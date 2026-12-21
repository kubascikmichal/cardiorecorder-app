package io.github.kubascikmichal.cardiorecorder.core.analysis

import io.github.kubascikmichal.cardiorecorder.core.domain.SampleChunk
import io.github.kubascikmichal.cardiorecorder.core.ecg.Beat
import io.github.kubascikmichal.cardiorecorder.core.ecg.BeatClass
import io.github.kubascikmichal.cardiorecorder.core.ecg.ClassifiedBeat
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgMeasurements
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgSetup
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgSetupXml
import io.github.kubascikmichal.cardiorecorder.core.ecg.Finding
import io.github.kubascikmichal.cardiorecorder.core.ecg.TwelveLeadSetup
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgLead
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgProcessor
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgQuality
import io.github.kubascikmichal.cardiorecorder.core.ecg.Hrv
import io.github.kubascikmichal.cardiorecorder.core.ecg.HrvSummary
import io.github.kubascikmichal.cardiorecorder.core.recording.MARKER_TYPE
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfChannel
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfFile
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfStream
import io.github.kubascikmichal.cardiorecorder.core.recording.child
import io.github.kubascikmichal.cardiorecorder.core.recording.parseXml

/** An event marker of a recording; [time] in seconds on the recording clock. */
data class Marker(val time: Double, val text: String)

fun XdfFile.markers(): List<Marker> = streams.filter { it.info.type == MARKER_TYPE }
    .flatMap { s -> s.timestamps.indices.map { Marker(s.timestamps[it], s.strings.getOrElse(it) { "" }) } }
    .sortedBy { it.time }

/** Start of the recording (clock): from the file header, else the first sample of any stream. */
fun XdfFile.startTime(): Double =
    runCatching { parseXml(fileHeaderXml).child("neurorehab")?.child("clock_at_start")?.textContent?.toDouble() }.getOrNull()
        ?: streams.mapNotNull { it.timestamps.firstOrNull() }.minOrNull() ?: 0.0

/** The stream as consecutive chunks of about [seconds] each (what the live pipelines expect). */
fun XdfStream.chunks(seconds: Double): Sequence<SampleChunk> {
    val ch = info.channelCount
    val per = (seconds * info.nominalSrate).toInt().coerceAtLeast(1)
    return (0 until sampleCount step per).asSequence().map { from ->
        val to = minOf(sampleCount, from + per)
        SampleChunk(info.sourceId, ch, timestamps.copyOfRange(from, to), data.copyOfRange(from * ch, to * ch))
    }
}

data class EcgAnalysis(
    val leadLabel: String,
    /** Names of the analysed leads (one, or the 12 standard leads). */
    val leadNames: List<String>,
    val twelveLead: Boolean,
    val beats: List<Beat>,
    val classified: List<ClassifiedBeat>,
    val classCounts: Map<BeatClass, Int>,
    /** Median-beat measurements every 10 s, with their curves. */
    val measurements: List<EcgMeasurements>,
    /** Everything worth a look, oldest first (informative only). */
    val findings: List<Finding>,
    val hrv: HrvSummary?,
    /** HRV per 5-minute segment: (segment start, summary). */
    val segments: List<Pair<Double, HrvSummary?>>,
    /** Beat times and heart rate (bpm) from normal intervals; NaN at artefacts. */
    val hrTimes: DoubleArray,
    val hr: DoubleArray,
    /** % of 1-second steps with quality OK. */
    val qualityOkPct: Double,
)

/**
 * Offline re-analysis of recorded raw data with the same code as the live screens
 * Deterministic: the same file always gives the same numbers.
 */
object OfflineAnalysis {
    fun ecg(stream: XdfStream): EcgAnalysis {
        val labels = stream.info.channels.map { it.label }.takeIf { it.size == stream.info.channelCount }
            ?: List(stream.info.channelCount) { "${it + 1}" }
        val setup = ecgSetup(stream, labels)
        val p = EcgProcessor(stream.info.channelCount, stream.info.nominalSrate, setup, channels = labels, keepMedianBeats = true)
        var steps = 0; var ok = 0
        stream.chunks(1.0).forEach { c ->
            p.process(c)
            steps++
            if (p.quality == EcgQuality.OK) ok++
        }
        p.finish()
        val beats = p.beats
        val withRr = beats.filter { it.rr != null }
        val normal = Hrv.normal(withRr.map { it.rr!! })
        val first = stream.timestamps.firstOrNull() ?: 0.0
        val last = stream.timestamps.lastOrNull() ?: 0.0
        val segments = generateSequence(first) { it + SEGMENT_SECONDS }.takeWhile { it < last }.map { s ->
            s to Hrv.summary(beats.filter { it.time >= s && it.time < s + SEGMENT_SECONDS }.mapNotNull { it.rr })
        }.toList()
        return EcgAnalysis(
            leadLabel = (setup as? EcgLead)?.label(labels) ?: "12-lead",
            leadNames = p.leadNames,
            twelveLead = setup is TwelveLeadSetup,
            beats = beats.toList(),
            classified = p.classified.toList(),
            classCounts = p.classCounts(),
            measurements = p.measurementHistory.toList(),
            findings = p.findings.all,
            hrv = Hrv.summary(withRr.map { it.rr!! }),
            segments = segments,
            hrTimes = DoubleArray(withRr.size) { withRr[it].time },
            hr = DoubleArray(withRr.size) { if (normal[it]) 60 / withRr[it].rr!! else Double.NaN },
            qualityOkPct = if (steps == 0) 0.0 else 100.0 * ok / steps,
        )
    }

    /** Setup stored in the stream header by the ECG screen, else the default (first two channels). */
    fun ecgSetup(stream: XdfStream, labels: List<String> = stream.info.channels.map { it.label }): EcgSetup =
        EcgSetupXml.read(stream.desc?.child("neurorehab"), labels) ?: EcgLead.default(stream.info.channelCount)

    /**
     * The 12 derived leads of a 12-lead ECG stream as a stream of their own (for viewing);
     * null for other streams.
     */
    fun derivedLeads(stream: XdfStream): XdfStream? {
        if (stream.info.type != "ECG") return null
        val labels = stream.info.channels.map { it.label }
        val setup = EcgSetupXml.read(stream.desc?.child("neurorehab"), labels) as? TwelveLeadSetup ?: return null
        val n = setup.leadCount
        val ch = stream.info.channelCount
        val out = FloatArray(stream.sampleCount * n)
        val tmp = DoubleArray(n)
        for (s in 0 until stream.sampleCount) {
            setup.derive(stream.data, ch, s, tmp)
            for (l in 0 until n) out[s * n + l] = tmp[l].toFloat()
        }
        val names = setup.leadNames(labels)
        val info = stream.info.copy(channelCount = n, channels = names.map { XdfChannel(it, "microvolts", "ECG") })
        return XdfStream(stream.id, info, stream.headerXml, stream.footerXml, stream.timestamps, out, emptyList())
    }

    const val SEGMENT_SECONDS = 300.0
}
