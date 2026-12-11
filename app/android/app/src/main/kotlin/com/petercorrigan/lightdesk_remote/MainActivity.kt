package com.petercorrigan.lightdesk_remote

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        DeskPush.clearOldChecks(this)
    }

    override fun onResume() {
        super.onResume()
        DeskPush.register(this)         // the desk learns (again) where to tell this phone the room changed
    }

    // Opens the Tailscale app (or its Play Store page if it isn't installed).
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "lightdesk/apps").setMethodCallHandler { call, result ->
            if (call.method == "openTailscale") {
                val launch = packageManager.getLaunchIntentForPackage("com.tailscale.ipn")
                    ?: Intent(Intent.ACTION_VIEW, Uri.parse("market://details?id=com.tailscale.ipn"))
                launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                try { startActivity(launch); result.success(true) } catch (e: Exception) { result.success(false) }
            } else result.notImplemented()
        }
        // The home-screen widget: the app tells it where the desk is and, while connected, whether anything is lit.
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "lightdesk/widget").setMethodCallHandler { call, result ->
            if (call.method == "update") {
                PowerWidget.fromApp(this, call.argument<List<String>>("homes") ?: listOf(),
                    call.argument<List<String>>("remotes") ?: listOf(), call.argument<Boolean>("on"))
                result.success(true)
            } else result.notImplemented()
        }
    }
}
