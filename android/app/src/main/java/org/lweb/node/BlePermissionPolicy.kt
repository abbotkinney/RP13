package org.lweb.node

import android.Manifest

/**
 * Separates permissions required for BLE operation from optional notification
 * visibility permission. Android 13+ can run a foreground service when the
 * notification permission is denied; the user must still be able to use BLE.
 */
internal object BlePermissionPolicy {
    fun requiredPermissions(sdkInt: Int): List<String> =
        if (sdkInt >= 31) {
            listOf(
                Manifest.permission.BLUETOOTH_SCAN,
                Manifest.permission.BLUETOOTH_ADVERTISE,
                Manifest.permission.BLUETOOTH_CONNECT
            )
        } else {
            listOf(Manifest.permission.ACCESS_FINE_LOCATION)
        }

    fun optionalPermissions(sdkInt: Int): List<String> =
        if (sdkInt >= 33) listOf(Manifest.permission.POST_NOTIFICATIONS) else emptyList()
}
