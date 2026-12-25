package org.lweb.node

import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

class MainActivity : Activity() {
    companion object {
        private const val BLE_PERMISSION_REQUEST = 1302
    }

    private lateinit var status: TextView
    private lateinit var hostInput: EditText
    private var ownTailnetAddress: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(32, 32, 32, 32)
        }
        val scroll = ScrollView(this).apply { addView(content) }
        content.addView(TextView(this).apply { text = "LWeb Node"; textSize = 28f })
        content.addView(TextView(this).apply {
            text = "Private two-phone resource and RP13 network"; textSize = 16f
        })

        ownTailnetAddress = TailnetAddress.find()
        status = TextView(this).apply {
            textSize = 15f
            text = ownTailnetAddress?.let { "This phone's Tailscale IP: " + it }
                ?: "Tailscale IP not detected. Confirm Tailscale is connected and reopen this screen."
            setPadding(0, 24, 0, 16)
        }
        content.addView(status)

        content.addView(Button(this).apply {
            text = "Copy this phone's Tailscale IP"
            setOnClickListener {
                val address = ownTailnetAddress ?: TailnetAddress.find()
                if (address != null) {
                    val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    clipboard.setPrimaryClip(ClipData.newPlainText("Tailscale IP", address))
                    status.text = "Copied " + address + ". Enter it on the other phone."
                } else status.text = "No Tailscale IPv4 address detected."
            }
        })

        content.addView(Button(this).apply {
            text = "Copy Canoe map address"
            setOnClickListener {
                val address = TailnetAddress.find()
                if (address != null) {
                    val mapUrl = "http://" + address + ":" + LWebHostService.PORT + "/map"
                    val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    clipboard.setPrimaryClip(ClipData.newPlainText("LWeb node map", mapUrl))
                    status.text = "Copied " + mapUrl + ". Open it in Canoe on the other phone."
                } else status.text = "No Tailscale IPv4 address detected."
            }
        })

        content.addView(Button(this).apply {
            text = "Start LWeb Node + BLE"
            setOnClickListener { requestBlePermissionsAndStart() }
        })

        content.addView(TextView(this).apply {
            text = "Nearby phones exchange canonical 13-byte RP13 HELLO frames plus a separate bounded LWeb application channel for OSCAR, five-bit parent-child PHY negotiation, and voice messages. The map is served privately over Tailscale. BLE uses documented Android APIs and does not impersonate Apple or Google beacon services."
            textSize = 13f
            setPadding(0, 18, 0, 0)
        })

        content.addView(TextView(this).apply {
            text = "Connect to the other phone"; textSize = 20f
            setPadding(0, 28, 0, 8)
        })
        hostInput = EditText(this).apply {
            hint = "Other phone's Tailscale IP (100.x.x.x)"
            inputType = InputType.TYPE_CLASS_TEXT
            setSingleLine(true)
        }
        content.addView(hostInput)
        content.addView(Button(this).apply {
            text = "Check LWeb Host"
            setOnClickListener { checkHost() }
        })
        content.addView(TextView(this).apply {
            text = "Tailnet APIs are read-only. RP13 frame ingress is loopback-only for the native BLE adapter. A peer label is attribution, not authentication."
            textSize = 13f
            setPadding(0, 24, 0, 0)
        })
        setContentView(scroll)
    }

    private fun currentBleGrantedPermissions(): Set<String> {
        val requested = BlePermissionPolicy.requiredPermissions(Build.VERSION.SDK_INT) +
            BlePermissionPolicy.optionalPermissions(Build.VERSION.SDK_INT)
        return requested.filter {
            checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED
        }.toSet()
    }

    private fun requestBlePermissionsAndStart() {
        val granted = currentBleGrantedPermissions()
        val requested = BlePermissionPolicy.missingPermissions(Build.VERSION.SDK_INT, granted)
        if (requested.isNotEmpty()) {
            requestPermissions(requested.toTypedArray(), BLE_PERMISSION_REQUEST)
        } else {
            val decision = BlePermissionPolicy.evaluate(Build.VERSION.SDK_INT, granted)
            startLWebHost(notificationsGranted = decision.notificationsGranted)
        }
    }

    @Suppress("UNUSED_PARAMETER")
    override fun onRequestPermissionsResult(
        requestCode: Int, permissions: Array<out String>, grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != BLE_PERMISSION_REQUEST) return

        // Re-read the system permission state. grantResults may be empty after
        // cancellation or activity recreation; it is never treated as success.
        val decision = BlePermissionPolicy.evaluate(
            Build.VERSION.SDK_INT,
            currentBleGrantedPermissions()
        )
        if (!decision.canStart) {
            status.text = "Bluetooth permissions are required for the LWeb BLE node. Grant them and start again."
            return
        }
        startLWebHost(notificationsGranted = decision.notificationsGranted)
    }

    private fun startLWebHost(notificationsGranted: Boolean) {
        val address = TailnetAddress.find()
        if (address == null) {
            status.text = "Cannot start: Tailscale IPv4 address not found."
            return
        }
        ownTailnetAddress = address
        val serviceIntent = Intent(this, LWebHostService::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) startForegroundService(serviceIntent)
        else startService(serviceIntent)
        status.text = if (notificationsGranted) {
            "Starting LWeb node at " + address + ":" + LWebHostService.PORT + " with BLE discovery."
        } else {
            "Starting LWeb node at " + address + ":" + LWebHostService.PORT +
                " with BLE discovery. Notifications are disabled."
        }
    }

    private fun isTailnetIpv4(value: String): Boolean {
        val parts = value.split(".")
        if (parts.size != 4 || parts.any { it.toIntOrNull() == null }) return false
        val nums = parts.map { it.toInt() }
        return nums.all { it in 0..255 } && nums[0] == 100 && nums[1] in 64..127
    }

    private fun checkHost() {
        val address = hostInput.text.toString().trim()
        if (!isTailnetIpv4(address)) {
            status.text = "Enter the other phone's Tailscale IPv4 address (100.64.0.0/10)."
            return
        }
        status.text = "Checking " + address + "…"
        thread(name = "lweb-health-check") {
            var connection: HttpURLConnection? = null
            val result = try {
                connection = URL("http://" + address + ":" + LWebHostService.PORT + "/v1/health")
                    .openConnection() as HttpURLConnection
                connection.connectTimeout = 5000
                connection.readTimeout = 5000
                connection.requestMethod = "GET"
                connection.inputStream.bufferedReader().use { it.readText() }
            } catch (error: Exception) {
                "Connection failed: " + (error.message ?: "unreachable")
            } finally {
                connection?.disconnect()
            }
            runOnUiThread { status.text = result }
        }
    }
}
