package org.lweb.node

import android.Manifest

internal data class BlePermissionDecision(
    val canStart: Boolean,
    val notificationsGranted: Boolean,
    val missingRequired: List<String>
)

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

    fun missingPermissions(sdkInt: Int, granted: Set<String>): List<String> =
        (requiredPermissions(sdkInt) + optionalPermissions(sdkInt))
            .filterNot(granted::contains)

    fun evaluate(sdkInt: Int, granted: Set<String>): BlePermissionDecision {
        val required = requiredPermissions(sdkInt)
        val missingRequired = required.filterNot(granted::contains)
        val notificationsGranted = optionalPermissions(sdkInt).all(granted::contains)
        return BlePermissionDecision(
            canStart = missingRequired.isEmpty(),
            notificationsGranted = notificationsGranted,
            missingRequired = missingRequired
        )
    }
}
