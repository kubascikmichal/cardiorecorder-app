package io.github.kubascikmichal.cardiorecorder.core

import io.github.kubascikmichal.cardiorecorder.core.domain.DiscoveredStream
import io.github.kubascikmichal.cardiorecorder.core.domain.SampleChunk
import io.github.kubascikmichal.cardiorecorder.core.recording.ChannelFormat
import io.github.kubascikmichal.cardiorecorder.core.recording.Recorder
import io.github.kubascikmichal.cardiorecorder.core.recording.SessionInfo
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfChannel
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfReader
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfStreamInfo
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.time.ZoneOffset
import java.time.ZonedDateTime

class RecorderTest {
    @get:Rule val tmp = TemporaryFolder()

    private val eeg = DiscoveredStream("BA MAXI 023", "BA MAXI 023", "MAXI", listOf("Cz", "C3"), "uV", 250.0)
    private val ecg = DiscoveredStream("BA MINI 7", "BA MINI 7", "MINI", listOf("LA", "RA"), "uV", 250.0)
    private var t = 1000.0

    private fun recorder() = Recorder(
        root = tmp.root,
        scope = CoroutineScope(SupervisorJob()),
        describe = { s ->
            XdfStreamInfo(s.name, "ECG", s.channelCount, s.nominalSrate,
                ChannelFormat.FLOAT32, s.sourceId, s.channelLabels.map { XdfChannel(it, "microvolts") })
        },
        software = "test 1.0",
        device = "JVM",
        io = Dispatchers.IO,
        clock = { t },
        now = { ZonedDateTime.of(2026, 11, 13, 10, 0, 0, 0, ZoneOffset.ofHours(1)) },
    )

    private fun chunk(s: DiscoveredStream, from: Int, n: Int) =
        SampleChunk(s.sourceId, 2, DoubleArray(n) { t + (from + it) / 250.0 }, FloatArray(2 * n) { (from * 2 + it).toFloat() })

    @Test
    fun recordsAllStreamsAndMarkersIntoOneXdf() = runBlocking {
        val r = recorder()
        val id = r.start(label = "P-017 <test>", note = "first session")
        assertEquals("20261113-100000", id)
        for (k in 0 until 10) {
            r.record(eeg, chunk(eeg, k * 25, 25))
            r.record(ecg, chunk(ecg, k * 25, 25))
            if (k == 4) r.marker("baseline_start")
        }
        t += 1.0
        val info = r.stop()!!
        assertEquals(SessionInfo.Status.FINISHED, info.status)
        assertEquals(listOf(250L, 250L), info.streams.map { it.samples })
        assertEquals(listOf("ECG", "ECG"), info.streams.map { it.type })
        assertEquals(3, info.markers) // start, baseline_start, stop
        assertEquals(Recorder.State.Idle, r.state.value)

        val dir = File(tmp.root, "recordings/$id")
        val xdf = File(dir, Recorder.XDF_NAME).inputStream().use { XdfReader.read(it) }
        val streams = xdf.streams.associateBy { it.info.name }
        assertEquals(listOf("recording_start", "baseline_start", "recording_stop"), streams.getValue("CardioRecorder markers").strings)
        assertEquals(500, streams.getValue("BA MAXI 023").data.size)
        assertEquals(499f, streams.getValue("BA MAXI 023").data.last())
        // The summary can be rebuilt from the XDF alone and matches the one written at stop.
        assertEquals(info, SessionInfo.fromXdf(dir, SessionInfo.Status.FINISHED))
        assertTrue(File(dir, Recorder.SESSION_NAME).readText().contains("\"label\": \"P-017 <test>\""))
    }

    @Test
    fun recordingCutByACrashIsRecoveredAsInterrupted() = runBlocking {
        val r = recorder()
        val id = r.start()
        repeat(8) { r.record(eeg, chunk(eeg, it * 25, 25)) }
        t += 1.0
        r.stop()
        val dir = File(tmp.root, "recordings/$id")
        // Simulate a kill: file cut mid-chunk, summary still says "recording".
        val xdf = File(dir, Recorder.XDF_NAME)
        xdf.writeBytes(xdf.readBytes().let { it.copyOf(it.size - 300) })
        File(dir, Recorder.SESSION_NAME).writeText(File(dir, Recorder.SESSION_NAME).readText().replace("\"finished\"", "\"recording\""))

        recorder().recoverInterrupted()
        val json = File(dir, Recorder.SESSION_NAME).readText()
        assertTrue(json, json.contains("\"status\": \"interrupted\""))
        assertTrue(json, json.contains("\"name\": \"BA MAXI 023\""))
    }
}
