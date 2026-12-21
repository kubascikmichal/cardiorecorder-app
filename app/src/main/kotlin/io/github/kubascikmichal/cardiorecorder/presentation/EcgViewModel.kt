package io.github.kubascikmichal.cardiorecorder.presentation

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import io.github.kubascikmichal.cardiorecorder.core.application.StreamSource
import io.github.kubascikmichal.cardiorecorder.core.domain.DiscoveredStream
import io.github.kubascikmichal.cardiorecorder.core.ecg.Beat
import io.github.kubascikmichal.cardiorecorder.core.ecg.BeatClass
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgLead
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgLimits
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgMeasurements
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgProcessor
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgQuality
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgSetup
import io.github.kubascikmichal.cardiorecorder.core.ecg.Finding
import io.github.kubascikmichal.cardiorecorder.core.ecg.HrvSummary
import io.github.kubascikmichal.cardiorecorder.core.ecg.Lead
import io.github.kubascikmichal.cardiorecorder.core.ecg.RhythmIrregularity
import io.github.kubascikmichal.cardiorecorder.core.ecg.TwelveLeadSetup
import io.github.kubascikmichal.cardiorecorder.infrastructure.EcgSetupStore
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/** Seconds of ECG kept for the live traces (rhythm strip). */
const val ECG_TRACE_SECONDS = 10.0

/** HRV window of the "last minute" numbers. */
const val ECG_RECENT_SECONDS = 60.0

/**
 * Live ECG from a headset: one lead or 12 leads, heart rate, beats, HRV,
 * median-beat measurements and findings to review. Informative only: no diagnosis, no alarms.
 */
class EcgViewModel(
    private val source: StreamSource,
    private val setups: EcgSetupStore,
    /** Event marker in a running recording (no-op otherwise). */
    private val marker: (String) -> Unit = {},
) : ViewModel() {
    data class UiState(
        val running: Boolean = false,
        val stream: DiscoveredStream? = null,
        val setup: EcgSetup? = null,
        val leadNames: List<String> = emptyList(),
        val standardLeads: List<Lead>? = null,
        val quality: EcgQuality = EcgQuality.STARTING,
        val leadQuality: List<EcgQuality> = emptyList(),
        val heartRate: Double? = null,
        val beats: List<Beat> = emptyList(),
        val classCounts: Map<BeatClass, Int> = emptyMap(),
        val hrvRecent: HrvSummary? = null,
        val hrvAll: HrvSummary? = null,
        val irregularity: RhythmIrregularity? = null,
        val measurements: EcgMeasurements? = null,
        val activeFindings: List<Finding> = emptyList(),
        val findings: List<Finding> = emptyList(),
        val limits: EcgLimits = EcgLimits(),
        val startTime: Double = 0.0,
        val revision: Long = 0,
        val error: String? = null,
    ) {
        val twelveLead: Boolean get() = setup is TwelveLeadSetup
        val detectionLead: Int get() = setup?.detectionLead ?: 0
    }

    private val _state = MutableStateFlow(UiState())
    val state: StateFlow<UiState> = _state.asStateFlow()

    /** Filtered leads for the live plots; read them together with [UiState.revision]. */
    var traces: List<TimedTrace> = emptyList()
        private set

    private var job: Job? = null

    /**
     * Saved setup of [stream] in the requested mode ([twelveLead]; null = whatever was saved), or
     * the default: first two channels as one bipolar lead, or channels in the order LA, LL, V1…V6.
     */
    fun setupFor(stream: DiscoveredStream, twelveLead: Boolean? = null): EcgSetup {
        val labels = stream.channelLabels
        val saved = setups.load(stream.sourceId, labels)
        val wantTwelve = twelveLead ?: (saved is TwelveLeadSetup)
        return when {
            wantTwelve && saved is TwelveLeadSetup -> saved
            !wantTwelve && saved is EcgLead -> saved
            wantTwelve -> TwelveLeadSetup.default(labels) ?: EcgLead.default(stream.channelCount)
            else -> EcgLead.default(stream.channelCount)
        }
    }

    fun start(stream: DiscoveredStream, setup: EcgSetup) {
        stop()
        val labels = stream.channelLabels
        setups.save(stream.sourceId, setup, labels)
        val processor = EcgProcessor(stream.channelCount, stream.nominalSrate, setup, channels = labels)
        traces = List(setup.leadCount) { TimedTrace((stream.nominalSrate * ECG_TRACE_SECONDS).toInt() + 1) }
        _state.value = UiState(
            running = true, stream = stream, setup = setup,
            leadNames = processor.leadNames, standardLeads = setup.standardLeads, limits = processor.limits,
        )
        val what = when (setup) {
            is EcgLead -> "lead=${setup.label(labels)}"
            is TwelveLeadSetup -> "12-lead " + setup.labels(labels).entries.joinToString(",") { "${it.key}=${it.value}" }
        }
        marker("ecg_start ${stream.sourceId} $what")
        job = viewModelScope.launch {
            var start = Double.NaN
            var slowAt = Double.NEGATIVE_INFINITY
            runCatching {
                source.open(stream).flowOn(Dispatchers.Default).collect { chunk ->
                    if (start.isNaN()) start = chunk.timestamps.firstOrNull() ?: Double.NaN
                    val update = processor.process(chunk)
                    update.leads.forEachIndexed { l, x -> traces[l].append(update.times, x) }
                    val now = update.times.lastOrNull() ?: 0.0
                    // Lists and summaries: when beats arrive, at most once a second otherwise.
                    val slow = update.beats.isNotEmpty() || now - slowAt >= 1.0
                    if (slow) slowAt = now
                    _state.update {
                        if (!slow) it.copy(revision = traces[0].revision) else it.copy(
                            quality = processor.quality,
                            leadQuality = processor.leadQuality,
                            heartRate = processor.heartRate,
                            beats = processor.beats.takeLast(MAX_BEATS),
                            classCounts = processor.classCounts(),
                            hrvRecent = processor.hrv(ECG_RECENT_SECONDS),
                            hrvAll = processor.hrv(),
                            irregularity = processor.irregularity,
                            measurements = processor.measurements,
                            activeFindings = processor.findings.active,
                            findings = processor.findings.all,
                            startTime = start,
                            revision = traces[0].revision,
                        )
                    }
                }
            }.onFailure { e -> if (e !is CancellationException) _state.update { it.copy(error = e.message ?: e.javaClass.simpleName) } }
        }
    }

    fun stop() {
        if (_state.value.running) marker("ecg_stop")
        job?.cancel()
        job = null
        _state.update { it.copy(running = false) }
    }

    private companion object {
        /** Beats kept for the tachogram and Poincaré plot (≈ 1 h at 80 bpm). */
        const val MAX_BEATS = 5000
    }
}
