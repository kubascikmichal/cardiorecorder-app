package io.github.kubascikmichal.cardiorecorder.presentation

import android.os.Build
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import io.github.kubascikmichal.cardiorecorder.R
import io.github.kubascikmichal.cardiorecorder.infrastructure.ThemeMode
import io.github.kubascikmichal.cardiorecorder.infrastructure.UserSettings

/** "" = follow the system language. */
const val SYSTEM_LANGUAGE = ""

/**
 * Personal preferences: language, theme, dynamic colours. Every change applies at once,
 * without leaving the screen underneath (the activity handles locale/uiMode changes itself).
 */
@Composable
fun SettingsPanel(
    languages: List<LanguageOption>,
    currentLanguage: String,
    settings: UserSettings,
    onLanguage: (String) -> Unit,
    onSettings: ((UserSettings) -> UserSettings) -> Unit,
    onDismiss: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        confirmButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.close)) } },
        title = { Text(stringResource(R.string.settings_title)) },
        text = {
            Column(
                Modifier.verticalScroll(rememberScrollState()).testTag("settingsPanel"),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Text(stringResource(R.string.settings_language), style = MaterialTheme.typography.titleSmall)
                Column(Modifier.selectableGroup()) {
                    (listOf(LanguageOption(SYSTEM_LANGUAGE, stringResource(R.string.settings_language_system))) + languages)
                        .forEach { opt ->
                            Row(
                                Modifier
                                    .fillMaxWidth()
                                    .selectable(opt.tag == currentLanguage, role = Role.RadioButton) { onLanguage(opt.tag) }
                                    .testTag("lang_${opt.tag.ifEmpty { "system" }}"),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                RadioButton(selected = opt.tag == currentLanguage, onClick = null)
                                Spacer(Modifier.width(8.dp))
                                Text(opt.label)
                            }
                        }
                }

                Text(stringResource(R.string.settings_theme), style = MaterialTheme.typography.titleSmall)
                val themes = listOf(
                    ThemeMode.SYSTEM to R.string.theme_system,
                    ThemeMode.LIGHT to R.string.theme_light,
                    ThemeMode.DARK to R.string.theme_dark,
                )
                SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
                    themes.forEachIndexed { i, (mode, label) ->
                        SegmentedButton(
                            selected = settings.theme == mode,
                            onClick = { onSettings { it.copy(theme = mode) } },
                            shape = SegmentedButtonDefaults.itemShape(i, themes.size),
                            modifier = Modifier.testTag("theme_${mode.name}"),
                        ) { Text(stringResource(label)) }
                    }
                }

                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text(stringResource(R.string.settings_dynamic_color))
                            Text(
                                stringResource(R.string.settings_dynamic_color_hint),
                                style = MaterialTheme.typography.bodySmall,
                            )
                        }
                        Switch(
                            checked = settings.dynamicColor,
                            onCheckedChange = { on -> onSettings { it.copy(dynamicColor = on) } },
                        )
                    }
                }
            }
        },
    )
}
