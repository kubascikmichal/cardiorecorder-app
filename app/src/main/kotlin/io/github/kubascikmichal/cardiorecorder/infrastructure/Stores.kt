package io.github.kubascikmichal.cardiorecorder.infrastructure

import android.content.Context
import androidx.core.content.edit
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgLead
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgSetup
import io.github.kubascikmichal.cardiorecorder.core.ecg.Electrode
import io.github.kubascikmichal.cardiorecorder.core.ecg.Lead
import io.github.kubascikmichal.cardiorecorder.core.ecg.TwelveLeadSetup
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import org.json.JSONObject

/** Colour theme of the app; [SYSTEM] follows Android's dark-theme setting. */
enum class ThemeMode { SYSTEM, LIGHT, DARK }

/**
 * Personal preferences of whoever uses this tablet. The language is not here: it is Android's
 * per-app language (AppCompatDelegate), so it also shows in the system settings.
 */
data class UserSettings(
    val theme: ThemeMode = ThemeMode.SYSTEM,
    /** Android 12+: colours taken from the wallpaper instead of the app's own. */
    val dynamicColor: Boolean = true,
)

class SettingsStore(context: Context) {
    private val prefs = context.getSharedPreferences("user_settings", Context.MODE_PRIVATE)
    private val _settings = MutableStateFlow(load())
    val settings: StateFlow<UserSettings> = _settings.asStateFlow()

    private fun load() = UserSettings(
        theme = ThemeMode.entries.firstOrNull { it.name == prefs.getString("theme", null) } ?: ThemeMode.SYSTEM,
        dynamicColor = prefs.getBoolean("dynamic_color", true),
    )

    fun update(change: (UserSettings) -> UserSettings) {
        val next = change(_settings.value)
        prefs.edit {
            putString("theme", next.theme.name)
            putBoolean("dynamic_color", next.dynamicColor)
        }
        _settings.value = next
    }
}

/**
 * ECG setup per device: one lead (+ and − electrode) or the 12-lead wiring, stored by channel
 * label, not index, so a changed active-channel set cannot silently point at the wrong electrode.
 * Old entries (`{"plus", "minus"}`) still load as a single lead.
 */
class EcgSetupStore(context: Context) {
    private val prefs = context.getSharedPreferences("ecg_leads", Context.MODE_PRIVATE)

    fun save(sourceId: String, setup: EcgSetup, channels: List<String>) {
        val o = when (setup) {
            is EcgLead -> JSONObject().put("mode", "single").put("plus", channels[setup.plus])
                .put("minus", setup.minus?.let(channels::get) ?: JSONObject.NULL)
            is TwelveLeadSetup -> JSONObject().put("mode", "12")
                .put("electrodes", JSONObject(setup.labels(channels).mapKeys { it.key.name }))
                .put("detection", setup.detection.name)
        }
        prefs.edit { putString(sourceId, o.toString()) }
    }

    /** Saved setup that fits [channels], or null. */
    fun load(sourceId: String, channels: List<String>): EcgSetup? {
        val json = prefs.getString(sourceId, null) ?: return null
        return runCatching {
            val o = JSONObject(json)
            if (o.optString("mode") == "12") {
                val e = o.getJSONObject("electrodes")
                val map = e.keys().asSequence().mapNotNull { k ->
                    runCatching { Electrode.valueOf(k) }.getOrNull()?.let { it to e.getString(k) }
                }.toMap()
                val det = runCatching { Lead.valueOf(o.optString("detection")) }.getOrDefault(Lead.II)
                TwelveLeadSetup.fromLabels(map, channels, det)
            } else {
                val plus = channels.indexOf(o.getString("plus")).takeIf { it >= 0 } ?: return@runCatching null
                val minus = if (o.isNull("minus")) null else channels.indexOf(o.getString("minus")).takeIf { it >= 0 && it != plus }
                EcgLead(plus, minus)
            }
        }.getOrNull()
    }
}
