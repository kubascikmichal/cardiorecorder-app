package io.github.kubascikmichal.cardiorecorder.presentation

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilterChip
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import io.github.kubascikmichal.cardiorecorder.R
import io.github.kubascikmichal.cardiorecorder.core.domain.DiscoveredStream
import io.github.kubascikmichal.cardiorecorder.core.ecg.Beat
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgLead
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgSetup
import io.github.kubascikmichal.cardiorecorder.core.ecg.Electrode
import io.github.kubascikmichal.cardiorecorder.core.ecg.TwelveLeadSetup
import io.github.kubascikmichal.cardiorecorder.core.ecg.Hrv
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgQuality
import io.github.kubascikmichal.cardiorecorder.core.ecg.HrvSummary

private enum class EcgView { LEADS, MEASUREMENTS, RHYTHM, FINDINGS }

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun EcgTab(
    state: EcgViewModel.UiState,
    traces: List<TimedTrace>,
    ecgDevices: List<DiscoveredStream>,
    setupFor: (DiscoveredStream, Boolean?) -> EcgSetup,
    onStart: (DiscoveredStream, EcgSetup) -> Unit,
    onStop: () -> Unit,
    modifier: Modifier,
) {
    var device by remember(ecgDevices) { mutableStateOf(state.stream?.takeIf { it in ecgDevices } ?: ecgDevices.firstOrNull()) }
    var setup by remember(device) { mutableStateOf(device?.let { setupFor(it, null) }) }
    var view by rememberSaveable { mutableStateOf(EcgView.LEADS) }
    var guide by remember { mutableStateOf(false) }
    if (guide) EcgPlacementDialog(twelveLead = setup is TwelveLeadSetup, onDismiss = { guide = false })
    val compact = LocalCompact.current
    // Phones: the whole tab scrolls, with the views one under the other.
    Column(if (compact) modifier.verticalScroll(rememberScrollState()) else modifier, verticalArrangement = Arrangement.spacedBy(if (compact) 8.dp else 12.dp)) {
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                ControlRow {
                    Text(stringResource(R.string.ecg_device))
                    Picker(ecgDevices, device, { it.name }, enabled = !state.running) { device = it }
                    val d = device
                    if (d != null) {
                        SingleChoiceSegmentedButtonRow {
                            listOf(false to R.string.ecg_mode_single, true to R.string.ecg_mode_12).forEachIndexed { i, (twelve, label) ->
                                SegmentedButton(
                                    selected = (setup is TwelveLeadSetup) == twelve,
                                    onClick = { setup = setupFor(d, twelve) },
                                    shape = SegmentedButtonDefaults.itemShape(i, 2),
                                    enabled = !state.running && (!twelve || d.channelCount >= 2),
                                    modifier = Modifier.testTag(if (twelve) "ecgMode12" else "ecgMode1"),
                                ) { Text(stringResource(label)) }
                            }
                        }
                    }
                    TextButton(onClick = { guide = true }, modifier = Modifier.testTag("ecgGuide")) {
                        Text("ⓘ  " + stringResource(R.string.guide_open))
                    }
                    if (!compact) Spacer(Modifier.weight(1f))
                    if (!state.running) {
                        Button(
                            onClick = { val dd = device; val st = setup; if (dd != null && st != null) onStart(dd, st) },
                            enabled = device != null && setup != null,
                            modifier = Modifier.testTag("ecgStart"),
                        ) { Text(stringResource(R.string.mon_start)) }
                    } else {
                        OutlinedButton(onClick = onStop) { Text(stringResource(R.string.mon_stop)) }
                    }
                }
                val labels = device?.channelLabels.orEmpty()
                // While measuring only the device row: more room for the traces.
                if (!state.running) when (val st = setup) {
                    is EcgLead -> {
                        ControlRow {
                            Text(stringResource(R.string.ecg_lead_plus))
                            Picker(labels.indices.toList(), st.plus, { labels[it] }, enabled = !state.running) {
                                setup = EcgLead(it, st.minus.takeIf { m -> m != it })
                            }
                            Text(stringResource(R.string.ecg_lead_minus))
                            Picker(listOf<Int?>(null) + labels.indices.filter { it != st.plus }, st.minus,
                                { it?.let(labels::get) ?: stringResource(R.string.ecg_lead_reference) }, enabled = !state.running) {
                                setup = st.copy(minus = it)
                            }
                        }
                        Text(stringResource(R.string.ecg_placement_hint), style = MaterialTheme.typography.bodySmall)
                    }
                    is TwelveLeadSetup -> {
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Electrode.entries.forEach { e ->
                                val required = e == Electrode.LA || e == Electrode.LL
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Text(e.name + " ", fontWeight = FontWeight.SemiBold)
                                    val options: List<Int?> = (if (required) emptyList<Int?>() else listOf(null)) + labels.indices
                                    Picker(options, st.channel[e], { it?.let(labels::get) ?: stringResource(R.string.ecg_electrode_unused) }, enabled = !state.running) { ch ->
                                        // A channel can only hold one electrode: take it away from the other one.
                                        val map = st.channel.filterValues { it != ch }.toMutableMap()
                                        if (ch == null) map.remove(e) else map[e] = ch
                                        if (Electrode.LA in map && Electrode.LL in map) setup = TwelveLeadSetup(map, st.detection)
                                    }
                                }
                            }
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Text(stringResource(R.string.ecg_detection_lead) + " ")
                                Picker(st.standardLeads, st.detection, { it.label }, enabled = !state.running) { setup = st.copy(detection = it) }
                            }
                        }
                        Text(stringResource(R.string.ecg_placement_12), style = MaterialTheme.typography.bodySmall)
                    }
                    null -> {}
                }
            }
        }
        if (ecgDevices.isEmpty()) {
            Text(stringResource(R.string.ecg_no_device), modifier = Modifier.testTag("ecgNoDevice"))
            return@Column
        }
        state.error?.let { Text(stringResource(R.string.error_prefix, it), color = MaterialTheme.colorScheme.error) }
        if (state.stream == null || traces.isEmpty()) return@Column
        val chips: @Composable (Modifier) -> Unit = { m ->
        Row(m, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            listOf(
                EcgView.LEADS to stringResource(R.string.ecg_view_leads),
                EcgView.MEASUREMENTS to stringResource(R.string.ecg_view_measurements),
                EcgView.RHYTHM to stringResource(R.string.ecg_view_rhythm),
                EcgView.FINDINGS to stringResource(R.string.ecg_view_findings, state.findings.size),
            ).forEach { (v, label) ->
                FilterChip(selected = view == v, onClick = { view = v }, label = { Text(label) }, modifier = Modifier.testTag("ecgView_${v.name}"))
            }
        }
        }
        if (compact) {
            HeartRateCard(state, onFindings = { view = EcgView.FINDINGS })
            chips(Modifier.horizontalScroll(rememberScrollState()))
            EcgViewBody(view, state, traces, scroll = false, Modifier.fillMaxWidth())
        } else {
            Row(Modifier.weight(1f).fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Column(Modifier.weight(2.2f).fillMaxSize(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    chips(Modifier)
                    EcgViewBody(view, state, traces, scroll = true, Modifier.weight(1f).fillMaxWidth())
                }
                Column(
                    Modifier.weight(1f).fillMaxSize().verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    HeartRateCard(state, onFindings = null)
                    Card(Modifier.fillMaxWidth()) {
                        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(stringResource(R.string.findings_title) + " · " + stringResource(R.string.findings_active), style = MaterialTheme.typography.titleMedium)
                            FindingsList(state.activeFindings, state.startTime, state.limits)
                        }
                    }
                }
            }
        }
    }
}

/**
 * One of the views. [scroll]: the view scrolls by itself (tablets); otherwise the whole tab scrolls
 * (phones) and the view's parts sit one under the other.
 */
@Composable
private fun EcgViewBody(view: EcgView, state: EcgViewModel.UiState, traces: List<TimedTrace>, scroll: Boolean, modifier: Modifier) {
    val stacked = !scroll
    val body = if (scroll) modifier.verticalScroll(rememberScrollState()) else modifier
    when (view) {
        EcgView.LEADS -> LeadsView(state, traces, modifier)
        EcgView.MEASUREMENTS -> Column(body, verticalArrangement = Arrangement.spacedBy(12.dp)) {
            val m = state.measurements
            if (m == null) Text(stringResource(R.string.ecg_waiting_measure)) else {
                if (stacked) {
                    MeasurementTable(m, state.limits)
                    MedianBeats(m, state.standardLeads, Modifier.fillMaxWidth())
                } else {
                    Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                        Box(Modifier.weight(1f)) { MeasurementTable(m, state.limits) }
                        MedianBeats(m, state.standardLeads, Modifier.weight(if (state.twelveLead) 2f else 1f))
                    }
                }
                StTable(m, state.standardLeads, state.limits)
                Text(stringResource(R.string.ecg_measure_note, m.beatsUsed), style = MaterialTheme.typography.bodySmall)
            }
        }
        EcgView.RHYTHM -> Column(body, verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text(stringResource(R.string.ecg_tachogram), style = MaterialTheme.typography.titleSmall)
            Tachogram(state.beats, state.startTime, Modifier.fillMaxWidth().height(if (stacked) 160.dp else 200.dp))
            val hrv: @Composable () -> Unit = {
                Text(stringResource(R.string.ecg_hrv), style = MaterialTheme.typography.titleSmall)
                HrvTable(listOf(stringResource(R.string.ecg_last_minute) to state.hrvRecent, stringResource(R.string.ecg_since_start) to state.hrvAll))
            }
            val poincare: @Composable () -> Unit = {
                Text(stringResource(R.string.ecg_poincare), style = MaterialTheme.typography.titleSmall)
                PoincarePlot(state.beats.mapNotNull { it.rr }, Modifier.fillMaxWidth().height(240.dp))
            }
            if (stacked) {
                Column { hrv() }
                Column { poincare() }
            } else {
                Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    Column(Modifier.weight(1f)) { hrv() }
                    Column(Modifier.weight(1f)) { poincare() }
                }
            }
            IrregularityText(state.irregularity)
        }
        EcgView.FINDINGS -> Column(body, verticalArrangement = Arrangement.spacedBy(12.dp)) {
            if (stacked) {
                // Phones have no side column: the ongoing findings and beat counts come first here.
                Text(stringResource(R.string.findings_title) + " · " + stringResource(R.string.findings_active), style = MaterialTheme.typography.titleSmall)
                FindingsList(state.activeFindings, state.startTime, state.limits, showNote = false)
                BeatCounts(state.classCounts)
                HorizontalDivider()
            }
            FindingsList(state.findings.reversed(), state.startTime, state.limits)
        }
    }
}

/** Heart rate and signal quality; on phones ([onFindings] set) also a link to the ongoing findings. */
@Composable
private fun HeartRateCard(state: EcgViewModel.UiState, onFindings: (() -> Unit)?) {
    val compact = onFindings != null
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp)) {
            if (!compact) Text(stringResource(R.string.ecg_heart_rate), style = MaterialTheme.typography.titleMedium)
            Row(verticalAlignment = Alignment.Bottom) {
                Text(
                    state.heartRate?.let { "%.0f".format(it) } ?: "–",
                    style = if (compact) MaterialTheme.typography.displaySmall else MaterialTheme.typography.displayMedium,
                    fontWeight = FontWeight.Bold,
                    modifier = Modifier.testTag("ecgHr"),
                )
                Spacer(Modifier.width(8.dp))
                Text(stringResource(R.string.ecg_bpm), modifier = Modifier.padding(bottom = 8.dp))
                if (compact) {
                    Spacer(Modifier.width(16.dp))
                    Row(Modifier.padding(bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                        LevelDot(state.quality.color())
                        Spacer(Modifier.width(8.dp))
                        Text(stringResource(state.quality.label()))
                    }
                }
            }
            if (!compact) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    LevelDot(state.quality.color())
                    Spacer(Modifier.width(8.dp))
                    Text(stringResource(state.quality.label()))
                }
                Spacer(Modifier.height(8.dp))
                BeatCounts(state.classCounts)
            } else if (state.activeFindings.isNotEmpty()) {
                TextButton(onClick = onFindings, modifier = Modifier.testTag("ecgActiveFindings")) {
                    Text("⚠ " + stringResource(R.string.findings_title) + " · " + stringResource(R.string.findings_active) + ": " + state.activeFindings.size)
                }
            }
        }
    }
}

/** Live traces: one lead large, or the 12-lead grid (2.5 s per lead) with a 10 s rhythm strip. */
@Composable
private fun LeadsView(state: EcgViewModel.UiState, traces: List<TimedTrace>, modifier: Modifier) {
    val beats = state.beats.takeLast(40).map { it.time }
    // Phones: fixed heights, as the tab scrolls.
    val compact = LocalCompact.current
    if (!state.twelveLead) {
        Column(modifier, verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Card((if (compact) Modifier.height(260.dp) else Modifier.weight(1.2f)).fillMaxWidth()) {
                Column(Modifier.padding(12.dp)) {
                    Text(stringResource(R.string.ecg_trace, state.leadNames.firstOrNull().orEmpty()), style = MaterialTheme.typography.titleMedium)
                    TracePlot(traces[0], state.revision, 8.0, Modifier.fillMaxSize().testTag("ecgTrace"), markers = beats)
                }
            }
            Card((if (compact) Modifier.height(200.dp) else Modifier.weight(1f)).fillMaxWidth()) {
                Column(Modifier.padding(12.dp)) {
                    Text(stringResource(R.string.ecg_tachogram), style = MaterialTheme.typography.titleMedium)
                    Tachogram(state.beats, state.startTime, Modifier.fillMaxSize())
                }
            }
        }
        return
    }
    var range by rememberSaveable { mutableFloatStateOf(1000f) }
    val std = state.standardLeads.orEmpty()
    Column(modifier, verticalArrangement = Arrangement.spacedBy(4.dp)) {
        val cell = if (compact) Modifier.height(96.dp) else Modifier.weight(1f)
        Row(
            if (compact) Modifier.horizontalScroll(rememberScrollState()) else Modifier,
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Text(stringResource(R.string.ecg_scale))
            listOf(500f, 1000f, 2000f, 4000f).forEach { r ->
                FilterChip(selected = range == r, onClick = { range = r }, label = { Text("±%s mV".format(if (r < 1000) "%.1f".format(r / 1000) else "%.0f".format(r / 1000))) })
            }
            if (!compact) Text(stringResource(R.string.ecg_grid_note), style = MaterialTheme.typography.bodySmall)
        }
        if (compact) Text(stringResource(R.string.ecg_grid_note), style = MaterialTheme.typography.bodySmall)
        (if (compact) TWELVE_LEAD_GRID_NARROW else TWELVE_LEAD_GRID).forEach { row ->
            Row(cell.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                row.forEach { lead ->
                    val i = std.indexOf(lead)
                    Box(Modifier.weight(1f).fillMaxSize()) {
                        if (i >= 0) {
                            TracePlot(traces[i], state.revision, 2.5, Modifier.fillMaxSize().testTag("ecgLead_${lead.label}"), rangeUv = range, paperGrid = true)
                        }
                        val q = state.leadQuality.getOrNull(i)
                        val bad = q == EcgQuality.FLAT || q == EcgQuality.NOISY
                        Text(lead.label, fontWeight = FontWeight.Bold, color = if (bad || i < 0) Amber else Color.Unspecified, modifier = Modifier.padding(4.dp))
                    }
                }
            }
        }
        Box((if (compact) Modifier.height(120.dp) else Modifier.weight(1f)).fillMaxWidth()) {
            TracePlot(traces[state.detectionLead], state.revision, ECG_TRACE_SECONDS, Modifier.fillMaxSize().testTag("ecgTrace"), markers = beats, rangeUv = range, paperGrid = true)
            Text(stringResource(R.string.ecg_rhythm_strip, state.leadNames.getOrNull(state.detectionLead).orEmpty()), fontWeight = FontWeight.Bold, modifier = Modifier.padding(4.dp))
        }
    }
}

/** HRV numbers in columns, one per window (e.g. last minute, since start). */
@Composable
fun HrvTable(columns: List<Pair<String, HrvSummary?>>) {
    fun f(v: Double?, digits: Int = 0) = if (v == null || v.isNaN()) "–" else "%.${digits}f".format(v)
    val rows = listOf<Pair<Int, (HrvSummary) -> String>>(
        R.string.hrv_mean_hr to { s -> f(s.meanHr) },
        R.string.hrv_sdnn to { s -> f(s.sdnn) },
        R.string.hrv_rmssd to { s -> f(s.rmssd) },
        R.string.hrv_pnn50 to { s -> f(s.pnn50, 1) },
        R.string.hrv_sd1 to { s -> f(s.sd1) },
        R.string.hrv_sd2 to { s -> f(s.sd2) },
        R.string.hrv_intervals to { s -> "${s.nnCount}/${s.intervals}" },
    )
    Column(Modifier.testTag("hrvTable")) {
        Row(Modifier.padding(vertical = 4.dp)) {
            Spacer(Modifier.weight(1.4f))
            columns.forEach { (title, _) -> Text(title, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f)) }
        }
        HorizontalDivider()
        rows.forEach { (label, value) ->
            Row(Modifier.padding(vertical = 3.dp)) {
                Text(stringResource(label), modifier = Modifier.weight(1.4f))
                columns.forEach { (_, s) -> Text(s?.let(value) ?: "–", modifier = Modifier.weight(1f)) }
            }
        }
        Text(stringResource(R.string.hrv_note), style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 6.dp))
    }
}

/** Normal RR intervals (ms) against time since [startTime]; artefacts leave a gap. */
@Composable
fun Tachogram(beats: List<Beat>, startTime: Double, modifier: Modifier) {
    val withRr = beats.filter { it.rr != null }
    if (withRr.size < 2) {
        Box(modifier, contentAlignment = Alignment.Center) { Text(stringResource(R.string.mon_waiting)) }
        return
    }
    val ok = Hrv.normal(withRr.map { it.rr!! })
    XYPlot(
        DoubleArray(withRr.size) { withRr[it].time - startTime },
        DoubleArray(withRr.size) { if (ok[it]) withRr[it].rr!! * 1000 else Double.NaN },
        modifier, yUnit = " ms",
    )
}

/** RRₙ against RRₙ₊₁ (ms) for neighbouring normal intervals, with the identity line. */
@Composable
fun PoincarePlot(rr: List<Double>, modifier: Modifier) {
    val ok = Hrv.normal(rr)
    val pairs = (0 until rr.size - 1).filter { ok[it] && ok[it + 1] }
    if (pairs.size < 2) {
        Box(modifier, contentAlignment = Alignment.Center) { Text(stringResource(R.string.mon_waiting)) }
        return
    }
    val xs = DoubleArray(pairs.size) { rr[pairs[it]] * 1000 }
    val ys = DoubleArray(pairs.size) { rr[pairs[it] + 1] * 1000 }
    val lo = minOf(xs.min(), ys.min()) - 20; val hi = maxOf(xs.max(), ys.max()) + 20
    XYPlot(xs, ys, modifier, dots = true, xRange = lo..hi, yRange = lo..hi, yUnit = " ms", diagonal = true)
}

@Composable
private fun <T> Picker(items: List<T>, current: T?, label: @Composable (T) -> String, enabled: Boolean, onPick: (T) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        OutlinedButton(onClick = { open = true }, enabled = enabled && items.isNotEmpty()) {
            Text(current?.let { label(it) } ?: "–")
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            items.forEach { item -> DropdownMenuItem(text = { Text(label(item)) }, onClick = { open = false; onPick(item) }) }
        }
    }
}

fun EcgQuality.color() = when (this) {
    EcgQuality.OK -> Green
    EcgQuality.STARTING -> Grey
    EcgQuality.NO_BEATS, EcgQuality.NOISY -> Amber
    EcgQuality.FLAT -> Red
}

fun EcgQuality.label() = when (this) {
    EcgQuality.STARTING -> R.string.ecg_q_starting
    EcgQuality.OK -> R.string.ecg_q_ok
    EcgQuality.FLAT -> R.string.ecg_q_flat
    EcgQuality.NOISY -> R.string.ecg_q_noisy
    EcgQuality.NO_BEATS -> R.string.ecg_q_no_beats
}
