package io.github.kubascikmichal.cardiorecorder.core.ecg

import kotlin.math.ln
import kotlin.math.sqrt

/**
 * How irregular a run of RR intervals is, after Dash et al., "Automatic real time detection of
 * atrial fibrillation", Ann Biomed Eng 2009: normalised RMSSD, Shannon entropy of the RR
 * histogram, and the turning-point ratio (TPR, a test of randomness). All three must point to
 * a random sequence: breathing variation is smooth (few turning points) and alternating ectopy
 * (bigeminy) has too many.
 */
data class RhythmIrregularity(
    val intervals: Int,
    /** RMSSD / mean RR. */
    val nRmssd: Double,
    /** Shannon entropy of a 16-bin RR histogram, 0..1. */
    val entropy: Double,
    val turningPoints: Int,
    /** Range of turning points expected from a random sequence of this length (mean ± 2 SD). */
    val tpRandom: ClosedFloatingPointRange<Double>,
) {
    val irregular: Boolean
        get() = nRmssd > Rhythm.N_RMSSD && entropy > Rhythm.ENTROPY && turningPoints.toDouble() in tpRandom
}

object Rhythm {
    const val N_RMSSD = 0.10
    const val ENTROPY = 0.70
    const val MIN_INTERVALS = 32
    const val WINDOW = 64

    /** Null with fewer than [MIN_INTERVALS] intervals; uses the last [WINDOW]. */
    fun irregularity(rrAll: List<Double>): RhythmIrregularity? {
        val rr = rrAll.takeLast(WINDOW).filter { it in Hrv.MIN_RR..Hrv.MAX_RR * 1.5 }
        if (rr.size < MIN_INTERVALS) return null
        val n = rr.size
        var tp = 0
        for (i in 1 until n - 1) {
            if ((rr[i] > rr[i - 1] && rr[i] > rr[i + 1]) || (rr[i] < rr[i - 1] && rr[i] < rr[i + 1])) tp++
        }
        val mu = (2.0 * n - 4) / 3
        val sd = sqrt((16.0 * n - 29) / 90)
        // Outliers (single missed or extra beats) out before RMSSD and entropy: the 1/16 shortest and longest.
        val cut = n / 16
        val sorted = rr.sorted()
        val lo = sorted[cut]; val hi = sorted[n - 1 - cut]
        val kept = rr.filter { it in lo..hi }
        val mean = kept.average()
        val diffs = (1 until kept.size).map { kept[it] - kept[it - 1] }
        val rmssd = sqrt(diffs.sumOf { it * it } / diffs.size.coerceAtLeast(1))
        val bins = IntArray(16)
        val span = (hi - lo).takeIf { it > 0 } ?: 1.0
        kept.forEach { bins[((it - lo) / span * 16).toInt().coerceIn(0, 15)]++ }
        val entropy = -bins.filter { it > 0 }.sumOf { val p = it.toDouble() / kept.size; p * ln(p) } / ln(16.0)
        return RhythmIrregularity(n, rmssd / mean, entropy, tp, (mu - 2 * sd)..(mu + 2 * sd))
    }
}
