package org.lweb.node

import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import kotlin.concurrent.thread

/** Loopback-only HTTP bridge from the Canoe PWA to the native BLE RP13 transport. */
class LocalRp13BridgeServer(
    private val transport: BleRp13Transport,
    private val port: Int = 8766,
    private val allowedOrigins: Set<String> = setOf("https://canoe-stateless.onrender.com")
) {
    @Volatile private var running = false
    private var server: ServerSocket? = null

    fun start() {
        if (running) return
        val socket = ServerSocket()
        socket.reuseAddress = true
        socket.bind(InetSocketAddress(InetAddress.getByName("127.0.0.1"), port))
        server = socket
        running = true
        thread(name = "canoe-rp13-loopback-bridge", isDaemon = true) {
            while (running) {
                try {
                    val client = socket.accept()
                    thread(name = "canoe-rp13-http", isDaemon = true) { handle(client) }
                } catch (_: Exception) {
                    if (running) android.util.Log.w("LWebBLE", "Local bridge accept failed")
                }
            }
        }
    }

    fun stop() {
        running = false
        try { server?.close() } catch (_: Exception) { }
        server = null
    }

    private fun readLine(input: BufferedInputStream): String {
        val bytes = ByteArrayOutputStream()
        var previous = -1
        while (bytes.size() < 8192) {
            val value = input.read()
            if (value < 0) break
            if (previous == 13 && value == 10) break
            if (previous >= 0) bytes.write(previous)
            previous = value
        }
        return bytes.toByteArray().toString(Charsets.US_ASCII)
    }

    private fun handle(client: Socket) {
        client.use { socket ->
            try {
                socket.soTimeout = 3000
                val input = BufferedInputStream(socket.getInputStream())
                val request = readLine(input).split(" ")
                if (request.size < 2) return
                val method = request[0].uppercase()
                val path = request[1].substringBefore("?")
                val headers = mutableMapOf<String, String>()
                while (true) {
                    val line = readLine(input)
                    if (line.isEmpty()) break
                    val split = line.indexOf(':')
                    if (split > 0) headers[line.substring(0, split).trim().lowercase()] = line.substring(split + 1).trim()
                }
                val origin = headers["origin"]
                val cors = origin != null && allowedOrigins.contains(origin)
                if (method == "OPTIONS") {
                    if (!cors) { respond(socket, 403, JSONObject().put("error", "origin_not_allowed")); return }
                    respond(socket, 204, JSONObject(), corsOrigin = origin)
                    return
                }
                if (origin != null && !cors) { respond(socket, 403, JSONObject().put("error", "origin_not_allowed")); return }
                if (method == "GET" && path == "/v1/status") {
                    respond(socket, 200, transport.statusJson(), corsOrigin = if (cors) origin else null)
                    return
                }
                if (method == "GET" && path == "/v1/messages") {
                    val messages = transport.drainApplicationMessages()
                    respond(socket, 200, JSONObject().put("messages", messages), corsOrigin = if (cors) origin else null)
                    return
                }
                if (method == "POST" && path == "/v1/message/send") {
                    val length = headers["content-length"]?.toIntOrNull() ?: 0
                    if (length !in 1..12288) {
                        respond(socket, 400, JSONObject().put("error", "message_body_size_invalid"), corsOrigin = if (cors) origin else null)
                        return
                    }
                    val body = ByteArray(length)
                    var offset = 0
                    while (offset < body.size) {
                        val count = input.read(body, offset, body.size - offset)
                        if (count <= 0) break
                        offset += count
                    }
                    if (offset != body.size) {
                        respond(socket, 400, JSONObject().put("error", "incomplete_message"), corsOrigin = if (cors) origin else null)
                        return
                    }
                    val message = JSONObject(body.toString(Charsets.UTF_8))
                    if (message.optString("schema") != "lweb.app-message/1") {
                        respond(socket, 400, JSONObject().put("error", "unsupported_message_schema"), corsOrigin = if (cors) origin else null)
                        return
                    }
                    val peers = transport.sendApplicationMessage(message)
                    respond(socket, 202, JSONObject().put("accepted", true).put("queued_peers", peers)
                        .put("type", message.optString("type")), corsOrigin = if (cors) origin else null)
                    return
                }
                if (method == "POST" && path == "/v1/rp13/send") {
                    val length = headers["content-length"]?.toIntOrNull() ?: 0
                    if (length != 13) { respond(socket, 400, JSONObject().put("error", "rp13_frame_must_be_13_bytes"), corsOrigin = if (cors) origin else null); return }
                    val frame = ByteArray(13)
                    var offset = 0
                    while (offset < frame.size) {
                        val count = input.read(frame, offset, frame.size - offset)
                        if (count <= 0) break
                        offset += count
                    }
                    if (offset != 13) { respond(socket, 400, JSONObject().put("error", "incomplete_frame"), corsOrigin = if (cors) origin else null); return }
                    val peers = transport.sendFrame(frame)
                    respond(socket, 202, JSONObject().put("accepted", true).put("queued_peers", peers), corsOrigin = if (cors) origin else null)
                    return
                }
                respond(socket, 404, JSONObject().put("error", "not_found"), corsOrigin = if (cors) origin else null)
            } catch (error: IllegalStateException) {
                respond(socket, 503, JSONObject().put("error", error.message ?: "ble_unavailable"))
            } catch (error: Exception) {
                android.util.Log.w("LWebBLE", "Local RP13 bridge request failed", error)
                try { respond(socket, 500, JSONObject().put("error", "bridge_error")) } catch (_: Exception) { }
            }
        }
    }

    private fun respond(socket: Socket, status: Int, body: JSONObject, corsOrigin: String? = null) {
        val bytes = if (status == 204) ByteArray(0) else body.toString().toByteArray(Charsets.UTF_8)
        val reason = when (status) { 200 -> "OK"; 202 -> "Accepted"; 204 -> "No Content"; 400 -> "Bad Request"; 403 -> "Forbidden"; 404 -> "Not Found"; 500 -> "Internal Server Error"; 503 -> "Service Unavailable"; else -> "Error" }
        val headers = StringBuilder()
            .append("HTTP/1.1 ").append(status).append(' ').append(reason).append("\r\n")
            .append("Content-Type: application/json\r\n")
            .append("Content-Length: ").append(bytes.size).append("\r\n")
            .append("Cache-Control: no-store\r\n")
            .append("Connection: close\r\n")
        if (corsOrigin != null) {
            headers.append("Access-Control-Allow-Origin: ").append(corsOrigin).append("\r\n")
                .append("Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n")
                .append("Access-Control-Allow-Headers: Content-Type\r\n")
                .append("Access-Control-Allow-Private-Network: true\r\n")
                .append("Vary: Origin\r\n")
        }
        headers.append("\r\n")
        socket.getOutputStream().use { out -> out.write(headers.toString().toByteArray(Charsets.US_ASCII)); out.write(bytes); out.flush() }
    }
}
