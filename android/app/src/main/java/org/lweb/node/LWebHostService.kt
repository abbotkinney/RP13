package org.lweb.node

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.os.Build
import android.os.IBinder
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform

class LWebHostService : Service() {
    companion object {
        const val CHANNEL_ID = "lweb-node"
        const val NOTIFICATION_ID = 1301
        const val PORT = 8765
    }

    private var bleTransport: BleRp13Transport? = null
    private var localBridge: LocalRp13BridgeServer? = null

    override fun onCreate() {
        super.onCreate()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(CHANNEL_ID, "LWeb private node",
                NotificationManager.IMPORTANCE_LOW)
            getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForeground(NOTIFICATION_ID, notification("Starting private LWeb node…"))
        val address = TailnetAddress.find()
        if (address == null) {
            stopSelf(startId)
            return START_NOT_STICKY
        }
        try {
            if (!Python.isStarted()) Python.start(AndroidPlatform(this))
            val result = Python.getInstance().getModule("lweb_android_host").callAttr(
                "start_server", filesDir.absolutePath, address, PORT
            ).toString()
            try {
                bleTransport?.stop()
                val transport = BleRp13Transport(this)
                try {
                    transport.start()
                    bleTransport = transport
                    localBridge?.stop()
                    val bridge = LocalRp13BridgeServer(transport)
                    bridge.start()
                    localBridge = bridge
                    updateNotification("LWeb node " + result + " · BLE + Canoe message bridge active")
                } catch (bleError: Exception) {
                    transport.stop()
                    throw bleError
                }
            } catch (bleError: Exception) {
                bleTransport = null
                updateNotification("LWeb node " + result + " · BLE unavailable: " +
                    (bleError.message ?: "permission or adapter unavailable"))
            }
        } catch (error: Exception) {
            updateNotification("LWeb host failed: " + (error.message ?: "startup error"))
            stopSelf(startId)
        }
        return START_STICKY
    }

    override fun onDestroy() {
        try { localBridge?.stop() } catch (_: Exception) { }
        localBridge = null
        try { bleTransport?.stop() } catch (_: Exception) { }
        bleTransport = null
        try {
            if (Python.isStarted()) {
                Python.getInstance().getModule("lweb_android_host").callAttr("stop_server")
            }
        } catch (_: Exception) { }
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun notification(message: String): Notification {
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O)
            Notification.Builder(this, CHANNEL_ID) else Notification.Builder(this)
        return builder.setContentTitle("LWeb Node").setContentText(message)
            .setSmallIcon(android.R.drawable.stat_sys_upload_done)
            .setOngoing(true).build()
    }

    private fun updateNotification(message: String) {
        getSystemService(NotificationManager::class.java)
            .notify(NOTIFICATION_ID, notification(message))
    }
}
