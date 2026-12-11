package com.petercorrigan.lightdesk_remote

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import android.os.Build
import android.os.PersistableBundle
import android.util.Log

// The widget's talking to the desk (PowerWidget.switch and check), as an expedited job. Android lets an expedited
// job use the network while the phone dozes and while the app is in the background; a widget's own receiver gets
// neither (tested on Peter's phone, 9 Nov: the same check failed every address in Doze from the receiver).
class WidgetJob : JobService() {

    override fun onStartJob(params: JobParameters): Boolean {
        val extras = params.extras
        Thread {
            try {
                if (params.jobId == SWITCH) PowerWidget.switch(applicationContext, extras.getLong(TAPPED_AT))
                else PowerWidget.check(applicationContext)
            } finally {
                jobFinished(params, false)
            }
        }.start()
        return true
    }

    // Android stopped it half way (rare for a job this short): the widget's own time limit shows it as not found.
    override fun onStopJob(params: JobParameters) = false

    companion object {
        private const val TAG = "WidgetJob"
        private const val CHECK = 1
        private const val SWITCH = 2
        private const val TAPPED_AT = "tappedAt"

        fun check(context: Context) = schedule(context, CHECK, PersistableBundle())

        fun switch(context: Context, tappedAt: Long) =
            schedule(context, SWITCH, PersistableBundle().apply { putLong(TAPPED_AT, tappedAt) })

        /** Expedited where Android allows it (12 and later, within the app's daily allowance, which a widget's few
         *  quick asks never use up); otherwise as an ordinary job as soon as there is a network. */
        private fun schedule(context: Context, id: Int, extras: PersistableBundle) {
            val js = context.getSystemService(JobScheduler::class.java) ?: return
            fun job(expedited: Boolean) = JobInfo.Builder(id, ComponentName(context, WidgetJob::class.java))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setExtras(extras)
                .apply { if (expedited && Build.VERSION.SDK_INT >= 31) setExpedited(true) }
                .build()
            if (js.schedule(job(true)) == JobScheduler.RESULT_SUCCESS) return
            Log.w(TAG, "expedited job refused; scheduling an ordinary one")
            js.schedule(job(false))
        }
    }
}
