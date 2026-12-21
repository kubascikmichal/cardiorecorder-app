package io.github.kubascikmichal.cardiorecorder.infrastructure

import android.content.Context
import android.content.Intent
import androidx.core.content.FileProvider
import io.github.kubascikmichal.cardiorecorder.R
import io.github.kubascikmichal.cardiorecorder.core.recording.RecordedStream
import io.github.kubascikmichal.cardiorecorder.core.recording.Recorder
import io.github.kubascikmichal.cardiorecorder.core.recording.SessionInfo
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfFile
import io.github.kubascikmichal.cardiorecorder.core.recording.XdfReader
import io.github.kubascikmichal.cardiorecorder.core.simulation.ExampleRecordings
import org.json.JSONObject
import java.io.File

/**
 * Recordings on this tablet (`files/recordings/<id>/`): list, load, delete, share. Plus the
 * read-only example recordings (`files/examples/<id>/`, ids `example-…`).
 */
class RecordingsRepository(
    private val context: Context,
    private val recorder: Recorder,
    private val examplesDir: File,
) {
    private val root: File get() = recorder.recordingsDir

    /** Newest first. Folders without a readable summary are skipped. */
    fun list(): List<SessionInfo> = read(root).sortedByDescending { it.id }

    /** The examples, in their fixed order. */
    fun examples(): List<SessionInfo> =
        ExampleRecordings.Example.entries.mapNotNull { e -> read(examplesDir).firstOrNull { it.id == e.id } }

    private fun read(dir: File): List<SessionInfo> =
        dir.listFiles()?.filter { it.isDirectory }?.mapNotNull { d ->
            runCatching { parse(File(d, Recorder.SESSION_NAME).readText()) }.getOrNull()
        }.orEmpty()

    fun load(id: String): XdfFile = File(dir(id), Recorder.XDF_NAME).inputStream().use { XdfReader.read(it) }

    fun delete(id: String) {
        require(!isExample(id)) { "examples can't be deleted" }
        dir(id).deleteRecursively()
    }

    /** Share sheet with the XDF and its summary (e.g. to a cloud drive or e-mail, chosen by the user). */
    fun shareIntent(id: String, title: String): Intent {
        val authority = context.packageName + ".files"
        val uris = listOf(Recorder.XDF_NAME, Recorder.SESSION_NAME).map {
            FileProvider.getUriForFile(context, authority, File(dir(id), it))
        }
        val send = Intent(Intent.ACTION_SEND_MULTIPLE).apply {
            type = "application/octet-stream"
            putParcelableArrayListExtra(Intent.EXTRA_STREAM, ArrayList(uris))
            putExtra(Intent.EXTRA_SUBJECT, "${context.getString(R.string.app_name)} $id")
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        return Intent.createChooser(send, title)
    }

    private fun dir(id: String): File {
        val base = if (isExample(id)) examplesDir else root
        val d = File(base, id)
        require(d.canonicalPath.startsWith(base.canonicalPath + File.separator)) { "bad recording id $id" }
        return d
    }

    companion object {
        fun isExample(id: String) = id.startsWith("example-")
    }

    private fun parse(json: String): SessionInfo {
        val o = JSONObject(json)
        val streams = o.optJSONArray("streams")
        return SessionInfo(
            id = o.getString("id"),
            label = o.optString("label"),
            note = o.optString("note"),
            created = o.optString("created"),
            status = SessionInfo.Status.entries.firstOrNull { it.name.equals(o.optString("status"), true) } ?: SessionInfo.Status.INTERRUPTED,
            software = o.optString("software"),
            device = o.optString("device"),
            durationSeconds = o.optDouble("duration_s", 0.0),
            streams = List(streams?.length() ?: 0) { i ->
                val s = streams!!.getJSONObject(i)
                RecordedStream(s.optString("name"), s.optString("type"), s.optString("source_id"), s.optInt("channels"), s.optDouble("srate"), s.optLong("samples"))
            },
            bytes = o.optLong("bytes"),
            sha256 = o.optString("sha256"),
            markers = o.optInt("markers"),
        )
    }
}
