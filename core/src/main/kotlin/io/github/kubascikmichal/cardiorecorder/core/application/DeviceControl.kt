package io.github.kubascikmichal.cardiorecorder.core.application

import io.github.kubascikmichal.cardiorecorder.core.domain.DiscoveredStream
import io.github.kubascikmichal.cardiorecorder.core.quality.ImpedanceReading
import kotlinx.coroutines.flow.Flow

/** Port: device features beyond streaming. Implemented by sources whose hardware supports them. */
interface DeviceControl {
    /**
     * Live electrode impedance of every active channel. The device measures while the flow is
     * collected and goes back to normal measurement when collection stops.
     */
    fun impedance(stream: DiscoveredStream): Flow<ImpedanceReading>

    /**
     * Switches the device to [hz] (one of [DiscoveredStream.sampleRates]); kept for the device and
     * re-applied on every connect. Returns the stream as it will arrive.
     */
    suspend fun setSampleRate(stream: DiscoveredStream, hz: Int): DiscoveredStream
}
