package io.github.kubascikmichal.cardiorecorder.core

import io.github.kubascikmichal.cardiorecorder.core.domain.SampleChunk
import io.github.kubascikmichal.cardiorecorder.core.ecg.BeatClass
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgLead
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgSetup
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgProcessor
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgSimulator
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgSimulator.Segment
import io.github.kubascikmichal.cardiorecorder.core.ecg.Electrode
import io.github.kubascikmichal.cardiorecorder.core.ecg.FindingKind
import io.github.kubascikmichal.cardiorecorder.core.ecg.Lead
import io.github.kubascikmichal.cardiorecorder.core.ecg.Rhythm
import io.github.kubascikmichal.cardiorecorder.core.ecg.Severity
import io.github.kubascikmichal.cardiorecorder.core.ecg.TwelveLeadSetup
import kotlin.math.abs
import kotlin.random.Random
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TwelveLeadTest {
    private val fs = 250.0

    private fun run(sim: EcgSimulator, seconds: Double, setup: EcgSetup = checkNotNull(TwelveLeadSetup.default(EcgSimulator.CHANNELS))): EcgProcessor {
        val p = EcgProcessor(8, fs, setup, channels = EcgSimulator.CHANNELS)
        val per = 25
        var n = 0
        while (n < seconds * fs) {
            val ts = DoubleArray(per) { (n + it) / fs }
            val data = FloatArray(per * 8)
            for (s in 0 until per) sim.sample(ts[s], data, s * 8)
            p.process(SampleChunk("sim", 8, ts, data))
            n += per
        }
        p.finish()
        return p
    }

    private fun kinds(p: EcgProcessor) = p.findings.all.map { it.kind }.toSet()

    @Test
    fun derivedLeadsFollowEinthovenAndGoldberger() {
        val setup = TwelveLeadSetup(Electrode.entries.withIndex().associate { (i, e) -> e to i })
        assertEquals(Lead.entries, setup.standardLeads)
        val rng = Random(3)
        repeat(20) {
            val data = FloatArray(8) { rng.nextFloat() * 2000 - 1000 }
            val out = DoubleArray(12)
            setup.derive(data, 8, 0, out)
            assertEquals(out[1], out[0] + out[2], 1e-3) // II = I + III
            assertEquals(0.0, out[3] + out[4] + out[5], 1e-3) // aVR + aVL + aVF = 0
            assertEquals(data[2] - (data[0] + data[1]) / 3.0, out[6], 1e-3) // V1 against WCT, RA = 0
        }
    }

    @Test
    fun electrodesFoundByLabelOrOrder() {
        val named = TwelveLeadSetup.default(listOf("V1", "LL", "x", "LA"))!!
        assertEquals(mapOf(Electrode.V1 to 0, Electrode.LL to 1, Electrode.LA to 3), named.channel)
        assertEquals(listOf("I", "II", "III", "aVR", "aVL", "aVF", "V1"), named.leadNames(emptyList()))
        val ordered = TwelveLeadSetup.default(List(8) { "Ch$it" })!!
        assertEquals(12, ordered.leadCount)
        assertEquals(Lead.II, ordered.standardLeads[ordered.detectionLead])
    }

    @Test
    fun normalSinusRhythmMeasuresSensiblyWithoutReviewFindings() {
        val sim = EcgSimulator(listOf(Segment(60.0, bpm = 70.0)))
        val p = run(sim, 60.0)
        val truth = sim.truth.filter { it.time in 3.0..58.0 }
        val found = p.beats.filter { it.time in 3.0..58.0 }
        assertEquals(truth.size, found.size)
        assertTrue(truth.all { t -> found.any { abs(it.time - t.time) < 0.02 } })

        val m = checkNotNull(p.measurements)
        assertTrue("QRS ${m.qrsMs}", m.qrsMs in 70.0..115.0)
        assertTrue("PR ${m.prMs}", m.prMs!! in 140.0..210.0)
        assertTrue("QTc ${m.qtcBazettMs}", m.qtcBazettMs!! in 380.0..460.0)
        assertTrue("axis ${m.qrsAxis}", m.qrsAxis!! in 20.0..85.0)
        assertTrue(m.pWave)
        val st = m.leads.maxOf { abs(it.stJ) }
        assertTrue("ST $st", st < 40)
        val review = p.findings.all.filter { it.severity == Severity.REVIEW }
        assertTrue("$review", review.isEmpty())
        val counts = p.classCounts()
        assertEquals(0, counts[BeatClass.WIDE] ?: 0)
        assertEquals(0, counts[BeatClass.PREMATURE] ?: 0)
    }

    @Test
    fun wideAndPrematureBeatsAreClassified() {
        val sim = EcgSimulator(listOf(Segment(30.0), Segment(120.0, wideEvery = 11, prematureEvery = 7)))
        val p = run(sim, 120.0)
        val from = 30.0; val to = 118.0
        fun truth(k: EcgSimulator.Kind) = sim.truth.filter { it.kind == k && it.time in from..to }.map { it.time }
        fun got(k: BeatClass) = p.classified.filter { it.kind == k && it.beat.time in from..to }.map { it.beat.time }
        val wide = truth(EcgSimulator.Kind.WIDE); val prem = truth(EcgSimulator.Kind.PREMATURE)
        assertTrue(wide.size >= 6 && prem.size >= 8)
        assertEquals(wide.size, got(BeatClass.WIDE).count { g -> wide.any { abs(it - g) < 0.05 } })
        assertEquals(prem.size, got(BeatClass.PREMATURE).count { g -> prem.any { abs(it - g) < 0.05 } })
        assertTrue("false wide", got(BeatClass.WIDE).size <= wide.size + 1)
        assertTrue(FindingKind.WIDE_BEATS in kinds(p))
        assertTrue(FindingKind.PREMATURE_BEATS in kinds(p))
        assertTrue(FindingKind.FREQUENT_ECTOPY in kinds(p))
    }

    @Test
    fun irregularRhythmIsFlaggedAndBreathingVariationIsNot() {
        val irregular = run(EcgSimulator(listOf(Segment(30.0), Segment(150.0, EcgSimulator.Rhythm.IRREGULAR, bpm = 95.0)), seed = 4), 150.0)
        assertTrue(kinds(irregular).toString(), FindingKind.IRREGULAR_RHYTHM in kinds(irregular))
        // No interval or ST findings from median beats of an irregular rhythm.
        val fromIntervals = setOf(FindingKind.LONG_PR, FindingKind.SHORT_PR, FindingKind.LONG_QTC, FindingKind.SHORT_QTC, FindingKind.ST_ELEVATION, FindingKind.ST_DEPRESSION)
        assertTrue(kinds(irregular).toString(), kinds(irregular).none { it in fromIntervals })
        assertFalse(checkNotNull(irregular.measurements).regular)
        // Back to a regular rhythm: the irregular stretch doesn't count as frequent ectopy afterwards.
        val after = run(EcgSimulator(listOf(Segment(30.0), Segment(110.0, EcgSimulator.Rhythm.IRREGULAR, bpm = 95.0), Segment(200.0, bpm = 80.0)), seed = 4), 200.0)
        val irr = after.findings.all.single { it.kind == FindingKind.IRREGULAR_RHYTHM }
        assertTrue(irr.end < 140)
        assertTrue(after.findings.all.none { it.kind == FindingKind.FREQUENT_ECTOPY && it.end > irr.end + 2 })
        val sinus = run(EcgSimulator(listOf(Segment(150.0, bpm = 75.0)), seed = 4), 150.0)
        assertFalse(FindingKind.IRREGULAR_RHYTHM in kinds(sinus))
        assertFalse(checkNotNull(sinus.irregularity).irregular)
    }

    @Test
    fun rhythmMetricsSeparateRandomFromSmoothSequences() {
        val rng = Random(9)
        val random = List(64) { 0.5 + 0.5 * rng.nextDouble() }
        val smooth = List(64) { 0.85 + 0.05 * kotlin.math.sin(it * 0.9) }
        assertTrue(Rhythm.irregularity(random)!!.irregular)
        assertFalse(Rhythm.irregularity(smooth)!!.irregular)
    }

    @Test
    fun pauseAndFastRate() {
        val sim = EcgSimulator(listOf(Segment(40.0, pauseAt = 25.0, pauseSeconds = 2.6), Segment(80.0, bpm = 120.0)))
        val p = run(sim, 80.0)
        val pause = p.findings.all.single { it.kind == FindingKind.PAUSE }
        assertEquals(2600.0, pause.value!!, 30.0)
        val fast = p.findings.all.single { it.kind == FindingKind.FAST_RATE }
        assertEquals(120.0, fast.value!!, 6.0)
        assertTrue(fast.start in 40.0..55.0)
    }

    @Test
    fun longPrAndLongQtAreFlagged() {
        val p = run(EcgSimulator(listOf(Segment(40.0)), prSeconds = 0.27, qtExtraSeconds = 0.12), 40.0)
        val m = checkNotNull(p.measurements)
        assertTrue("PR ${m.prMs}", m.prMs!! > 220)
        assertTrue("QTc ${m.qtcBazettMs}", m.qtcBazettMs!! > 480)
        assertTrue(FindingKind.LONG_PR in kinds(p))
        assertTrue(FindingKind.LONG_QTC in kinds(p))
    }

    @Test
    fun inferiorStElevationIsReportedInTheInferiorLeads() {
        val p = run(EcgSimulator(listOf(Segment(40.0)), stVector = doubleArrayOf(0.0, 120.0, 0.0)), 40.0)
        val f = p.findings.all.single { it.kind == FindingKind.ST_ELEVATION }
        assertEquals(Severity.REVIEW, f.severity)
        assertTrue(f.leads.toString(), f.leads.containsAll(listOf("II", "III", "aVF")))
        assertFalse(f.leads.toString(), "I" in f.leads)
    }

    @Test
    fun swappedArmElectrodesAreNoticed() {
        val p = run(EcgSimulator(listOf(Segment(40.0)), armsSwapped = true), 40.0)
        assertTrue(kinds(p).toString(), FindingKind.ARM_ELECTRODES_SWAPPED in kinds(p))
        assertNotNull(p.measurements)
    }

    @Test
    fun singleLeadGetsIntervalsButNoAxis() {
        // LL against the reference (RA) = lead II.
        val p = run(EcgSimulator(listOf(Segment(40.0))), 40.0, EcgLead(1))
        val m = checkNotNull(p.measurements)
        assertEquals(1, m.leads.size)
        assertTrue("QRS ${m.qrsMs}", m.qrsMs in 60.0..115.0)
        assertTrue("PR ${m.prMs}", m.prMs!! in 140.0..210.0)
        assertTrue("QTc ${m.qtcBazettMs}", m.qtcBazettMs!! in 340.0..460.0)
        assertEquals(null, m.qrsAxis)
        assertTrue(p.findings.all.none { it.severity == Severity.REVIEW })
    }

    @Test
    fun noisySignalGivesNoReviewFindings() {
        val p = run(EcgSimulator(listOf(Segment(90.0, bpm = 80.0)), seed = 11, noiseUv = 35.0), 90.0)
        assertNotNull(p.measurements)
        val review = p.findings.all.filter { it.severity == Severity.REVIEW }
        assertTrue("$review", review.isEmpty())
    }

    @Test
    fun aSuddenRateRiseIsNotAStreamOfPrematureBeats() {
        val p = run(EcgSimulator(listOf(Segment(40.0, bpm = 65.0), Segment(90.0, bpm = 115.0))), 90.0)
        val premature = p.classified.count { it.kind == BeatClass.PREMATURE && it.beat.time > 43 }
        assertTrue("premature after the jump: $premature", premature == 0)
    }

    @Test
    fun intervalsAreMeasuredAtFastRatesAndWithIsolatedEctopy() {
        val fast = run(EcgSimulator(listOf(Segment(40.0, bpm = 115.0))), 40.0)
        val m = checkNotNull(fast.measurements)
        assertTrue("PR at 115 bpm ${m.prMs}", m.prMs != null && m.prMs!! in 130.0..210.0)
        assertTrue("QTc ${m.qtcBazettMs}", m.qtcBazettMs!! in 360.0..470.0)

        val ectopy = run(EcgSimulator(listOf(Segment(30.0), Segment(150.0, wideEvery = 9, prematureEvery = 13))), 150.0)
        val later = ectopy.measurementHistory.filter { it.time > 40 }
        val withPr = later.count { it.prMs != null }
        assertTrue("PR in $withPr of ${later.size} windows", withPr >= 0.7 * later.size)
    }
}
