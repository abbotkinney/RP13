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
        private const val LOCAL_INGRESS = "http://127.0.0.1:8765/v1/rp13/frame"
        private const val LOCAL_HELLO = "http://127.0.0.1:8765/v1/hello"
    }

    private val manager = context.getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager
    private var adapter: BluetoothAdapter? = null
    private var server: BluetoothGattServer? = null
    private val clients = ConcurrentHashMap<String, BluetoothGatt>()
    private val connecting = ConcurrentHashMap.newKeySet<String>()
    private val writing = ConcurrentHashMap.newKeySet<String>()
    private val scheduler = Executors.newSingleThreadScheduledExecutor()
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
            if (characteristic.uuid != FRAME_UUID || offset != 0 || value.size != 13) {
                if (responseNeeded) {
                    server?.sendResponse(
                        device, requestId, BluetoothGatt.GATT_INVALID_ATTRIBUTE_LENGTH, 0, null
                    )
                }
                return
            }
            if (responseNeeded) {
                server?.sendResponse(device, requestId, BluetoothGatt.GATT_SUCCESS, 0, null)
            }
            val frame = value.copyOf()
            thread(name = "lweb-ble-frame-ingress") { postReceivedFrame(frame) }
        }
    }

    private val gattCallback = object : BluetoothGattCallback() {
        override fun onConnectionStateChange(gatt: BluetoothGatt, status: Int, newState: Int) {
            val address = gatt.device.address
            if (status != BluetoothGatt.GATT_SUCCESS || newState == BluetoothProfile.STATE_DISCONNECTED) {
                clients.remove(address)
                connecting.remove(address)
                writing.remove(address)
                gatt.close()
                return
            }
            if (newState == BluetoothProfile.STATE_CONNECTED) {
                clients[address] = gatt
                gatt.discoverServices()
            }
        }

        override fun onServicesDiscovered(gatt: BluetoothGatt, status: Int) {
            if (status != BluetoothGatt.GATT_SUCCESS) return
            sendHello(gatt)
        }

        override fun onCharacteristicWrite(
            gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic, status: Int
        ) {
            writing.remove(gatt.device.address)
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

    private fun sendHello(gatt: BluetoothGatt) {
        thread(name = "lweb-ble-send-hello") {
            val characteristic = gatt.getService(SERVICE_UUID)?.getCharacteristic(FRAME_UUID) ?: return@thread
            val frame = fetchLocalHelloFrame() ?: return@thread
            writeFrame(gatt, characteristic, frame)
        }
    }

    @SuppressLint("MissingPermission")
    private fun writeFrame(gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic, frame: ByteArray) {
        val address = gatt.device.address
        if (!running || frame.size != 13 || !writing.add(address)) return
        try {
            if (Build.VERSION.SDK_INT >= 33) {
                val result = gatt.writeCharacteristic(
                    characteristic, frame, BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
                )
                if (result != BluetoothStatusCodes.SUCCESS) writing.remove(address)
            } else {
                @Suppress("DEPRECATION")
                characteristic.writeType = BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
                @Suppress("DEPRECATION")
                characteristic.value = frame
                @Suppress("DEPRECATION")
                if (!gatt.writeCharacteristic(characteristic)) writing.remove(address)
            }
        } catch (_: SecurityException) {
            writing.remove(address)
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

    private fun postReceivedFrame(frame: ByteArray) {
        var connection: HttpURLConnection? = null
        try {
            connection = URL(LOCAL_INGRESS).openConnection() as HttpURLConnection
            connection.connectTimeout = 2500
            connection.readTimeout = 2500
            connection.requestMethod = "POST"
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/octet-stream")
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
        clients.clear()
        connecting.clear()
        writing.clear()
        try { server?.close() } catch (_: Exception) { }
        server = null
        adapter = null
    }
}
