package io.github.kubascikmichal.cardiorecorder.presentation

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import io.github.kubascikmichal.cardiorecorder.R

/** Wide dialog: drawing on the left, numbered steps on the right; on phones the steps under the drawing. */
@Composable
private fun GuideDialog(title: String, onDismiss: () -> Unit, header: @Composable () -> Unit = {}, drawing: @Composable (Modifier) -> Unit, steps: List<String>) {
    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        val compact = LocalCompact.current
        Surface(
            shape = MaterialTheme.shapes.large,
            modifier = (if (compact) Modifier.fillMaxWidth().padding(8.dp) else Modifier.width(1000.dp).padding(16.dp)),
        ) {
            Column(
                (if (compact) Modifier.verticalScroll(rememberScrollState()) else Modifier).padding(if (compact) 12.dp else 20.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(title, style = MaterialTheme.typography.titleLarge, modifier = Modifier.weight(1f))
                    TextButton(onClick = onDismiss) { Text(stringResource(R.string.close)) }
                }
                header()
                val stepList: @Composable (Modifier) -> Unit = { m ->
                    Column(m, verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        steps.forEachIndexed { i, s ->
                            Row {
                                Text("${i + 1}.", fontWeight = FontWeight.Bold, modifier = Modifier.width(28.dp))
                                Text(s)
                            }
                        }
                    }
                }
                if (compact) {
                    drawing(Modifier.fillMaxWidth().height(380.dp))
                    stepList(Modifier)
                } else {
                    Row(horizontalArrangement = Arrangement.spacedBy(20.dp)) {
                        drawing(Modifier.weight(1f).height(520.dp))
                        stepList(Modifier.weight(1f).heightIn(max = 520.dp).verticalScroll(rememberScrollState()))
                    }
                }
            }
        }
    }
}

private class Ink(val line: Color, val text: Color, val skin: Color)

@Composable
private fun ink() = Ink(
    line = MaterialTheme.colorScheme.onSurfaceVariant,
    text = MaterialTheme.colorScheme.onSurface,
    skin = MaterialTheme.colorScheme.surfaceVariant,
)

private fun DrawScope.label(text: String, at: Offset, color: Color, size: Float = 26f, bold: Boolean = false, center: Boolean = false) {
    val paint = android.graphics.Paint().apply {
        this.color = color.toArgb(); textSize = size; isAntiAlias = true
        isFakeBoldText = bold
        textAlign = if (center) android.graphics.Paint.Align.CENTER else android.graphics.Paint.Align.LEFT
    }
    drawContext.canvas.nativeCanvas.drawText(text, at.x, at.y, paint)
}

private fun DrawScope.electrode(at: Offset, fill: Color, outline: Color, r: Float = 13f) {
    drawCircle(fill, r, at)
    drawCircle(outline, r, at, style = Stroke(2.5f))
}

/** IEC colour code of ECG electrodes (AHA uses other colours). */
private val IEC = mapOf(
    "RA" to Color(0xFFE53935), "LA" to Color(0xFFFDD835), "LL" to Color(0xFF43A047), "RL" to Color(0xFF212121),
    "V1" to Color(0xFFE53935), "V2" to Color(0xFFFDD835), "V3" to Color(0xFF43A047),
    "V4" to Color(0xFF795548), "V5" to Color(0xFF212121), "V6" to Color(0xFF8E24AA),
)

/** Front of the torso (patient's left on the viewer's right), clavicles, sternum and rib spaces 2–6. */
private fun DrawScope.torso(ink: Ink) {
    val w = size.width; val h = size.height
    fun o(x: Float, y: Float) = Offset(x * w, y * h)
    val body = Path().apply {
        moveTo(0.43f * w, 0.02f * h)
        lineTo(0.43f * w, 0.09f * h)
        cubicTo(0.30f * w, 0.10f * h, 0.14f * w, 0.11f * h, 0.10f * w, 0.18f * h) // right shoulder
        lineTo(0.06f * w, 0.48f * h) // right arm
        lineTo(0.13f * w, 0.49f * h)
        lineTo(0.17f * w, 0.32f * h) // right armpit
        cubicTo(0.19f * w, 0.55f * h, 0.22f * w, 0.75f * h, 0.20f * w, 0.98f * h)
        lineTo(0.80f * w, 0.98f * h)
        cubicTo(0.78f * w, 0.75f * h, 0.81f * w, 0.55f * h, 0.83f * w, 0.32f * h)
        lineTo(0.87f * w, 0.49f * h)
        lineTo(0.94f * w, 0.48f * h)
        lineTo(0.90f * w, 0.18f * h)
        cubicTo(0.86f * w, 0.11f * h, 0.70f * w, 0.10f * h, 0.57f * w, 0.09f * h)
        lineTo(0.57f * w, 0.02f * h)
        close()
    }
    drawPath(body, ink.skin)
    drawPath(body, ink.line, style = Stroke(3f))
    // Clavicles and sternum
    drawLine(ink.line, o(0.47f, 0.15f), o(0.24f, 0.13f), 4f)
    drawLine(ink.line, o(0.53f, 0.15f), o(0.76f, 0.13f), 4f)
    drawLine(ink.line, o(0.5f, 0.15f), o(0.5f, 0.50f), 6f)
    // Intercostal spaces 2–6 (dashed), each side of the sternum
    val dash = PathEffect.dashPathEffect(floatArrayOf(8f, 8f))
    listOf(0.215f, 0.27f, 0.325f, 0.38f, 0.435f).forEachIndexed { i, y ->
        drawLine(ink.line.copy(alpha = 0.35f), o(0.25f, y + 0.01f * i), o(0.48f, y), 2f, pathEffect = dash)
        drawLine(ink.line.copy(alpha = 0.35f), o(0.52f, y), o(0.82f, y + 0.012f * i), 2f, pathEffect = dash)
        label("${i + 2}", o(0.235f, y + 0.01f * i + 0.006f), ink.line.copy(alpha = 0.7f), 18f, center = true)
    }
    // Mid-clavicular, anterior and mid-axillary lines on the patient's left
    listOf(0.645f, 0.745f, 0.81f).forEach { x ->
        drawLine(ink.line.copy(alpha = 0.25f), o(x, 0.16f), o(x, 0.60f), 2f, pathEffect = PathEffect.dashPathEffect(floatArrayOf(3f, 9f)))
    }
}

/** ECG electrode placement: 12 leads from a MINI (REF = RA, bias = RL) or one lead. */
@Composable
fun EcgPlacementDialog(twelveLead: Boolean, onDismiss: () -> Unit) {
    var twelve by remember { mutableStateOf(twelveLead) }
    val ink = ink()
    val right = stringResource(R.string.guide_patient_right)
    val left = stringResource(R.string.guide_patient_left)
    val ref = "REF"; val bias = "bias"
    GuideDialog(
        title = stringResource(R.string.guide_ecg_title),
        onDismiss = onDismiss,
        header = {
            SingleChoiceSegmentedButtonRow(if (LocalCompact.current) Modifier.fillMaxWidth() else Modifier.width(460.dp)) {
                listOf(true to R.string.ecg_mode_12, false to R.string.ecg_mode_single).forEachIndexed { i, (v, l) ->
                    SegmentedButton(selected = twelve == v, onClick = { twelve = v }, shape = SegmentedButtonDefaults.itemShape(i, 2)) { Text(stringResource(l)) }
                }
            }
        },
        drawing = { m ->
            Canvas(m.testTag("ecgGuideDrawing")) {
                torso(ink)
                val w = size.width; val h = size.height
                fun o(x: Float, y: Float) = Offset(x * w, y * h)
                label(right, o(0.02f, 0.06f), ink.line, 20f)
                label(left, o(0.80f, 0.06f), ink.line, 20f)
                if (twelve) {
                    val pts = linkedMapOf(
                        "V1" to o(0.465f, 0.325f), "V2" to o(0.535f, 0.325f), "V3" to o(0.59f, 0.36f),
                        "V4" to o(0.645f, 0.395f), "V5" to o(0.745f, 0.40f), "V6" to o(0.81f, 0.405f),
                        "RA" to o(0.25f, 0.19f), "LA" to o(0.75f, 0.19f), "RL" to o(0.30f, 0.86f), "LL" to o(0.70f, 0.86f),
                    )
                    pts.forEach { (name, p) -> electrode(p, IEC.getValue(name), ink.text) }
                    // Label sides chosen so neighbouring labels don't collide.
                    val at = mapOf(
                        "V1" to Offset(-48f, 8f), "V2" to Offset(0f, 44f), "V3" to Offset(-6f, -22f),
                        "V4" to Offset(0f, 46f), "V5" to Offset(0f, 46f), "V6" to Offset(40f, 8f),
                    )
                    pts.filterKeys { it.startsWith("V") }.forEach { (name, p) ->
                        val d = at.getValue(name)
                        label(name, Offset(p.x + d.x, p.y + d.y), ink.text, 24f, bold = true, center = true)
                    }
                    label("RA · $ref", Offset(pts.getValue("RA").x - 20f, pts.getValue("RA").y - 22f), ink.text, 24f, bold = true)
                    label("LA", Offset(pts.getValue("LA").x + 20f, pts.getValue("LA").y - 18f), ink.text, 24f, bold = true)
                    label("RL · $bias", Offset(pts.getValue("RL").x - 40f, pts.getValue("RL").y + 42f), ink.text, 24f, bold = true)
                    label("LL", Offset(pts.getValue("LL").x + 20f, pts.getValue("LL").y + 8f), ink.text, 24f, bold = true)
                } else {
                    val minus = o(0.27f, 0.20f); val plus = o(0.68f, 0.62f)
                    val r = o(0.30f, 0.66f); val b = o(0.30f, 0.74f)
                    electrode(minus, Color(0xFFE53935), ink.text, 20f); label("−", Offset(minus.x, minus.y + 11f), Color.White, 34f, bold = true, center = true)
                    electrode(plus, Color(0xFF43A047), ink.text, 20f); label("+", Offset(plus.x, plus.y + 11f), Color.White, 34f, bold = true, center = true)
                    electrode(r, Color.White, ink.text); electrode(b, Color(0xFF212121), ink.text)
                    label(ref, Offset(r.x + 22f, r.y + 8f), ink.text, 24f, bold = true)
                    label(bias, Offset(b.x + 22f, b.y + 8f), ink.text, 24f, bold = true)
                    drawLine(ink.line.copy(alpha = 0.5f), minus, plus, 2f, pathEffect = PathEffect.dashPathEffect(floatArrayOf(10f, 8f)))
                }
            }
        },
        steps = if (twelve) listOf(
            stringResource(R.string.guide_ecg_skin), stringResource(R.string.guide_ecg12_count), stringResource(R.string.guide_ecg12_v),
            stringResource(R.string.guide_ecg12_limbs), stringResource(R.string.guide_ecg12_channels), stringResource(R.string.guide_ecg_still),
        ) else listOf(
            stringResource(R.string.guide_ecg_skin), stringResource(R.string.guide_ecg1_place), stringResource(R.string.guide_ecg1_ref),
            stringResource(R.string.guide_ecg1_channels), stringResource(R.string.guide_ecg_still),
        ),
    )
}
