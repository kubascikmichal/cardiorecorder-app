package io.github.kubascikmichal.cardiorecorder.infrastructure

import io.github.kubascikmichal.cardiorecorder.core.application.StreamSource

/** Release builds have no demo data: only real headsets. */
object Demo {
    fun source(): StreamSource? = null
}
