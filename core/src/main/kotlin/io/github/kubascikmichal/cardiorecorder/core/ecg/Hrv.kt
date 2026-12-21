package io.github.kubascikmichal.cardiorecorder.core.ecg

import kotlin.math.abs
import kotlin.math.sqrt

/**
 * Time-domain heart-rate variability (Task Force of the ESC/NASPE, Circulation 1996) and the
 * Poincaré descriptors SD1/SD2. Values in ms and beats per minute.
 *
 * Short windows (< 2 min) give rough numbers; the UI says how many intervals were used.
 */
data class HrvSummary(
    /** RR intervals looked at, and how many of them were kept as normal-to-normal (NN). */
    val intervals: Int,
    val nnCount: Int,
    val meanHr: Double,
    val meanNn: Double,
    val sdnn: Double,
    val rmssd: Double,
    /** % of successive NN differences > 50 ms. */
    val pnn50: Double,
    val sd1: Double,
    val sd2: Double,
) {
    /** % of RR intervals rejected as artefacts (missed / extra beats, noise). */
    val artefactPct: Double get() = if (intervals == 0) 0.0 else 100.0 * (intervals - nnCount) / intervals
}

object Hrv {
    /** Physiological range of an RR interval (200–30 bpm). */
    const val MIN_RR = 0.3
    const val MAX_RR = 2.0

    /** An RR interval more than this fraction away from its neighbours' median is an artefact. */
    const val MAX_DEVIATION = 0.2

    /**
     * Which RR intervals (s) are normal-to-normal: inside [MIN_RR]..[MAX_RR] and within
     * [MAX_DEVIATION] of the median of up to 5 intervals around them.
     */
    fun normal(rr: List<Double>): BooleanArray = BooleanArray(rr.size) { i ->
        val x = rr[i]
        if (x !in MIN_RR..MAX_RR) return@BooleanArray false
        val around = (maxOf(0, i - 2)..minOf(rr.lastIndex, i + 2)).map { rr[it] }.filter { it in MIN_RR..MAX_RR }.sorted()
        val med = around[around.size / 2]
        abs(x - med) <= MAX_DEVIATION * med
    }

    /** Null with fewer than 3 NN intervals. */
    fun summary(rr: List<Double>): HrvSummary? {
        val ok = normal(rr)
        val nn = rr.filterIndexed { i, _ -> ok[i] }.map { it * 1000 }
        if (nn.size < 3) return null
        val mean = nn.average()
        val sdnn = sqrt(nn.sumOf { (it - mean) * (it - mean) } / (nn.size - 1))
        // Successive differences only between neighbouring intervals that are both NN.
        val diffs = (1 until rr.size).filter { ok[it] && ok[it - 1] }.map { (rr[it] - rr[it - 1]) * 1000 }
        val rmssd = if (diffs.isEmpty()) Double.NaN else sqrt(diffs.sumOf { it * it } / diffs.size)
        val pnn50 = if (diffs.isEmpty()) Double.NaN else 100.0 * diffs.count { abs(it) > 50 } / diffs.size
        val sdDiff = if (diffs.size < 2) Double.NaN else {
            val m = diffs.average()
            sqrt(diffs.sumOf { (it - m) * (it - m) } / (diffs.size - 1))
        }
        val sd1 = sdDiff / sqrt(2.0)
        val sd2 = sqrt((2 * sdnn * sdnn - sd1 * sd1).coerceAtLeast(0.0))
        return HrvSummary(
            intervals = rr.size,
            nnCount = nn.size,
            meanHr = 60_000 / mean,
            meanNn = mean,
            sdnn = sdnn,
            rmssd = rmssd,
            pnn50 = pnn50,
            sd1 = sd1,
            sd2 = sd2,
        )
    }
}
