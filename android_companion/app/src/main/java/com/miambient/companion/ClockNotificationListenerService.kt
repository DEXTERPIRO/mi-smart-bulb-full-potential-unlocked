package com.miambient.companion

import android.app.Notification
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Watches ONLY Google Clock (com.google.android.deskclock).
 * Drives the Mi Smart Bulb DIRECTLY over Wi-Fi (Yeelight LAN TCP 55443) — no PC needed!
 *
 * Classification rules derived directly from Pixel 10 debug log:
 * - RINGING (POSTED):  channelId == "Firing" && category == "alarm" (non-group-summary)
 * - STOPPED (REMOVED): removal of the active Firing notification (handles both Snooze and Dismiss)
 * - IGNORED:           "Upcoming Alarms v2", "Snoozed Alarms v2", and group summaries (FLAG_GROUP_SUMMARY)
 */
class ClockNotificationListenerService : NotificationListenerService() {

    private val activeFiringKeys = mutableSetOf<String>()

    override fun onListenerConnected() {
        super.onListenerConnected()
        AppPrefs.setLastEvent(this, "Listener connected (PC-free direct bulb mode)")
    }

    override fun onListenerDisconnected() {
        super.onListenerDisconnected()
        AppPrefs.setLastEvent(this, "Listener disconnected")
    }

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        if (sbn.packageName != GOOGLE_CLOCK_PACKAGE) return
        AppPrefs.appendDebugLog(this, formatNotification("POSTED", sbn))

        when (classifyPosted(sbn)) {
            AlarmEvent.RINGING -> {
                val added = synchronized(activeFiringKeys) { activeFiringKeys.add(sbn.key) }
                if (added) {
                    BulbAlarmRunner.start(this, "Google Clock")
                }
            }
            AlarmEvent.STOPPED -> Unit
            AlarmEvent.IGNORE -> {
                val ch = sbn.notification.channelId ?: "-"
                AppPrefs.setLastEvent(this, "Ignored Clock POSTED (ch=$ch)")
            }
        }
    }

    override fun onNotificationRemoved(sbn: StatusBarNotification, rankingMap: RankingMap?, reason: Int) {
        if (sbn.packageName != GOOGLE_CLOCK_PACKAGE) return
        AppPrefs.appendDebugLog(this, formatNotification("REMOVED (reason=$reason)", sbn))

        val wasActive = synchronized(activeFiringKeys) { activeFiringKeys.remove(sbn.key) }
        val isFiring = isFiringNotification(sbn.notification)
        if (wasActive || isFiring) {
            BulbAlarmRunner.stop(this, settleWarmWhite = true)
        } else {
            val ch = sbn.notification.channelId ?: "-"
            AppPrefs.setLastEvent(this, "Ignored Clock REMOVED (ch=$ch)")
        }
    }

    private fun isFiringNotification(n: Notification): Boolean {
        if ((n.flags and Notification.FLAG_GROUP_SUMMARY) != 0) return false
        return n.channelId == FIRING_CHANNEL_ID && n.category == Notification.CATEGORY_ALARM
    }

    private fun classifyPosted(sbn: StatusBarNotification): AlarmEvent {
        val n = sbn.notification
        if ((n.flags and Notification.FLAG_GROUP_SUMMARY) != 0) return AlarmEvent.IGNORE
        val ch = n.channelId ?: ""
        if (ch.startsWith("Upcoming Alarms", ignoreCase = true) ||
            ch.startsWith("Snoozed Alarms", ignoreCase = true)
        ) {
            return AlarmEvent.IGNORE
        }
        return if (isFiringNotification(n)) AlarmEvent.RINGING else AlarmEvent.IGNORE
    }

    private fun formatNotification(event: String, sbn: StatusBarNotification): String {
        val ts = SimpleDateFormat("HH:mm:ss.SSS", Locale.US).format(Date())
        val n = sbn.notification
        val extras = n.extras
        val actionTitles = n.actions?.mapNotNull { it.title?.toString() } ?: emptyList()

        return buildString {
            appendLine("=== $ts | $event ===")
            appendLine("key=${sbn.key}")
            appendLine("id=${sbn.id} tag=${sbn.tag} isOngoing=${sbn.isOngoing} postTime=${sbn.postTime}")
            appendLine("category=${n.category} channelId=${n.channelId} flags=0x${Integer.toHexString(n.flags)}")
            appendLine("fullScreenIntent=${n.fullScreenIntent != null} actions=$actionTitles")
            appendLine("title=${extras?.getCharSequence(Notification.EXTRA_TITLE)}")
            appendLine("text=${extras?.getCharSequence(Notification.EXTRA_TEXT)}")
            appendLine("extraKeys=${extras?.keySet()?.sorted()?.joinToString(",")}")
        }
    }

    private enum class AlarmEvent { RINGING, STOPPED, IGNORE }

    companion object {
        const val GOOGLE_CLOCK_PACKAGE = "com.google.android.deskclock"
        const val FIRING_CHANNEL_ID = "Firing"
    }
}
