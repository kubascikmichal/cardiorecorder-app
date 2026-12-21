package io.github.kubascikmichal.cardiorecorder.core.domain

/**
 * A stream that a source can deliver, before it is opened.
 */
data class DiscoveredStream(
    val name: String,
    /** Stable ID: advertised BLE name for BrainAccess headsets. */
    val sourceId: String,
    /** Device or host that produces the stream. */
    val origin: String,
    val channelLabels: List<String>,
    val unit: String,
    val nominalSrate: Double,
    /** Sample rates (Hz) the device can be switched to; empty when the rate is fixed. */
    val sampleRates: List<Int> = emptyList(),
) {
    val channelCount: Int get() = channelLabels.size
}

/**
 * Consecutive samples of one stream, row-major: `data[sample * channelCount + channel]`.
 * Timestamps are seconds on the source's monotonic clock, one per sample.
 */
class SampleChunk(
    val sourceId: String,
    val channelCount: Int,
    val timestamps: DoubleArray,
    val data: FloatArray,
) {
    init {
        require(channelCount > 0) { "channelCount must be > 0" }
        require(data.size == timestamps.size * channelCount) {
            "data has ${data.size} values, expected ${timestamps.size} x $channelCount"
        }
    }

    val sampleCount: Int get() = timestamps.size

    operator fun get(sample: Int, channel: Int): Float = data[sample * channelCount + channel]
}
