package io.github.kubascikmichal.cardiorecorder.presentation

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import io.github.kubascikmichal.cardiorecorder.core.analysis.EcgAnalysis
import io.github.kubascikmichal.cardiorecorder.core.analysis.Marker
import io.github.kubascikmichal.cardiorecorder.core.analysis.OfflineAnalysis
import io.github.kubascikmichal.cardiorecorder.core.analysis.markers
import io.github.kubascikmichal.cardiorecorder.core.analysis.startTime
import io.github.kubascikmichal.cardiorecorder.core.processing.FilterChain
import io.github.kubascikmichal.cardiorecorder.core.recording.ChannelFormat
import io.github.kubascikmichal.cardiorecorder.core.recording.Recorder
import io.github.kubascikmichal.cardiorecorder.core.recording.SessionInfo
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfStream
import io.github.kubascikmichal.cardiorecorder.infrastructure.RecordingsRepository
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.distinctUntilChangedBy
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** A recording opened in the viewer: numeric streams, their display-filtered copies, markers. */
class LoadedRecording(
    val info: SessionInfo,
    /** Clock time of the recording start; the viewer shows seconds since then. */
    val t0: Double,
    val streams: List<XdfStream>,
    /** Per stream, what the viewer shows: the 12 derived leads of a 12-lead ECG, else the stream itself. */
    val display: List<XdfStream>,
    /** Per stream, [display] data filtered for viewing (same layout as [XdfStream.data]). */
    val filtered: List<FloatArray>,
    val markers: List<Marker>,
    val truncated: Boolean,
) {
    val duration: Double = (streams.mapNotNull { it.timestamps.lastOrNull() }.maxOrNull() ?: t0) - t0
}

sealed interface Analysis {
    data object Running : Analysis
    data class Ecg(val result: EcgAnalysis) : Analysis
    data class Failed(val message: String) : Analysis
}

class RecordingsViewModel(
    private val repository: RecordingsRepository,
    recorderState: StateFlow<Recorder.State>,
    /** Bumped when the example recordings have been (re)written. */
    examplesReady: StateFlow<Int>,
) : ViewModel() {
    enum class View { SIGNAL, ANALYSIS }

    data class UiState(
        val list: List<SessionInfo> = emptyList(),
        val examples: List<SessionInfo> = emptyList(),
        val activeId: String? = null,
        val openId: String? = null,
        val loading: Boolean = false,
        val loaded: LoadedRecording? = null,
        val error: String? = null,
        val stream: Int = 0,
        val view: View = View.SIGNAL,
        val windowSeconds: Double = 10.0,
        /** Left edge of the signal window, seconds since the recording start. */
        val position: Double = 0.0,
        val analyses: Map<Int, Analysis> = emptyMap(),
    )

    private val _state = MutableStateFlow(UiState())
    val state: StateFlow<UiState> = _state.asStateFlow()
    private var loadJob: Job? = null

    init {
        viewModelScope.launch { examplesReady.collect { refresh() } }
        // Refresh the list whenever a recording starts or ends.
        viewModelScope.launch {
            recorderState.distinctUntilChangedBy { (it as? Recorder.State.Active)?.id }.collect { s ->
                _state.update { it.copy(activeId = (s as? Recorder.State.Active)?.id) }
                refresh()
            }
        }
    }

    fun refresh() {
        viewModelScope.launch {
            val (list, examples) = withContext(Dispatchers.IO) { repository.list() to repository.examples() }
            _state.update { st -> st.copy(list = list, examples = examples) }
        }
    }

    fun open(id: String) {
        if (id == _state.value.activeId) return
        loadJob?.cancel()
        _state.update { it.copy(openId = id, loading = true, loaded = null, error = null, stream = 0, position = 0.0, analyses = emptyMap(), view = View.SIGNAL) }
        loadJob = viewModelScope.launch {
            runCatching {
                withContext(Dispatchers.Default) {
                    val file = repository.load(id)
                    val info = (_state.value.list + _state.value.examples).first { it.id == id }
                    val numeric = file.streams.filter { it.info.format != ChannelFormat.STRING && it.sampleCount > 0 }
                    val display = numeric.map { OfflineAnalysis.derivedLeads(it) ?: it }
                    LoadedRecording(info, file.startTime(), numeric, display, display.map(::displayFilter), file.markers(), file.truncated)
                }
            }.onSuccess { rec -> _state.update { it.copy(loading = false, loaded = rec) } }
                .onFailure { e -> _state.update { it.copy(loading = false, error = e.message ?: e.javaClass.simpleName) } }
        }
    }

    fun close() {
        loadJob?.cancel()
        _state.update { it.copy(openId = null, loaded = null, loading = false, analyses = emptyMap()) }
    }

    fun delete(id: String) {
        if (id == _state.value.activeId || RecordingsRepository.isExample(id)) return
        if (_state.value.openId == id) close()
        viewModelScope.launch {
            withContext(Dispatchers.IO) { repository.delete(id) }
            refresh()
        }
    }

    fun shareIntent(id: String, title: String) = repository.shareIntent(id, title)

    fun selectStream(i: Int) {
        _state.update { it.copy(stream = i) }
        if (_state.value.view == View.ANALYSIS) analyze(i)
    }

    fun setView(v: View) {
        _state.update { it.copy(view = v) }
        if (v == View.ANALYSIS) analyze(_state.value.stream)
    }

    fun setWindow(seconds: Double) = _state.update { it.copy(windowSeconds = seconds, position = clampPosition(it.position, seconds)) }

    fun setPosition(seconds: Double) = _state.update { it.copy(position = clampPosition(seconds, it.windowSeconds)) }

    /** Moves the window by [fraction] of its length (e.g. ±0.9 for previous/next page). */
    fun step(fraction: Double) = _state.update { it.copy(position = clampPosition(it.position + fraction * it.windowSeconds, it.windowSeconds)) }

    /** Centres the signal window on [time] (seconds since start), e.g. a marker. */
    fun goTo(time: Double) {
        _state.update { it.copy(view = View.SIGNAL, position = clampPosition(time - it.windowSeconds / 2, it.windowSeconds)) }
    }

    private fun clampPosition(p: Double, window: Double): Double {
        val d = _state.value.loaded?.duration ?: 0.0
        return p.coerceIn(0.0, (d - window).coerceAtLeast(0.0))
    }

    /** Runs the offline analysis of stream [i] once (on a background thread). */
    fun analyze(i: Int) {
        val rec = _state.value.loaded ?: return
        val s = rec.streams.getOrNull(i) ?: return
        if (_state.value.analyses[i] != null) return
        _state.update { it.copy(analyses = it.analyses + (i to Analysis.Running)) }
        viewModelScope.launch {
            val result = withContext(Dispatchers.Default) {
                runCatching {
                    Analysis.Ecg(OfflineAnalysis.ecg(s))
                }.getOrElse { Analysis.Failed(it.message ?: it.javaClass.simpleName) }
            }
            if (_state.value.loaded === rec) _state.update { it.copy(analyses = it.analyses + (i to result)) }
        }
    }

    companion object {
        /**
         * Viewing filter, as on the live screen: 0.5–40 Hz and 50 Hz notch. Each channel's mean over the first second is subtracted first, so electrode DC offsets
         * don't ring in the filters (one sample would still carry mains hum).
         */
        fun displayFilter(s: XdfStream): FloatArray {
            val fs = s.info.nominalSrate
            val ch = s.info.channelCount
            if (fs <= 0) return s.data
            val filters = List(ch) { listOf(FilterChain.mainsNotch(fs), FilterChain.bandPass(0.5, 40.0, fs)) }
            val out = FloatArray(s.data.size)
            val n0 = minOf(s.sampleCount, fs.toInt()).coerceAtLeast(1)
            val offset = DoubleArray(ch) { c -> (0 until n0).sumOf { s.data[it * ch + c].toDouble() } / n0 }
            // Warm the filters on the first second mirrored about the first sample (odd extension,
            // as in filtfilt: value and slope continue), so they don't ring at the start.
            for (i in n0 - 1 downTo 1) for (c in 0 until ch) {
                val mirrored = 2.0 * s.data[c] - s.data[i * ch + c] - offset[c]
                filters[c].fold(mirrored) { v, f -> f.process(v) }
            }
            for (i in 0 until s.sampleCount) for (c in 0 until ch) {
                val x = s.data[i * ch + c] - offset[c]
                out[i * ch + c] = filters[c].fold(x) { v, f -> f.process(v) }.toFloat()
            }
            return out
        }
    }
}
