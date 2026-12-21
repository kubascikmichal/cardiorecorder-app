package io.github.kubascikmichal.cardiorecorder.core.ecg

import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cbrt
import kotlin.math.roundToInt
import kotlin.math.sqrt

/**
 * One beat cut out of the measurement-filtered leads (0.05–40 Hz, so ST levels are kept):
 * [leads] hold [BeatWindow.PRE_S] before and [BeatWindow.POST_S] after the R peak at index [r].
 */
class BeatWindow(val time: Double, val rr: Double?, val leads: Array<FloatArray>, val r: Int) {
    companion object {
        const val PRE_S = 0.40
        const val POST_S = 0.60
    }
}

/** Per-lead numbers of a median beat; amplitudes in µV against the PR-segment (isoelectric) level. */
data class LeadMeasurement(
    val lead: String,
    val rAmp: Double,
    val sAmp: Double,
    /** R − |S|: sign of the main QRS deflection, used for the axis. */
    val qrsNet: Double,
    /** ST level at the J point (QRS end) and 60 ms after it. */
    val stJ: Double,
    val st60: Double,
    val tAmp: Double,
    val pAmp: Double,
)

/**
 * Measurements of the median beat of a stretch of normal beats (usually the last 10 s), as in a
 * resting 12-lead ECG. Times in ms, amplitudes in µV, axes in degrees. Null where a wave
 * wasn't found. Computer measurements, to be checked by a qualified reader.
 */
data class EcgMeasurements(
    /** End of the stretch (stream clock, s). */
    val time: Double,
    val beatsUsed: Int,
    val rrMs: Double,
    val heartRate: Double,
    /**
     * False when the RR intervals vary too much (e.g. atrial fibrillation): a median beat then
     * mixes in neighbouring beats and fibrillatory waves, so PR, QT/QTc and ST are not measured.
     */
    val regular: Boolean = true,
    val pWave: Boolean,
    val prMs: Double?,
    val pDurationMs: Double?,
    val qrsMs: Double,
    val qtMs: Double?,
    val qtcBazettMs: Double?,
    val qtcFridericiaMs: Double?,
    /** Frontal-plane axes from leads I and aVF (12-lead only). */
    val pAxis: Double?,
    val qrsAxis: Double?,
    val tAxis: Double?,
    val leads: List<LeadMeasurement>,
    /** Sokolow–Lyon index S(V1) + max R(V5, V6), µV (12-lead only). */
    val sokolowLyon: Double?,
    /** Largest QRS peak-to-peak of the six limb leads, µV (12-lead only). */
    val limbQrsMaxPtp: Double?,
    /** Median beats per lead with the isoelectric level subtracted, for plotting. */
    val median: List<FloatArray>,
    val fs: Double,
    /** Sample indices in [median]: R peak, P onset, QRS onset, QRS end (J), T end. */
    val rIndex: Int,
    val pOnset: Int?,
    val qrsOnset: Int,
    val qrsEnd: Int,
    val tEnd: Int?,
)

/** Wave boundaries of beats and median beats; works on 1 to 12 leads. */
object Delineation {
    private const val QRS_THRESHOLD = 0.08
    private const val GAP_S = 0.016

    /** Spatial velocity |dx/dt| over all leads (µV/s), central differences. */
    fun spatialVelocity(leads: List<FloatArray>, fs: Double): DoubleArray {
        val n = leads[0].size
        val sv = DoubleArray(n)
        for (i in 1 until n - 1) {
            var s = 0.0
            for (x in leads) { val d = (x[i + 1] - x[i - 1]).toDouble(); s += d * d }
            sv[i] = sqrt(s) / 2 * fs
        }
        return sv
    }

    /**
     * QRS onset and end around the R peak at [r]: the stretch where the spatial velocity is above
     * 8 % of its QRS maximum (or 4× its 20th percentile, whatever is higher), allowing gaps of 16 ms
     * where single leads pass through a peak. Null if there's no QRS.
     */
    fun qrs(leads: List<FloatArray>, r: Int, fs: Double): IntRange? {
        val sv = spatialVelocity(leads, fs)
        val n = sv.size
        val near = (0.06 * fs).roundToInt()
        val reach = (0.20 * fs).roundToInt()
        val gap = maxOf(2, (GAP_S * fs).roundToInt())
        val a = (r - near).coerceAtLeast(1); val b = (r + near).coerceAtMost(n - 2)
        if (a > b) return null
        var pk = a
        for (i in a..b) if (sv[i] > sv[pk]) pk = i
        if (sv[pk] <= 0) return null
        val floor = sv.copyOfRange(1, n - 1).also { it.sort() }.let { it[it.size / 5] }
        val thr = maxOf(QRS_THRESHOLD * sv[pk], 4 * floor)
        var on = pk
        for (k in pk downTo (r - reach).coerceAtLeast(1)) {
            if (sv[k] >= thr) on = k else if (on - k > gap) break
        }
        var off = pk
        for (k in pk..(r + reach).coerceAtMost(n - 2)) {
            if (sv[k] >= thr) off = k else if (k - off > gap) break
        }
        return on..off
    }

    /** Mean of [x] over [from, to) (clamped). */
    fun mean(x: FloatArray, from: Int, to: Int): Double {
        val a = from.coerceIn(0, x.size - 1); val b = to.coerceIn(a + 1, x.size)
        var s = 0.0
        for (i in a until b) s += x[i]
        return s / (b - a)
    }

    /**
     * T-wave end by the tangent method: the steepest slope after the T peak, extended to the
     * isoelectric level [iso]. Searches between [from] and [to]. Null if the T wave is under 100 µV.
     */
    fun tEnd(x: FloatArray, iso: Double, from: Int, to: Int): Double? {
        val a = from.coerceIn(0, x.size - 3); val b = to.coerceIn(a + 2, x.size - 3)
        var pk = a
        for (i in a..b) if (abs(x[i] - iso) > abs(x[pk] - iso)) pk = i
        val amp = x[pk] - iso
        if (abs(amp) < MIN_T_UV) return null
        var best = 0.0; var k = -1
        for (i in maxOf(pk, 2)..b) {
            val d = (x[i + 2] - x[i - 2]) / 4.0 // per sample, smoothed
            if (d * amp < 0 && abs(d) > best) { best = abs(d); k = i }
        }
        if (k < 0) return null
        val slope = (x[k + 2] - x[k - 2]) / 4.0
        val end = k + (iso - x[k]) / slope
        return end.takeIf { it > pk && it < x.size - 1 }
    }

    const val MIN_T_UV = 100.0
}

object MedianBeat {
    /**
     * Median beat of [beats] (all from the same leads) and its measurements. [leadNames] name the
     * leads, [standard] gives their standard meaning when known (12-lead). [good] marks leads with
     * usable signal; the others are left out of the wave boundaries.
     */
    fun measure(
        beats: List<BeatWindow>,
        fs: Double,
        leadNames: List<String>,
        standard: List<Lead>?,
        good: BooleanArray = BooleanArray(leadNames.size) { true },
        detectionLead: Int = 0,
        regular: Boolean = true,
    ): EcgMeasurements? {
        if (beats.isEmpty() || good.none { it }) return null
        val nLeads = leadNames.size
        val r = beats[0].r
        val n = beats[0].leads[0].size
        // Each beat relative to its own PR-segment level, then the median per sample.
        val isoA = r - (0.08 * fs).roundToInt(); val isoB = r - (0.06 * fs).roundToInt()
        val col = DoubleArray(beats.size)
        val median = List(nLeads) { l ->
            val levels = beats.map { Delineation.mean(it.leads[l], isoA, isoB + 1) }
            FloatArray(n) { i ->
                for (b in beats.indices) col[b] = beats[b].leads[l][i] - levels[b]
                col.sort()
                (if (col.size % 2 == 1) col[col.size / 2] else (col[col.size / 2 - 1] + col[col.size / 2]) / 2).toFloat()
            }
        }
        val use = median.filterIndexed { l, _ -> good[l] }
        val qrs = Delineation.qrs(use, r, fs) ?: return null
        val on = qrs.first; val off = qrs.last
        val ms = 1000.0 / fs

        // Isoelectric level per lead: PR segment just before QRS onset; then measure against it.
        val iso = DoubleArray(nLeads) { l -> Delineation.mean(median[l], on - (0.030 * fs).roundToInt(), on - (0.010 * fs).roundToInt() + 1) }
        val rel = List(nLeads) { l -> FloatArray(n) { (median[l][it] - iso[l]).toFloat() } }

        val rrs = beats.mapNotNull { it.rr }.sorted()
        val rr = if (rrs.isEmpty()) Double.NaN else rrs[rrs.size / 2]

        // T wave: global peak (largest spatial magnitude), end from the leads with a clear T.
        val tFrom = off + (0.06 * fs).roundToInt()
        val tTo = (r + (minOf(0.60, if (rr.isNaN()) 0.60 else rr - 0.12) * fs).roundToInt()).coerceAtMost(n - 3)
        val tOk = tTo > tFrom
        val ends = if (!tOk) emptyList() else (0 until nLeads).filter { good[it] }.mapNotNull { Delineation.tEnd(rel[it], 0.0, tFrom, tTo) }.sorted()
        val tEnd = if (ends.isEmpty()) null else ends[ends.size / 2]
        val tPeak = if (!tOk) off else argMax(tFrom, tTo) { i -> (0 until nLeads).filter { good[it] }.sumOf { val v = rel[it][i].toDouble(); v * v } }

        // P wave in lead II (12-lead) or the detection lead.
        val ref = standard?.indexOf(Lead.II)?.takeIf { it >= 0 && good[it] } ?: detectionLead
        // Not before the previous beat's T wave has ended (same QT, one RR earlier).
        val prevTEnd = if (rr.isNaN()) Int.MIN_VALUE
        else ((tEnd ?: (r + 0.6 * rr * fs)) - rr * fs + 0.02 * fs).roundToInt()
        val pFrom = maxOf(on - (0.30 * fs).roundToInt(), prevTEnd, 1)
        val pTo = on - (0.05 * fs).roundToInt()
        var pOnset: Int? = null; var pDur: Double? = null; var pPeak: Int? = null
        if (pTo > pFrom + 2) {
            // 20 ms moving average: noise ripples must not look like P-wave edges or peaks.
            val raw = rel[ref]
            val h = maxOf(1, (0.010 * fs).roundToInt())
            val x = FloatArray(n) { i -> var sum = 0f; var c = 0; for (k in maxOf(0, i - h)..minOf(n - 1, i + h)) { sum += raw[k]; c++ }; sum / c }
            // The largest true local peak of |x|: at fast rates the previous T wave's tail reaches
            // into the window but only falls there, so it is no peak.
            var pk = -1
            for (i in pFrom + 1 until pTo) {
                val a = abs(x[i])
                if (a >= abs(x[i - 1]) && a >= abs(x[i + 1]) && (pk < 0 || a > abs(x[pk]))) pk = i
            }
            val amp = if (pk < 0) 0.0 else x[pk].toDouble()
            if (pk >= 0 && abs(amp) >= MIN_P_UV) {
                // Edges: below 10 % of the peak, or the trough before the T wave / QRS (≤ 120 ms away).
                val reach = (0.12 * fs).roundToInt()
                var a = pk
                fun trough(i: Int, next: Int) = abs(x[next]) > abs(x[i]) && abs(x[i]) < 0.5 * abs(amp)
                while (a > maxOf(1, pk - reach) && abs(x[a]) > 0.1 * abs(amp) && !trough(a, a - 1)) a--
                var b = pk
                while (b < minOf(on - 1, pk + reach) && abs(x[b]) > 0.1 * abs(amp) && !trough(b, b + 1)) b++
                pOnset = a; pDur = (b - a) * ms; pPeak = pk
            }
        }

        val leads = (0 until nLeads).map { l ->
            val x = rel[l]
            var hi = 0.0; var lo = 0.0
            for (i in on..off) { hi = maxOf(hi, x[i].toDouble()); lo = minOf(lo, x[i].toDouble()) }
            LeadMeasurement(
                lead = leadNames[l],
                rAmp = hi, sAmp = -lo, qrsNet = hi + lo,
                stJ = x[off].toDouble(),
                st60 = x[(off + (0.06 * fs).roundToInt()).coerceAtMost(n - 1)].toDouble(),
                tAmp = x[tPeak].toDouble(),
                pAmp = pPeak?.let { x[it].toDouble() } ?: 0.0,
            )
        }

        fun axis(value: (LeadMeasurement) -> Double): Double? {
            val i = standard?.indexOf(Lead.I) ?: return null
            val f = standard.indexOf(Lead.AVF)
            if (i < 0 || f < 0 || !good[i] || !good[f]) return null
            val x = value(leads[i]); val y = 2 * value(leads[f]) / sqrt(3.0)
            if (x == 0.0 && y == 0.0) return null
            return Math.toDegrees(atan2(y, x))
        }
        fun lead(l: Lead) = standard?.indexOf(l)?.takeIf { it >= 0 && good[it] }?.let { leads[it] }

        val qt = if (regular) tEnd?.let { (it - on) * ms } else null
        val rrS = rr
        val sokolow = lead(Lead.V1)?.let { v1 ->
            val r56 = listOfNotNull(lead(Lead.V5), lead(Lead.V6)).maxOfOrNull { it.rAmp }
            r56?.let { v1.sAmp + it }
        }
        val limb = standard?.let { st -> st.indices.filter { st[it].isLimb && good[it] }.map { leads[it].rAmp + leads[it].sAmp } }
        return EcgMeasurements(
            time = beats.last().time,
            beatsUsed = beats.size,
            rrMs = rrS * 1000,
            heartRate = 60 / rrS,
            regular = regular,
            pWave = pOnset != null,
            prMs = if (regular) pOnset?.let { (on - it) * ms } else null,
            pDurationMs = pDur,
            qrsMs = (off - on) * ms,
            qtMs = qt,
            qtcBazettMs = qt?.takeIf { !rrS.isNaN() }?.let { it / sqrt(rrS) },
            qtcFridericiaMs = qt?.takeIf { !rrS.isNaN() }?.let { it / cbrt(rrS) },
            pAxis = if (pOnset != null) axis { it.pAmp } else null,
            qrsAxis = axis { it.qrsNet },
            tAxis = if (tEnd != null) axis { it.tAmp } else null,
            leads = leads,
            sokolowLyon = sokolow,
            limbQrsMaxPtp = limb?.maxOrNull(),
            median = rel,
            fs = fs,
            rIndex = r,
            pOnset = pOnset,
            qrsOnset = on,
            qrsEnd = off,
            tEnd = if (regular) tEnd?.roundToInt() else null,
        )
    }

    private inline fun argMax(from: Int, to: Int, value: (Int) -> Double): Int {
        var best = from; var bv = value(from)
        for (i in from + 1..to) { val v = value(i); if (v > bv) { bv = v; best = i } }
        return best
    }

    const val MIN_P_UV = 40.0
}
