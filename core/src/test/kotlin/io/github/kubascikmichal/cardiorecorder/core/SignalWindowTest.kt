package io.github.kubascikmichal.cardiorecorder.core

import io.github.kubascikmichal.cardiorecorder.core.application.SignalWindow
import io.github.kubascikmichal.cardiorecorder.core.domain.SampleChunk
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Test

class SignalWindowTest {
    private fun chunk(vararg samples: Pair<Float, Float>) = SampleChunk(
        sourceId = "x",
        channelCount = 2,
        timestamps = DoubleArray(samples.size) { it.toDouble() },
        data = samples.flatMap { listOf(it.first, it.second) }.toFloatArray(),
    )

    @Test
    fun keepsOrderBeforeWrap() {
        val w = SignalWindow(channelCount = 2, capacity = 4)
        w.append(chunk(1f to 10f, 2f to 20f))
        assertEquals(2, w.size)
        assertArrayEquals(floatArrayOf(1f, 2f), w.channel(0), 0f)
        assertArrayEquals(floatArrayOf(10f, 20f), w.channel(1), 0f)
    }

    @Test
    fun keepsOnlyNewestAfterWrap() {
        val w = SignalWindow(channelCount = 2, capacity = 3)
        w.append(chunk(1f to 10f, 2f to 20f))
        w.append(chunk(3f to 30f, 4f to 40f, 5f to 50f))
        assertEquals(3, w.size)
        assertEquals(5L, w.totalAppended)
        assertArrayEquals(floatArrayOf(3f, 4f, 5f), w.channel(0), 0f)
        assertArrayEquals(floatArrayOf(30f, 40f, 50f), w.channel(1), 0f)
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsWrongChannelCount() {
        SignalWindow(channelCount = 3, capacity = 4).append(chunk(1f to 2f))
    }

    @Test(expected = IllegalArgumentException::class)
    fun chunkRejectsInconsistentShape() {
        SampleChunk("x", 2, doubleArrayOf(0.0, 1.0), floatArrayOf(1f, 2f, 3f))
    }
}
