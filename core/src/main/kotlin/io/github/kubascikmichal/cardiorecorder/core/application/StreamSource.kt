package io.github.kubascikmichal.cardiorecorder.core.application

import io.github.kubascikmichal.cardiorecorder.core.domain.DiscoveredStream
import io.github.kubascikmichal.cardiorecorder.core.domain.SampleChunk
import kotlinx.coroutines.flow.Flow

/**
 * Port: anything that can deliver ECG data.
 *
 * Implementations: the BrainAccess SDK
 * and, later, the WitMotion BLE driver (IMUs). Desktop equivalent: `StreamDiscovery` + LSL inlets.
 */
interface StreamSource {
    /** Short stable ID, e.g. "brainaccess". */
    val id: String

    /** Whether this source can work at all on this device (SDK present, Bluetooth on, …). */
    fun availability(): Availability

    /** All streams visible within [timeoutMs]. Never throws for "nothing found": returns an empty list. */
    suspend fun discover(timeoutMs: Long): List<DiscoveredStream>

    /** Samples of [stream] until the collector is cancelled. Cold: each collector opens its own connection. */
    fun open(stream: DiscoveredStream): Flow<SampleChunk>
}

sealed interface Availability {
    data object Ready : Availability

    /** [reason] is a stable key that the UI maps to a translated message. */
    data class Unavailable(val reason: Reason) : Availability

    enum class Reason { SDK_MISSING, BLUETOOTH_PERMISSION, BLUETOOTH_OFF }
}
