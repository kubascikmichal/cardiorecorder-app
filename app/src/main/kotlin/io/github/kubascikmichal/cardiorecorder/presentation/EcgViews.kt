package io.github.kubascikmichal.cardiorecorder.presentation

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import io.github.kubascikmichal.cardiorecorder.R
import io.github.kubascikmichal.cardiorecorder.core.ecg.BeatClass
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgLimits
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgMeasurements
import io.github.kubascikmichal.cardiorecorder.core.ecg.Finding
import io.github.kubascikmichal.cardiorecorder.core.ecg.FindingKind
import io.github.kubascikmichal.cardiorecorder.core.ecg.Lead
import io.github.kubascikmichal.cardiorecorder.core.ecg.RhythmIrregularity
import io.github.kubascikmichal.cardiorecorder.core.ecg.Severity
import kotlin.math.abs

/** Standard 12-lead layout: rows of (I, aVR, V1, V4), (II, aVL, V2, V5), (III, aVF, V3, V6). */
val TWELVE_LEAD_GRID = listOf(
    listOf(Lead.I, Lead.AVR, Lead.V1, Lead.V4),
    listOf(Lead.II, Lead.AVL, Lead.V2, Lead.V5),
    listOf(Lead.III, Lead.AVF, Lead.V3, Lead.V6),
)

/** The same leads on a narrow screen: limb leads on the left, chest leads on the right, six rows. */
val TWELVE_LEAD_GRID_NARROW = listOf(Lead.I, Lead.II, Lead.III, Lead.AVR, Lead.AVL, Lead.AVF)
    .zip(listOf(Lead.V1, Lead.V2, Lead.V3, Lead.V4, Lead.V5, Lead.V6)) { limb, chest -> listOf(limb, chest) }

/** One finding as a sentence with its numbers. */
@Composable
fun findingText(f: Finding, limits: EcgLimits): String {
    val v = f.value ?: Double.NaN
    val leads = f.leads.joinToString(", ")
    return when (f.kind) {
        FindingKind.LEAD_SIGNAL -> stringResource(R.string.f_lead_signal, leads)
        FindingKind.ARM_ELECTRODES_SWAPPED -> stringResource(R.string.f_arms_swapped)
        FindingKind.FAST_RATE -> stringResource(R.string.f_fast_rate, v, limits.tachycardiaBpm)
        FindingKind.SLOW_RATE -> stringResource(R.string.f_slow_rate, v, limits.bradycardiaBpm)
        FindingKind.PAUSE -> stringResource(R.string.f_pause, v / 1000, limits.pauseSeconds)
        FindingKind.IRREGULAR_RHYTHM -> stringResource(R.string.f_irregular)
        FindingKind.NO_P_WAVE -> stringResource(R.string.f_no_p)
        FindingKind.PREMATURE_BEATS -> stringResource(R.string.f_premature)
        FindingKind.WIDE_BEATS -> stringResource(R.string.f_wide)
        FindingKind.WIDE_BEAT_RUN -> stringResource(R.string.f_wide_run, v)
        FindingKind.FREQUENT_ECTOPY -> stringResource(R.string.f_frequent, v, limits.frequentEctopyPct)
        FindingKind.LONG_PR -> stringResource(R.string.f_long_pr, v, limits.prLongMs)
        FindingKind.SHORT_PR -> stringResource(R.string.f_short_pr, v, limits.prShortMs)
        FindingKind.WIDE_QRS -> stringResource(R.string.f_wide_qrs, v, limits.qrsWideMs)
        FindingKind.LONG_QTC -> stringResource(R.string.f_long_qtc, v, limits.qtcLongMs)
        FindingKind.SHORT_QTC -> stringResource(R.string.f_short_qtc, v, limits.qtcShortMs)
        FindingKind.LEFT_AXIS -> stringResource(R.string.f_left_axis, v, limits.axisLeftDeg)
        FindingKind.RIGHT_AXIS -> stringResource(R.string.f_right_axis, v, limits.axisRightDeg)
        FindingKind.EXTREME_AXIS -> stringResource(R.string.f_extreme_axis, v)
        FindingKind.ST_ELEVATION -> stringResource(R.string.f_st_up, v / 1000, leads)
        FindingKind.ST_DEPRESSION -> stringResource(R.string.f_st_down, v / 1000, leads)
        FindingKind.LOW_VOLTAGE -> stringResource(R.string.f_low_voltage, v / 1000, limits.lowVoltageUv / 1000)
        FindingKind.HIGH_VOLTAGE -> stringResource(R.string.f_high_voltage, v / 1000, limits.sokolowLyonUv / 1000)
    }
}

fun Severity.color() = if (this == Severity.REVIEW) Amber else Grey

/** m:ss of [t] seconds. */
fun clock(t: Double): String {
    val s = t.coerceAtLeast(0.0).toLong()
    return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s / 60 % 60, s % 60) else "%d:%02d".format(s / 60, s % 60)
}

/**
 * Findings with severity, text, count and time (since [t0]); a tap calls [onOpen] with the start
 * time (recordings: jump to the trace). Disclaimer underneath.
 */
@Composable
fun FindingsList(findings: List<Finding>, t0: Double, limits: EcgLimits, onOpen: ((Double) -> Unit)? = null, showNote: Boolean = true) {
    Column(Modifier.testTag("ecgFindings"), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        if (findings.isEmpty()) Text(stringResource(R.string.findings_none))
        findings.forEach { f ->
            Row(
                Modifier.fillMaxWidth().let { m -> if (onOpen != null) m.clickable { onOpen(f.start) } else m },
                verticalAlignment = Alignment.Top,
            ) {
                Column(Modifier.width(84.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        LevelDot(f.severity.color())
                        Spacer(Modifier.width(6.dp))
                        Text(
                            stringResource(if (f.severity == Severity.REVIEW) R.string.sev_review else R.string.sev_note),
                            style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.SemiBold,
                        )
                    }
                }
                Column(Modifier.weight(1f)) {
                    Text(findingText(f, limits) + if (f.kind.event && f.count > 1) " · ×${f.count}" else "")
                    val time = if (f.end - f.start < 1) clock(f.start - t0) else clock(f.start - t0) + "–" + clock(f.end - t0)
                    Text(
                        time + if (f.active) " · " + stringResource(R.string.finding_ongoing) else "",
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }
        if (showNote) Text(stringResource(R.string.findings_note), style = MaterialTheme.typography.bodySmall)
    }
}

/** Intervals, axes and voltages of a median beat. */
@Composable
fun MeasurementTable(m: EcgMeasurements, limits: EcgLimits) {
    fun f(v: Double?) = if (v == null || v.isNaN()) "–" else "%.0f".format(v)
    @Composable
    fun row(label: String, value: String, warn: Boolean = false) = Row(Modifier.padding(vertical = 2.dp)) {
        Text(label, modifier = Modifier.weight(1.4f))
        Text(value, modifier = Modifier.weight(1f), fontWeight = if (warn) FontWeight.Bold else null, color = if (warn) Amber else Color.Unspecified)
    }
    Column(Modifier.testTag("ecgMeasurements")) {
        Text(stringResource(R.string.m_intervals), style = MaterialTheme.typography.titleSmall)
        HorizontalDivider()
        row(stringResource(R.string.hrv_mean_hr), f(m.heartRate), m.heartRate > limits.tachycardiaBpm || m.heartRate < limits.bradycardiaBpm)
        row(stringResource(R.string.m_rr), f(m.rrMs))
        row(stringResource(R.string.m_p_wave), stringResource(if (m.pWave) R.string.m_found else R.string.m_not_found), !m.pWave)
        row(stringResource(R.string.m_p_dur), f(m.pDurationMs))
        val pr = m.prMs
        row(stringResource(R.string.m_pr), f(pr), pr != null && (pr > limits.prLongMs || pr < limits.prShortMs))
        row(stringResource(R.string.m_qrs), f(m.qrsMs), m.qrsMs >= limits.qrsWideMs)
        row(stringResource(R.string.m_qt), f(m.qtMs))
        val qtc = m.qtcBazettMs
        row(stringResource(R.string.m_qtc_b), f(qtc), qtc != null && (qtc > limits.qtcLongMs || qtc < limits.qtcShortMs))
        row(stringResource(R.string.m_qtc_f), f(m.qtcFridericiaMs))
        val a = m.qrsAxis
        if (a != null) {
            row(stringResource(R.string.m_axis), "${f(m.pAxis)} / ${f(a)} / ${f(m.tAxis)}", a < limits.axisLeftDeg || a > limits.axisRightDeg)
        }
        m.sokolowLyon?.let { row(stringResource(R.string.m_sokolow), "%.1f".format(it / 1000), it >= limits.sokolowLyonUv) }
        if (!m.regular) Text(stringResource(R.string.m_irregular_note), color = Amber, style = MaterialTheme.typography.bodySmall)
    }
}

/** ST level per lead at the J point and 60 ms later (mV); values beyond the limits in bold amber. */
@Composable
fun StTable(m: EcgMeasurements, standard: List<Lead>?, limits: EcgLimits) {
    Column {
        Text(stringResource(R.string.m_st_title), style = MaterialTheme.typography.titleSmall)
        HorizontalDivider()
        val cols = m.leads.indices.toList()
        // (text, beyond the limits) of lead [l] at the J point or 60 ms later.
        fun st(l: Int, atJ: Boolean): Pair<String, Boolean> {
            val v = if (atJ) m.leads[l].stJ else m.leads[l].st60
            val lead = standard?.getOrNull(l)
            val up = if (lead == Lead.V2 || lead == Lead.V3) limits.stElevationV2V3Uv else limits.stElevationUv
            val warn = atJ && lead != Lead.AVR && (v >= up || v <= -limits.stDepressionUv)
            return "%.2f".format(if (abs(v) < 5) 0.0 else v / 1000) to warn
        }
        @Composable
        fun value(cell: Pair<String, Boolean>, modifier: Modifier) = Text(
            cell.first, modifier = modifier, style = MaterialTheme.typography.labelSmall,
            fontWeight = if (cell.second) FontWeight.Bold else null, color = if (cell.second) Amber else Color.Unspecified,
        )
        if (LocalCompact.current) {
            // Phones: one row per lead, twelve columns do not fit.
            Row(Modifier.padding(vertical = 2.dp)) {
                Spacer(Modifier.width(56.dp))
                listOf("J", "J+60").forEach { Text(it, modifier = Modifier.weight(1f), style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.SemiBold) }
            }
            cols.forEach { l ->
                Row(Modifier.padding(vertical = 2.dp)) {
                    Text(m.leads[l].lead, modifier = Modifier.width(56.dp), style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.SemiBold)
                    value(st(l, true), Modifier.weight(1f))
                    value(st(l, false), Modifier.weight(1f))
                }
            }
            return@Column
        }
        Row(Modifier.padding(vertical = 2.dp)) {
            Spacer(Modifier.width(44.dp))
            cols.forEach { Text(m.leads[it].lead, modifier = Modifier.weight(1f), style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.SemiBold) }
        }
        listOf("J" to true, "J+60" to false).forEach { (name, atJ) ->
            Row(Modifier.padding(vertical = 2.dp)) {
                Text(name, modifier = Modifier.width(44.dp), style = MaterialTheme.typography.labelSmall)
                cols.forEach { l -> value(st(l, atJ), Modifier.weight(1f)) }
            }
        }
    }
}

/** Median beats: the 12-lead grid, or the single lead larger. Same scale for all leads. */
@Composable
fun MedianBeats(m: EcgMeasurements, standard: List<Lead>?, modifier: Modifier = Modifier) {
    if (m.median.isEmpty()) return
    val range = (m.median.maxOf { x -> x.maxOf { abs(it) } } * 1.1f).coerceAtLeast(500f)
    Column(modifier) {
        Text(stringResource(R.string.ecg_median_beat) + " · ±%.1f mV".format(range / 1000), style = MaterialTheme.typography.titleSmall)
        if (standard != null && standard.size == 12) {
            TWELVE_LEAD_GRID.forEach { row ->
                Row(Modifier.fillMaxWidth().height(110.dp)) {
                    row.forEach { lead ->
                        val i = standard.indexOf(lead)
                        Box(Modifier.weight(1f).fillMaxWidth()) {
                            if (i >= 0) MedianBeatPlot(m, i, range, Modifier.fillMaxWidth().height(110.dp))
                            Text(lead.label, style = MaterialTheme.typography.labelSmall, modifier = Modifier.padding(2.dp))
                        }
                    }
                }
            }
        } else {
            Row(Modifier.fillMaxWidth()) {
                m.median.indices.forEach { i ->
                    Box(Modifier.weight(1f)) {
                        MedianBeatPlot(m, i, range, Modifier.fillMaxWidth().height(200.dp))
                        Text(m.leads[i].lead, style = MaterialTheme.typography.labelSmall, modifier = Modifier.padding(2.dp))
                    }
                }
            }
        }
    }
}

@Composable
private fun MedianBeatPlot(m: EcgMeasurements, lead: Int, rangeUv: Float, modifier: Modifier) {
    val color = MaterialTheme.colorScheme.primary
    val mark = Amber.copy(alpha = 0.8f)
    val zero = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.4f)
    Canvas(modifier.clipToBounds()) {
        val x = m.median[lead]
        if (x.size < 2) return@Canvas
        fun px(i: Double) = (i / (x.size - 1) * size.width).toFloat()
        fun py(v: Float) = size.height / 2 - v / rangeUv * size.height / 2
        val grid = PaperGrid.copy(alpha = 0.12f)
        var g = 0.0
        while (g < x.size) { drawLine(grid, Offset(px(g), 0f), Offset(px(g), size.height)); g += 0.2 * m.fs }
        drawLine(zero, Offset(0f, py(0f)), Offset(size.width, py(0f)))
        listOfNotNull(m.pOnset, m.qrsOnset, m.qrsEnd, m.tEnd).forEach { i ->
            drawLine(mark, Offset(px(i.toDouble()), 0f), Offset(px(i.toDouble()), size.height), 2.5f,
                pathEffect = PathEffect.dashPathEffect(floatArrayOf(10f, 6f)))
        }
        val path = Path()
        path.moveTo(px(0.0), py(x[0]))
        for (i in 1 until x.size) path.lineTo(px(i.toDouble()), py(x[i]))
        drawPath(path, color, style = Stroke(width = 2f))
    }
}

/** Beats per class. */
@Composable
fun BeatCounts(counts: Map<BeatClass, Int>) {
    Column {
        Text(stringResource(R.string.m_beats), style = MaterialTheme.typography.titleSmall)
        listOf(
            BeatClass.NORMAL to R.string.beat_normal, BeatClass.PREMATURE to R.string.beat_premature,
            BeatClass.WIDE to R.string.beat_wide, BeatClass.UNCLASSIFIED to R.string.beat_unclassified,
        ).forEach { (c, label) ->
            Row { Text(stringResource(label), modifier = Modifier.weight(1f)); Text("${counts[c] ?: 0}") }
        }
    }
}

@Composable
fun IrregularityText(r: RhythmIrregularity?) {
    if (r == null) return
    Text(
        stringResource(R.string.ecg_irregularity, r.intervals, r.nRmssd, r.entropy, r.turningPoints, r.tpRandom.start, r.tpRandom.endInclusive),
        style = MaterialTheme.typography.bodySmall,
    )
}
