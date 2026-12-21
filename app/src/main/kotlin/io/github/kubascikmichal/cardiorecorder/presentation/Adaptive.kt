package io.github.kubascikmichal.cardiorecorder.presentation

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/**
 * True on phones: a window narrower than 600 dp (Material "compact") or lower than 480 dp (a phone
 * held sideways). Panels then stack and the tab scrolls instead of sitting side by side.
 */
val LocalCompact = staticCompositionLocalOf { false }

/** True on a phone held upright: too narrow for controls in the title bar. */
val LocalNarrow = staticCompositionLocalOf { false }

@Composable
fun ProvideWindowSize(content: @Composable () -> Unit) {
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val narrow = maxWidth < 600.dp
        CompositionLocalProvider(
            LocalCompact provides (narrow || maxHeight < 480.dp),
            LocalNarrow provides narrow,
            content = content,
        )
    }
}

/** A row of controls; on phones it wraps onto more lines instead of running off the screen. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ControlRow(modifier: Modifier = Modifier, spacing: Dp = 12.dp, content: @Composable RowScope.() -> Unit) {
    if (LocalCompact.current) {
        FlowRow(
            modifier,
            horizontalArrangement = Arrangement.spacedBy(spacing),
            verticalArrangement = Arrangement.spacedBy(4.dp),
            itemVerticalAlignment = Alignment.CenterVertically,
        ) { content() }
    } else {
        Row(modifier, horizontalArrangement = Arrangement.spacedBy(spacing), verticalAlignment = Alignment.CenterVertically, content = content)
    }
}
