package io.github.kubascikmichal.cardiorecorder.infrastructure

import android.content.Context
import com.neurotec.brainaccess.core.BrainAccessClient
import com.neurotec.brainaccess.core.DeviceSession
import com.neurotec.brainaccess.core.DeviceState
import com.neurotec.brainaccess.core.DiscoveredDevice
import com.neurotec.brainaccess.core.EegChunk
import com.neurotec.brainaccess.core.SharedPreferencesConfigStore
import com.neurotec.brainaccess.protocol.DeviceConfig
import com.neurotec.brainaccess.protocol.ImpedanceMode
import com.neurotec.brainaccess.transport.NordicTransport
import io.github.kubascikmichal.cardiorecorder.core.application.Availability
import io.github.kubascikmichal.cardiorecorder.core.application.Availability.Reason
import io.github.kubascikmichal.cardiorecorder.core.application.DeviceControl
import io.github.kubascikmichal.cardiorecorder.core.application.StreamSource
import io.github.kubascikmichal.cardiorecorder.core.domain.DiscoveredStream
import io.github.kubascikmichal.cardiorecorder.core.domain.SampleChunk
import io.github.kubascikmichal.cardiorecorder.core.quality.ImpedanceReading
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import java.util.concurrent.ConcurrentHashMap

/**
 * ECG from BrainAccess devices through BrainAccessKit.
 *
 * One stream per headset. `sourceId` is the advertised BLE name ("BA MAXI 1234").
 * The headset's configuration (rate, active channels, labels) is kept per headset by the SDK's
 * config store and re-applied on connect.
 */
class BrainAccessSdkSource(private val context: Context) : StreamSource, DeviceControl {
    override val id = "brainaccess"

    private val store by lazy { SharedPreferencesConfigStore(context.applicationContext) }
    private val client by lazy { BrainAccessClient(NordicTransport(context.applicationContext), store) }

    /** Last scan results by BLE name, so a stream can be opened without scanning again. */
    private val seen = ConcurrentHashMap<String, DiscoveredDevice>()

    /** Users per headset: the session is closed when the last one is done. */
    private val users = HashMap<String, Int>()
    private val sessionLock = Mutex()

    override fun availability(): Availability = when {
        !Bluetooth.hasPermissions(context) -> Availability.Unavailable(Reason.BLUETOOTH_PERMISSION)
        !Bluetooth.isEnabled(context) -> Availability.Unavailable(Reason.BLUETOOTH_OFF)
        else -> Availability.Ready
    }

    override suspend fun discover(timeoutMs: Long): List<DiscoveredStream> {
        // A connected headset may stop advertising: list open sessions first.
        val connected = client.sessions.value.values.filter { it.isLive() }.associateBy { it.name }
        val found = LinkedHashMap<String, DiscoveredDevice>()
        runCatching {
            withTimeoutOrNull(timeoutMs) {
                client.scan().collect { found.putIfAbsent(it.name, it) }
            }
        } // scan errors (Bluetooth switched off meanwhile, …) just mean "nothing found"
        seen.putAll(found)
        return (connected.keys + found.keys).sorted().map { name ->
            val session = connected[name]
            val config = session?.currentConfig()
                ?: found.getValue(name).let { store.load(it.id) ?: it.model.defaultConfig() }
            toStream(name, config, session)
        }
    }

    override fun open(stream: DiscoveredStream): Flow<SampleChunk> = flow {
        withSession(stream.sourceId) { session ->
            session.stream().collect { chunk ->
                check(chunk.channels.size == stream.channelCount) {
                    "${stream.sourceId}: ${chunk.channels.size} active channels, expected ${stream.channelCount}. Search again."
                }
                emit(chunk.toSampleChunk(session, stream.sourceId))
            }
        }
    }

    override fun impedance(stream: DiscoveredStream): Flow<ImpedanceReading> = flow {
        withSession(stream.sourceId) { session ->
            val normal = session.currentConfig()
            // 7.8 Hz test wave: the ADS1299 lead-off standard; the SDK drops to 250 Hz if needed.
            session.configure(normal.copy(impedanceMode = ImpedanceMode.HZ_7_8)).getOrThrow()
            try {
                session.stream().collect { chunk ->
                    // Values are kΩ, refreshed every 25 samples per active channel: show the newest row.
                    val last = chunk.sampleCount - 1
                    if (last >= 0) {
                        val n = chunk.channels.size
                        emit(ImpedanceReading(chunk.channels, List(n) { c -> chunk.samples[last * n + c].toDouble() }))
                    }
                }
            } finally {
                withContext(NonCancellable) { session.configure(normal.copy(impedanceMode = ImpedanceMode.OFF)) }
            }
        }
    }

    override suspend fun setSampleRate(stream: DiscoveredStream, hz: Int): DiscoveredStream =
        reconfigure(stream.sourceId) { c -> c.copy(srate = hz, impedanceMode = ImpedanceMode.OFF) }

    private suspend fun reconfigure(name: String, change: (DeviceConfig) -> DeviceConfig): DiscoveredStream {
        var result: DiscoveredStream? = null
        withSession(name) { session ->
            val updated = change(session.currentConfig())
            session.configure(updated).getOrThrow()
            store.save(session.id, updated)
            result = toStream(name, session.currentConfig(), session)
        }
        return result!!
    }

    private suspend fun withSession(name: String, block: suspend (DeviceSession) -> Unit) {
        val session = sessionLock.withLock {
            // A session whose link dropped stays in `sessions` (state Disconnected) until it is
            // replaced: reusing it fails with NotConnected. connect() opens a fresh one instead.
            val s = client.sessions.value.values.firstOrNull { it.name == name && it.isLive() }
                ?: client.connect(seen[name] ?: error("$name not found, search again")).getOrThrow()
            users[name] = (users[name] ?: 0) + 1
            s
        }
        try {
            block(session)
        } finally {
            withContext(NonCancellable) {
                sessionLock.withLock {
                    val left = (users[name] ?: 1) - 1
                    if (left <= 0) {
                        users.remove(name)
                        // Free the headset (and its battery) when nobody uses it. client.disconnect
                        // also forgets the session; session.disconnect() alone leaves it in `sessions`.
                        client.disconnect(session.id)
                    } else {
                        users[name] = left
                    }
                }
            }
        }
    }

    private fun DeviceSession.isLive(): Boolean =
        when (state.value) {
            is DeviceState.Disconnected, is DeviceState.Error -> false
            else -> true
        }

    /**
     * Rates per board come from the connected session's hardware (HALO V3 adds 1 kHz, EXG8 1 and
     * 2 kHz); before the first connection only the rates every board has: 250 and 500 Hz.
     */
    private fun toStream(name: String, config: DeviceConfig, session: DeviceSession? = null): DiscoveredStream {
        val labels = config.channels.filterIndexed { i, _ -> config.active[i] }
        val rates = (session?.hardware?.supportedSrates?.map { it.toInt() } ?: COMMON_RATES) + config.srate
        return DiscoveredStream(
            name = name,
            sourceId = name,
            origin = config.model.name,
            channelLabels = labels,
            unit = "uV",
            nominalSrate = config.srate.toDouble(),
            sampleRates = rates.distinct().sorted(),
        )
    }

    private companion object {
        val COMMON_RATES = listOf(250, 500)
    }
}

/**
 * Per-sample timestamps in seconds of `System.nanoTime()` (monotonic, shared by all sources).
 * Uses the headset clock fit when the SDK has one (firmware 3.8+); otherwise spaces samples
 * backwards from the packet's arrival time.
 */
private fun EegChunk.toSampleChunk(session: DeviceSession, sourceId: String): SampleChunk {
    val n = sampleCount
    val timestamps = DoubleArray(n) { i ->
        val exact = session.sampleHostTimeNs(firstSampleIndex + i)
        if (exact != null) exact / 1e9 else hostTimeNs / 1e9 - (n - 1 - i).toDouble() / srate
    }
    return SampleChunk(sourceId, channels.size, timestamps, samples.copyOf())
}
