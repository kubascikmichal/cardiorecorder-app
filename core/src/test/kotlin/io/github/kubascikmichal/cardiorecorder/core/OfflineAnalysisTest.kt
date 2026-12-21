package io.github.kubascikmichal.cardiorecorder.core

import io.github.kubascikmichal.cardiorecorder.core.analysis.OfflineAnalysis
import io.github.kubascikmichal.cardiorecorder.core.ecg.BeatClass
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgSetupXml
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgSimulator
import io.github.kubascikmichal.cardiorecorder.core.ecg.Electrode
import io.github.kubascikmichal.cardiorecorder.core.ecg.FindingKind
import io.github.kubascikmichal.cardiorecorder.core.ecg.Lead
import io.github.kubascikmichal.cardiorecorder.core.ecg.TwelveLeadSetup
import io.github.kubascikmichal.cardiorecorder.core.recording.ChannelFormat
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfChannel
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfStream
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfStreamInfo
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.abs

class OfflineAnalysisTest {
    private val t0 = 5000.0 // recordings start at an arbitrary clock time

    /** A recorded stream: [seconds] of [value](channel, seconds since start). */
    private fun stream(type: String, labels: List<String>, fs: Double, seconds: Double, desc: String = "", value: (Int, Double) -> Double): XdfStream {
        val n = (seconds * fs).toInt()
        val info = XdfStreamInfo("test $type", type, labels.size, fs, ChannelFormat.FLOAT32, "test-$type",
            labels.map { XdfChannel(it, "microvolts", type) }, descXml = desc)
        val data = FloatArray(n * labels.size)
        for (s in 0 until n) for (c in labels.indices) data[s * labels.size + c] = value(c, s / fs).toFloat()
        return XdfStream(1, info, info.headerXml(), null, DoubleArray(n) { t0 + it / fs }, data, emptyList())
    }

    @Test
    fun ecgUsesTheRecordedLeadAndFindsEveryBeat() {
        val ecg = SyntheticEcg(SyntheticEcg.rsa(120.0, 0.85))
        val sig = Signals(250.0, 1, seed = 2)
        // Channel order RA, LA; the header says the lead is LA − RA (upright).
        val s = stream("ECG", listOf("RA", "LA"), 250.0, 120.0,
            desc = "<neurorehab><ecg_lead><plus>LA</plus><minus>RA</minus></ecg_lead></neurorehab>") { c, t ->
            (if (c == 1) ecg.at(t) else 0.0) + 15 * sig.gaussian()
        }
        val a = OfflineAnalysis.ecg(s)
        assertEquals("LA − RA", a.leadLabel)
        val expected = ecg.rTimes.filter { it in 2.5..118.5 }
        val found = a.beats.map { it.time - t0 }
        assertTrue("found ${found.size}, expected ${expected.size}", expected.all { r -> found.any { abs(it - r) < 0.015 } })
        assertEquals(70.6, a.hrv!!.meanHr, 3.0)
        assertTrue("quality ${a.qualityOkPct}", a.qualityOkPct > 90)
    }

    @Test
    fun twelveLeadRecordingUsesTheStoredWiring() {
        val sim = EcgSimulator(listOf(EcgSimulator.Segment(30.0), EcgSimulator.Segment(90.0, wideEvery = 9)))
        // Channels stored in reverse order (V6 … LA) under neutral labels; the header maps them.
        val labels = List(8) { "Ch${it + 1}" }
        val setup = TwelveLeadSetup(Electrode.entries.withIndex().associate { (i, e) -> e to 7 - i })
        val buf = FloatArray(8)
        val s = stream("ECG", labels, 250.0, 90.0, desc = "<neurorehab>" + EcgSetupXml.write(setup, labels) + "</neurorehab>") { c, t ->
            if (c == 0) sim.sample(t, buf)
            buf[7 - c].toDouble()
        }
        assertEquals(setup, OfflineAnalysis.ecgSetup(s))
        val leads = checkNotNull(OfflineAnalysis.derivedLeads(s))
        assertEquals(Lead.entries.map { it.label }, leads.info.channels.map { it.label })
        val a = OfflineAnalysis.ecg(s)
        assertTrue(a.twelveLead)
        assertEquals(12, a.leadNames.size)
        val wide = sim.truth.count { it.kind == EcgSimulator.Kind.WIDE && it.time in 31.0..88.0 }
        assertEquals(wide, a.classified.count { it.kind == BeatClass.WIDE && it.beat.time - t0 in 31.0..88.0 })
        assertTrue(a.findings.any { it.kind == FindingKind.WIDE_BEATS })
        val m = a.measurements.last()
        assertEquals(12, m.median.size)
        assertTrue("axis ${m.qrsAxis}", m.qrsAxis!! in 20.0..85.0)
    }

}
