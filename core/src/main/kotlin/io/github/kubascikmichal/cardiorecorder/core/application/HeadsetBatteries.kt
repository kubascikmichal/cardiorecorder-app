package io.github.kubascikmichal.cardiorecorder.core.application

import io.github.kubascikmichal.cardiorecorder.core.battery.BatteryReport
import kotlinx.coroutines.flow.Flow

/** Port: battery levels of the connected headsets (desktop: `Headsets.batteries`). */
interface HeadsetBatteries {
    /** A report whenever a level changes, and one with no level when a headset disconnects. */
    fun batteryReports(): Flow<BatteryReport>
}
