package org.lweb.node

import android.Manifest
import org.junit.Assert.assertEquals
import org.junit.Test

class BlePermissionPolicyTest {
    @Test
    fun preAndroid12RequiresLocationForBleScan() {
        assertEquals(
            listOf(Manifest.permission.ACCESS_FINE_LOCATION),
            BlePermissionPolicy.requiredPermissions(30)
        )
        assertEquals(emptyList<String>(), BlePermissionPolicy.optionalPermissions(30))
    }

    @Test
    fun android12RequiresBluetoothRuntimePermissions() {
        assertEquals(
            listOf(
                Manifest.permission.BLUETOOTH_SCAN,
                Manifest.permission.BLUETOOTH_ADVERTISE,
                Manifest.permission.BLUETOOTH_CONNECT
            ),
            BlePermissionPolicy.requiredPermissions(31)
        )
        assertEquals(emptyList<String>(), BlePermissionPolicy.optionalPermissions(31))
    }

    @Test
    fun android13MakesNotificationPermissionOptional() {
        assertEquals(
            listOf(
                Manifest.permission.BLUETOOTH_SCAN,
                Manifest.permission.BLUETOOTH_ADVERTISE,
                Manifest.permission.BLUETOOTH_CONNECT
            ),
            BlePermissionPolicy.requiredPermissions(33)
        )
        assertEquals(
            listOf(Manifest.permission.POST_NOTIFICATIONS),
            BlePermissionPolicy.optionalPermissions(33)
        )
    }
}
