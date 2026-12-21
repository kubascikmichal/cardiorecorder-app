package io.github.kubascikmichal.cardiorecorder.presentation

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import io.github.kubascikmichal.cardiorecorder.core.application.Availability
import io.github.kubascikmichal.cardiorecorder.core.application.DeviceControl
import io.github.kubascikmichal.cardiorecorder.core.application.SignalWindow
import io.github.kubascikmichal.cardiorecorder.core.application.StreamSource
import io.github.kubascikmichal.cardiorecorder.core.domain.DiscoveredStream
import io.github.kubascikmichal.cardiorecorder.core.quality.ImpedanceReading
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.joinAll
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

const val DISCOVERY_TIMEOUT_MS = 4_000L // BLE headsets advertise about once a second
const val PREVIEW_SECONDS = 5.0

data class SourceStatus(val id: String, val availability: Availability)

/** A stream plus the source that found it (and can open it). */
data class FoundStream(val sourceId: String, val stream: DiscoveredStream)

data class Preview(val stream: DiscoveredStream, val window: SignalWindow)

data class MainUiState(
    val sources: List<SourceStatus> = emptyList(),
    val streams: List<FoundStream> = emptyList(),
    val searching: Boolean = false,
    val preview: Preview? = null,
    /** Bumped on every new chunk so the plot redraws; the window itself is mutable. */
    val previewRevision: Long = 0,
    /** Why the live signal stopped (connection lost, device refused, …); null while fine. */
    val previewError: String? = null,
    val impedance: ImpedanceUi? = null,
    /** Headset being switched to another sample rate (sourceId). */
    val rateChanging: String? = null,
    /** Last device-setting error (e.g. rate refused), shown under the stream list. */
    val deviceError: String? = null,
)

/** Impedance check in progress for one headset. */
data class ImpedanceUi(val stream: DiscoveredStream, val reading: ImpedanceReading? = null, val error: String? = null)

class MainViewModel(
    private val sources: List<StreamSource>,
    private val control: DeviceControl?,
) : ViewModel() {
    private val _state = MutableStateFlow(MainUiState())
    val state: StateFlow<MainUiState> = _state.asStateFlow()

    private var searchJob: Job? = null
    private var previewJob: Job? = null
    private var impedanceJob: Job? = null

    /**
     * Cancelled headset jobs whose clean-up may still run (impedance off, disconnect). A new job
     * waits for them, or it would talk to the headset while it is being reset or released.
     */
    private var releasing: List<Job> = emptyList()

    val canMeasureImpedance: Boolean get() = control != null

    init {
        search()
    }

    /** Re-check sources (e.g. after a permission was granted) and discover streams again. */
    fun search() {
        if (searchJob?.isActive == true) return
        searchJob = viewModelScope.launch {
            val statuses = sources.map { SourceStatus(it.id, it.availability()) }
            _state.update { it.copy(sources = statuses, searching = true) }
            val found = sources
                .filter { it.availability() == Availability.Ready }
                .map { s ->
                    async(Dispatchers.Default) {
                        s.discover(DISCOVERY_TIMEOUT_MS).map { FoundStream(s.id, it) }
                    }
                }
                .awaitAll()
                .flatten()
            // Keep the live preview if its stream is still there.
            val keep = _state.value.preview?.takeIf { p -> found.any { it.stream == p.stream } }
            if (keep == null) stopPreview()
            _state.update { it.copy(streams = found, searching = false, preview = keep) }
        }
    }

    fun select(found: FoundStream) {
        val source = sources.firstOrNull { it.id == found.sourceId } ?: return
        val stream = found.stream
        stopPreview()
        val capacity = (stream.nominalSrate * PREVIEW_SECONDS).toInt().coerceAtLeast(1)
        val window = SignalWindow(stream.channelCount, capacity)
        _state.update { it.copy(preview = Preview(stream, window), previewRevision = 0, previewError = null) }
        val before = releasing
        previewJob = viewModelScope.launch {
            before.joinAll()
            // Generated off the main thread, appended on it: SignalWindow is single-threaded.
            source.open(stream)
                .flowOn(Dispatchers.Default)
                .catch { e -> _state.update { it.copy(previewError = e.message ?: e.javaClass.simpleName) } }
                .collect { chunk ->
                    window.append(chunk)
                    _state.update { it.copy(previewRevision = window.totalAppended) }
                }
        }
    }

    /** Electrode impedance of one headset; stops the live view of it first (one stream per headset). */
    fun startImpedance(stream: DiscoveredStream) {
        val ctrl = control ?: return
        stopImpedance()
        if (_state.value.preview?.stream == stream) {
            stopPreview()
            _state.update { it.copy(preview = null) }
        }
        _state.update { it.copy(impedance = ImpedanceUi(stream)) }
        val before = releasing
        impedanceJob = viewModelScope.launch {
            before.joinAll()
            ctrl.impedance(stream)
                .flowOn(Dispatchers.Default)
                .catch { e -> _state.update { st -> st.copy(impedance = st.impedance?.copy(error = e.message ?: e.javaClass.simpleName)) } }
                .collect { reading -> _state.update { st -> st.copy(impedance = st.impedance?.copy(reading = reading)) } }
        }
    }

    fun stopImpedance() {
        impedanceJob?.let(::release)
        impedanceJob = null
        _state.update { it.copy(impedance = null) }
    }

    /**
     * Switches a headset to [hz]. Its live view and impedance check stop first (the device can't be
     * reconfigured while streaming); the live view comes back at the new rate.
     */
    fun setSampleRate(found: FoundStream, hz: Int) {
        val ctrl = control ?: return
        val stream = found.stream
        if (hz == stream.nominalSrate.toInt() || _state.value.rateChanging != null) return
        val wasPreview = _state.value.preview?.stream == stream
        if (_state.value.impedance?.stream == stream) stopImpedance()
        if (wasPreview) { stopPreview(); _state.update { it.copy(preview = null) } }
        _state.update { it.copy(rateChanging = stream.sourceId, deviceError = null) }
        val before = releasing
        val job = viewModelScope.launch {
            before.joinAll()
            runCatching { ctrl.setSampleRate(stream, hz) }
                .onSuccess { updated ->
                    _state.update { st ->
                        st.copy(rateChanging = null, streams = st.streams.map { if (it.stream.sourceId == stream.sourceId) it.copy(stream = updated) else it })
                    }
                    if (wasPreview) select(found.copy(stream = updated))
                }
                .onFailure { e -> _state.update { it.copy(rateChanging = null, deviceError = "${stream.name}: ${e.message ?: e.javaClass.simpleName}") } }
        }
        // Later jobs on this headset wait until the new rate is written.
        releasing = releasing.filter { it.isActive } + job
    }

    /** Release the headsets before another screen uses them. */
    fun stopAll() {
        stopImpedance()
        stopPreview()
        _state.update { it.copy(preview = null) }
    }

    private fun stopPreview() {
        previewJob?.let(::release)
        previewJob = null
    }

    private fun release(job: Job) {
        job.cancel()
        releasing = releasing.filter { it.isActive } + job
    }
}
