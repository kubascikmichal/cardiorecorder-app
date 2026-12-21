package io.github.kubascikmichal.cardiorecorder.presentation

import androidx.compose.foundation.Canvas
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.unit.dp

/**
 * Last [capacity] samples of one signal with their timestamps, for live plots.
 * Single-threaded: append and read on the main thread; [revision] changes on every append.
 */
class TimedTrace(val capacity: Int) {
    private val t = DoubleArray(capacity)
    private val v = FloatArray(capacity)
    private var next = 0
    var size = 0
        private set
    var revision = 0L
        private set

    fun append(times: DoubleArray, values: FloatArray) {
        for (i in times.indices) {
            t[next] = times[i]; v[next] = values[i]
            next = (next + 1) % capacity
        }
        size = minOf(capacity, size + times.size)
        revision++
    }

    fun clear() { size = 0; next = 0; revision++ }

    private fun idx(i: Int) = (next - size + i + capacity) % capacity
    fun time(i: Int) = t[idx(i)]
    fun value(i: Int) = v[idx(i)]
    val lastTime: Double get() = if (size == 0) 0.0 else time(size - 1)
}

/** ECG paper colour for [TracePlot]'s grid. */
val PaperGrid = Color(0xFFE57373)

/**
 * Signal against time: the last [seconds] of [trace] (newest at the right edge), with vertical
 * [markers] (times) such as detected heartbeats. y is scaled to the visible min/max, or fixed to
 * ±[rangeUv] (ECG: the same scale for every lead). [paperGrid]: ECG paper lines every 0.2 s and 500 µV.
 */
@Composable
fun TracePlot(
    trace: TimedTrace,
    revision: Long,
    seconds: Double,
    modifier: Modifier = Modifier,
    markers: List<Double> = emptyList(),
    color: Color = MaterialTheme.colorScheme.primary,
    markerColor: Color = MaterialTheme.colorScheme.tertiary,
    rangeUv: Float? = null,
    paperGrid: Boolean = false,
) {
    val grid = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.15f)
    Canvas(modifier.clipToBounds()) {
        if (revision < 0 || trace.size < 2) return@Canvas
        val end = trace.lastTime
        val start = end - seconds
        val first = (0 until trace.size).firstOrNull { trace.time(it) >= start } ?: return@Canvas
        var lo = Float.MAX_VALUE; var hi = -Float.MAX_VALUE
        if (rangeUv != null) { lo = -rangeUv; hi = rangeUv }
        else for (i in first until trace.size) { val y = trace.value(i); if (y < lo) lo = y; if (y > hi) hi = y }
        val span = (hi - lo).takeIf { it > 0f } ?: 1f
        fun x(time: Double) = ((time - start) / seconds * size.width).toFloat()
        fun y(value: Float) = size.height * 0.95f - (value - lo) / span * size.height * 0.9f
        if (paperGrid && rangeUv != null) {
            val c = PaperGrid.copy(alpha = 0.35f)
            var s = Math.ceil(start / 0.2) * 0.2
            while (s <= end) { drawLine(c, Offset(x(s), 0f), Offset(x(s), size.height)); s += 0.2 }
            var v = -Math.floor(rangeUv / 500.0).toFloat() * 500f
            while (v <= rangeUv) { drawLine(c, Offset(0f, y(v)), Offset(size.width, y(v))); v += 500f }
        } else drawTimeGrid(start, end, grid)
        markers.filter { it >= start }.forEach { m ->
            drawLine(markerColor.copy(alpha = 0.6f), Offset(x(m), 0f), Offset(x(m), size.height), strokeWidth = 2f)
        }
        // At most ~2 points per pixel.
        val step = maxOf(1, (trace.size - first) / (size.width.toInt() * 2).coerceAtLeast(1))
        val path = Path()
        var i = first
        path.moveTo(x(trace.time(i)), y(trace.value(i)))
        while (i < trace.size) { path.lineTo(x(trace.time(i)), y(trace.value(i).coerceIn(lo - span, hi + span))); i += step }
        drawPath(path, color, style = Stroke(width = 2f))
    }
}

/** Light vertical lines at round times between [start] and [end] (s), right of [left] px. */
fun DrawScope.drawTimeGrid(start: Double, end: Double, color: Color, left: Float = 0f) {
    val span = end - start
    if (span <= 0) return
    val every = when { span > 600 -> 60.0; span > 120 -> 10.0; span > 30 -> 5.0; else -> 1.0 }
    var s = Math.ceil(start / every) * every
    while (s <= end) {
        val x = (left + (s - start) / span * (size.width - left)).toFloat()
        drawLine(color, Offset(x, 0f), Offset(x, size.height))
        s += every
    }
}

/**
 * Points (x, y) as a line or as dots, with axis labels at min/max. Used for the RR tachogram,
 * analysis time courses and similar summaries.
 */
@Composable
fun XYPlot(
    xs: DoubleArray,
    ys: DoubleArray,
    modifier: Modifier = Modifier,
    dots: Boolean = false,
    xRange: ClosedFloatingPointRange<Double>? = null,
    yRange: ClosedFloatingPointRange<Double>? = null,
    yUnit: String = "",
    color: Color = MaterialTheme.colorScheme.primary,
    diagonal: Boolean = false,
    zeroLine: Boolean = false,
    bands: List<Pair<Double, Double>> = emptyList(),
) {
    val axis = MaterialTheme.colorScheme.onSurfaceVariant
    val bandColor = MaterialTheme.colorScheme.secondary.copy(alpha = 0.12f)
    Canvas(modifier) {
        val finite = ys.indices.filter { !ys[it].isNaN() && !xs[it].isNaN() }
        if (finite.isEmpty()) return@Canvas
        val x0 = xRange?.start ?: finite.minOf { xs[it] }
        val x1 = (xRange?.endInclusive ?: finite.maxOf { xs[it] }).let { if (it > x0) it else x0 + 1 }
        var y0 = yRange?.start ?: finite.minOf { ys[it] }
        var y1 = yRange?.endInclusive ?: finite.maxOf { ys[it] }
        if (y1 <= y0) { y0 -= 1; y1 += 1 }
        val pad = (y1 - y0) * 0.08
        if (yRange == null) { y0 -= pad; y1 += pad }
        val left = 64f
        val w = size.width - left
        fun px(x: Double) = (left + (x - x0) / (x1 - x0) * w).toFloat()
        fun py(y: Double) = (size.height - (y - y0) / (y1 - y0) * size.height).toFloat()
        bands.forEach { (a, b) ->
            drawRect(bandColor, Offset(px(a), 0f), androidx.compose.ui.geometry.Size(px(b) - px(a), size.height))
        }
        drawLine(axis.copy(alpha = 0.4f), Offset(left, 0f), Offset(left, size.height))
        drawLine(axis.copy(alpha = 0.4f), Offset(left, size.height), Offset(size.width, size.height))
        if (zeroLine && y0 < 0 && y1 > 0) {
            drawLine(axis.copy(alpha = 0.4f), Offset(left, py(0.0)), Offset(size.width, py(0.0)),
                pathEffect = PathEffect.dashPathEffect(floatArrayOf(8f, 8f)))
        }
        if (diagonal) {
            val a = maxOf(x0, y0); val b = minOf(x1, y1)
            if (b > a) drawLine(axis.copy(alpha = 0.4f), Offset(px(a), py(a)), Offset(px(b), py(b)),
                pathEffect = PathEffect.dashPathEffect(floatArrayOf(8f, 8f)))
        }
        val paint = android.graphics.Paint().apply {
            this.color = android.graphics.Color.argb((axis.alpha * 255).toInt(), (axis.red * 255).toInt(), (axis.green * 255).toInt(), (axis.blue * 255).toInt())
            textSize = 22f
            isAntiAlias = true
        }
        drawContext.canvas.nativeCanvas.drawText(formatAxis(y1) + yUnit, 2f, 22f, paint)
        drawContext.canvas.nativeCanvas.drawText(formatAxis(y0) + yUnit, 2f, size.height - 4f, paint)
        if (dots) {
            finite.forEach { drawCircle(color, radius = 3.dp.toPx() / 1.5f, center = Offset(px(xs[it]), py(ys[it]))) }
        } else {
            val path = Path()
            var started = false
            for (i in xs.indices) {
                if (ys[i].isNaN() || xs[i].isNaN()) { started = false; continue }
                if (!started) { path.moveTo(px(xs[i]), py(ys[i])); started = true } else path.lineTo(px(xs[i]), py(ys[i]))
            }
            drawPath(path, color, style = Stroke(width = 2.5f))
        }
    }
}

private fun formatAxis(v: Double): String =
    if (kotlin.math.abs(v) >= 100 || v == Math.floor(v)) "%.0f".format(v) else "%.1f".format(v)
