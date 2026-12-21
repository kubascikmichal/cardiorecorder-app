package io.github.kubascikmichal.cardiorecorder.core.simulation

import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgLead
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgSetup
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgSimulator
import io.github.kubascikmichal.cardiorecorder.core.ecg.TwelveLeadSetup
import io.github.kubascikmichal.cardiorecorder.core.recording.ChannelFormat
import io.github.kubascikmichal.cardiorecorder.core.recording.MARKER_TYPE
import io.github.kubascikmichal.cardiorecorder.core.recording.Recorder
import io.github.kubascikmichal.cardiorecorder.core.recording.SessionInfo
import io.github.kubascikmichal.cardiorecorder.core.recording.StreamDescription
import io.github.kubascikmichal.cardiorecorder.core.recording.Xdf
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfChannel
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfStreamInfo
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfWriter
import java.io.File

/**
 * Showcase recordings made from the synthetic generators, written exactly like real ones
 * (`<id>/recording.xdf` + `session.json`), so the viewer and offline analysis can be tried
 * without a headset. Deterministic: the same files every time. Markers starting with `sim:`
 * say what was simulated (ground truth), the others are the ones the app writes live.
 */
object ExampleRecordings {
    /** Bump when the content changes: the app rewrites the examples. */
    const val VERSION = 2

    enum class Example(val id: String, val label: String, val seconds: Double) {
        ECG_12("example-ecg12", "Example · ECG, 12 leads", 270.0),
        ECG_1("example-ecg1", "Example · ECG, one lead", 120.0),
    }

    private const val CLOCK0 = 1000.0
    private const val SOFTWARE = "CardioRecorder example generator"
    private const val DEVICE = "synthetic"

    /** Writes every example into [root] (one folder each) unless they are already at [VERSION]. */
    fun ensure(root: File) {
        val stamp = File(root, "version")
        if (stamp.exists() && stamp.readText().trim() == VERSION.toString() &&
            Example.entries.all { File(File(root, it.id), Recorder.SESSION_NAME).exists() }
        ) return
        root.deleteRecursively()
        root.mkdirs()
        Example.entries.forEach { write(File(root, it.id), it) }
        stamp.writeText(VERSION.toString())
    }

    fun write(dir: File, example: Example) {
        dir.mkdirs()
        val created = "2026-11-13T10:00:00+01:00"
        val header = "<?xml version=\"1.0\"?><info><version>1.0</version><neurorehab>" +
            "<id>${example.id}</id><label>${Xdf.escape(example.label)}</label><note></note>" +
            "<created>$created</created><software>$SOFTWARE</software><device>$DEVICE</device>" +
            "<clock_at_start>$CLOCK0</clock_at_start></neurorehab></info>"
        val file = File(dir, Recorder.XDF_NAME)
        file.outputStream().buffered(1 shl 16).use { out ->
            val w = XdfWriter(out, header)
            val markerId = w.addStream(XdfStreamInfo("CardioRecorder markers", MARKER_TYPE, 1, 0.0, ChannelFormat.STRING, "cardiorecorder-markers-$DEVICE", hostname = DEVICE))
            w.clockOffset(markerId, CLOCK0)
            val markers = ArrayList<Pair<Double, String>>()
            fun mark(t: Double, text: String) { markers += t to text }
            mark(0.0, "recording_start")

            when (example) {
                Example.ECG_12 -> {
                    val sim = EcgSimulator(EcgSimulator.SHOWCASE, seed = 13)
                    val channels = EcgSimulator.CHANNELS
                    val setup: EcgSetup = TwelveLeadSetup.default(channels)!!
                    mark(0.5, "ecg_start 12-lead " + channels.joinToString(",") { "$it=$it" })
                    listOf(
                        0.0 to "sim: normal rhythm 72/min", 60.0 to "sim: premature and wide beats",
                        120.0 to "sim: irregular rhythm, no P waves", 180.0 to "sim: fast rhythm 112/min",
                        220.0 to "sim: normal rhythm 68/min", 240.0 to "sim: pause 2.5 s",
                    ).forEach { (t, text) -> mark(t + 0.1, text) }
                    mark(example.seconds - 0.5, "ecg_stop")
                    stream(w, example, channels, 250.0, StreamDescription.xml("MINI", channels, ecg = setup)) { t, d, o -> sim.sample(t, d, o) }
                }
                Example.ECG_1 -> {
                    val sim = SingleLeadEcgSimulator(seed = 14, artefactEvery = 45.0, prematureEvery = 17)
                    val channels = SingleLeadEcgSimulator.CHANNELS
                    mark(0.5, "ecg_start lead=LA − RA")
                    var a = 40.0
                    while (a < example.seconds) { mark(a, "sim: movement artefact 3 s"); a += 45.0 }
                    mark(example.seconds - 0.5, "ecg_stop")
                    stream(w, example, channels, 250.0, StreamDescription.xml("MINI", channels, ecg = EcgLead(0, 1))) { t, d, o -> sim.sample(t, d, o) }
                }
            }
            mark(example.seconds, "recording_stop")
            markers.sortBy { it.first }
            w.markers(markerId, DoubleArray(markers.size) { CLOCK0 + markers[it].first }, markers.map { it.second })
            w.clockOffset(markerId, CLOCK0 + example.seconds)
            w.close()
        }
        val info = SessionInfo.fromXdf(dir, SessionInfo.Status.FINISHED)
        File(dir, Recorder.SESSION_NAME).writeText(info.toJson())
    }

    private fun stream(
        w: XdfWriter, example: Example, channels: List<String>, fs: Double, desc: String,
        generate: (Double, FloatArray, Int) -> Unit,
    ) {
        val info = XdfStreamInfo(
            name = "Example ECG (synthetic)", type = "ECG", channelCount = channels.size, nominalSrate = fs,
            format = ChannelFormat.FLOAT32, sourceId = example.id, channels = channels.map { XdfChannel(it, "microvolts", "ECG") },
            descXml = desc, createdAt = CLOCK0, hostname = DEVICE,
        )
        val id = w.addStream(info)
        val n = (example.seconds * fs).toInt()
        val per = (fs / 2).toInt()
        val ch = channels.size
        var lastOffset = Double.NEGATIVE_INFINITY
        for (from in 0 until n step per) {
            val m = minOf(per, n - from)
            val ts = DoubleArray(m) { CLOCK0 + (from + it) / fs }
            val data = FloatArray(m * ch)
            for (s in 0 until m) generate((from + s) / fs, data, s * ch)
            w.samples(id, ts, data)
            if (ts.last() - lastOffset >= Recorder.CLOCK_OFFSET_EVERY) { w.clockOffset(id, ts.last()); lastOffset = ts.last() }
        }
    }
}
