package io.github.kubascikmichal.cardiorecorder

import android.os.Build
import android.os.Bundle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.app.AppCompatDelegate
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.getValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.core.os.LocaleListCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import io.github.kubascikmichal.cardiorecorder.presentation.LanguageOption
import io.github.kubascikmichal.cardiorecorder.presentation.SYSTEM_LANGUAGE
import io.github.kubascikmichal.cardiorecorder.presentation.SettingsPanel
import io.github.kubascikmichal.cardiorecorder.infrastructure.ThemeMode
import android.graphics.Color
import androidx.activity.SystemBarStyle
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import io.github.kubascikmichal.cardiorecorder.presentation.AppFrame
import io.github.kubascikmichal.cardiorecorder.presentation.DevicesTab
import io.github.kubascikmichal.cardiorecorder.presentation.EcgTab
import io.github.kubascikmichal.cardiorecorder.presentation.RecordingControls
import io.github.kubascikmichal.cardiorecorder.presentation.RecordingsTab
import io.github.kubascikmichal.cardiorecorder.presentation.RecordingsViewModel
import io.github.kubascikmichal.cardiorecorder.infrastructure.RecordingService
import android.Manifest
import kotlinx.coroutines.launch
import io.github.kubascikmichal.cardiorecorder.presentation.EcgViewModel
import io.github.kubascikmichal.cardiorecorder.presentation.Tab
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import io.github.kubascikmichal.cardiorecorder.presentation.MainViewModel
import io.github.kubascikmichal.cardiorecorder.infrastructure.Bluetooth

private val LANGUAGE_TAGS = listOf("en", "sk", "de", "es")

class MainActivity : AppCompatActivity() {
    private val requestBluetooth =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { vm?.search() }
    private var vm: MainViewModel? = null

    /** The recording notification needs this on Android 13+; recording works without it. */
    private val requestNotifications = registerForActivityResult(ActivityResultContracts.RequestPermission()) {}

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val container = (application as CardioRecorderApp).container
        if (BuildConfig.DEBUG && intent.getBooleanExtra("demo", false)) container.useDemo()
        setContent {
            val model: MainViewModel = viewModel(factory = viewModelFactory {
                initializer { MainViewModel(container.sources, container.deviceControl) }
            })
            val ecg: EcgViewModel = viewModel(factory = viewModelFactory {
                initializer { EcgViewModel(container.sources.first(), container.ecgSetups, container.recorder::marker) }
            })
            vm = model
            val state by model.state.collectAsStateWithLifecycle()
            val recordingsVm: RecordingsViewModel = viewModel(factory = viewModelFactory {
                initializer { RecordingsViewModel(container.recordings, container.recorder.state, container.examplesReady) }
            })
            val ecgState by ecg.state.collectAsStateWithLifecycle()
            val recordingsState by recordingsVm.state.collectAsStateWithLifecycle()
            val recording by container.recorder.state.collectAsStateWithLifecycle()
            val batteries by container.batteryMonitor.batteries.collectAsStateWithLifecycle()
            var markerCount by rememberSaveable { mutableIntStateOf(0) }
            var tab by rememberSaveable { mutableStateOf(Tab.DEVICES) }
            val streams = state.streams.map { it.stream }
            // A headset streams to one screen at a time.
            fun switchTo(next: Tab) {
                if (next == tab) return
                when (tab) {
                    Tab.DEVICES -> model.stopAll()
                    Tab.ECG -> ecg.stop()
                    Tab.RECORDINGS -> {}
                }
                if (next == Tab.RECORDINGS) recordingsVm.refresh()
                tab = next
            }

            val settings by container.settings.settings.collectAsStateWithLifecycle()
            var language by remember { mutableStateOf(chosenLanguage()) }
            var showSettings by rememberSaveable { mutableStateOf(false) }
            val dark = when (settings.theme) {
                ThemeMode.SYSTEM -> isSystemInDarkTheme()
                ThemeMode.LIGHT -> false
                ThemeMode.DARK -> true
            }
            LaunchedEffect(dark) {
                // Status/navigation bar icons follow the app theme, not only the system one.
                val bars = if (dark) SystemBarStyle.dark(Color.TRANSPARENT)
                else SystemBarStyle.light(Color.TRANSPARENT, Color.TRANSPARENT)
                enableEdgeToEdge(statusBarStyle = bars, navigationBarStyle = bars)
            }
            val ctx = LocalContext.current
            val colors = when {
                settings.dynamicColor && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S ->
                    if (dark) dynamicDarkColorScheme(ctx) else dynamicLightColorScheme(ctx)
                dark -> darkColorScheme()
                else -> lightColorScheme()
            }
            MaterialTheme(colorScheme = colors) {
                if (showSettings) {
                    SettingsPanel(
                        languages = LANGUAGE_TAGS.map { LanguageOption(it, languageLabel(it)) },
                        currentLanguage = language,
                        settings = settings,
                        onLanguage = { tag ->
                            language = tag
                            // Stored by Android (also shown in system settings). The manifest declares
                            // configChanges=locale, so this updates the UI in place: no restart.
                            AppCompatDelegate.setApplicationLocales(LocaleListCompat.forLanguageTags(tag))
                        },
                        onSettings = container.settings::update,
                        onDismiss = { showSettings = false },
                    )
                }
                AppFrame(
                    runtimeInfo = stringResource(
                        R.string.runtime_info,
                        BuildConfig.VERSION_NAME,
                        Build.VERSION.RELEASE,
                        Build.VERSION.SDK_INT,
                        "${Build.MANUFACTURER} ${Build.MODEL}",
                        if (BuildConfig.HAS_BRAINACCESS_SDK) "✓" else "–",
                    ),
                    licences = licencesText,
                    onOpenSettings = { showSettings = true },
                    recording = {
                        RecordingControls(
                            state = recording,
                            onStart = { label, note ->
                                markerCount = 0
                                container.recorder.start(label, note)
                                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                                    requestNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
                                }
                                RecordingService.start(this@MainActivity)
                            },
                            onStop = {
                                container.appScope.launch {
                                    container.recorder.stop()
                                    RecordingService.stop(this@MainActivity)
                                }
                            },
                            onMarker = { container.recorder.marker("marker ${++markerCount}") },
                        )
                    },
                    tab = tab,
                    onTab = ::switchTo,
                ) { modifier ->
                    when (tab) {
                        Tab.DEVICES -> DevicesTab(
                            state = state,
                            canMeasureImpedance = model.canMeasureImpedance,
                            onSearch = model::search,
                            onSelect = model::select,
                            onGrantBluetooth = { requestBluetooth.launch(Bluetooth.requiredPermissions) },
                            onImpedance = model::startImpedance,
                            onStopImpedance = model::stopImpedance,
                            onSampleRate = model::setSampleRate,
                            modifier = modifier,
                            batteries = batteries,
                        )
                        Tab.RECORDINGS -> RecordingsTab(recordingsState, recordingsVm, modifier)
                        Tab.ECG -> EcgTab(
                            state = ecgState,
                            traces = ecg.traces,
                            ecgDevices = streams,
                            setupFor = ecg::setupFor,
                            onStart = ecg::start,
                            onStop = ecg::stop,
                            modifier = modifier,
                        )
                    }
                }
            }
        }
    }

    override fun onResume() {
        super.onResume()
        vm?.search() // user may have toggled Bluetooth or permissions in system settings
    }

    /** Licence texts bundled in assets/licenses/ (BrainAccessKit licence and third-party notices). */
    private val licencesText: String by lazy {
        val files = assets.list("licenses").orEmpty().sorted()
        val bundled = files.joinToString("\n\n────────\n\n") { name ->
            assets.open("licenses/$name").bufferedReader().use { it.readText() }
        }
        listOf(
            "${getString(R.string.app_name)} ${BuildConfig.VERSION_NAME}. Uses AndroidX, Jetpack Compose and Kotlin libraries " +
                "(Apache License 2.0).",
            bundled,
        ).filter { it.isNotBlank() }.joinToString("\n\n────────\n\n")
    }

    /** The in-app language, or [SYSTEM_LANGUAGE] when the app follows the system. */
    private fun chosenLanguage(): String =
        AppCompatDelegate.getApplicationLocales()[0]?.language?.takeIf { it in LANGUAGE_TAGS } ?: SYSTEM_LANGUAGE

    private fun languageLabel(tag: String): String = getString(
        when (tag) {
            "sk" -> R.string.lang_sk
            "de" -> R.string.lang_de
            "es" -> R.string.lang_es
            else -> R.string.lang_en
        },
    )
}
