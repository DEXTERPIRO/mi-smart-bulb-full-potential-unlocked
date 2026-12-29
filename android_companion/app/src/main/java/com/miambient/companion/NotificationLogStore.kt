package com.miambient.companion

import android.content.Context
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Simple persistent store for PC connection settings and Google Clock debug logs.
 * Never logs or exposes the shared secret in debug logs.
 */
object AppPrefs {
    private const val PREFS_NAME = "mi_ambient_companion_prefs"
    private const val KEY_BULB_IP = "bulb_ip"
    private const val KEY_ALARM_STYLE = "alarm_style"
    private const val KEY_PC_IP = "pc_ip"
    private const val KEY_PC_PORT = "pc_port"
    private const val KEY_SECRET = "alarm_secret"
    private const val KEY_LAST_EVENT = "last_event"
    private const val KEY_DEBUG_LOG = "debug_log"
    private const val MAX_LOG_CHARS = 24000

    private val lock = Any()
    private val listeners = mutableSetOf<() -> Unit>()

    fun addListener(listener: () -> Unit) {
        synchronized(lock) { listeners.add(listener) }
    }

    fun removeListener(listener: () -> Unit) {
        synchronized(lock) { listeners.remove(listener) }
    }

    private fun notifyListeners() {
        val snapshot = synchronized(lock) { listeners.toList() }
        snapshot.forEach { it.invoke() }
    }

    private fun prefs(context: Context) =
        context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    fun getBulbIp(context: Context): String = prefs(context).getString(KEY_BULB_IP, "") ?: ""

    fun saveBulbIp(context: Context, ip: String) {
        prefs(context).edit().putString(KEY_BULB_IP, ip.trim()).apply()
    }

    fun getAlarmStyle(context: Context): String =
        prefs(context).getString(KEY_ALARM_STYLE, BulbAlarmRunner.AlarmStyle.WHITE_FLASH.id)
            ?: BulbAlarmRunner.AlarmStyle.WHITE_FLASH.id

    fun saveAlarmStyle(context: Context, styleId: String) {
        prefs(context).edit().putString(KEY_ALARM_STYLE, styleId).apply()
    }

    fun getPcIp(context: Context): String = prefs(context).getString(KEY_PC_IP, "192.168.0.127") ?: "192.168.0.127"

    fun getPcPort(context: Context): Int = prefs(context).getInt(KEY_PC_PORT, 8765)

    fun getSecret(context: Context): String = prefs(context).getString(KEY_SECRET, "") ?: ""

    fun saveConnection(context: Context, ip: String, port: Int, secret: String) {
        prefs(context).edit()
            .putString(KEY_PC_IP, ip.trim())
            .putInt(KEY_PC_PORT, port)
            .putString(KEY_SECRET, secret.trim())
            .apply()
    }

    fun getLastEvent(context: Context): String = prefs(context).getString(KEY_LAST_EVENT, "None yet") ?: "None yet"

    fun setLastEvent(context: Context, text: String) {
        val ts = SimpleDateFormat("HH:mm:ss", Locale.US).format(Date())
        prefs(context).edit().putString(KEY_LAST_EVENT, "[$ts] $text").apply()
        notifyListeners()
    }

    fun getDebugLog(context: Context): String = prefs(context).getString(KEY_DEBUG_LOG, "") ?: ""

    fun appendDebugLog(context: Context, entry: String) {
        synchronized(lock) {
            val existing = getDebugLog(context)
            val combined = if (existing.isEmpty()) entry else "$existing\n\n$entry"
            val trimmed = if (combined.length > MAX_LOG_CHARS) {
                combined.takeLast(MAX_LOG_CHARS)
            } else {
                combined
            }
            prefs(context).edit().putString(KEY_DEBUG_LOG, trimmed).apply()
        }
        notifyListeners()
    }

    fun clearDebugLog(context: Context) {
        synchronized(lock) {
            prefs(context).edit().remove(KEY_DEBUG_LOG).apply()
        }
        notifyListeners()
    }
}
