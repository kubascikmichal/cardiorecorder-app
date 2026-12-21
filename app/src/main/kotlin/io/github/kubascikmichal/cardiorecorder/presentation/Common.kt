package io.github.kubascikmichal.cardiorecorder.presentation

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import io.github.kubascikmichal.cardiorecorder.R
import io.github.kubascikmichal.cardiorecorder.core.quality.ImpedanceLevel

val Green = Color(0xFF2E7D32)
val Amber = Color(0xFFF9A825)
val Red = Color(0xFFC62828)
val Grey = Color(0xFF9E9E9E)

@Composable
fun LevelDot(color: Color, modifier: Modifier = Modifier) {
    Box(modifier.size(14.dp).clip(CircleShape).background(color))
}

fun ImpedanceLevel.color(): Color = when (this) {
    ImpedanceLevel.GOOD -> Green
    ImpedanceLevel.FAIR -> Amber
    ImpedanceLevel.POOR -> Red
    ImpedanceLevel.NO_CONTACT -> Grey
}

fun ImpedanceLevel.label(): Int = when (this) {
    ImpedanceLevel.GOOD -> R.string.imp_good
    ImpedanceLevel.FAIR -> R.string.imp_fair
    ImpedanceLevel.POOR -> R.string.imp_poor
    ImpedanceLevel.NO_CONTACT -> R.string.imp_no_contact
}
