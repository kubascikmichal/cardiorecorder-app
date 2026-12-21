package io.github.kubascikmichal.cardiorecorder.infrastructure

import io.github.kubascikmichal.cardiorecorder.core.application.Availability
import io.github.kubascikmichal.cardiorecorder.core.application.HeadsetBatteries
import io.github.kubascikmichal.cardiorecorder.core.application.StreamSource
import io.github.kubascikmichal.cardiorecorder.core.battery.BatteryReport
import io.github.kubascikmichal.cardiorecorder.core.domain.DiscoveredStream
import io.github.kubascikmichal.cardiorecorder.core.domain.SampleChunk
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgSimulator
import io.github.kubascikmichal.cardiorecorder.core.simulation.SingleLeadEcgSimulator
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.flow

/**
 * DEBUG BUILDS ONLY, for showing the screens on an emulator without Bluetooth.
 * Off unless the app is started with `adb shell am start -n …/.MainActivity --ez demo true`;
 * the release source set has a stub that returns null, so release APKs never contain it.
 */
object Demo {
    fun source(): StreamSource = DemoSource()
}

/**
 * Synthetic headsets running in real time (seconds from the first stream opened): a 2-electrode ECG ([SingleLeadEcgSimulator]) and a
 * 12-lead ECG from a MINI ([EcgSimulator.SHOWCASE] in a loop).
 */
private class DemoSource : StreamSource, HeadsetBatteries {
    override val id = "demo"
    override fun availability() = Availability.Ready

    /** Each headset starts at 85 % and drops 1 % every two minutes, so the time left shows after ten. */
    private val reports = MutableSharedFlow<BatteryReport>(extraBufferCapacity = 64)

    override fun batteryReports(): Flow<BatteryReport> = reports

    private val ecg = DiscoveredStream("DEMO ECG (synthetic)", ECG_ID, "debug demo", SingleLeadEcgSimulator.CHANNELS, "µV", 250.0)
    private val ecg12 = DiscoveredStream(
        "DEMO ECG 12-lead (MINI, synthetic)", ECG12_ID, "debug demo", EcgSimulator.CHANNELS, "µV", 250.0,
    )

    @Volatile private var epochNs = 0L
    @Volatile private var open = 0

    override suspend fun discover(timeoutMs: Long) = listOf(ecg, ecg12)

    override fun open(stream: DiscoveredStream): Flow<SampleChunk> = flow {
        synchronized(this@DemoSource) { if (open++ == 0) epochNs = System.nanoTime() }
        try {
            val fs = stream.nominalSrate
            val n = stream.channelCount
            val seed = stream.sourceId.hashCode()
            val generate: (Double, FloatArray, Int) -> Unit = when (stream.sourceId) {
                ECG12_ID -> EcgSimulator(EcgSimulator.SHOWCASE, seed, loop = true)::sample
                else -> SingleLeadEcgSimulator(seed)::sample
            }
            val connectedNs = System.nanoTime()
            var battery = 0
            var sent = 0L
            while (true) {
                delay(50)
                val due = ((System.nanoTime() - epochNs) / 1e9 * fs).toLong()
                val m = (due - sent).toInt()
                if (m <= 0) continue
                // Timestamps on System.nanoTime() like real headsets (markers use the same clock);
                // the synthetic script runs on seconds since the first stream opened.
                val ts = DoubleArray(m) { epochNs / 1e9 + (sent + it) / fs }
                val data = FloatArray(m * n)
                for (s in 0 until m) generate((sent + s) / fs, data, s * n)
                sent += m
                emit(SampleChunk(stream.sourceId, n, ts, data))
                val level = (85 - ((System.nanoTime() - connectedNs) / 120e9).toInt()).coerceAtLeast(1)
                if (level != battery) {
                    battery = level
                    reports.tryEmit(BatteryReport(stream.sourceId, level))
                }
            }
        } finally {
            reports.tryEmit(BatteryReport(stream.sourceId, null))
            synchronized(this@DemoSource) { open-- }
        }
    }

    companion object {
        const val ECG_ID = "DEMO-ECG"
        const val ECG12_ID = "DEMO-ECG12"
    }
}
