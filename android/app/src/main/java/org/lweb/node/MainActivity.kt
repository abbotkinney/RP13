package org.lweb.node

import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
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
            text = "Private two-phone resource network"; textSize = 16f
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
            text = "Start LWeb Host on This Phone"
            setOnClickListener {
                val address = TailnetAddress.find()
                if (address == null) {
                    status.text = "Cannot start: Tailscale IPv4 address not found."
                    return@setOnClickListener
                }
                ownTailnetAddress = address
                val serviceIntent = Intent(this@MainActivity, LWebHostService::class.java)
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) startForegroundService(serviceIntent)
                else startService(serviceIntent)
                status.text = "Starting read-only LWeb host at " + address + ":" + LWebHostService.PORT
            }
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
            text = "First milestone is read-only: health, catalog and resource retrieval. Remote writes are disabled. The server binds only to the Tailscale IPv4 interface. RP13 frames are unchanged."
            textSize = 13f
            setPadding(0, 24, 0, 0)
        })
        setContentView(scroll)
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
