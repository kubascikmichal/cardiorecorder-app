package io.github.kubascikmichal.cardiorecorder.infrastructure

import android.content.Context
import io.github.kubascikmichal.cardiorecorder.core.application.Availability
import io.github.kubascikmichal.cardiorecorder.core.application.Availability.Reason
import io.github.kubascikmichal.cardiorecorder.core.application.StreamSource
import io.github.kubascikmichal.cardiorecorder.core.domain.DiscoveredStream
import io.github.kubascikmichal.cardiorecorder.core.domain.SampleChunk
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.emptyFlow

/**
 * Placeholder used when BrainAccessKit is not in `app/libs/` (e.g. CI without the SDK secret).
 * The real adapter is `src/brainaccess/kotlin/.../BrainAccessSdkSource.kt`.
 */
@Suppress("UNUSED_PARAMETER")
class BrainAccessSdkSource(context: Context) : StreamSource {
    override val id = "brainaccess"

    override fun availability(): Availability = Availability.Unavailable(Reason.SDK_MISSING)

    override suspend fun discover(timeoutMs: Long): List<DiscoveredStream> = emptyList()

    override fun open(stream: DiscoveredStream): Flow<SampleChunk> = emptyFlow()
}
