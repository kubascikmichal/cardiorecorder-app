package io.github.kubascikmichal.cardiorecorder.core.recording

import io.github.kubascikmichal.cardiorecorder.core.domain.DiscoveredStream
import io.github.kubascikmichal.cardiorecorder.core.domain.SampleChunk
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import java.io.File
import java.io.FileOutputStream
import java.security.MessageDigest
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter

/** One stream of a recording, as listed in `session.json`. */
data class RecordedStream(
    val name: String,
    val type: String,
    val sourceId: String,
    val channels: Int,
    val srate: Double,
    val samples: Long,
)

/**
 * Summary of a recording (`session.json`). Derived from the XDF file, so it can always be rebuilt
 * from it ([fromXdf]); the XDF is the source of truth.
 */
data class SessionInfo(
    val id: String,
    val label: String,
    val note: String,
    /** ISO-8601 with offset, wall clock at the start. */
    val created: String,
    val status: Status,
    val software: String,
    val device: String,
    val durationSeconds: Double,
    val streams: List<RecordedStream>,
    val bytes: Long,
    val sha256: String,
    val markers: Int,
) {
    enum class Status { RECORDING, FINISHED, INTERRUPTED }

    fun toJson(): String = buildString {
        fun str(s: String) = "\"" + s.replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", "\\n").replace("\r", "") + "\""
        append("{\n")
        append("  \"id\": ").append(str(id)).append(",\n")
        append("  \"label\": ").append(str(label)).append(",\n")
        append("  \"note\": ").append(str(note)).append(",\n")
        append("  \"created\": ").append(str(created)).append(",\n")
        append("  \"status\": ").append(str(status.name.lowercase())).append(",\n")
        append("  \"software\": ").append(str(software)).append(",\n")
        append("  \"device\": ").append(str(device)).append(",\n")
        append("  \"duration_s\": ").append("%.3f".format(java.util.Locale.ROOT, durationSeconds)).append(",\n")
        append("  \"file\": \"").append(Recorder.XDF_NAME).append("\",\n")
        append("  \"bytes\": ").append(bytes).append(",\n")
        append("  \"sha256\": ").append(str(sha256)).append(",\n")
        append("  \"markers\": ").append(markers).append(",\n")
        append("  \"streams\": [")
        append(streams.joinToString(",") {
            "\n    {\"name\": ${str(it.name)}, \"type\": ${str(it.type)}, \"source_id\": ${str(it.sourceId)}, " +
                "\"channels\": ${it.channels}, \"srate\": ${it.srate}, \"samples\": ${it.samples}}"
        })
        append("\n  ]\n}\n")
    }

    companion object {
        /** Rebuilds the summary of [dir] from its XDF (e.g. after the app was killed while recording). */
        fun fromXdf(dir: File, status: Status): SessionInfo {
            val file = File(dir, Recorder.XDF_NAME)
            val xdf = file.inputStream().use { XdfReader.read(it) }
            val head = runCatching { parseXml(xdf.fileHeaderXml).child("neurorehab") }.getOrNull()
            fun h(tag: String) = head?.child(tag)?.textContent.orEmpty()
            val start = h("clock_at_start").toDoubleOrNull()
            val numeric = xdf.streams.filter { it.info.format != ChannelFormat.STRING }
            val end = xdf.streams.mapNotNull { it.timestamps.lastOrNull() }.maxOrNull()
            val markerStream = xdf.streams.firstOrNull { it.info.type == MARKER_TYPE }
            return SessionInfo(
                id = h("id").ifEmpty { dir.name },
                label = h("label"),
                note = h("note"),
                created = h("created"),
                status = if (status == Status.INTERRUPTED || xdf.truncated) Status.INTERRUPTED else status,
                software = h("software"),
                device = h("device"),
                durationSeconds = if (start != null && end != null) (end - start).coerceAtLeast(0.0) else 0.0,
                streams = numeric.map {
                    RecordedStream(it.info.name, it.info.type, it.info.sourceId, it.info.channelCount, it.info.nominalSrate, it.sampleCount.toLong())
                },
                bytes = file.length(),
                sha256 = sha256(file),
                markers = markerStream?.sampleCount ?: 0,
            )
        }

        fun sha256(file: File): String {
            val md = MessageDigest.getInstance("SHA-256")
            file.inputStream().use { inp ->
                val buf = ByteArray(1 shl 16)
                while (true) { val n = inp.read(buf); if (n < 0) break; md.update(buf, 0, n) }
            }
            return md.digest().joinToString("") { "%02x".format(it) }
        }
    }
}

const val MARKER_TYPE = "Markers"

/**
 * Records every chunk handed to [record] (all streams open anywhere in the app) plus [marker]s into
 * one XDF file per recording: `root/<id>/recording.xdf` and its summary `session.json`.
 *
 * [record] and [marker] never block: data goes through a queue to one writer coroutine on [io],
 * which flushes at least once per second (a crash loses at most ~1 s). Stream headers are written
 * when a stream first delivers data; a stream whose channels or rate change becomes a
 * new XDF stream. Clock offsets (0: one clock) every 5 s per stream.
 */
class Recorder(
    private val root: File,
    private val scope: CoroutineScope,
    /** XDF header of a stream (channel units, ECG lead, …). */
    private val describe: (DiscoveredStream) -> XdfStreamInfo,
    private val software: String = "",
    private val device: String = "",
    private val io: CoroutineDispatcher = Dispatchers.IO,
    /** Seconds on the same monotonic clock as the sample timestamps. */
    private val clock: () -> Double = { System.nanoTime() / 1e9 },
    private val now: () -> ZonedDateTime = { ZonedDateTime.now() },
) {
    data class StreamStat(val name: String, val type: String, val samples: Long, val lastTime: Double)

    sealed interface State {
        data object Idle : State
        data class Active(
            val id: String,
            val label: String,
            val startClock: Double,
            val streams: List<StreamStat> = emptyList(),
            val bytes: Long = 0,
            val markers: Int = 0,
        ) : State
    }

    private sealed interface Msg {
        class Data(val stream: DiscoveredStream, val chunk: SampleChunk) : Msg
        class Marker(val time: Double, val text: String) : Msg
        class Stop(val done: CompletableDeferred<SessionInfo>) : Msg
    }

    private val _state = MutableStateFlow<State>(State.Idle)
    val state: StateFlow<State> = _state.asStateFlow()

    @Volatile private var queue: Channel<Msg>? = null
    private val lock = Any()

    val recordingsDir: File get() = File(root, "recordings")

    /** Starts a new recording; returns its id. No-op (returns the current id) if one is running. */
    fun start(label: String = "", note: String = ""): String = synchronized(lock) {
        (state.value as? State.Active)?.let { return it.id }
        val time = now()
        var id = time.format(DateTimeFormatter.ofPattern("yyyyMMdd-HHmmss"))
        while (File(recordingsDir, id).exists()) id += "b"
        val dir = File(recordingsDir, id).apply { mkdirs() }
        val startClock = clock()
        val header = "<?xml version=\"1.0\"?><info><version>1.0</version><neurorehab>" +
            "<id>${Xdf.escape(id)}</id><label>${Xdf.escape(label)}</label><note>${Xdf.escape(note)}</note>" +
            "<created>${time.format(DateTimeFormatter.ISO_OFFSET_DATE_TIME)}</created>" +
            "<software>${Xdf.escape(software)}</software><device>${Xdf.escape(device)}</device>" +
            "<clock_at_start>$startClock</clock_at_start></neurorehab></info>"
        val q = Channel<Msg>(Channel.UNLIMITED)
        queue = q
        val started = State.Active(id, label, startClock)
        _state.value = started
        val pending = SessionInfo(
            id, label, note, time.format(DateTimeFormatter.ISO_OFFSET_DATE_TIME), SessionInfo.Status.RECORDING,
            software, device, 0.0, emptyList(), 0, "", 0,
        )
        File(dir, SESSION_NAME).writeText(pending.toJson())
        scope.launch(io) { write(dir, header, q, started, pending) }
        marker("recording_start")
        id
    }

    /** Hands one chunk of [stream] to the recording; ignored when idle. Thread-safe, non-blocking. */
    fun record(stream: DiscoveredStream, chunk: SampleChunk) {
        queue?.trySend(Msg.Data(stream, chunk))
    }

    /** Event marker at the current time; ignored when idle. */
    fun marker(text: String) {
        queue?.trySend(Msg.Marker(clock(), text))
    }

    /** Finishes the file (footers, hash, summary). Null if nothing was recording. */
    suspend fun stop(): SessionInfo? {
        val q = synchronized(lock) {
            val q = queue ?: return null
            q.trySend(Msg.Marker(clock(), "recording_stop"))
            queue = null
            q
        }
        val done = CompletableDeferred<SessionInfo>()
        q.send(Msg.Stop(done))
        q.close()
        return done.await().also { _state.value = State.Idle }
    }

    /**
     * Recordings left in status "recording" by a killed app (not the one running now):
     * rebuilds their summary from the XDF and marks them interrupted. Call at app start.
     */
    fun recoverInterrupted(isRecording: (String) -> Boolean = { id -> (state.value as? State.Active)?.id == id }) {
        recordingsDir.listFiles()?.filter { it.isDirectory && !isRecording(it.name) }?.forEach { dir ->
            val json = File(dir, SESSION_NAME)
            if (json.exists() && json.readText().contains("\"status\": \"recording\"") && File(dir, XDF_NAME).exists()) {
                runCatching { json.writeText(SessionInfo.fromXdf(dir, SessionInfo.Status.INTERRUPTED).toJson()) }
            }
        }
    }

    private class Track(val id: Int, val info: XdfStreamInfo, var samples: Long = 0, var last: Double = Double.NaN, var lastOffset: Double = Double.NaN)

    private suspend fun write(dir: File, header: String, q: Channel<Msg>, started: State.Active, pending: SessionInfo) {
        val file = File(dir, XDF_NAME)
        val out = FileOutputStream(file).buffered(1 shl 16)
        val w = XdfWriter(out, header)
        val markerId = w.addStream(XdfStreamInfo("CardioRecorder markers", MARKER_TYPE, 1, 0.0, ChannelFormat.STRING, "cardiorecorder-markers-$device", hostname = device))
        w.clockOffset(markerId, started.startClock)
        val tracks = LinkedHashMap<String, Track>()
        var markers = 0
        var lastFlush = clock() - 1.0
        fun publish() {
            _state.value = started.copy(
                streams = tracks.values.map { StreamStat(it.info.name, it.info.type, it.samples, it.last) },
                bytes = w.bytesWritten,
                markers = markers,
            )
        }
        for (msg in q) {
            when (msg) {
                is Msg.Data -> {
                    val s = msg.stream
                    val c = msg.chunk
                    if (c.channelCount != s.channelCount || c.sampleCount == 0) continue
                    val key = s.sourceId + "|" + s.channelLabels.joinToString(",") + "|" + s.nominalSrate
                    val t = tracks.getOrPut(key) {
                        val info = describe(s)
                        Track(w.addStream(info), info).also { w.clockOffset(it.id, c.timestamps.first()) }
                    }
                    w.samples(t.id, c.timestamps, c.data)
                    t.samples += c.sampleCount
                    t.last = c.timestamps.last()
                    if (t.lastOffset.isNaN() || t.last - t.lastOffset >= CLOCK_OFFSET_EVERY) {
                        w.clockOffset(t.id, t.last); t.lastOffset = t.last
                    }
                }
                is Msg.Marker -> {
                    w.markers(markerId, doubleArrayOf(msg.time), listOf(msg.text)); markers++
                }
                is Msg.Stop -> {
                    w.clockOffset(markerId, clock())
                    w.close()
                    val end = (tracks.values.map { it.last } + clock()).filter { !it.isNaN() }.max()
                    val info = pending.copy(
                        status = SessionInfo.Status.FINISHED,
                        durationSeconds = end - started.startClock,
                        streams = tracks.values.map {
                            RecordedStream(it.info.name, it.info.type, it.info.sourceId, it.info.channelCount, it.info.nominalSrate, it.samples)
                        },
                        bytes = file.length(),
                        sha256 = SessionInfo.sha256(file),
                        markers = markers,
                    )
                    File(dir, SESSION_NAME).writeText(info.toJson())
                    msg.done.complete(info)
                    return
                }
            }
            val t = clock()
            if (t - lastFlush >= 1.0) {
                w.flush(); lastFlush = t
                publish()
            }
        }
    }

    companion object {
        const val XDF_NAME = "recording.xdf"
        const val SESSION_NAME = "session.json"
        const val CLOCK_OFFSET_EVERY = 5.0
    }
}
