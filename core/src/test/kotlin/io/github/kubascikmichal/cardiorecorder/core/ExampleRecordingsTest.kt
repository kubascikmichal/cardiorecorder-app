package io.github.kubascikmichal.cardiorecorder.core

import io.github.kubascikmichal.cardiorecorder.core.analysis.OfflineAnalysis
import io.github.kubascikmichal.cardiorecorder.core.ecg.FindingKind
import io.github.kubascikmichal.cardiorecorder.core.recording.Recorder
import io.github.kubascikmichal.cardiorecorder.core.recording.SessionInfo
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfFile
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfReader
import io.github.kubascikmichal.cardiorecorder.core.simulation.ExampleRecordings
import io.github.kubascikmichal.cardiorecorder.core.simulation.ExampleRecordings.Example
import org.junit.AfterClass
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.BeforeClass
import org.junit.Test
import java.io.File
import java.nio.file.Files

class ExampleRecordingsTest {
    companion object {
        private lateinit var root: File

        @BeforeClass @JvmStatic
        fun write() {
            root = Files.createTempDirectory("examples").toFile()
            val t = System.nanoTime()
            ExampleRecordings.ensure(root)
            println("examples written in %.1f s".format((System.nanoTime() - t) / 1e9))
        }

        @AfterClass @JvmStatic
        fun clean() { root.deleteRecursively() }
    }

    private fun load(e: Example): XdfFile = File(File(root, e.id), Recorder.XDF_NAME).inputStream().use { XdfReader.read(it) }

    @Test
    fun everyExampleHasAFinishedSummary() {
        Example.entries.forEach { e ->
            val json = File(File(root, e.id), Recorder.SESSION_NAME).readText()
            assertTrue(json, json.contains("\"status\": \"finished\""))
            val info = SessionInfo.fromXdf(File(root, e.id), SessionInfo.Status.FINISHED)
            assertEquals(e.label, info.label)
            assertEquals(e.seconds, info.durationSeconds, 0.1)
        }
        // Already there: not written again.
        val before = File(File(root, Example.ECG_1.id), Recorder.XDF_NAME).lastModified()
        ExampleRecordings.ensure(root)
        assertEquals(before, File(File(root, Example.ECG_1.id), Recorder.XDF_NAME).lastModified())
    }

    @Test
    fun ecgExamplesShowTheirFindings() {
        val x12 = load(Example.ECG_12)
        val a12 = OfflineAnalysis.ecg(x12.streams.first { it.info.type == "ECG" })
        assertTrue(a12.twelveLead)
        val kinds = a12.findings.map { it.kind }.toSet()
        listOf(FindingKind.WIDE_BEATS, FindingKind.PREMATURE_BEATS, FindingKind.IRREGULAR_RHYTHM, FindingKind.FAST_RATE, FindingKind.PAUSE)
            .forEach { assertTrue("$it in $kinds", it in kinds) }

        val x1 = load(Example.ECG_1)
        val a1 = OfflineAnalysis.ecg(x1.streams.first { it.info.type == "ECG" })
        assertEquals("LA − RA", a1.leadLabel)
        assertTrue(a1.findings.any { it.kind == FindingKind.PREMATURE_BEATS })
        assertTrue(a1.measurements.isNotEmpty())
    }
}
