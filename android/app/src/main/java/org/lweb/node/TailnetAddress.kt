package org.lweb.node

import java.net.Inet4Address
import java.net.NetworkInterface

object TailnetAddress {
    fun find(): String? {
        val interfaces = NetworkInterface.getNetworkInterfaces() ?: return null
        while (interfaces.hasMoreElements()) {
            val networkInterface = interfaces.nextElement()
            try {
                if (!networkInterface.isUp || networkInterface.isLoopback) continue
                val addresses = networkInterface.inetAddresses
                while (addresses.hasMoreElements()) {
                    val address = addresses.nextElement() as? Inet4Address ?: continue
                    val bytes = address.address
                    val first = bytes[0].toInt() and 0xff
                    val second = bytes[1].toInt() and 0xff
                    if (first == 100 && second in 64..127) {
                        return address.hostAddress?.substringBefore('%')
                    }
                }
            } catch (_: Exception) { }
        }
        return null
    }
}
