package org.lweb.node

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattServer
import android.bluetooth.BluetoothGattServerCallback
import android.bluetooth.BluetoothGattService
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.BluetoothStatusCodes
import android.bluetooth.le.AdvertiseCallback
import android.bluetooth.le.AdvertiseData
import android.bluetooth.le.AdvertiseSettings
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.os.Build
import android.os.ParcelUuid
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.ConcurrentLinkedQueue
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/**
 * Native Android BLE GATT leg for canonical RP13 v1.
 * Advertises only an LWeb-owned 128-bit service UUID; the RP13 HELLO frame
 * travels as binary GATT characteristic data, not a third-party beacon clone.
 */
class BleRp13Transport(private val context: Context) {
    companion object {
        val SERVICE_UUID: UUID = UUID.fromString("7e1a9c6b-5d43-4f80-9b2c-13a7e4c8d501")
        val FRAME_UUID: UUID = UUID.fromString("7e1a9c6b-5d43-4f80-9b2c-13a7e4c8d502")
        val APP_UUID: UUID = UUID.fromString("7e1a9c6b-5d43-4f80-9b2c-13a7e4c8d503")
        private const val APP_HEADER_SIZE = 9
        private const val MAX_APP_MESSAGE = 8192
        private const val LOCAL_INGRESS = "http://127.0.0.1:8765/v1/rp13/frame"
        private const val LOCAL_HELLO = "http://127.0.0.1:8765/v1/hello"
    }

    private val manager = context.getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager
    private var adapter: BluetoothAdapter? = null
    private var server: BluetoothGattServer? = null
    private val clients = ConcurrentHashMap<String, BluetoothGatt>()
    private val peerNodeIds = ConcurrentHashMap<String, Int>()
    private val connecting = ConcurrentHashMap.newKeySet<String>()
    private val writing = ConcurrentHashMap.newKeySet<String>()
    private data class OutboundPacket(val characteristic: UUID, val bytes: ByteArray)
    private data class AppAssembly(val count: Int, val parts: Array<ByteArray?>, var bytes: Int = 0, val startedAt: Long = System.currentTimeMillis())
    private val outbound = ConcurrentHashMap<String, ConcurrentLinkedQueue<OutboundPacket>>()
    private val peerMtu = ConcurrentHashMap<String, Int>()
    private val appAssemblies = ConcurrentHashMap<String, ConcurrentHashMap<Int, AppAssembly>>()
    private val inboundApplicationMessages = ConcurrentLinkedQueue<JSONObject>()
    private val nextMessageId = AtomicInteger(1)
    private val appMessagesReceived = AtomicInteger(0)
    private val appMessagesSent = AtomicInteger(0)
    private val gattWriteFailures = AtomicInteger(0)
    private val gattWriteSuccesses = AtomicInteger(0)
    private val scheduler = Executors.newSingleThreadScheduledExecutor()
    private val ingressExecutor = Executors.newSingleThreadExecutor()
    private var presenceTask: ScheduledFuture<*>? = null
    @Volatile private var running = false

    private val advertiseCallback = object : AdvertiseCallback() {
        override fun onStartFailure(errorCode: Int) {
            android.util.Log.w("LWebBLE", "BLE advertise failed: " + errorCode)
        }
    }

    private val serverCallback = object : BluetoothGattServerCallback() {
        override fun onConnectionStateChange(device: BluetoothDevice, status: Int, newState: Int) {
            if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                peerNodeIds.remove(device.address)
                android.util.Log.i("LWebBLE", "GATT peer disconnected: " + device.address)
            }
        }

        override fun onCharacteristicWriteRequest(
            device: BluetoothDevice,
            requestId: Int,
            characteristic: BluetoothGattCharacteristic,
            preparedWrite: Boolean,
            responseNeeded: Boolean,
            offset: Int,
            value: ByteArray
        ) {
            if (offset != 0 || value.isEmpty() ||
                (characteristic.uuid == FRAME_UUID && value.size != 13) ||
                (characteristic.uuid != FRAME_UUID && characteristic.uuid != APP_UUID) ||
                (characteristic.uuid == APP_UUID && value.size > 244)) {
                if (responseNeeded) server?.sendResponse(device, requestId, BluetoothGatt.GATT_INVALID_ATTRIBUTE_LENGTH, 0, null)
                return
            }
            if (responseNeeded) server?.sendResponse(device, requestId, BluetoothGatt.GATT_SUCCESS, 0, null)
            if (characteristic.uuid == APP_UUID) {
                ingestApplicationFragment(device.address, value.copyOf())
                return
            }
            val frame = value.copyOf()
            val opcode = frame[0].toInt() and 0x3f
            if (opcode == 0x01) {
                val nodeId = ((frame[1].toInt() and 0xff) shl 8) or (frame[2].toInt() and 0xff)
                if (nodeId in 1..0xfffe) peerNodeIds[device.address] = nodeId
            }
            val sourceNodeId = peerNodeIds[device.address]
            ingressExecutor.execute { postReceivedFrame(frame, sourceNodeId) }
        }
    }

    private val gattCallback = object : BluetoothGattCallback() {
        override fun onConnectionStateChange(gatt: BluetoothGatt, status: Int, newState: Int) {
            val address = gatt.device.address
            if (status != BluetoothGatt.GATT_SUCCESS || newState == BluetoothProfile.STATE_DISCONNECTED) {
                clients.remove(address)
                connecting.remove(address)
                writing.remove(address)
                outbound.remove(address)
                peerMtu.remove(address)
                appAssemblies.remove(address)
                gatt.close()
                return
            }
            if (newState == BluetoothProfile.STATE_CONNECTED) {
                clients[address] = gatt
                try { gatt.requestMtu(247) } catch (_: Exception) { gatt.discoverServices() }
            }
        }

        override fun onMtuChanged(gatt: BluetoothGatt, mtu: Int, status: Int) {
            peerMtu[gatt.device.address] = if (status == BluetoothGatt.GATT_SUCCESS) mtu else 23
            if (gatt.services.isNotEmpty()) sendHello(gatt) else gatt.discoverServices()
        }

        override fun onServicesDiscovered(gatt: BluetoothGatt, status: Int) {
            if (status != BluetoothGatt.GATT_SUCCESS) return
            if (peerMtu[gatt.device.address] == null) peerMtu[gatt.device.address] = 23
            sendHello(gatt)
        }

        override fun onCharacteristicWrite(
            gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic, status: Int
        ) {
            val address = gatt.device.address
            writing.remove(address)
            if (status != BluetoothGatt.GATT_SUCCESS) gattWriteFailures.incrementAndGet() else gattWriteSuccesses.incrementAndGet()
            pumpNext(address)
        }
    }

    @SuppressLint("MissingPermission")
    fun start() {
        if (running) return
        val bt = manager.adapter ?: throw IllegalStateException("Bluetooth adapter unavailable")
        if (!bt.isEnabled) throw IllegalStateException("Bluetooth is turned off")
        adapter = bt
        val advertiser = bt.bluetoothLeAdvertiser
            ?: throw IllegalStateException("BLE advertising is unsupported")
        val scanner = bt.bluetoothLeScanner
            ?: throw IllegalStateException("BLE scanning is unsupported")

        val gattServer = manager.openGattServer(context, serverCallback)
            ?: throw IllegalStateException("Could not open BLE GATT server")
        val service = BluetoothGattService(SERVICE_UUID, BluetoothGattService.SERVICE_TYPE_PRIMARY)
        val frameCharacteristic = BluetoothGattCharacteristic(
            FRAME_UUID,
            BluetoothGattCharacteristic.PROPERTY_WRITE or
                BluetoothGattCharacteristic.PROPERTY_WRITE_NO_RESPONSE,
            BluetoothGattCharacteristic.PERMISSION_WRITE
        )
        service.addCharacteristic(frameCharacteristic)
        val appCharacteristic = BluetoothGattCharacteristic(
            APP_UUID,
            BluetoothGattCharacteristic.PROPERTY_WRITE or BluetoothGattCharacteristic.PROPERTY_WRITE_NO_RESPONSE,
            BluetoothGattCharacteristic.PERMISSION_WRITE
        )
        service.addCharacteristic(appCharacteristic)
        if (!gattServer.addService(service)) {
            gattServer.close()
            throw IllegalStateException("Could not register LWeb BLE service")
        }
        server = gattServer

        val settings = AdvertiseSettings.Builder()
            .setAdvertiseMode(AdvertiseSettings.ADVERTISE_MODE_LOW_LATENCY)
            .setTxPowerLevel(AdvertiseSettings.ADVERTISE_TX_POWER_MEDIUM)
            .setConnectable(true)
            .setTimeout(0)
            .build()
        val data = AdvertiseData.Builder()
            .addServiceUuid(ParcelUuid(SERVICE_UUID))
            .setIncludeDeviceName(false)
            .build()
        advertiser.startAdvertising(settings, data, advertiseCallback)

        val filters = listOf(ScanFilter.Builder().setServiceUuid(ParcelUuid(SERVICE_UUID)).build())
        val scanSettings = ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
            .build()
        running = true
        scanner.startScan(filters, scanSettings, scanCallback)
        presenceTask = scheduler.scheduleAtFixedRate({
            clients.values.forEach { gatt -> sendHello(gatt) }
        }, 30, 30, TimeUnit.SECONDS)
    }

    private val scanCallback = object : ScanCallback() {
        @SuppressLint("MissingPermission")
        override fun onScanResult(callbackType: Int, result: ScanResult) {
            if (!running) return
            val device = result.device
            val address = device.address ?: return
            if (clients.containsKey(address) || !connecting.add(address)) return
            try {
                val gatt = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                    device.connectGatt(context, false, gattCallback, BluetoothDevice.TRANSPORT_LE)
                } else {
                    device.connectGatt(context, false, gattCallback)
                }
                if (gatt == null) connecting.remove(address)
            } catch (_: SecurityException) {
                connecting.remove(address)
            }
        }
    }

    /** Queue an unchanged 13-byte RP13 frame for every connected BLE peer. */
    fun sendFrame(frame: ByteArray): Int {
        if (!running) throw IllegalStateException("BLE transport is not running")
        if (frame.size != 13) throw IllegalArgumentException("RP13 frame must be exactly 13 bytes")
        val targets = clients.entries.toList()
        if (targets.isEmpty()) throw IllegalStateException("no BLE peers connected")
        val queues = targets.map { entry ->
            entry.key to outbound.computeIfAbsent(entry.key) { ConcurrentLinkedQueue() }
        }
        val full = queues.firstOrNull { it.second.size >= 256 }
        if (full != null) throw IllegalStateException("BLE transmit queue full for peer " + full.first)
        for ((address, queue) in queues) queue.add(OutboundPacket(FRAME_UUID, frame.copyOf()))
        for ((address, _queue) in queues) pumpNext(address)
        return targets.size
    }

    fun statusJson(): JSONObject {
        val queued = outbound.values.sumOf { it.size }
        return JSONObject()
            .put("service", "lweb-ble-bridge")
            .put("running", running)
            .put("connected_peers", clients.size)
            .put("peers", org.json.JSONArray().also { array ->
                peerNodeIds.entries.sortedBy { it.value }.forEach { entry ->
                    array.put(JSONObject().put("id", entry.value).put("transport", "ble-gatt"))
                }
            })
            .put("queued_frames", queued)
            .put("application_messages_received", appMessagesReceived.get())
            .put("application_messages_sent", appMessagesSent.get())
            .put("application_queue_depth", inboundApplicationMessages.size)
            .put("in_flight_writes", writing.size)
            .put("pending_frames", queued + writing.size)
            .put("gatt_write_failures", gattWriteFailures.get())
            .put("gatt_write_successes", gattWriteSuccesses.get())
    }

    @SuppressLint("MissingPermission")
    private fun pumpNext(address: String) {
        if (!running || writing.contains(address)) return
        val gatt = clients[address] ?: return
        val queue = outbound[address] ?: return
        val packet = queue.poll() ?: return
        val characteristic = gatt.getService(SERVICE_UUID)?.getCharacteristic(packet.characteristic)
        if (characteristic == null || !writePacket(gatt, characteristic, packet.bytes)) {
            queue.add(packet)
            scheduler.schedule({ pumpNext(address) }, 250, TimeUnit.MILLISECONDS)
        }
    }

    private fun sendHello(gatt: BluetoothGatt) {
        thread(name = "lweb-ble-send-hello") {
            val characteristic = gatt.getService(SERVICE_UUID)?.getCharacteristic(FRAME_UUID) ?: return@thread
            val frame = fetchLocalHelloFrame() ?: return@thread
            writePacket(gatt, characteristic, frame)
        }
    }

    @SuppressLint("MissingPermission")
    private fun writePacket(gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic, frame: ByteArray): Boolean {
        val address = gatt.device.address
        val maxLength = (peerMtu[address] ?: 23) - 3
        if (!running || frame.isEmpty() || frame.size > maxLength || !writing.add(address)) return false
        try {
            if (Build.VERSION.SDK_INT >= 33) {
                val result = gatt.writeCharacteristic(
                    characteristic, frame, BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
                )
                if (result != BluetoothStatusCodes.SUCCESS) { writing.remove(address); return false }
            } else {
                @Suppress("DEPRECATION")
                characteristic.writeType = BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
                @Suppress("DEPRECATION")
                characteristic.value = frame
                @Suppress("DEPRECATION")
                if (!gatt.writeCharacteristic(characteristic)) { writing.remove(address); return false }
            }
        } catch (_: SecurityException) {
            writing.remove(address)
            return false
        }
        return true
    }

    /** Queue a bounded JSON application message over the separate LWeb GATT characteristic. */
    fun sendApplicationMessage(message: JSONObject): Int {
        if (!running) throw IllegalStateException("BLE transport is not running")
        val type = message.optString("type", "")
        if (type !in setOf("oscar.request", "oscar.response", "sigil.parent.offer",
                "sigil.child.accept", "sigil.parent.confirm", "sigil.child.confirmed",
                "voice.audio", "voice.text", "text.message")) throw IllegalArgumentException("unsupported LWeb application message type")
        if (type == "text.message") {
            val body = message.optString("body", "")
            if (body.isBlank()) throw IllegalArgumentException("text.message body is required")
            if (body.toByteArray(Charsets.UTF_8).size > 4096) {
                throw IllegalArgumentException("text.message body exceeds 4096 UTF-8 bytes")
            }
            if (message.optString("schema") != "lweb.app-message/1") {
                throw IllegalArgumentException("text.message schema must be lweb.app-message/1")
            }
        }
        val raw = message.toString().toByteArray(Charsets.UTF_8)
        if (raw.isEmpty() || raw.size > MAX_APP_MESSAGE) throw IllegalArgumentException("application message exceeds 8192 bytes")
        val targets = clients.entries.filter {
            it.value.getService(SERVICE_UUID)?.getCharacteristic(APP_UUID) != null
        }
        if (targets.isEmpty()) throw IllegalStateException("no connected peer exposes the LWeb application channel")
        val id = nextMessageId.getAndUpdate { if (it >= 65535) 1 else it + 1 }
        val staged = mutableMapOf<String, List<OutboundPacket>>()
        for (entry in targets) {
            val mtu = peerMtu[entry.key] ?: 23
            val payloadSize = mtu - 3 - APP_HEADER_SIZE
            if (payloadSize < 1) throw IllegalStateException("BLE MTU too small")
            val count = (raw.size + payloadSize - 1) / payloadSize
            val packets = ArrayList<OutboundPacket>(count)
            for (index in 0 until count) {
                val start = index * payloadSize
                val end = minOf(raw.size, start + payloadSize)
                val fragment = ByteArray(APP_HEADER_SIZE + end - start)
                fragment[0] = 0x4c.toByte()
                fragment[1] = 0x57.toByte()
                fragment[2] = 1.toByte()
                fragment[3] = (id ushr 8).toByte()
                fragment[4] = id.toByte()
                fragment[5] = (index ushr 8).toByte()
                fragment[6] = index.toByte()
                fragment[7] = (count ushr 8).toByte()
                fragment[8] = count.toByte()
                raw.copyInto(fragment, APP_HEADER_SIZE, start, end)
                packets.add(OutboundPacket(APP_UUID, fragment))
            }
            staged[entry.key] = packets
        }
        for (entry in targets) {
            val queue = outbound.computeIfAbsent(entry.key) { ConcurrentLinkedQueue() }
            val packets = staged.getValue(entry.key)
            if (queue.size + packets.size > 8192) throw IllegalStateException("BLE application queue full")
        }
        for (entry in targets) {
            val queue = outbound.computeIfAbsent(entry.key) { ConcurrentLinkedQueue() }
            staged.getValue(entry.key).forEach(queue::add)
            pumpNext(entry.key)
        }
        appMessagesSent.incrementAndGet()
        return targets.size
    }

    fun drainApplicationMessages(limit: Int = 32): org.json.JSONArray {
        val out = org.json.JSONArray()
        repeat(limit.coerceIn(1, 128)) {
            val item = inboundApplicationMessages.poll() ?: return@repeat
            out.put(item)
        }
        return out
    }

    private fun ingestApplicationFragment(address: String, fragment: ByteArray) {
        if (fragment.size <= APP_HEADER_SIZE ||
            (fragment[0].toInt() and 0xff) != 0x4c ||
            (fragment[1].toInt() and 0xff) != 0x57 ||
            (fragment[2].toInt() and 0xff) != 1) return
        val id = ((fragment[3].toInt() and 0xff) shl 8) or (fragment[4].toInt() and 0xff)
        val index = ((fragment[5].toInt() and 0xff) shl 8) or (fragment[6].toInt() and 0xff)
        val count = ((fragment[7].toInt() and 0xff) shl 8) or (fragment[8].toInt() and 0xff)
        if (count !in 1..8192 || index !in 0 until count) return
        val peerMap = appAssemblies.computeIfAbsent(address) { ConcurrentHashMap() }
        val now = System.currentTimeMillis()
        peerMap.entries.removeIf { now - it.value.startedAt > 30_000 }
        if (peerMap.size >= 8 && !peerMap.containsKey(id)) return
        val assembly = peerMap.computeIfAbsent(id) { AppAssembly(count, arrayOfNulls(count)) }
        if (assembly.count != count || System.currentTimeMillis() - assembly.startedAt > 30_000) {
            peerMap.remove(id); return
        }
        val piece = fragment.copyOfRange(APP_HEADER_SIZE, fragment.size)
        if (assembly.parts[index] == null) {
            assembly.bytes += piece.size
            if (assembly.bytes > MAX_APP_MESSAGE) { peerMap.remove(id); return }
            assembly.parts[index] = piece
        }
        if (assembly.parts.all { it != null }) {
            val joined = ByteArray(assembly.bytes)
            var offset = 0
            assembly.parts.forEach { part -> part!!.copyInto(joined, offset); offset += part.size }
            peerMap.remove(id)
            try {
                val message = JSONObject(joined.toString(Charsets.UTF_8))
                if (message.optString("schema") != "lweb.app-message/1") return
                val type = message.optString("type", "")
                if (type !in setOf("oscar.request", "oscar.response", "sigil.parent.offer",
                        "sigil.child.accept", "sigil.parent.confirm", "sigil.child.confirmed",
                        "voice.audio", "voice.text", "text.message")) return
                if (type == "text.message") {
                    val bodyText = message.optString("body", "")
                    if (bodyText.isBlank() || bodyText.toByteArray(Charsets.UTF_8).size > 4096) return
                }
                val transportPeer = peerNodeIds[address] ?: return
                message.put("claimed_from_node_id", message.opt("from_node_id") ?: JSONObject.NULL)
                message.put("from_node_id", transportPeer)
                message.put("peer_node_id", transportPeer)
                message.put("received_at_ms", System.currentTimeMillis())
                if (inboundApplicationMessages.size < 128) {
                    inboundApplicationMessages.add(message)
                    appMessagesReceived.incrementAndGet()
                }
            } catch (_: Exception) { }
        }
    }

    private fun fetchLocalHelloFrame(): ByteArray? {
        var connection: HttpURLConnection? = null
        return try {
            connection = URL(LOCAL_HELLO).openConnection() as HttpURLConnection
            connection.connectTimeout = 2500
            connection.readTimeout = 2500
            val body = connection.inputStream.bufferedReader().use { it.readText() }
            val hex = JSONObject(body).getString("frame_hex")
            if (hex.length != 26) return null
            ByteArray(13) { index -> hex.substring(index * 2, index * 2 + 2).toInt(16).toByte() }
        } catch (error: Exception) {
            android.util.Log.w("LWebBLE", "Could not get local RP13 HELLO", error)
            null
        } finally {
            connection?.disconnect()
        }
    }

    private fun postReceivedFrame(frame: ByteArray, sourceNodeId: Int?) {
        var connection: HttpURLConnection? = null
        try {
            connection = URL(LOCAL_INGRESS).openConnection() as HttpURLConnection
            connection.connectTimeout = 2500
            connection.readTimeout = 2500
            connection.requestMethod = "POST"
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/octet-stream")
            if (sourceNodeId != null) connection.setRequestProperty("X-LWeb-Transport-Peer", sourceNodeId.toString())
            connection.setFixedLengthStreamingMode(frame.size)
            connection.outputStream.use { it.write(frame) }
            connection.inputStream.close()
        } catch (error: Exception) {
            android.util.Log.w("LWebBLE", "Could not submit received RP13 frame", error)
        } finally {
            connection?.disconnect()
        }
    }

    @SuppressLint("MissingPermission")
    fun stop() {
        running = false
        try { adapter?.bluetoothLeScanner?.stopScan(scanCallback) } catch (_: Exception) { }
        try { adapter?.bluetoothLeAdvertiser?.stopAdvertising(advertiseCallback) } catch (_: Exception) { }
        clients.values.forEach { gatt ->
            try { gatt.disconnect(); gatt.close() } catch (_: Exception) { }
        }
        presenceTask?.cancel(true)
        presenceTask = null
        scheduler.shutdownNow()
        ingressExecutor.shutdownNow()
        clients.clear()
        peerNodeIds.clear()
        peerMtu.clear()
        appAssemblies.clear()
        inboundApplicationMessages.clear()
        connecting.clear()
        writing.clear()
        outbound.clear()
        try { server?.close() } catch (_: Exception) { }
        server = null
        adapter = null
    }
}
