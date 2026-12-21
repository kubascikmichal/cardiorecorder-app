package io.github.kubascikmichal.cardiorecorder.presentation

import androidx.annotation.StringRes
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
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
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.PrimaryScrollableTabRow
import androidx.compose.material3.PrimaryTabRow
import androidx.compose.material3.LocalTextStyle
import androidx.compose.material3.Tab
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.kubascikmichal.cardiorecorder.R
import io.github.kubascikmichal.cardiorecorder.core.battery.Battery
import io.github.kubascikmichal.cardiorecorder.infrastructure.batteryText
import io.github.kubascikmichal.cardiorecorder.core.application.Availability
import io.github.kubascikmichal.cardiorecorder.core.application.Availability.Reason
import io.github.kubascikmichal.cardiorecorder.core.domain.DiscoveredStream
import io.github.kubascikmichal.cardiorecorder.core.quality.ImpedanceLimits

/** Width from which the stream list and the live signal sit side by side (Material "expanded"). */
private val TWO_PANE_MIN_WIDTH = 840.dp

data class LanguageOption(val tag: String, val label: String)

enum class Tab(@param:StringRes val label: Int) {
    DEVICES(R.string.tab_devices),
    ECG(R.string.tab_ecg),
    RECORDINGS(R.string.tab_recordings),
}

/** Frame shared by all tabs: title with settings, disclaimer, tabs, footer with licences. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AppFrame(
    runtimeInfo: String,
    licences: String,
    onOpenSettings: () -> Unit,
    recording: @Composable () -> Unit,
    tab: Tab,
    onTab: (Tab) -> Unit,
    content: @Composable (Modifier) -> Unit,
) {
    ProvideWindowSize {
        val compact = LocalCompact.current
        val narrow = LocalNarrow.current
        var showLicences by remember { mutableStateOf(false) }
        Scaffold(
            topBar = {
                TopAppBar(
                    title = { Text(stringResource(R.string.window_title), maxLines = 1, overflow = TextOverflow.Ellipsis) },
                    actions = {
                        // Upright phones: the recording controls get their own row below.
                        if (!narrow) recording()
                        TextButton(onClick = onOpenSettings, modifier = Modifier.testTag("openSettings")) {
                            Text(stringResource(R.string.settings_open))
                        }
                        if (compact && !narrow) {
                            TextButton(onClick = { showLicences = true }) { Text(stringResource(R.string.licences)) }
                        }
                    },
                )
            },
        ) { padding ->
            Column(
                Modifier.padding(padding).padding(horizontal = if (compact) 8.dp else 16.dp).fillMaxSize(),
                verticalArrangement = Arrangement.spacedBy(if (compact) 6.dp else 12.dp),
            ) {
                if (narrow) {
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        TextButton(onClick = { showLicences = true }) { Text(stringResource(R.string.licences)) }
                        Spacer(Modifier.weight(1f))
                        recording()
                    }
                }
                Text(
                    stringResource(R.string.disclaimer),
                    color = Color(0xFF3B2F00),
                    style = if (compact) MaterialTheme.typography.bodySmall else LocalTextStyle.current,
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(Color(0xFFFFF4CE))
                        .border(1.dp, Color(0xFFE0C060))
                        .padding(if (compact) 6.dp else 8.dp)
                        .testTag("disclaimer"),
                )
                val tabs: @Composable () -> Unit = {
                    Tab.entries.forEach { t ->
                        Tab(
                            selected = tab == t,
                            onClick = { onTab(t) },
                            text = { Text(stringResource(t.label)) },
                            modifier = Modifier.testTag("tab_${t.name}"),
                        )
                    }
                }
                if (compact) {
                    // Tab names do not fit side by side on a phone: the row scrolls.
                    PrimaryScrollableTabRow(selectedTabIndex = tab.ordinal, edgePadding = 0.dp, tabs = tabs)
                } else {
                    PrimaryTabRow(selectedTabIndex = tab.ordinal, modifier = Modifier.fillMaxWidth(), tabs = tabs)
                }
                content(Modifier.weight(1f).fillMaxWidth())
                // Phones: version info is in the licences dialog, the button at the top.
                if (!compact) {
                    Row(Modifier.padding(bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text(runtimeInfo, style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f))
                        TextButton(onClick = { showLicences = true }) { Text(stringResource(R.string.licences)) }
                    }
                }
            }
        }
        if (showLicences) {
            LicencesDialog(if (compact) runtimeInfo + "\n\n" + licences else licences, onDismiss = { showLicences = false })
        }
    }
}

@Composable
fun DevicesTab(
    state: MainUiState,
    canMeasureImpedance: Boolean,
    onSearch: () -> Unit,
    onSelect: (FoundStream) -> Unit,
    onGrantBluetooth: () -> Unit,
    onImpedance: (DiscoveredStream) -> Unit,
    onStopImpedance: () -> Unit,
    onSampleRate: (FoundStream, Int) -> Unit,
    modifier: Modifier,
    batteries: Map<String, Battery> = emptyMap(),
) {
    if (LocalCompact.current) {
        // Phones: one column that scrolls, the live signal under the stream list.
        Column(modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            SourcesCard(state.sources, onGrantBluetooth)
            StreamsCard(state, canMeasureImpedance, onSearch, onSelect, onImpedance, onSampleRate, Modifier.fillMaxWidth())
            PreviewCard(state, batteries, Modifier.fillMaxWidth().height(if (state.preview == null) 96.dp else 340.dp))
        }
    } else Column(modifier, verticalArrangement = Arrangement.spacedBy(12.dp)) {
        SourcesCard(state.sources, onGrantBluetooth)
        BoxWithConstraints(Modifier.weight(1f).fillMaxWidth()) {
            val streams: @Composable (Modifier) -> Unit = {
                StreamsCard(state, canMeasureImpedance, onSearch, onSelect, onImpedance, onSampleRate, it)
            }
            if (maxWidth >= TWO_PANE_MIN_WIDTH) {
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    streams(Modifier.weight(1.2f).fillMaxSize())
                    PreviewCard(state, batteries, Modifier.weight(1f).fillMaxSize())
                }
            } else {
                Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    streams(Modifier.weight(1f).fillMaxWidth())
                    PreviewCard(state, batteries, Modifier.weight(1f).fillMaxWidth())
                }
            }
        }
    }
    state.impedance?.let { imp ->
        ImpedanceDialog(imp, onStopImpedance)
    }
}

@Composable
private fun SourcesCard(sources: List<SourceStatus>, onGrantBluetooth: () -> Unit) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(stringResource(R.string.sources_title), style = MaterialTheme.typography.titleMedium)
            val compact = LocalCompact.current
            sources.forEach { s ->
                val needsPermission =
                    (s.availability as? Availability.Unavailable)?.reason == Reason.BLUETOOTH_PERMISSION
                if (compact) {
                    Column(Modifier.testTag("source_${s.id}")) {
                        Text(sourceName(s.id), fontWeight = FontWeight.Medium)
                        Text(availabilityText(s.availability))
                        if (needsPermission) {
                            OutlinedButton(onClick = onGrantBluetooth) { Text(stringResource(R.string.grant_bluetooth)) }
                        }
                    }
                } else {
                    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.testTag("source_${s.id}")) {
                        Text(sourceName(s.id), fontWeight = FontWeight.Medium, modifier = Modifier.width(220.dp))
                        Text(availabilityText(s.availability), modifier = Modifier.weight(1f))
                        if (needsPermission) {
                            OutlinedButton(onClick = onGrantBluetooth) { Text(stringResource(R.string.grant_bluetooth)) }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun StreamsCard(
    state: MainUiState,
    canMeasureImpedance: Boolean,
    onSearch: () -> Unit,
    onSelect: (FoundStream) -> Unit,
    onImpedance: (DiscoveredStream) -> Unit,
    onSampleRate: (FoundStream, Int) -> Unit,
    modifier: Modifier,
) {
    Card(modifier) {
        Column(Modifier.padding(12.dp)) {
            Text(stringResource(R.string.streams_title), style = MaterialTheme.typography.titleMedium)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Button(onClick = onSearch, enabled = !state.searching) { Text(stringResource(R.string.search_again)) }
                Spacer(Modifier.width(12.dp))
                Text(
                    if (state.searching) stringResource(R.string.searching)
                    else stringResource(R.string.streams_found, state.streams.size),
                    modifier = Modifier.testTag("streamsStatus"),
                )
            }
            state.deviceError?.let {
                Text(stringResource(R.string.error_prefix, it), color = MaterialTheme.colorScheme.error, modifier = Modifier.testTag("deviceError"))
            }
            val compact = LocalCompact.current
            Spacer(Modifier.height(8.dp))
            if (!compact) Row(Modifier.fillMaxWidth().padding(vertical = 8.dp)) {
                listOf(
                    R.string.col_name to 1.6f, R.string.col_channels to 0.9f,
                    R.string.col_rate to 1f, R.string.col_device to 0.9f, R.string.impedance to 1.3f,
                ).forEach { (label, w) ->
                    Text(stringResource(label), fontWeight = FontWeight.SemiBold, maxLines = 1,
                        overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(w).padding(end = 6.dp))
                }
            }
            HorizontalDivider()
            if (state.streams.isEmpty() && !state.searching) {
                Text(
                    stringResource(R.string.no_streams),
                    style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier.padding(vertical = 12.dp).testTag("noStreams"),
                )
            }
            val row: @Composable (FoundStream) -> Unit = { found ->
                StreamRow(found, state, canMeasureImpedance, compact, onSelect, onImpedance, onSampleRate)
            }
            // A phone scrolls the whole tab, and a lazy list cannot sit in a scrolling column.
            if (compact) {
                Column {
                    state.streams.forEach { found -> key(found.sourceId + "/" + found.stream.sourceId) { row(found) } }
                }
            } else {
                LazyColumn {
                    items(state.streams, key = { it.sourceId + "/" + it.stream.sourceId }) { row(it) }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun StreamRow(
    found: FoundStream,
    state: MainUiState,
    canMeasureImpedance: Boolean,
    compact: Boolean,
    onSelect: (FoundStream) -> Unit,
    onImpedance: (DiscoveredStream) -> Unit,
    onSampleRate: (FoundStream, Int) -> Unit,
) {
    val s = found.stream
    val selected = state.preview?.stream == s
    val rowModifier = Modifier
        .fillMaxWidth()
        .clickable { onSelect(found) }
        .background(if (selected) MaterialTheme.colorScheme.secondaryContainer else Color.Transparent)
        .padding(vertical = 4.dp)
        .testTag("streamRow")
    val rate: @Composable () -> Unit = {
        when {
            state.rateChanging == s.sourceId -> Text(stringResource(R.string.rate_changing))
            // Only devices the app can configure; others stream at their own rate.
            canMeasureImpedance && s.sampleRates.size > 1 ->
                RateMenu(s, enabled = state.rateChanging == null) { onSampleRate(found, it) }
            else -> Text(formatRate(s.nominalSrate) + if (compact) " Hz" else "", maxLines = 1)
        }
    }
    val impedance: @Composable () -> Unit = {
        OutlinedButton(onClick = { onImpedance(s) }, enabled = canMeasureImpedance) {
            Text(stringResource(R.string.impedance_check), maxLines = 1)
        }
    }
    if (compact) {
        // Phones: the stream's name and details on top, its controls wrapped underneath.
        Column(rowModifier) {
            Text(s.name, fontWeight = FontWeight.Medium, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(
                stringResource(R.string.col_channels) + ": " + s.channelCount + " · " +
                    stringResource(R.string.col_device) + ": " + s.origin,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), itemVerticalAlignment = Alignment.CenterVertically) {
                rate(); impedance()
            }
        }
        HorizontalDivider()
    } else {
        Row(rowModifier, verticalAlignment = Alignment.CenterVertically) {
            Cell(s.name, 1.6f)
            Cell(s.channelCount.toString(), 0.9f)
            Box(Modifier.weight(1f)) { rate() }
            Cell(s.origin, 0.9f)
            Box(Modifier.weight(1.3f)) { impedance() }
        }
    }
}

@Composable
private fun RowScope.Cell(text: String, weight: Float) {
    Text(text, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(weight).padding(end = 6.dp))
}

@Composable
private fun RateMenu(s: DiscoveredStream, enabled: Boolean, onPick: (Int) -> Unit) {
    var open by remember { mutableStateOf(false) }
    TextButton(onClick = { open = true }, enabled = enabled, modifier = Modifier.testTag("rateMenu")) {
        Text(formatRate(s.nominalSrate) + " ▾", maxLines = 1)
    }
    DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
        s.sampleRates.forEach { hz ->
            DropdownMenuItem(text = { Text("$hz Hz") }, onClick = { open = false; onPick(hz) })
        }
    }
}

@Composable
private fun ImpedanceDialog(imp: ImpedanceUi, onClose: () -> Unit) {
    val limits = ImpedanceLimits.GEL
    AlertDialog(
        onDismissRequest = onClose,
        confirmButton = { TextButton(onClick = onClose) { Text(stringResource(R.string.close)) } },
        title = { Text(stringResource(R.string.impedance_title, imp.stream.name)) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                when {
                    imp.error != null -> Text(stringResource(R.string.error_prefix, imp.error), color = MaterialTheme.colorScheme.error)
                    imp.reading == null -> Text(stringResource(R.string.impedance_measuring))
                    else -> imp.reading.labels.zip(imp.reading.kOhm).forEach { (label, k) ->
                        val level = limits.level(k)
                        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.testTag("impedanceRow")) {
                            LevelDot(level.color())
                            Spacer(Modifier.width(8.dp))
                            Text(label, fontWeight = FontWeight.Medium, modifier = Modifier.width(90.dp))
                            Text(if (k.isNaN()) "–" else "%.0f kΩ".format(k), modifier = Modifier.width(110.dp))
                            Text(stringResource(level.label()))
                        }
                    }
                }
                Text(stringResource(R.string.impedance_note), style = MaterialTheme.typography.bodySmall)
            }
        },
    )
}

@Composable
private fun PreviewCard(state: MainUiState, batteries: Map<String, Battery>, modifier: Modifier) {
    Card(modifier) {
        Column(Modifier.padding(12.dp).fillMaxSize()) {
            val preview = state.preview
            if (preview == null) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    Text(stringResource(R.string.select_stream))
                }
                return@Column
            }
            Text(
                stringResource(R.string.live_signal, preview.stream.name),
                style = MaterialTheme.typography.titleMedium,
            )
            batteries[preview.stream.sourceId]?.let {
                Text(batteryText(LocalContext.current, it), modifier = Modifier.testTag("battery"))
            }
            state.previewError?.let {
                Text(
                    stringResource(R.string.signal_stopped, it),
                    color = MaterialTheme.colorScheme.error,
                    modifier = Modifier.testTag("previewError"),
                )
            }
            SignalPlot(preview, state.previewRevision, Modifier.fillMaxSize().testTag("preview"))
        }
    }
}

/** Stacked traces, each channel scaled to its own min/max over the window. Not calibrated: a liveness view. */
@Composable
private fun SignalPlot(preview: Preview, revision: Long, modifier: Modifier) {
    val labels = preview.stream.channelLabels
    val color = MaterialTheme.colorScheme.primary
    val labelColor = MaterialTheme.colorScheme.onSurfaceVariant
    Row(modifier) {
        Column(Modifier.width(56.dp).fillMaxSize(), verticalArrangement = Arrangement.SpaceEvenly) {
            labels.forEach { Text(it, style = MaterialTheme.typography.labelSmall, color = labelColor) }
        }
        Canvas(Modifier.weight(1f).fillMaxSize()) {
            // Reading `revision` here makes the canvas redraw whenever new samples arrive.
            val w = preview.window
            if (revision == 0L || w.size < 2) return@Canvas
            val rowH = size.height / w.channelCount
            val step = maxOf(1, w.size / size.width.toInt().coerceAtLeast(1))
            val xScale = size.width / (w.capacity - 1)
            for (c in 0 until w.channelCount) {
                var lo = Float.MAX_VALUE
                var hi = -Float.MAX_VALUE
                for (i in 0 until w.size step step) {
                    val v = w.get(i, c); if (v < lo) lo = v; if (v > hi) hi = v
                }
                val span = (hi - lo).takeIf { it > 0f } ?: 1f
                val top = c * rowH
                val path = Path()
                var i = 0
                while (i < w.size) {
                    val x = i * xScale
                    val y = top + rowH * 0.9f - (w.get(i, c) - lo) / span * rowH * 0.8f
                    if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
                    i += step
                }
                drawPath(path, color, style = Stroke(width = 1.5f))
                drawLine(labelColor.copy(alpha = 0.2f), Offset(0f, top + rowH), Offset(size.width, top + rowH))
            }
        }
    }
}

@Composable
private fun sourceName(id: String): String = when (id) {
    "brainaccess" -> stringResource(R.string.source_brainaccess)
    else -> id
}

@Composable
private fun availabilityText(a: Availability): String = when (a) {
    Availability.Ready -> stringResource(R.string.status_ready)
    is Availability.Unavailable -> stringResource(
        when (a.reason) {
            Reason.SDK_MISSING -> R.string.reason_sdk_missing
            Reason.BLUETOOTH_PERMISSION -> R.string.reason_bt_permission
            Reason.BLUETOOTH_OFF -> R.string.reason_bt_off
        },
    )
}

/** 500.0 -> "500", 12.5 -> "12.5". */
internal fun formatRate(hz: Double): String =
    if (hz == Math.floor(hz) && !hz.isInfinite()) hz.toLong().toString() else hz.toString()

@Composable
private fun LicencesDialog(text: String, onDismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        confirmButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.close)) } },
        title = { Text(stringResource(R.string.licences)) },
        text = {
            Text(
                text,
                style = MaterialTheme.typography.bodySmall,
                modifier = Modifier.verticalScroll(rememberScrollState()),
            )
        },
    )
}
