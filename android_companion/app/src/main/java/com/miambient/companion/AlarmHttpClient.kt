package com.miambient.companion

import java.io.IOException
import java.net.HttpURLConnection
import java.net.Inet4Address
import java.net.InetAddress
import java.net.URL

data class HttpResult(
    val ok: Boolean,
    val statusCode: Int,
    val message: String,
)

/**
 * Minimal stdlib HTTP client calling the PC's /ping, /alarm/start, and /alarm/stop.
 * Enforces plain HTTP strictly for private RFC 1918 / loopback IPv4 addresses only.
 * Never logs or includes the shared secret in error messages.
 */
class AlarmHttpClient(
    private val maxRetries: Int = 3,
    private val connectTimeoutMs: Int = 2500,
    private val readTimeoutMs: Int = 3000,
) {
    fun ping(pcIp: String, port: Int, secret: String): HttpResult =
        requestWithRetries(pcIp, port, "/ping", "GET", secret)

    fun startAlarm(pcIp: String, port: Int, secret: String): HttpResult =
        requestWithRetries(pcIp, port, "/alarm/start", "POST", secret)

    fun stopAlarm(pcIp: String, port: Int, secret: String): HttpResult =
        requestWithRetries(pcIp, port, "/alarm/stop", "POST", secret)

    private fun requestWithRetries(
        rawIp: String,
        port: Int,
        path: String,
        method: String,
        secret: String,
    ): HttpResult {
        val ip = rawIp.trim()
        if (!isPrivateLanIpv4(ip)) {
            return HttpResult(false, 0, "Refused: plain HTTP is allowed only for private LAN IPv4 addresses.")
        }
        if (port !in 1024..65535) {
            return HttpResult(false, 0, "Invalid port: $port")
        }
        val cleanedSecret = secret.trim()
        if (cleanedSecret.isEmpty()) {
            return HttpResult(false, 0, "Shared secret is empty.")
        }

        val url = URL("http://$ip:$port$path")
        var lastError = "Unknown error"

        for (attempt in 1..maxRetries) {
            var conn: HttpURLConnection? = null
            try {
                conn = (url.openConnection() as HttpURLConnection).apply {
                    requestMethod = method
                    connectTimeout = connectTimeoutMs
                    readTimeout = readTimeoutMs
                    useCaches = false
                    setRequestProperty("X-Mi-Ambient-Secret", cleanedSecret)
                    if (method == "POST") {
                        doOutput = true
                        setFixedLengthStreamingMode(0)
                    }
                }
                val code = conn.responseCode
                val body = try {
                    val stream = if (code in 200..299) conn.inputStream else conn.errorStream
                    stream?.bufferedReader()?.use { it.readText() } ?: ""
                } catch (_: IOException) {
                    ""
                }
                return if (code in 200..299) {
                    HttpResult(true, code, "OK ($code) $body".trim())
                } else {
                    HttpResult(false, code, "HTTP $code $body".trim())
                }
            } catch (e: IOException) {
                lastError = "${e.javaClass.simpleName}: ${e.message ?: "connection failed"}"
                if (attempt < maxRetries) {
                    try {
                        Thread.sleep(400L * attempt)
                    } catch (_: InterruptedException) {
                        Thread.currentThread().interrupt()
                        return HttpResult(false, 0, "Interrupted")
                    }
                }
            } finally {
                conn?.disconnect()
            }
        }
        return HttpResult(false, 0, "Failed after $maxRetries attempts: $lastError")
    }

    companion object {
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
