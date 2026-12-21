package io.github.kubascikmichal.cardiorecorder.presentation

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.width
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import io.github.kubascikmichal.cardiorecorder.R
import io.github.kubascikmichal.cardiorecorder.core.recording.Recorder
import kotlinx.coroutines.delay

/** A stream counts as live if it delivered data in the last 2 s. */
private const val LIVE_SECONDS = 2.0

/**
 * Top-bar recording controls. Idle: "Record" (asks for an optional label and note). Recording:
 * elapsed time, how many streams are being written, "Marker" and "Stop".
 */
@Composable
fun RecordingControls(
    state: Recorder.State,
    onStart: (label: String, note: String) -> Unit,
    onStop: () -> Unit,
    onMarker: () -> Unit,
) {
    var asking by rememberSaveable { mutableStateOf(false) }
    when (state) {
        Recorder.State.Idle -> TextButton(onClick = { asking = true }, modifier = Modifier.testTag("recStart")) {
            Text("● " + stringResource(R.string.rec_start), color = Red)
        }
        is Recorder.State.Active -> {
            var now by remember { mutableDoubleStateOf(System.nanoTime() / 1e9) }
            LaunchedEffect(state.id) { while (true) { now = System.nanoTime() / 1e9; delay(500) } }
            val elapsed = (now - state.startClock).toLong().coerceAtLeast(0)
            val live = state.streams.count { now - it.lastTime < LIVE_SECONDS }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(horizontalAlignment = Alignment.End) {
                    Text(
                        "● REC %d:%02d".format(elapsed / 60, elapsed % 60),
                        color = Red, fontWeight = FontWeight.Bold, modifier = Modifier.testTag("recClock"),
                    )
                    Text(
                        if (live == 0) stringResource(R.string.rec_nothing_streaming)
                        else pluralStringResource(R.plurals.rec_streams, live, live),
                        style = MaterialTheme.typography.bodySmall,
                        color = if (live == 0) Amber else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Spacer(Modifier.width(8.dp))
                TextButton(onClick = onMarker) { Text(stringResource(R.string.rec_marker)) }
                TextButton(onClick = onStop, modifier = Modifier.testTag("recStop")) { Text(stringResource(R.string.rec_stop)) }
            }
        }
    }
    if (asking) StartRecordingDialog(onDismiss = { asking = false }, onStart = { l, n -> asking = false; onStart(l, n) })
}

@Composable
private fun StartRecordingDialog(onDismiss: () -> Unit, onStart: (String, String) -> Unit) {
    var label by rememberSaveable { mutableStateOf("") }
    var note by rememberSaveable { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(R.string.rec_new)) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(
                    value = label, onValueChange = { label = it.take(60) }, singleLine = true,
                    label = { Text(stringResource(R.string.rec_label)) },
                    supportingText = { Text(stringResource(R.string.rec_label_hint)) },
                )
                OutlinedTextField(
                    value = note, onValueChange = { note = it.take(500) }, minLines = 2,
                    label = { Text(stringResource(R.string.rec_note)) },
                )
                Text(stringResource(R.string.rec_what), style = MaterialTheme.typography.bodySmall)
            }
        },
        confirmButton = {
            Button(onClick = { onStart(label.trim(), note.trim()) }, modifier = Modifier.testTag("recConfirm")) {
                Text(stringResource(R.string.rec_start))
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.cancel)) } },
    )
}
