package io.github.kubascikmichal.cardiorecorder.core.application

import io.github.kubascikmichal.cardiorecorder.core.domain.SampleChunk

/**
 * Fixed-size ring buffer holding the last [capacity] samples of every channel, for live plots.
 * Not thread-safe: feed and read it from one coroutine / thread.
 */
class SignalWindow(val channelCount: Int, val capacity: Int) {
    private val buffer = FloatArray(channelCount * capacity)
    private var next = 0

    /** Number of valid samples, at most [capacity]. */
    var size = 0
        private set

    /** Total samples ever appended; lets the UI detect new data cheaply. */
    var totalAppended = 0L
        private set

    init {
        require(channelCount > 0 && capacity > 0)
    }

    fun append(chunk: SampleChunk) {
        require(chunk.channelCount == channelCount) {
            "chunk has ${chunk.channelCount} channels, window has $channelCount"
        }
        for (s in 0 until chunk.sampleCount) {
            chunk.data.copyInto(buffer, next * channelCount, s * channelCount, (s + 1) * channelCount)
            next = (next + 1) % capacity
        }
        size = minOf(capacity, size + chunk.sampleCount)
        totalAppended += chunk.sampleCount
    }

    /** Sample [i] of [channel], oldest first (`i` in `0 until size`). */
    fun get(i: Int, channel: Int): Float {
        require(i in 0 until size) { "index $i outside 0 until $size" }
        val start = (next - size + capacity) % capacity
        return buffer[((start + i) % capacity) * channelCount + channel]
    }

    /** Copy of one channel, oldest first. */
    fun channel(channel: Int): FloatArray = FloatArray(size) { get(it, channel) }
}
