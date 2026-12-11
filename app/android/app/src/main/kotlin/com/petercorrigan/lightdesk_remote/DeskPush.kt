package com.petercorrigan.lightdesk_remote

import android.app.job.JobScheduler
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.util.Log
import com.google.firebase.messaging.FirebaseMessaging
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

// The desk tells this phone the moment the room goes on or off (Peter, 29 Oct: "send a message whenever the button
// is pressed to keep them in sync"), through Firebase Cloud Messaging, so the home-screen widget is right without
// asking the desk on a timer. The phone gives the desk its FCM address (token) when the app starts, when FCM
// changes it, and when the desk's address changes; the desk keeps it (lightdesk/push.py). Each time the app comes
// to the front it checks again (at most hourly once the desk has it), so a first try that Firebase or the network
// let down (29 Oct: the first install never registered) is put right the next time the app is opened.
object DeskPush {
    private const val TAG = "DeskPush"
    private const val PREFS = "desk_push"
    private const val TOKEN = "token"           // the push address the desk last took
    private const val AT = "at"                 // when (ms)
    private const val AGAIN_MS = 3_600_000L     // registered within the hour with the same address: nothing to do

    /** Send this phone's FCM token to the desk (in the background; nothing waits for it). force: even if the desk
     *  took this same address within the hour (the desk's address changed). */
    fun register(context: Context, force: Boolean = false) {
        val app = context.applicationContext
        try {
            val task = FirebaseMessaging.getInstance().token
            task.addOnCompleteListener { t ->
                val token = if (t.isSuccessful) t.result else null
                if (token == null) {
                    Log.w(TAG, "Firebase gave no push address", t.exception)
                    return@addOnCompleteListener
                }
                val p = prefs(app)
                if (!force && p.getString(TOKEN, null) == token && System.currentTimeMillis() - p.getLong(AT, 0) < AGAIN_MS) {
                    return@addOnCompleteListener
                }
                Log.i(TAG, "Sending this phone's push address to the desk")
                Thread { send(app, token) }.start()
            }
            Handler(Looper.getMainLooper()).postDelayed({
                if (!task.isComplete) Log.w(TAG, "Firebase has given no push address after 30 s (Google Play services?)")
            }, 30_000)
        } catch (e: Exception) {
            Log.w(TAG, "Firebase isn't set up", e)
        }
    }

    /** (Off the main thread.) The home network's desks first, then Tailscale; true once one has it. */
    fun send(context: Context, token: String): Boolean {
        val body = JSONObject().put("token", token).toString().toByteArray()
        for (bases in PowerWidget.bases(context)) {
            for (base in bases) {
                var c: HttpURLConnection? = null
                try {
                    c = URL("$base/api/push/register").openConnection() as HttpURLConnection
                    c.connectTimeout = if (PowerWidget.remote(base)) 3000 else 1000
                    c.readTimeout = 3000
                    c.requestMethod = "POST"
                    c.doOutput = true
                    c.setRequestProperty("Content-Type", "application/json")
                    c.outputStream.use { it.write(body) }
                    val code = c.responseCode
                    if (code == 200 && JSONObject(c.inputStream.bufferedReader().use { it.readText() }).optBoolean("ok")) {
                        Log.i(TAG, "Registered with the desk at $base")
                        prefs(context).edit().putString(TOKEN, token).putLong(AT, System.currentTimeMillis()).apply()
                        return true
                    }
                    Log.w(TAG, "The desk at $base answered $code")
                } catch (e: Exception) {
                    Log.w(TAG, "No answer from $base (${e.javaClass.simpleName}: ${e.message})")
                } finally {
                    c?.disconnect()
                }
            }
        }
        Log.w(TAG, "No desk took this phone's push address; it tries again when the app next opens")
        return false
    }

    private fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    /** Before push, the widget had WorkManager check the desk every 15 minutes; that library is gone, so its
     *  leftover job (scheduled on phones that had that build) is cancelled once rather than left to fail. */
    fun clearOldChecks(context: Context) {
        try {
            val jobs = context.getSystemService(JobScheduler::class.java) ?: return
            for (job in jobs.allPendingJobs) {
                if (job.service.className.startsWith("androidx.work.")) jobs.cancel(job.id)
            }
        } catch (_: Exception) {
        }
    }
}

/** Firebase hands the desk's messages here, even when the app is closed. */
class DeskPushService : FirebaseMessagingService() {
    override fun onMessageReceived(message: RemoteMessage) {
        val data = message.data
        if (data["type"] == "power") {
            Log.i("DeskPush", "The desk says the room is ${if (data["on"] == "true") "on" else "off"}")
            PowerWidget.fromPush(applicationContext, data["on"] == "true", data["at"]?.toLongOrNull() ?: 0)
        }
    }

    override fun onNewToken(token: String) {
        Log.i("DeskPush", "Firebase gave this phone a new push address")
        DeskPush.send(applicationContext, token)       // (FCM already calls this off the main thread)
    }
}
