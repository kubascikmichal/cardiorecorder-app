package io.github.kubascikmichal.cardiorecorder.core

import io.github.kubascikmichal.cardiorecorder.core.recording.ChannelFormat
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfChannel
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfReader
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfStreamInfo
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfWriter
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File

class XdfTest {
    private val eeg = XdfStreamInfo(
        "BA MAXI 023", "EEG", 3, 250.0, ChannelFormat.FLOAT32, "BA MAXI 023",
        listOf(XdfChannel("Cz", "microvolts", "EEG"), XdfChannel("FC1", "microvolts", "EEG"), XdfChannel("CP2", "microvolts", "EEG")),
        descXml = "<acquisition><manufacturer>Neurotechnology</manufacturer></acquisition>",
    )
    private val markers = XdfStreamInfo("CardioRecorder markers", "Markers", 1, 0.0, ChannelFormat.STRING, "cardiorecorder-markers")

    /** EEG in 2 chunks (one larger than 255 and 65 535 bytes, so 4-byte lengths), markers in between. */
    private fun write(): Pair<ByteArray, FloatArray> {
        val bytes = ByteArrayOutputStream()
        val n = 6000
        val values = FloatArray(n * 3) { (it % 997) * 0.25f - 100f }
        XdfWriter(bytes).use { w ->
            val e = w.addStream(eeg)
            val m = w.addStream(markers)
            w.clockOffset(e, 100.0); w.clockOffset(m, 100.0)
            w.samples(e, DoubleArray(10) { 100.0 + it / 250.0 }, values.copyOfRange(0, 30))
            w.markers(m, doubleArrayOf(100.02, 100.03), listOf("baseline_start", "Ž ünïcode"))
            w.boundary()
            w.samples(e, DoubleArray(n - 10) { 100.0 + (it + 10) / 250.0 }, values.copyOfRange(30, n * 3))
            w.clockOffset(e, 124.0); w.clockOffset(m, 124.0)
        }
        return bytes.toByteArray() to values
    }

    @Test
    fun roundTrip() {
        val (bytes, values) = write()
        val f = XdfReader.read(ByteArrayInputStream(bytes))
        assertFalse(f.truncated)
        assertEquals(2, f.streams.size)
        val e = f.streams[0]
        assertEquals(eeg.copy(descXml = ""), e.info)
        assertEquals(6000, e.sampleCount)
        assertArrayEquals(values, e.data, 0f)
        assertEquals(100.0 + 5999 / 250.0, e.timestamps.last(), 1e-12)
        assertTrue(e.footerXml!!.contains("<sample_count>6000</sample_count>"))
        assertEquals("Neurotechnology", e.desc!!.getElementsByTagName("manufacturer").item(0).textContent)
        val m = f.streams[1]
        assertEquals(listOf("baseline_start", "Ž ünïcode"), m.strings)
        assertArrayEquals(doubleArrayOf(100.02, 100.03), m.timestamps, 0.0)
    }

    @Test
    fun cutFileIsReadUpToTheLastCompleteChunk() {
        val (bytes, _) = write()
        // Cut inside the second EEG chunk: only the first 10 samples and the markers survive.
        val f = XdfReader.read(ByteArrayInputStream(bytes.copyOf(bytes.size - 50_000)))
        assertTrue(f.truncated)
        assertEquals(10, f.streams[0].sampleCount)
        assertEquals(2, f.streams[1].sampleCount)
    }

    /** Leaves build/xdf-sample.xdf for checking with other readers (pyxdf). */
    @Test
    fun writesSampleFile() {
        File("build").mkdirs()
        File("build/xdf-sample.xdf").writeBytes(write().first)
    }
}
