package io.github.kubascikmichal.cardiorecorder.core

import io.github.kubascikmichal.cardiorecorder.core.processing.Biquad
import io.github.kubascikmichal.cardiorecorder.core.processing.FilterChain
import io.github.kubascikmichal.cardiorecorder.core.processing.MovingAverage
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.sqrt

class ProcessingTest {
    private val fs = 250.0

    private fun rmsAfter(filter: (Double) -> Double, hz: Double): Double {
        val n = (4 * fs).toInt()
        val out = DoubleArray(n) { filter(sine(hz, it / fs, 1.0)) }
        return sqrt(out.drop(n / 2).sumOf { it * it } / (n / 2))
    }

    @Test
    fun bandPassKeepsBandAndRejectsOutside() {
        val inBand = rmsAfter(FilterChain.bandPass(8.0, 13.0, fs)::process, 10.0)
        val below = rmsAfter(FilterChain.bandPass(8.0, 13.0, fs)::process, 2.0)
        val above = rmsAfter(FilterChain.bandPass(8.0, 13.0, fs)::process, 40.0)
        assertEquals(0.707, inBand, 0.1) // RMS of a unit sine
        assertTrue("2 Hz leaks: $below", below < 0.05)
        assertTrue("40 Hz leaks: $above", above < 0.05)
    }

    @Test
    fun bandEdgesAreAboutMinus3Db() {
        for ((lo, hi) in listOf(8.0 to 13.0, 13.0 to 30.0)) {
            for (edge in listOf(lo, hi)) {
                val r = rmsAfter(FilterChain.bandPass(lo, hi, fs)::process, edge)
                assertEquals("$lo-$hi Hz band at $edge Hz", 0.5, r, 0.05) // −3 dB of a unit sine RMS 0.707
            }
        }
    }

    @Test
    fun notchRemovesMains() {
        assertTrue(rmsAfter(Biquad.notch(50.0, fs)::process, 50.0) < 0.02)
        assertEquals(0.707, rmsAfter(Biquad.notch(50.0, fs)::process, 10.0), 0.02)
    }

    @Test
    fun filterIsChunkInvariant() {
        val x = DoubleArray(500) { sine(10.0, it / fs, 1.0) + sine(60.0, it / fs, 0.5) }
        val whole = FilterChain.bandPass(8.0, 13.0, fs).let { f -> x.map(f::process) }
        val chunked = FilterChain.bandPass(8.0, 13.0, fs).let { f -> x.toList().chunked(37).flatMap { c -> c.map(f::process) } }
        assertEquals(whole, chunked)
    }

    @Test
    fun movingAverageUsesLastValuesOnly() {
        val m = MovingAverage(3)
        listOf(1.0, 2.0, 3.0, 10.0).forEach(m::add)
        assertEquals(5.0, m.mean, 1e-12)
        assertTrue(m.isFull)
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsCutOffAboveNyquist() {
        Biquad.lowPass(200.0, fs)
    }
}
