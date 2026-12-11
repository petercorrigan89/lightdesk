package com.petercorrigan.lightdesk_remote

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.util.Log
import android.widget.RemoteViews
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Callable
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

// The home-screen widget: one tap switches every light off or on, as the app's power button does (the desk's
// /api/power: All off, or All on with the house deciding). It talks to the desk itself, so the app needn't be open.
// It says what the room is in words and by the icon's shape (a filled disc when lit, a ring when off).
// It never asks the desk on a timer: the desk tells the phone the moment the room goes on or off, through Firebase
// (DeskPush.kt), and the open app keeps it right too.
//
// The asking itself runs in WidgetJob, an expedited job, never in this receiver's own thread. Android cuts a
// background app off the network while the phone dozes and for a moment after it wakes (Android 16 on Peter's phone:
// "blocked=DOZE|APP_BACKGROUND"), so a tap straight after waking the phone used to fail every address within a
// second and say "No desk" (Peter, 9 Nov, about 01:45). Expedited jobs are let through, and the job keeps trying for
// a while, saying "Trying…", before it gives up.
class PowerWidget : AppWidgetProvider() {

    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        render(context)
        WidgetJob.check(context)                // just added, the app updated, or the phone restarted
    }

    override fun onReceive(context: Context, intent: Intent) {
        when (intent.action) {
            TAP -> tap(context)
            else -> super.onReceive(context, intent)
        }
    }

    private fun tap(context: Context) {
        val p = prefs(context)
        if (busy(p)) return                                  // already on its way
        val now = System.currentTimeMillis()
        p.edit().putString(STATUS, "busy").putLong(BUSY_AT, now).putString(DOING, "switch").commit()
        render(context)
        WidgetJob.switch(context, now)
    }

    companion object {
        const val TAP = "com.petercorrigan.lightdesk_remote.POWER_TAP"
        private const val TAG = "PowerWidget"
        private const val PREFS = "power_widget"
        private const val ON = "on"
        private const val STATUS = "status"     // ok | busy | trying | lost (desk not found) | offline (no network)
        private const val DOING = "doing"       // while busy or trying: switch | check
        private const val BUSY_AT = "busyAt"
        private const val KNOWN_AT = "knownAt"  // when what it shows was true (ms), so an older message can't undo it
        private const val HOMES = "homes"
        private const val REMOTES = "remotes"

        // How long a tap or a check keeps trying before it says so. Long enough to ride out the phone waking up and
        // the Wi-Fi coming back; short enough that a switch never lands long after the tap.
        const val SWITCH_WINDOW_MS = 15_000L
        const val CHECK_WINDOW_MS = 20_000L
        // Busy or trying for longer than this means Android stopped the job half way: the next tap isn't blocked.
        private const val STALE_MS = 45_000L

        // Until the app has told it (the app sends the addresses on the Connection page): the Pi by Wi-Fi and by cable.
        // The house's own addresses, built in from house.json (app/android/app/build.gradle.kts).
        private val defaultHomes = listOf("http://${BuildConfig.DESK_WIFI}:8000", "http://${BuildConfig.DESK_CABLE}:8000")
        private val defaultRemotes = listOf("https://${BuildConfig.DESK_TAILSCALE}")

        fun prefs(context: Context): SharedPreferences = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

        private fun working(p: SharedPreferences) = p.getString(STATUS, "") in setOf("busy", "trying")
        private fun busy(p: SharedPreferences) = working(p) && System.currentTimeMillis() - p.getLong(BUSY_AT, 0) < STALE_MS

        /** From the app while it's open: where the desk is, and (when it's connected) whether anything is lit. */
        fun fromApp(context: Context, homes: List<String>, remotes: List<String>, on: Boolean?) {
            val p = prefs(context)
            val moved = (homes.isNotEmpty() && homes != list(p, HOMES, defaultHomes)) ||
                (remotes.isNotEmpty() && remotes != list(p, REMOTES, defaultRemotes))
            val e = p.edit()
            if (homes.isNotEmpty()) e.putString(HOMES, homes.joinToString("\n"))
            if (remotes.isNotEmpty()) e.putString(REMOTES, remotes.joinToString("\n"))
            if (on != null && !busy(p)) e.putBoolean(ON, on).putString(STATUS, "ok").putLong(KNOWN_AT, System.currentTimeMillis())
            e.commit()
            render(context)
            if (moved) DeskPush.register(context, force = true)       // a desk at a new address learns where this phone is
        }

        /** The desk's message that the room went on or off (at: when, by the desk's clock). Shown straight away,
         *  unless something newer is already shown; during a tap the switch's own answer still follows. */
        fun fromPush(context: Context, on: Boolean, at: Long) {
            val p = prefs(context)
            if (at in 1 until p.getLong(KNOWN_AT, 0)) return
            val e = p.edit().putBoolean(ON, on).putLong(KNOWN_AT, maxOf(at, 1))
            if (!busy(p)) e.putString(STATUS, "ok")
            e.commit()
            render(context)
        }

        /** The desk's addresses: the home network ones, then the Tailscale ones. */
        fun bases(context: Context): List<List<String>> {
            val p = prefs(context)
            return listOf(list(p, HOMES, defaultHomes), list(p, REMOTES, defaultRemotes))
        }

        /** Ask the desk what the room is and show it, trying for a while (run by WidgetJob, off the main thread).
         *  A check doesn't take over the widget while a tap is on its way. */
        fun check(context: Context) {
            val p = prefs(context)
            if (busy(p)) return                                       // a tap is on its way and will say
            p.edit().putString(DOING, "check").putLong(BUSY_AT, System.currentTimeMillis()).commit()
            save(context, keepTrying(context, CHECK_WINDOW_MS) { find(context)?.second })
        }

        /** The tap: the room goes to the opposite of what it really is now, not of what the widget last saw (the
         *  house or the app may have changed it since: Peter, 29 Oct, the widget "reversed from what the lights are").
         *  The desk is asked for the room first and then told on or off outright, so trying again after a lost answer
         *  can't switch it back. tappedAt: when the tap was; a switch that couldn't start soon after it never runs. */
        fun switch(context: Context, tappedAt: Long) {
            if (System.currentTimeMillis() - tappedAt > SWITCH_WINDOW_MS) {   // Android held the job back too long
                save(context, null)
                return
            }
            var target: Boolean? = null
            val result = keepTrying(context, SWITCH_WINDOW_MS - (System.currentTimeMillis() - tappedAt)) {
                val (base, on) = find(context) ?: return@keepTrying null
                val want = target ?: !on
                target = want
                if (on == want) on                                           // an earlier try got there after all
                else request(base, want)
            }
            save(context, result)
        }

        /** Runs attempt until it gives an answer or the time is up, waiting a little longer between tries. After the
         *  first miss the widget says "Trying…". The answer, or null. */
        private fun keepTrying(context: Context, windowMs: Long, attempt: () -> Boolean?): Boolean? {
            val until = System.currentTimeMillis() + windowMs
            var pause = 500L
            var tries = 0
            while (true) {
                attempt()?.let { return it }
                tries++
                Log.i(TAG, "desk didn't answer (try $tries, network ${if (online(context)) "up" else "down"})")
                if (tries == 1) {
                    prefs(context).edit().putString(STATUS, "trying").commit()
                    render(context)
                }
                if (System.currentTimeMillis() + pause >= until) return null
                Thread.sleep(pause)
                pause = minOf(pause * 2, 4000L)
            }
        }

        /** What it shows after asking: the room (on), or, when the desk never answered, why. */
        private fun save(context: Context, on: Boolean?) {
            val e = prefs(context).edit()
            if (on == null) e.putString(STATUS, if (online(context)) "lost" else "offline")
            else e.putBoolean(ON, on).putString(STATUS, "ok").putLong(KNOWN_AT, System.currentTimeMillis())
            e.commit()
            render(context)
        }

        /** Whether this app can reach any network at all just now (Android says none while it holds the app back). */
        private fun online(context: Context): Boolean {
            val cm = context.getSystemService(ConnectivityManager::class.java) ?: return true
            val caps = cm.activeNetwork?.let { cm.getNetworkCapabilities(it) } ?: return false
            return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) ||
                caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) || caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)
        }

        private fun list(p: SharedPreferences, key: String, fallback: List<String>) =
            p.getString(key, null)?.split("\n")?.filter { it.isNotBlank() }?.ifEmpty { null } ?: fallback

        /** The desk: the home network first (quick), then Tailscale; the addresses in each are asked at the same time
         *  and the first to answer is used, as the app does. Its address and whether anything is lit, or null. */
        private fun find(context: Context): Pair<String, Boolean>? {
            for (bases in bases(context)) {
                val pool = Executors.newFixedThreadPool(bases.size)
                try {
                    val tries = bases.map { b -> Callable { Pair(b, request(b, null) ?: throw Exception("no answer")) } }
                    return pool.invokeAny(tries, wait(bases.first()), TimeUnit.MILLISECONDS)
                } catch (_: Exception) {
                } finally {
                    pool.shutdownNow()
                }
            }
            return null
        }

        fun remote(base: String) = base.startsWith("https")
        // Each try waits past the first resend of a lost connection request (Android resends after 1 s), which a
        // phone just waking up often needs.
        private fun connectTimeout(base: String) = if (remote(base)) 3000 else 2000
        private fun wait(base: String) = if (remote(base)) 5000L else 3000L

        /** GET (on null), or POST /api/power {"on": on}; whether anything is lit afterwards, or null if it didn't answer. */
        private fun request(base: String, on: Boolean?): Boolean? {
            var c: HttpURLConnection? = null
            return try {
                c = URL("$base/api/power").openConnection() as HttpURLConnection
                c.connectTimeout = connectTimeout(base)
                c.readTimeout = if (remote(base)) 3000 else 2500
                if (on != null) {
                    c.requestMethod = "POST"
                    c.doOutput = true
                    c.setRequestProperty("Content-Type", "application/json")
                    c.outputStream.use { it.write("{\"on\":$on}".toByteArray()) }
                }
                if (c.responseCode != 200) return null
                JSONObject(c.inputStream.bufferedReader().use { it.readText() }).getBoolean("on")
            } catch (e: Exception) {
                Log.i(TAG, "$base: ${e.javaClass.simpleName}")
                null
            } finally {
                c?.disconnect()
            }
        }

        fun render(context: Context) {
            val manager = AppWidgetManager.getInstance(context)
            val ids = manager.getAppWidgetIds(ComponentName(context, PowerWidget::class.java))
            if (ids.isEmpty()) return
            val p = prefs(context)
            val status = p.getString(STATUS, "").let { if (working(p) && !busy(p)) "lost" else it }   // (stopped half way)
            val known = p.contains(ON) && status !in setOf("lost", "offline")
            val on = known && p.getBoolean(ON, false)
            val lit = on && status == "ok"
            val switching = p.getString(DOING, "") == "switch"
            // One cell: one word under the icon; the whole sentence for TalkBack.
            val (word, title, sub) = when {
                status == "busy" && switching -> Triple("…", "Switching…", "One moment")
                status == "busy" -> Triple("…", "Checking…", "One moment")
                status == "trying" -> Triple("Trying…", "Looking for the desk", if (switching) "Still trying to switch" else "One moment")
                status == "lost" -> Triple("No desk", "Desk not found", "Tap to try again")
                status == "offline" -> Triple("Offline", "This phone has no network", "Tap to try again")
                !known -> Triple("…", "Checking…", "One moment")
                on -> Triple("On", "Lights on", "Tap to switch off")
                else -> Triple("Off", "Lights off", "Tap to switch on")
            }
            val v = RemoteViews(context.packageName, R.layout.power_widget)
            v.setTextViewText(R.id.power_title, word)
            v.setTextViewText(R.id.power_sub, sub)
            // On: a filled disc, bright words on a lighter card. Off (or not sure): a ring, dimmer words, nearly black.
            v.setImageViewResource(R.id.power_icon, if (lit) R.drawable.power_on else R.drawable.power_off)
            v.setInt(R.id.power_root, "setBackgroundResource", if (lit) R.drawable.power_bg_on else R.drawable.power_bg_off)
            v.setTextColor(R.id.power_title, if (lit) 0xFFEBE7DF.toInt() else 0xFFC9C5BD.toInt())
            v.setTextColor(R.id.power_sub, if (lit) 0xFFC9C5BD.toInt() else 0xFF8F8B84.toInt())
            v.setContentDescription(R.id.power_root, "$title. $sub")
            val tap = Intent(context, PowerWidget::class.java).setAction(TAP)
            val press = PendingIntent.getBroadcast(context, 0, tap, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            v.setOnClickPendingIntent(R.id.power_cell, press)     // the whole cell, not only the card
            v.setOnClickPendingIntent(R.id.power_root, press)
            manager.updateAppWidget(ids, v)
        }
    }
}
