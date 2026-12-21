package io.github.kubascikmichal.cardiorecorder.core

import io.github.kubascikmichal.cardiorecorder.core.domain.SampleChunk
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.ln
import kotlin.math.sqrt
import kotlin.random.Random

/** Synthetic test signals with a known answer. */
class Signals(val fs: Double, val channelCount: Int, seed: Int = 1) {
    private val rng = Random(seed)
    private var t0 = 0L

    fun gaussian(): Double {
        var u = 0.0
        while (u == 0.0) u = rng.nextDouble()
        return sqrt(-2 * ln(u)) * cos(2 * PI * rng.nextDouble())
    }

    /** [seconds] of signal in 0.1 s chunks; [value] gets (channel, time in s). */
    fun chunks(seconds: Double, value: (Int, Double) -> Double): List<SampleChunk> {
        val n = (seconds * fs).toInt()
        val per = (0.1 * fs).toInt()
        return (0 until n step per).map { start ->
            val m = minOf(per, n - start)
            val ts = DoubleArray(m) { (t0 + start + it) / fs }
            val data = FloatArray(m * channelCount)
            for (s in 0 until m) for (c in 0 until channelCount) data[s * channelCount + c] = value(c, ts[s]).toFloat()
            SampleChunk("test", channelCount, ts, data)
        }.also { t0 += n }
    }
}

fun sine(hz: Double, t: Double, amp: Double, phase: Double = 0.0) = amp * kotlin.math.sin(2 * PI * hz * t + phase)
