package io.github.kubascikmichal.cardiorecorder.presentation

import android.content.Intent
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.widthIn
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.kubascikmichal.cardiorecorder.R
import io.github.kubascikmichal.cardiorecorder.core.analysis.EcgAnalysis
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgLimits
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgMeasurements
import io.github.kubascikmichal.cardiorecorder.core.ecg.Lead
import io.github.kubascikmichal.cardiorecorder.core.recording.SessionInfo
import io.github.kubascikmichal.cardiorecorder.core.simulation.ExampleRecordings
import io.github.kubascikmichal.cardiorecorder.infrastructure.RecordingsRepository
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfStream
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle

@Composable
fun RecordingsTab(state: RecordingsViewModel.UiState, vm: RecordingsViewModel, modifier: Modifier) {
    var confirmDelete by remember { mutableStateOf<SessionInfo?>(null) }
    val list: @Composable (Modifier) -> Unit = { cardModifier ->
        Card(cardModifier) {
            Column(Modifier.padding(12.dp)) {
                Text(stringResource(R.string.recs_title), style = MaterialTheme.typography.titleMedium)
                if (state.list.isEmpty()) {
                    Text(stringResource(R.string.recs_empty), modifier = Modifier.padding(top = 12.dp).testTag("recsEmpty"))
                }
                LazyColumn(verticalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.padding(top = 8.dp)) {
                    items(state.list, key = { it.id }) { r -> RecordingItem(r, r.id == state.openId, r.id == state.activeId) { vm.open(r.id) } }
                    if (state.examples.isNotEmpty()) {
                        item(key = "examplesHeader") {
                            Text(
                                stringResource(R.string.recs_examples), style = MaterialTheme.typography.titleMedium,
                                modifier = Modifier.padding(top = 16.dp, bottom = 2.dp),
                            )
                        }
                        items(state.examples, key = { it.id }) { r -> RecordingItem(r, r.id == state.openId, false) { vm.open(r.id) } }
                    }
                }
            }
        }
    }
    val detail: @Composable (Modifier) -> Unit = { cardModifier ->
        Card(cardModifier) {
            Column(Modifier.padding(12.dp).fillMaxSize()) {
                val info = (state.list + state.examples).firstOrNull { it.id == state.openId }
                when {
                    info == null -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { Text(stringResource(R.string.recs_pick)) }
                    else -> RecordingDetail(info, state, vm, onDelete = { confirmDelete = info })
                }
            }
        }
    }
    if (LocalCompact.current) {
        // Phones: the list, or the open recording on the whole screen; Back returns to the list.
        val open = state.openId != null && (state.list + state.examples).any { it.id == state.openId }
        BackHandler(enabled = open) { vm.close() }
        if (open) detail(modifier.fillMaxHeight()) else list(modifier.fillMaxHeight())
    } else {
        Row(modifier, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            list(Modifier.weight(1f).fillMaxHeight())
            detail(Modifier.weight(2.6f).fillMaxHeight())
        }
    }
    confirmDelete?.let { r ->
        AlertDialog(
            onDismissRequest = { confirmDelete = null },
            title = { Text(stringResource(R.string.recs_delete_title)) },
            text = { Text(stringResource(R.string.recs_delete_text, r.label.ifEmpty { r.id })) },
            confirmButton = { TextButton(onClick = { vm.delete(r.id); confirmDelete = null }) { Text(stringResource(R.string.recs_delete), color = Red) } },
            dismissButton = { TextButton(onClick = { confirmDelete = null }) { Text(stringResource(R.string.cancel)) } },
        )
    }
}

@Composable
private fun RecordingItem(r: SessionInfo, selected: Boolean, active: Boolean, onClick: () -> Unit) {
    Column(
        Modifier
            .fillMaxWidth()
            .background(if (selected) MaterialTheme.colorScheme.secondaryContainer else Color.Transparent, MaterialTheme.shapes.small)
            .clickable(enabled = !active, onClick = onClick)
            .padding(8.dp)
            .testTag("recItem"),
    ) {
        Text(displayLabel(r), fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
        Text(
            "${formatCreated(r.created)} · ${formatDuration(r.durationSeconds)} · ${r.streams.joinToString(" · ") { it.type }.ifEmpty { "–" }}",
            style = MaterialTheme.typography.bodySmall,
        )
        when {
            active -> Text(stringResource(R.string.recs_status_recording), color = Red, style = MaterialTheme.typography.bodySmall)
            r.status == SessionInfo.Status.INTERRUPTED -> Text(stringResource(R.string.recs_status_interrupted), color = Amber, style = MaterialTheme.typography.bodySmall)
        }
    }
}

@Composable
private fun RecordingDetail(info: SessionInfo, state: RecordingsViewModel.UiState, vm: RecordingsViewModel, onDelete: () -> Unit) {
    val context = LocalContext.current
    val shareTitle = stringResource(R.string.recs_share)
    val compact = LocalCompact.current
    // Phones: the title above, the buttons wrapped underneath.
    val header: @Composable (Modifier) -> Unit = { m ->
        Column(m) {
            Text(displayLabel(info), style = MaterialTheme.typography.titleLarge)
            Text(
                "${formatCreated(info.created)} · ${formatDuration(info.durationSeconds)} · %.1f MB · SHA-256 ${info.sha256.take(12)}…".format(info.bytes / 1e6),
                style = MaterialTheme.typography.bodySmall,
            )
            if (info.note.isNotEmpty()) Text(info.note, style = MaterialTheme.typography.bodyMedium)
        }
    }
    if (compact) header(Modifier)
    ControlRow(spacing = 0.dp) {
        if (!compact) header(Modifier.weight(1f))
        if (state.loaded != null && state.loaded.streams.isNotEmpty()) {
            val views = listOf(RecordingsViewModel.View.SIGNAL to R.string.recs_view_signal, RecordingsViewModel.View.ANALYSIS to R.string.recs_view_analysis)
            SingleChoiceSegmentedButtonRow {
                views.forEachIndexed { i, (v, label) ->
                    SegmentedButton(selected = state.view == v, onClick = { vm.setView(v) }, shape = SegmentedButtonDefaults.itemShape(i, views.size),
                        modifier = Modifier.testTag("recView_${v.name}")) { Text(stringResource(label)) }
                }
            }
            Spacer(Modifier.width(8.dp))
        }
        TextButton(onClick = { context.startActivity(vm.shareIntent(info.id, shareTitle).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }) {
            Text(shareTitle)
        }
        if (!RecordingsRepository.isExample(info.id)) TextButton(onClick = onDelete) { Text(stringResource(R.string.recs_delete), color = Red) }
        TextButton(onClick = vm::close) { Text(stringResource(R.string.close)) }
    }
    if (RecordingsRepository.isExample(info.id)) {
        Text(stringResource(R.string.recs_example_note), style = MaterialTheme.typography.bodySmall)
    }
    if (info.status == SessionInfo.Status.INTERRUPTED || state.loaded?.truncated == true) {
        Text(stringResource(R.string.recs_interrupted_note), color = Amber, style = MaterialTheme.typography.bodySmall)
    }
    state.error?.let { Text(stringResource(R.string.error_prefix, it), color = MaterialTheme.colorScheme.error) }
    val rec = state.loaded
    if (state.loading || rec == null) {
        if (state.loading) Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
        return
    }
    if (rec.streams.isEmpty()) { Text(stringResource(R.string.recs_no_data)); return }

    Row(Modifier.horizontalScroll(rememberScrollState()).padding(vertical = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        rec.streams.forEachIndexed { i, s ->
            FilterChip(selected = state.stream == i, onClick = { vm.selectStream(i) }, label = { Text("${s.info.type} · ${s.info.name}") })
        }
    }
    val stream = rec.streams[state.stream.coerceIn(rec.streams.indices)]
    when (state.view) {
        RecordingsViewModel.View.SIGNAL -> SignalView(rec, stream, state, vm)
        RecordingsViewModel.View.ANALYSIS -> AnalysisView(rec, stream, state.analyses[state.stream], vm)
    }
}

@Composable
private fun SignalView(rec: LoadedRecording, stream: XdfStream, state: RecordingsViewModel.UiState, vm: RecordingsViewModel) {
    val from = state.position
    val to = from + state.windowSeconds
    ControlRow(spacing = 6.dp) {
        listOf(5.0, 10.0, 30.0, 60.0).forEach { w ->
            FilterChip(selected = state.windowSeconds == w, onClick = { vm.setWindow(w) }, label = { Text("%.0f s".format(w)) })
        }
        OutlinedButton(onClick = { vm.step(-0.9) }) { Text("◀") }
        OutlinedButton(onClick = { vm.step(0.9) }) { Text("▶") }
        Text("%.1f – %.1f s / %.1f s".format(from, minOf(to, rec.duration), rec.duration), style = MaterialTheme.typography.bodySmall)
    }
    if (rec.duration > state.windowSeconds) {
        Slider(
            value = from.toFloat(),
            onValueChange = { vm.setPosition(it.toDouble()) },
            valueRange = 0f..(rec.duration - state.windowSeconds).toFloat(),
        )
    }
    if (rec.markers.isNotEmpty()) {
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            rec.markers.forEach { m ->
                AssistChip(onClick = { vm.goTo(m.time - rec.t0) }, label = { Text("%.1f s · %s".format(m.time - rec.t0, m.text), maxLines = 1) })
            }
        }
    }
    val idx = rec.streams.indexOf(stream)
    val beats = (state.analyses[idx] as? Analysis.Ecg)?.result?.beats?.map { it.time }.orEmpty()
    StackedSignalPlot(
        rec.display[idx], rec.filtered[idx], rec.t0, from, to, rec.markers.map { it.time to it.text }, beats,
        Modifier.fillMaxSize().padding(top = 6.dp).testTag("recSignal"),
    )
}

/** All channels of [stream] between [from] and [to] (s since [t0]), each scaled to its own range. */
@Composable
private fun StackedSignalPlot(
    stream: XdfStream, data: FloatArray, t0: Double, from: Double, to: Double,
    markers: List<Pair<Double, String>>, beats: List<Double>, modifier: Modifier,
) {
    val color = MaterialTheme.colorScheme.primary
    val labelColor = MaterialTheme.colorScheme.onSurfaceVariant
    val markerColor = MaterialTheme.colorScheme.tertiary
    val beatColor = Red.copy(alpha = 0.5f)
    val labels = stream.info.channels.map { it.label }.takeIf { it.size == stream.info.channelCount }
        ?: List(stream.info.channelCount) { "${it + 1}" }
    Canvas(modifier) {
        val ch = stream.info.channelCount
        val ts = stream.timestamps
        val a = lowerBound(ts, t0 + from)
        val b = lowerBound(ts, t0 + to)
        val left = 64f
        val w = size.width - left
        fun x(t: Double) = (left + (t - t0 - from) / (to - from) * w).toFloat()
        drawTimeGrid(from, to, labelColor.copy(alpha = 0.12f), left)
        val paint = android.graphics.Paint().apply {
            this.color = android.graphics.Color.argb(255, (labelColor.red * 255).toInt(), (labelColor.green * 255).toInt(), (labelColor.blue * 255).toInt())
            textSize = 20f; isAntiAlias = true
        }
        val markerPaint = android.graphics.Paint(paint).apply {
            this.color = android.graphics.Color.argb(255, (markerColor.red * 255).toInt(), (markerColor.green * 255).toInt(), (markerColor.blue * 255).toInt())
        }
        beats.filter { it - t0 in from..to }.forEach { drawLine(beatColor, Offset(x(it), 0f), Offset(x(it), size.height), 1.5f) }
        markers.filter { it.first - t0 in from..to }.forEach { (t, text) ->
            drawLine(markerColor, Offset(x(t), 0f), Offset(x(t), size.height), 2f)
            drawContext.canvas.nativeCanvas.drawText(text, x(t) + 4f, 18f, markerPaint)
        }
        if (b - a < 2) return@Canvas
        val rowH = size.height / ch
        val step = maxOf(1, (b - a) / (w.toInt() * 2).coerceAtLeast(1))
        for (c in 0 until ch) {
            var lo = Float.MAX_VALUE; var hi = -Float.MAX_VALUE
            var i = a
            while (i < b) { val v = data[i * ch + c]; if (v < lo) lo = v; if (v > hi) hi = v; i += step }
            val span = (hi - lo).takeIf { it > 0f } ?: 1f
            val top = c * rowH
            val path = Path()
            i = a
            path.moveTo(x(ts[i]), top + rowH * 0.9f - (data[i * ch + c] - lo) / span * rowH * 0.8f)
            while (i < b) {
                path.lineTo(x(ts[i]), top + rowH * 0.9f - (data[i * ch + c] - lo) / span * rowH * 0.8f)
                i += step
            }
            drawPath(path, color, style = Stroke(width = 1.5f))
            if (rowH >= 12f) drawContext.canvas.nativeCanvas.drawText(labels[c], 2f, top + rowH / 2 + 7f, paint)
        }
    }
}

private fun lowerBound(a: DoubleArray, v: Double): Int {
    var lo = 0; var hi = a.size
    while (lo < hi) { val m = (lo + hi) ushr 1; if (a[m] < v) lo = m + 1 else hi = m }
    return lo
}

@Composable
private fun AnalysisView(rec: LoadedRecording, stream: XdfStream, analysis: Analysis?, vm: RecordingsViewModel) {
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text(stringResource(R.string.recs_analysis_note), style = MaterialTheme.typography.bodySmall)
        when (analysis) {
            null, Analysis.Running -> Row(verticalAlignment = Alignment.CenterVertically) {
                CircularProgressIndicator(Modifier.width(24.dp).height(24.dp)); Spacer(Modifier.width(12.dp)); Text(stringResource(R.string.recs_analysing))
            }
            is Analysis.Failed -> Text(stringResource(R.string.error_prefix, analysis.message), color = MaterialTheme.colorScheme.error)
            is Analysis.Ecg -> EcgAnalysisView(analysis.result, rec.t0, vm)
        }
    }
}

@Composable
private fun EcgAnalysisView(a: EcgAnalysis, t0: Double, vm: RecordingsViewModel) {
    val limits = EcgLimits()
    val std = if (a.twelveLead) Lead.entries.filter { it.label in a.leadNames } else null
    Text(
        if (a.twelveLead) stringResource(R.string.recs_ecg_12_summary, a.beats.size, a.qualityOkPct)
        else stringResource(R.string.recs_ecg_summary, a.leadLabel.ifEmpty { "–" }, a.beats.size, a.qualityOkPct),
        modifier = Modifier.testTag("recEcgSummary"),
    )
    Text(stringResource(R.string.findings_title), style = MaterialTheme.typography.titleSmall)
    FindingsList(a.findings, t0, limits, onOpen = { vm.goTo(it - t0) })
    BeatCounts(a.classCounts)

    if (a.measurements.isNotEmpty()) {
        var pick by remember(a) { mutableIntStateOf(a.measurements.lastIndex) }
        val m = a.measurements[pick.coerceIn(a.measurements.indices)]
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(stringResource(R.string.recs_measure_at) + " " + clock(m.time - t0), style = MaterialTheme.typography.titleSmall)
            OutlinedButton(onClick = { pick = (pick - 1).coerceAtLeast(0) }) { Text("◀") }
            OutlinedButton(onClick = { pick = (pick + 1).coerceAtMost(a.measurements.lastIndex) }) { Text("▶") }
        }
        if (a.measurements.size > 1) {
            Slider(value = pick.toFloat(), onValueChange = { pick = it.toInt() }, valueRange = 0f..a.measurements.lastIndex.toFloat())
        }
        if (LocalCompact.current) {
            MeasurementTable(m, limits)
            MedianBeats(m, std, Modifier.fillMaxWidth())
        } else {
            Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                Box(Modifier.width(300.dp)) { MeasurementTable(m, limits) }
                MedianBeats(m, std, Modifier.weight(1f))
            }
        }
        StTable(m, std, limits)
        Text(stringResource(R.string.ecg_measure_note, m.beatsUsed), style = MaterialTheme.typography.bodySmall)

        Text(stringResource(R.string.recs_intervals_over_time), style = MaterialTheme.typography.titleSmall)
        val times = DoubleArray(a.measurements.size) { a.measurements[it].time - t0 }
        listOf(
            stringResource(R.string.m_pr) to { x: EcgMeasurements -> x.prMs },
            stringResource(R.string.m_qrs) to { x: EcgMeasurements -> x.qrsMs },
            stringResource(R.string.m_qtc_b) to { x: EcgMeasurements -> x.qtcBazettMs },
        ).forEach { (label, value) ->
            Text(label, style = MaterialTheme.typography.labelMedium)
            XYPlot(times, DoubleArray(times.size) { value(a.measurements[it]) ?: Double.NaN }, Modifier.fillMaxWidth().height(90.dp))
        }
    }

    Text(stringResource(R.string.ecg_hrv), style = MaterialTheme.typography.titleSmall)
    val columns = listOf(stringResource(R.string.recs_whole) to a.hrv) +
        if (a.segments.size > 1) a.segments.map { (s, h) -> "%.0f–%.0f min".format((s - a.segments.first().first) / 60, (s - a.segments.first().first) / 60 + 5) to h } else emptyList()
    HrvTable(columns.take(4))
    Text(stringResource(R.string.recs_hr_over_time), style = MaterialTheme.typography.titleSmall)
    XYPlot(DoubleArray(a.hrTimes.size) { a.hrTimes[it] - t0 }, a.hr, Modifier.fillMaxWidth().height(180.dp), yUnit = " /min")
    Text(stringResource(R.string.ecg_poincare), style = MaterialTheme.typography.titleSmall)
    PoincarePlot(a.beats.mapNotNull { it.rr }, Modifier.widthIn(max = 320.dp).fillMaxWidth().height(280.dp))
}

/** Examples get a translated name; recordings show their label (or id). */
@Composable
private fun displayLabel(r: SessionInfo): String = when (r.id) {
    ExampleRecordings.Example.ECG_12.id -> stringResource(R.string.ex_ecg12)
    ExampleRecordings.Example.ECG_1.id -> stringResource(R.string.ex_ecg1)
    else -> r.label.ifEmpty { r.id }
}

@Composable
private fun formatCreated(iso: String): String {
    val locale = LocalConfiguration.current.locales[0]
    return runCatching {
        ZonedDateTime.parse(iso).format(DateTimeFormatter.ofLocalizedDateTime(FormatStyle.MEDIUM, FormatStyle.SHORT).withLocale(locale))
    }.getOrDefault(iso)
}

private fun formatDuration(s: Double): String {
    val t = s.toLong()
    return if (t >= 3600) "%d:%02d:%02d".format(t / 3600, t / 60 % 60, t % 60) else "%d:%02d".format(t / 60, t % 60)
}
