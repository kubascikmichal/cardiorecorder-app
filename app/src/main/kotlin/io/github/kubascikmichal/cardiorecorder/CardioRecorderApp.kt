package io.github.kubascikmichal.cardiorecorder

import android.app.Application
import android.content.Context
import android.os.Build
import io.github.kubascikmichal.cardiorecorder.core.application.DeviceControl
import io.github.kubascikmichal.cardiorecorder.core.application.StreamSource
import io.github.kubascikmichal.cardiorecorder.core.domain.DiscoveredStream
import io.github.kubascikmichal.cardiorecorder.core.recording.ChannelFormat
import io.github.kubascikmichal.cardiorecorder.core.recording.Recorder
import io.github.kubascikmichal.cardiorecorder.core.recording.StreamDescription
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfChannel
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfStreamInfo
import io.github.kubascikmichal.cardiorecorder.core.application.HeadsetBatteries
import io.github.kubascikmichal.cardiorecorder.infrastructure.BatteryMonitor
import io.github.kubascikmichal.cardiorecorder.infrastructure.BrainAccessSdkSource
import io.github.kubascikmichal.cardiorecorder.infrastructure.Demo
import io.github.kubascikmichal.cardiorecorder.infrastructure.EcgSetupStore
import io.github.kubascikmichal.cardiorecorder.infrastructure.RecordingSource
import io.github.kubascikmichal.cardiorecorder.infrastructure.RecordingsRepository
import io.github.kubascikmichal.cardiorecorder.infrastructure.SettingsStore
import io.github.kubascikmichal.cardiorecorder.core.simulation.ExampleRecordings
import java.io.File
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/** Composition root. The only place that picks implementations. */
class AppContainer(context: Context) {
    /** Lives as long as the process: recordings must not stop with a screen. */
    val appScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    val settings = SettingsStore(context)
    val ecgSetups = EcgSetupStore(context)

    val recorder = Recorder(
        root = context.filesDir,
        scope = appScope,
        describe = ::describe,
        software = "${context.getString(R.string.app_name)} Android ${BuildConfig.VERSION_NAME}",
        device = "${Build.MANUFACTURER} ${Build.MODEL}",
    )

    /** Read-only showcase recordings, written at first start (see [ExampleRecordings]). */
    private val examplesDir = File(context.filesDir, "examples")

    val recordings = RecordingsRepository(context, recorder, examplesDir)

    private val _examplesReady = MutableStateFlow(0)
    val examplesReady: StateFlow<Int> = _examplesReady.asStateFlow()

    private val brainAccess = BrainAccessSdkSource(context)

    /** Battery of the connected headsets, measured in the background as long as the app runs. */
    val batteryMonitor = BatteryMonitor(context, appScope)

    /** Every stream opened through these sources is also recorded while a recording runs. */
    var sources: List<StreamSource> = listOf(RecordingSource(brainAccess, recorder))
        private set

    /** Null when the build has no BrainAccess SDK (and in demo mode). */
    var deviceControl: DeviceControl? = (brainAccess as StreamSource) as? DeviceControl
        private set

    init {
        batteryMonitor.watch(brainAccess as? HeadsetBatteries)
        // Recordings cut by a crash or a killed app: rebuild their summary, mark them interrupted.
        appScope.launch(Dispatchers.IO) { recorder.recoverInterrupted() }
        appScope.launch(Dispatchers.IO) {
            runCatching { ExampleRecordings.ensure(examplesDir) }
            _examplesReady.value++
        }
    }

    /** Debug builds only: synthetic headsets instead of Bluetooth (see infrastructure/Demo.kt). */
    fun useDemo(): Boolean {
        val demo = Demo.source() ?: return false
        sources = listOf(RecordingSource(demo, recorder))
        batteryMonitor.watch(demo as? HeadsetBatteries)
        deviceControl = null
        return true
    }

    /**
     * XDF header of a recorded stream: labelled channels in µV and the lead or 12-lead wiring,
     * which the offline analysis needs.
     */
    private fun describe(s: DiscoveredStream): XdfStreamInfo {
        val unit = if (s.unit in setOf("uV", "µV")) "microvolts" else s.unit
        val extra = StreamDescription.xml(
            model = s.origin,
            channels = s.channelLabels,
            ecg = ecgSetups.load(s.sourceId, s.channelLabels),
        )
        return XdfStreamInfo(
            name = s.name,
            type = "ECG",
            channelCount = s.channelCount,
            nominalSrate = s.nominalSrate,
            format = ChannelFormat.FLOAT32,
            sourceId = s.sourceId,
            channels = s.channelLabels.map { XdfChannel(it, unit, "ECG") },
            descXml = extra,
            createdAt = System.nanoTime() / 1e9,
            hostname = "${Build.MANUFACTURER} ${Build.MODEL}",
        )
    }
}

class CardioRecorderApp : Application() {
    lateinit var container: AppContainer
        private set

    override fun onCreate() {
        super.onCreate()
        container = AppContainer(this)
    }
}
