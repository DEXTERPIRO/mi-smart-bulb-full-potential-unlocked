package com.miambient.companion

import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.BufferedWriter
import java.io.IOException
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.Inet4Address
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.Socket

data class BulbResult(
    val ok: Boolean,
    val message: String,
)

data class BulbSnapshot(
    val powerOn: Boolean,
    val brightness: Int,
    val colorTemp: Int,
    val rgb: Int,
    val colorMode: Int,
)

/**
 * Direct Yeelight LAN (TCP 55443) client using pure Java sockets — zero third-party SDKs.
 * Enforces private RFC 1918 / loopback IPv4 addresses only.
 * Works completely without the PC turned on.
 */
class YeelightLanClient(
    private val port: Int = YEELIGHT_PORT,
    private val connectTimeoutMs: Int = 2500,
    private val readTimeoutMs: Int = 3000,
    private val maxRetries: Int = 2,
) {

    fun testConnection(ip: String): BulbResult {
        val resp = sendCommand(ip, "get_prop", JSONArray().put("power").put("bright").put("ct").put("color_mode"))
        if (!resp.ok) return resp
        return BulbResult(true, "Connected to bulb (${resp.message})")
    }

    fun readState(ip: String): BulbSnapshot? {
        val resp = sendCommand(
            ip,
            "get_prop",
            JSONArray().put("power").put("bright").put("ct").put("rgb").put("color_mode"),
        )
        if (!resp.ok) return null
        return try {
            val arr = JSONArray(resp.message)
            val powerOn = arr.optString(0, "off").equals("on", ignoreCase = true)
            val brightness = arr.optString(1, "80").toIntOrNull()?.coerceIn(1, 100) ?: 80
            val ct = arr.optString(2, "4000").toIntOrNull()?.coerceIn(1700, 6500) ?: 4000
            val rawRgb = arr.optString(3, "16777215").toIntOrNull() ?: 0xFFFFFF
            val rgbColor = android.graphics.Color.rgb(
                (rawRgb shr 16) and 0xFF,
                (rawRgb shr 8) and 0xFF,
                rawRgb and 0xFF,
            )
            val mode = arr.optString(4, "2").toIntOrNull() ?: 2
            BulbSnapshot(powerOn, brightness, ct, rgbColor, mode)
        } catch (_: Exception) {
            null
        }
    }

    fun setPower(ip: String, on: Boolean, durationMs: Int = 80): BulbResult {
        val params = JSONArray()
            .put(if (on) "on" else "off")
            .put("smooth")
            .put(durationMs.coerceAtLeast(30))
        return sendCommand(ip, "set_power", params)
    }

    fun setRgb(ip: String, r: Int, g: Int, b: Int, durationMs: Int = 80): BulbResult {
        var cr = r.coerceIn(0, 255)
        var cg = g.coerceIn(0, 255)
        var cb = b.coerceIn(0, 255)
        // Yeelight LAN rejects RGB value 0 (pure black).
        if (cr == 0 && cg == 0 && cb == 0) {
            cr = 1
            cg = 1
            cb = 1
        }
        val rgbInt = (cr shl 16) or (cg shl 8) or cb
        val params = JSONArray()
            .put(rgbInt)
            .put("smooth")
            .put(durationMs.coerceAtLeast(30))
        return sendCommand(ip, "set_rgb", params)
    }

    fun setBrightness(ip: String, level: Int, durationMs: Int = 80): BulbResult {
        val clamped = level.coerceIn(1, 100)
        val params = JSONArray()
            .put(clamped)
            .put("smooth")
            .put(durationMs.coerceAtLeast(30))
        return sendCommand(ip, "set_bright", params)
    }

    fun setColorTemp(ip: String, kelvin: Int, durationMs: Int = 80): BulbResult {
        val clamped = kelvin.coerceIn(1700, 6500)
        val params = JSONArray()
            .put(clamped)
            .put("smooth")
            .put(durationMs.coerceAtLeast(30))
        return sendCommand(ip, "set_ct_abx", params)
    }

    /**
     * Start an on-bulb Yeelight colour flow (start_cf).
     * Flow runs directly inside the bulb even if the phone locks again.
     */
    fun startFlow(ip: String, count: Int, flowExpression: String, action: Int = FLOW_ACTION_RECOVER): BulbResult {
        val onRes = setPower(ip, true, durationMs = 80)
        if (!onRes.ok) return onRes
        val params = JSONArray()
            .put(count.coerceAtLeast(0))
            .put(action)
            .put(flowExpression)
        return sendCommand(ip, "start_cf", params)
    }

    fun stopFlow(ip: String): BulbResult =
        sendCommand(ip, "stop_cf", JSONArray())

    fun exitMusicMode(ip: String): BulbResult =
        sendCommand(ip, "set_music", JSONArray().put(0))

    private fun sendCommand(rawIp: String, method: String, params: JSONArray): BulbResult {
        val ip = rawIp.trim()
        if (!isPrivateLanIpv4(ip)) {
            return BulbResult(false, "Refused: bulb IP must be a private LAN IPv4 address.")
        }

        val payload = JSONObject()
            .put("id", 1)
            .put("method", method)
            .put("params", params)
            .toString() + "\r\n"

        var lastError = "Unknown error"
        for (attempt in 1..maxRetries) {
            var socket: Socket? = null
            try {
                socket = Socket()
                socket.connect(InetSocketAddress(ip, port), connectTimeoutMs)
                socket.soTimeout = readTimeoutMs

                val writer = BufferedWriter(OutputStreamWriter(socket.getOutputStream(), Charsets.US_ASCII))
                writer.write(payload)
                writer.flush()

                val reader = BufferedReader(InputStreamReader(socket.getInputStream(), Charsets.US_ASCII))
                val line = reader.readLine() ?: return BulbResult(false, "Empty reply from bulb")

                val json = JSONObject(line)
                return if (json.has("error")) {
                    val errObj = json.optJSONObject("error")
                    BulbResult(false, errObj?.optString("message") ?: line)
                } else {
                    BulbResult(true, json.opt("result")?.toString() ?: "ok")
                }
            } catch (e: IOException) {
                lastError = "${e.javaClass.simpleName}: ${e.message ?: "connection failed"}"
                if (attempt < maxRetries) {
                    try {
                        Thread.sleep(250L * attempt)
                    } catch (_: InterruptedException) {
                        Thread.currentThread().interrupt()
                        return BulbResult(false, "Interrupted")
                    }
                }
            } catch (e: Exception) {
                return BulbResult(false, "${e.javaClass.simpleName}: ${e.message ?: "error"}")
            } finally {
                try {
                    socket?.close()
                } catch (_: IOException) {
                }
            }
        }
        return BulbResult(false, "Failed after $maxRetries attempts: $lastError")
    }

    companion object {
        const val YEELIGHT_PORT = 55443
        const val FLOW_ACTION_RECOVER = 0

        fun rgbInt(r: Int, g: Int, b: Int): Int =
            (r.coerceIn(0, 255) shl 16) or (g.coerceIn(0, 255) shl 8) or b.coerceIn(0, 255)

        fun isPrivateLanIpv4(host: String): Boolean {
            val parts = host.split(".")
            if (parts.size != 4) return false
            val nums = parts.map { it.toIntOrNull() ?: return false }
            if (nums.any { it !in 0..255 }) return false
            return try {
                val addr = InetAddress.getByName(host)
                addr is Inet4Address && (addr.isSiteLocalAddress || addr.isLoopbackAddress)
            } catch (_: Exception) {
                false
            }
        }
    }
}
