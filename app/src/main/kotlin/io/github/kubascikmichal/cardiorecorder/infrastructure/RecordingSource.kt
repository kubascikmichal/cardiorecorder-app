package io.github.kubascikmichal.cardiorecorder.infrastructure

import io.github.kubascikmichal.cardiorecorder.core.application.StreamSource
import io.github.kubascikmichal.cardiorecorder.core.domain.DiscoveredStream
import io.github.kubascikmichal.cardiorecorder.core.domain.SampleChunk
import io.github.kubascikmichal.cardiorecorder.core.recording.Recorder
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.onEach

/**
 * Passes every chunk of every opened stream to the [recorder] as well (ignored when it is idle),
 * so whatever any screen shows is what gets recorded.
 */
class RecordingSource(private val inner: StreamSource, private val recorder: Recorder) : StreamSource by inner {
    override fun open(stream: DiscoveredStream): Flow<SampleChunk> =
        inner.open(stream).onEach { recorder.record(stream, it) }
}
