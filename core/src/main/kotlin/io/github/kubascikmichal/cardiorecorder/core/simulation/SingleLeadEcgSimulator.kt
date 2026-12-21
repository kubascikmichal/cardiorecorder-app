package io.github.kubascikmichal.cardiorecorder.core.simulation

import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.ln
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.random.Random

/**
 * Synthetic 2-electrode ECG (channels LA, RA; lead = LA − RA, upright) for demo mode and the
 * example recording: ~70 bpm with ±60 ms breathing variation and a slow drift, mains hum common
 * to both electrodes, every [artefactEvery] s a 3 s movement artefact, and every
 * [prematureEvery]-th beat early (0 = never).
 */
class SingleLeadEcgSimulator(seed: Int = 1, private val artefactEvery: Double = 45.0, private val prematureEvery: Int = 0) {
    private val rng = Random(seed)
    private val beats = ArrayList<Double>().apply { add(0.4) }
    private var count = 0

    private fun beatsAround(t: Double): List<Double> {
        while (beats.last() < t + 1.0) {
            val b = beats.last()
            val rr = 0.86 + 0.06 * sin(2 * PI * 0.25 * b) + 0.05 * sin(2 * PI * b / 90.0)
            count++
            beats += b + if (prematureEvery > 0 && count % prematureEvery == 0) 0.6 * rr else rr
        }
        val from = beats.binarySearch(t - 0.7).let { if (it < 0) -it - 1 else it }
        return beats.subList(from, beats.size).takeWhile { it < t + 0.7 }
    }

    private fun gauss(): Double {
        var u = 0.0
        while (u == 0.0) u = rng.nextDouble()
        return sqrt(-2 * ln(u)) * cos(2 * PI * rng.nextDouble())
    }

    /** LA and RA at [t] into [out] from [o], µV. */
    fun sample(t: Double, out: FloatArray, o: Int) {
        fun g(x: Double, w: Double) = exp(-x * x / (2 * w * w))
        var v = 0.0
        for (r in beatsAround(t)) {
            val x = t - r
            v += 150 * g(x + 0.20, 0.025) - 100 * g(x + 0.03, 0.008) + 1200 * g(x, 0.010) -
                250 * g(x - 0.03, 0.008) + 300 * g(x - 0.25, 0.04)
        }
        val moving = t % artefactEvery in (artefactEvery - 5.0)..(artefactEvery - 2.0)
        val noise = 15 * gauss() + if (moving) 900 * gauss() + 1500 * sin(2 * PI * 1.3 * t) else 0.0
        val common = 300 * sin(2 * PI * 50.0 * t) + 200 * sin(2 * PI * 0.2 * t)
        out[o] = (common + v / 2 + noise).toFloat() // LA
        out[o + 1] = (common - v / 2).toFloat() // RA
    }

    companion object {
        val CHANNELS = listOf("LA", "RA")
    }
}
