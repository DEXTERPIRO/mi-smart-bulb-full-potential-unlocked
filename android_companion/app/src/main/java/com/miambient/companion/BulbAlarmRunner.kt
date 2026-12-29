package com.miambient.companion

import android.content.Context
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Runs the PC-free wake-up alarm sequence directly on the bulb over Yeelight LAN (TCP 55443).
 *
 * Brighter, high-visibility alarm curves (all flashing capped at >= 500 ms/step -> <= 2 flashes/sec):
 * - white_flash (default): 5000 K crisp white flashing bright (60% -> 100%) <-> dim (10%)
 * - red_alert:             vivid red flashing bright (60% -> 100%) <-> dim (12%)
 * - sunrise:               bright warm-to-daylight ramp (1700 K -> 5500 K, 20% -> 100%, no flash)
 * - warm_pulse:            warm white breathing pulse (55% -> 100%)
 * - rainbow:               bright multicolour flashing (55% -> 100%)
 *
 * Every style hits 100% peak brightness rapidly and finishes on 5000 K, 100%.
 * Stopping (snooze / dismiss / Stop button) cancels immediately and settles to warm white (4000 K, 80%).
 */
object BulbAlarmRunner {

    enum class AlarmStyle(val id: String, val label: String) {
        WHITE_FLASH("white_flash", "White Flash"),
        RED_ALERT("red_alert", "Red Flash"),
        SUNRISE("sunrise", "Sunrise Ramp"),
        WARM_PULSE("warm_pulse", "Warm Pulse"),
        RAINBOW("rainbow", "Colour Flash");

        companion object {
            fun fromId(id: String): AlarmStyle =
                entries.firstOrNull { it.id == id } ?: WHITE_FLASH
        }
    }

    private const val FLASH_STEP_MS = 560L // >= 500 ms -> <= 2 flashes/sec safety cap
    private const val RAMP_STEP_MS = 900L
    private const val DEFAULT_DURATION_MS = 60_000L

    private val RAINBOW_COLORS = arrayOf(
        Triple(255, 50, 30),
        Triple(255, 185, 0),
        Triple(30, 145, 255),
        Triple(255, 35, 185),
    )

    private val client = YeelightLanClient()
    private val lock = Any()
    private val running = AtomicBoolean(false)
    private var worker: Thread? = null

    fun isRunning(): Boolean = running.get()

    fun start(context: Context, source: String, durationMs: Long = DEFAULT_DURATION_MS) {
        val bulbIp = AppPrefs.getBulbIp(context)
        if (bulbIp.isEmpty()) {
            AppPrefs.setLastEvent(context, "ALARM FAILED: Set your bulb IP first")
            return
        }

        val style = AlarmStyle.fromId(AppPrefs.getAlarmStyle(context))
        stopInternal()

        val appContext = context.applicationContext
        running.set(true)
        AppPrefs.setLastEvent(appContext, "ALARM RINGING ($source · ${style.label})")

        val t = Thread {
            try {
                client.stopFlow(bulbIp)
                client.setPower(bulbIp, true, durationMs = 60)

                when (style) {
                    AlarmStyle.WHITE_FLASH -> runWhiteFlashRamp(bulbIp, durationMs)
                    AlarmStyle.RED_ALERT -> runRedFlashRamp(bulbIp, durationMs)
                    AlarmStyle.SUNRISE -> runSunriseRamp(bulbIp, durationMs)
                    AlarmStyle.WARM_PULSE -> runWarmPulseRamp(bulbIp, durationMs)
                    AlarmStyle.RAINBOW -> runRainbowFlashRamp(bulbIp, durationMs)
                }

                if (running.get()) {
                    client.setColorTemp(bulbIp, 5000, durationMs = 180)
                    client.setBrightness(bulbIp, 100, durationMs = 180)
                    AppPrefs.setLastEvent(appContext, "ALARM complete -> bright white (5000 K, 100%)")
                }
            } catch (_: InterruptedException) {
                // Cancelled cleanly by snooze/dismiss/stop.
            } catch (e: Exception) {
                AppPrefs.setLastEvent(appContext, "ALARM error: ${e.message ?: e.javaClass.simpleName}")
            } finally {
                running.set(false)
            }
        }
        t.name = "BulbAlarmWorker"
        synchronized(lock) { worker = t }
        t.start()
    }

    /** Ramp reaches 100% peak within the first ~15 seconds and stays bright. */
    private fun brightRamp(elapsed: Long, durationMs: Long, startPct: Int): Int {
        val rampWindow = (durationMs * 0.25f).coerceAtLeast(8_000f)
        val frac = (elapsed.toFloat() / rampWindow).coerceIn(0f, 1f)
        return (startPct + ((100 - startPct) * frac)).toInt().coerceIn(startPct, 100)
    }

    private fun runWhiteFlashRamp(bulbIp: String, durationMs: Long) {
        client.setColorTemp(bulbIp, 5000, durationMs = 80)
        val start = System.currentTimeMillis()
        var step = 0
        while (running.get()) {
            val elapsed = System.currentTimeMillis() - start
            if (elapsed >= durationMs) break
            val peak = brightRamp(elapsed, durationMs, startPct = 60)
            val bri = if (step % 2 == 0) peak else 10
            step++
            client.setBrightness(bulbIp, bri, durationMs = 90)
            Thread.sleep(FLASH_STEP_MS)
        }
    }

    private fun runRedFlashRamp(bulbIp: String, durationMs: Long) {
        client.setRgb(bulbIp, 255, 25, 15, durationMs = 80)
        val start = System.currentTimeMillis()
        var step = 0
        while (running.get()) {
            val elapsed = System.currentTimeMillis() - start
            if (elapsed >= durationMs) break
            val peak = brightRamp(elapsed, durationMs, startPct = 60)
            val bri = if (step % 2 == 0) peak else 12
            step++
            client.setBrightness(bulbIp, bri, durationMs = 90)
            Thread.sleep(FLASH_STEP_MS)
        }
    }

    private fun runSunriseRamp(bulbIp: String, durationMs: Long) {
        val start = System.currentTimeMillis()
        while (running.get()) {
            val elapsed = System.currentTimeMillis() - start
            if (elapsed >= durationMs) break
            val frac = (elapsed.toFloat() / durationMs.toFloat()).coerceIn(0f, 1f)
            val curved = frac * frac * (3f - 2f * frac)
            val bri = (20 + (80 * curved)).toInt().coerceIn(20, 100)
            val ct = (1700 + (3800 * curved)).toInt().coerceIn(1700, 5500)
            client.setColorTemp(bulbIp, ct, durationMs = 350)
            client.setBrightness(bulbIp, bri, durationMs = 350)
            Thread.sleep(RAMP_STEP_MS)
        }
    }

    private fun runWarmPulseRamp(bulbIp: String, durationMs: Long) {
        val start = System.currentTimeMillis()
        var step = 0
        while (running.get()) {
            val elapsed = System.currentTimeMillis() - start
            if (elapsed >= durationMs) break
            val frac = (elapsed.toFloat() / durationMs.toFloat()).coerceIn(0f, 1f)
            val peak = brightRamp(elapsed, durationMs, startPct = 55)
            val low = (peak * 0.35f).toInt().coerceIn(15, 40)
            val ct = (2700 + (1800 * frac)).toInt().coerceIn(2700, 4500)
            val bri = if (step % 2 == 0) peak else low
            step++
            client.setColorTemp(bulbIp, ct, durationMs = 450)
            client.setBrightness(bulbIp, bri, durationMs = 450)
            Thread.sleep(800L)
        }
    }

    private fun runRainbowFlashRamp(bulbIp: String, durationMs: Long) {
        val start = System.currentTimeMillis()
        var idx = 0
        while (running.get()) {
            val elapsed = System.currentTimeMillis() - start
            if (elapsed >= durationMs) break
            val bri = brightRamp(elapsed, durationMs, startPct = 55)
            val (r, g, b) = RAINBOW_COLORS[idx % RAINBOW_COLORS.size]
            idx++
            client.setBrightness(bulbIp, bri, durationMs = 100)
            client.setRgb(bulbIp, r, g, b, durationMs = 100)
            Thread.sleep(FLASH_STEP_MS)
        }
    }

    fun stop(context: Context, settleWarmWhite: Boolean = true) {
        val wasRunning = running.get()
        stopInternal()
        val bulbIp = AppPrefs.getBulbIp(context)
        if (!wasRunning || bulbIp.isEmpty()) return

        val appContext = context.applicationContext
        Thread {
            if (settleWarmWhite) {
                client.stopFlow(bulbIp)
                client.setPower(bulbIp, true, durationMs = 120)
                client.setColorTemp(bulbIp, 4000, durationMs = 180)
                client.setBrightness(bulbIp, 80, durationMs = 180)
            }
            AppPrefs.setLastEvent(appContext, "ALARM stopped -> warm white (4000 K, 80%)")
        }.start()
    }

    private fun stopInternal() {
        running.set(false)
        val t = synchronized(lock) {
            val prev = worker
            worker = null
            prev
        }
        t?.interrupt()
    }
}
