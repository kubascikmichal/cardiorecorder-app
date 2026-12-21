package io.github.kubascikmichal.cardiorecorder.core

import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgLead
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgProcessor
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgQuality
import io.github.kubascikmichal.cardiorecorder.core.ecg.Hrv
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.sin
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Synthetic ECG: P-QRS-T as Gaussians around known R times (µV). */
internal class SyntheticEcg(val rTimes: List<Double>, val tWaveUv: Double = 300.0, val sign: Double = 1.0) {
    private val waves = listOf(
        // offset s, amplitude µV, width s
        Triple(-0.20, 150.0, 0.025), // P
        Triple(-0.03, -100.0, 0.008), // Q
        Triple(0.0, 1200.0, 0.010), // R
        Triple(0.03, -250.0, 0.008), // S
    )

    fun at(t: Double): Double {
        var v = 0.0
        // Only beats within ±0.6 s matter.
        var i = rTimes.binarySearch(t - 0.6).let { if (it < 0) -it - 1 else it }
        while (i < rTimes.size && rTimes[i] < t + 0.6) {
            val r = rTimes[i]
            for ((off, a, w) in waves) v += a * g(t - r - off, w)
            v += tWaveUv * g(t - r - 0.25, 0.04)
            i++
        }
        return sign * v
    }

    private fun g(x: Double, w: Double) = exp(-x * x / (2 * w * w))

    companion object {
        /** Beats with respiratory sinus arrhythmia: RR = base ± 60 ms at 0.25 Hz. */
        fun rsa(seconds: Double, baseRr: Double): List<Double> {
            val out = ArrayList<Double>()
            var t = 0.5
            while (t < seconds) {
                out += t
                t += baseRr + 0.06 * sin(2 * PI * 0.25 * t)
            }
            return out
        }
    }
}

class EcgTest {
    private val fs = 250.0

    /** Feeds [seconds] of a 2-channel recording: ch0 = ECG + noise, ch1 = common-mode only. */
    private fun run(
        ecg: SyntheticEcg,
        seconds: Double,
        noiseUv: Double = 20.0,
        lead: EcgLead = EcgLead(0, 1),
        extra: (Double) -> Double = { 0.0 },
    ): EcgProcessor {
        val sig = Signals(fs, 2, seed = 7)
        val p = EcgProcessor(2, fs, lead)
        sig.chunks(seconds) { c, t ->
            val common = 400 * sin(2 * PI * 50 * t) + 300 * sin(2 * PI * 0.25 * t) // mains + baseline wander
            if (c == 0) common + ecg.at(t) + noiseUv * sig.gaussian() + extra(t) else common
        }.forEach { p.process(it) }
        return p
    }

    /** Every true beat after [from] s found within 15 ms, and no extra beats. */
    private fun assertMatches(truth: List<Double>, found: List<Double>, from: Double = 2.5, until: Double = Double.MAX_VALUE) {
        // A beat is confirmed up to ~0.4 s after its R peak: skip the last second of the signal.
        val expected = truth.filter { it > from && it < until - 1.0 }
        val got = found.filter { it > from && it < until - 1.0 }
        val missed = expected.filter { r -> got.none { abs(it - r) < 0.015 } }
        val extra = got.filter { f -> truth.none { abs(it - f) < 0.015 } }
        assertTrue("missed ${missed.size}/${expected.size}: ${missed.take(5)}", missed.isEmpty())
        assertTrue("extra ${extra.size}: ${extra.take(5)}", extra.isEmpty())
    }

    @Test
    fun findsEveryBeatWithBreathingVariation() {
        val ecg = SyntheticEcg(SyntheticEcg.rsa(60.0, 0.83))
        val p = run(ecg, 60.0)
        assertMatches(ecg.rTimes, p.beats.map { it.time }, until = 60.0)
        assertEquals(EcgQuality.OK, p.quality)
        val hr = checkNotNull(p.heartRate)
        assertTrue("HR $hr", hr in 65.0..80.0)
    }

    @Test
    fun invertedLeadWorksToo() {
        val ecg = SyntheticEcg(SyntheticEcg.rsa(40.0, 0.9), sign = -1.0)
        assertMatches(ecg.rTimes, run(ecg, 40.0).beats.map { it.time }, until = 40.0)
    }

    @Test
    fun followsAJumpFrom60To150Bpm() {
        val slow = generateSequence(0.5) { it + 1.0 }.takeWhile { it < 20.0 }.toList()
        val fast = generateSequence(slow.last() + 0.4) { it + 0.4 }.takeWhile { it < 40.0 }.toList()
        val ecg = SyntheticEcg(slow + fast)
        val p = run(ecg, 40.0)
        assertMatches(ecg.rTimes, p.beats.map { it.time }, until = 40.0)
        assertEquals(150.0, checkNotNull(p.heartRate), 2.0)
    }

    @Test
    fun tallTWavesAreNotCountedAsBeats() {
        val ecg = SyntheticEcg(SyntheticEcg.rsa(40.0, 0.8), tWaveUv = 700.0)
        assertMatches(ecg.rTimes, run(ecg, 40.0).beats.map { it.time }, until = 40.0)
    }

    @Test
    fun electrodeOffIsFlatAndBeatsComeBackAfterwards() {
        val ecg = SyntheticEcg(SyntheticEcg.rsa(50.0, 0.85))
        val sig = Signals(fs, 1, seed = 3)
        val p = EcgProcessor(1, fs, EcgLead(0))
        val off = 15.0..25.0
        sig.chunks(15.0) { _, t -> ecg.at(t) + 20 * sig.gaussian() }.forEach { p.process(it) }
        sig.chunks(10.0) { _, _ -> 0.5 * sig.gaussian() }.forEach { p.process(it) }
        assertEquals(EcgQuality.FLAT, p.quality)
        assertNull(p.heartRate)
        sig.chunks(25.0) { _, t -> ecg.at(t) + 20 * sig.gaussian() }.forEach { p.process(it) }
        assertEquals(EcgQuality.OK, p.quality)
        // After the electrode is back the detector re-learns (≤ 3 s) and finds every beat again.
        assertMatches(ecg.rTimes, p.beats.map { it.time }, from = off.endInclusive + 3.0, until = 50.0)
        assertTrue("beats during electrode off", p.beats.none { it.time in off.start + 0.3..off.endInclusive })
    }

    @Test
    fun noBeatsInNoise() {
        val sig = Signals(fs, 1, seed = 5)
        val p = EcgProcessor(1, fs, EcgLead(0))
        sig.chunks(20.0) { _, _ -> 60 * sig.gaussian() }.forEach { p.process(it) }
        assertEquals("beats found: ${p.beats.size}", EcgQuality.NO_BEATS, p.quality)
    }

    @Test
    fun hrvOfKnownIntervals() {
        val s = checkNotNull(Hrv.summary(listOf(0.80, 0.82, 0.78, 0.80)))
        assertEquals(16.33, s.sdnn, 0.01) // sample SD of 800, 820, 780, 800 ms
        assertEquals(28.28, s.rmssd, 0.01) // √((20² + 40² + 20²) / 3)
        assertEquals(0.0, s.pnn50, 1e-9)
        assertEquals(75.0, s.meanHr, 1e-9)
        assertEquals(0.0, s.artefactPct, 1e-9)
    }

    @Test
    fun missedBeatIsAnArtefactNotVariability() {
        val rr = List(20) { 0.8 + if (it % 2 == 0) 0.01 else -0.01 }.toMutableList()
        rr[10] = 1.6 // one beat not detected
        val s = checkNotNull(Hrv.summary(rr))
        assertEquals(19, s.nnCount)
        assertTrue("RMSSD ${s.rmssd} includes the missed beat", s.rmssd < 25)
        assertEquals(5.0, s.artefactPct, 1e-9)
    }
}
