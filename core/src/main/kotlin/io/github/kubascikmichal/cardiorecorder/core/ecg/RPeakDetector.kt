package io.github.kubascikmichal.cardiorecorder.core.ecg

import io.github.kubascikmichal.cardiorecorder.core.processing.FilterChain
import io.github.kubascikmichal.cardiorecorder.core.processing.MovingAverage
import kotlin.math.abs
import kotlin.math.roundToInt

/**
 * One heartbeat. [time] is the R peak on the stream clock (s); [rr] the interval to the previous
 * beat (s), null for the first beat after (re)learning; [amplitude] the filtered lead at the peak (µV).
 */
data class Beat(val time: Double, val rr: Double?, val amplitude: Double)

/**
 * Streaming QRS detector after Pan & Tompkins (IEEE TBME 1985), sample by sample:
 *
 *  1. 5–15 Hz band-pass (QRS energy; P/T waves and baseline wander suppressed),
 *  2. five-point derivative, squared, 150 ms moving-window integration (MWI),
 *  3. local maxima of the MWI, merged within 200 ms, classified as signal or noise with adaptive
 *     thresholds `THR1 = NPKI + 0.25 (SPKI − NPKI)`,
 *  4. refractory 200 ms; within 360 ms of a beat a peak with less than half the previous QRS slope
 *     is a T wave,
 *  5. search-back: no beat for 1.66 × mean RR → the largest noise peak above THR1 / 2 is a beat,
 *  6. prominence: |R − median| must be at least [MIN_PROMINENCE] × the median absolute deviation
 *     (MAD) of the last second.
 *     The adaptive thresholds alone would find "beats" in pure noise or on a disconnected lead.
 *
 * The R peak itself is the largest |x| of the input in the 250 ms before the MWI peak, so the
 * filter and integration delays do not shift beat times. Learns its thresholds from the first 2 s,
 * and again after 3 s without a beat (electrode re-attached, gain changed).
 *
 * Input: one ECG lead already filtered for display (baseline removed). Not a diagnostic device:
 * no rhythm classification.
 */
class RPeakDetector(private val fs: Double) {
    private val qrsBand = FilterChain.bandPass(5.0, 15.0, fs)
    private val hist = DoubleArray(5)
    private val mwiLen = (0.150 * fs).roundToInt().coerceAtLeast(1)
    private val mwi = MovingAverage(mwiLen)

    private val ringSize = (1.0 * fs).roundToInt().coerceAtLeast(mwiLen + 2)
    private val ringX = DoubleArray(ringSize)
    private val ringT = DoubleArray(ringSize)
    private val ringSlope = DoubleArray(ringSize)

    private val learnSamples = (2.0 * fs).roundToInt()
    private val relearnSamples = (3.0 * fs).roundToInt()
    private val mergeSamples = (0.200 * fs).roundToInt()
    private val refractory = (0.200 * fs).roundToInt()
    private val tWaveWindow = (0.360 * fs).roundToInt()
    private val rSearch = (0.250 * fs).roundToInt().coerceAtMost(ringSize - 1)

    private var n = 0L
    private var prev1 = 0.0
    private var prev2 = 0.0

    private var learningFrom = 0L
    private var learnMax = 0.0
    private var learnSum = 0.0
    private var learned = false
    private var learnedAt = 0L
    private var spki = 0.0
    private var npki = 0.0
    private val thr1 get() = npki + 0.25 * (spki - npki)

    private class Peak(val idx: Long, val value: Double, val slope: Double, val rTime: Double, val rAmp: Double, val prominent: Boolean)

    private var pending: Peak? = null
    private var searchBack: Peak? = null
    private var lastBeatIdx = Long.MIN_VALUE / 2
    private var lastBeatTime = Double.NaN
    private var lastSlope = 0.0
    private val recentRr = ArrayDeque<Double>()

    /** Feeds one sample at time [t]; returns the beat confirmed by it, if any (≈ 0.2–0.4 s later). */
    fun process(x: Double, t: Double): Beat? {
        val b = qrsBand.process(x)
        for (k in hist.size - 1 downTo 1) hist[k] = hist[k - 1]
        hist[0] = b
        val d = (2 * hist[0] + hist[1] - hist[3] - 2 * hist[4]) * fs / 8
        mwi.add(d * d)
        val m = mwi.mean
        val slot = (n % ringSize).toInt()
        ringX[slot] = x; ringT[slot] = t; ringSlope[slot] = abs(d)

        var beat: Beat? = null
        if (!learned) {
            learnMax = maxOf(learnMax, m); learnSum += m
            if (n - learningFrom + 1 >= learnSamples) {
                spki = learnMax / 3
                npki = learnSum / learnSamples / 2
                learned = true
                learnedAt = n
            }
        } else {
            if (prev1 > prev2 && prev1 >= m) beat = onLocalMax(localPeak(n - 1, prev1))
            pending?.let { p -> if (n - p.idx > mergeSamples) { pending = null; beat = classify(p) ?: beat } }
            beat = checkSearchBack() ?: beat
            if (n - maxOf(lastBeatIdx, learnedAt) > relearnSamples) relearn()
        }
        prev2 = prev1; prev1 = m
        n++
        return beat
    }

    /** MWI peak at sample [idx] with its QRS slope and the R peak located in the raw lead. */
    private fun localPeak(idx: Long, value: Double): Peak {
        var slope = 0.0
        var best = -1.0; var bestT = Double.NaN; var bestX = 0.0
        for (k in 0..rSearch) {
            val i = idx - k
            if (i < 0 || n - i >= ringSize) break
            val s = (i % ringSize).toInt()
            if (k < mwiLen) slope = maxOf(slope, ringSlope[s])
            val a = abs(ringX[s])
            if (a > best) { best = a; bestT = ringT[s]; bestX = ringX[s] }
        }
        val (median, mad) = medianAndMad()
        return Peak(idx, value, slope, bestT, bestX, abs(bestX - median) >= MIN_PROMINENCE * mad)
    }

    /**
     * Median and median absolute deviation of the last second: the level between beats (P/T waves,
     * noise). Measured from the median, not from 0: at high heart rates the high-pass filter
     * shifts the baseline between beats.
     */
    private fun medianAndMad(): Pair<Double, Double> {
        val filled = minOf(n + 1, ringSize.toLong()).toInt()
        val a = DoubleArray(filled) { ringX[it] }
        a.sort()
        val median = a[filled / 2]
        for (i in a.indices) a[i] = abs(a[i] - median)
        a.sort()
        return median to a[filled / 2]
    }

    /** Merges maxima closer than 200 ms (keeps the larger); returns a beat only via [classify]. */
    private fun onLocalMax(p: Peak): Beat? {
        val q = pending
        if (q == null) { pending = p; return null }
        if (p.idx - q.idx <= mergeSamples) {
            if (p.value > q.value) pending = p
            return null
        }
        pending = p
        return classify(q)
    }

    private fun classify(p: Peak): Beat? {
        val since = p.idx - lastBeatIdx
        if (!p.prominent) {
            npki = 0.125 * p.value + 0.875 * npki
            return null
        }
        if (p.value > thr1 && since > refractory) {
            val tWave = since < tWaveWindow && p.slope < 0.5 * lastSlope
            if (!tWave) return accept(p, weight = 0.125)
        }
        npki = 0.125 * p.value + 0.875 * npki
        if (since > refractory && p.value > thr1 / 2 && (searchBack?.value ?: 0.0) < p.value) searchBack = p
        return null
    }

    private fun checkSearchBack(): Beat? {
        val c = searchBack ?: return null
        if (recentRr.isEmpty()) return null
        val mean = recentRr.average()
        if (n - lastBeatIdx <= 1.66 * mean * fs) return null
        return if (c.value > thr1 / 2) accept(c, weight = 0.25) else null
    }

    private fun accept(p: Peak, weight: Double): Beat? {
        searchBack = null
        if (!lastBeatTime.isNaN() && p.rTime - lastBeatTime < refractory / fs) return null
        spki = weight * p.value + (1 - weight) * spki
        val rr = if (lastBeatTime.isNaN()) null else p.rTime - lastBeatTime
        if (rr != null) {
            recentRr.addLast(rr)
            if (recentRr.size > 8) recentRr.removeFirst()
        }
        lastBeatIdx = p.idx; lastBeatTime = p.rTime; lastSlope = p.slope
        return Beat(p.rTime, rr, p.rAmp)
    }

    companion object {
        /** |R − median| / MAD: ≥ 10 in a clean ECG, ≈ 4–5 for the largest peaks of Gaussian noise. */
        const val MIN_PROMINENCE = 6.0
    }

    private fun relearn() {
        learned = false
        learningFrom = n
        learnMax = 0.0; learnSum = 0.0
        pending = null; searchBack = null
        lastBeatTime = Double.NaN
        recentRr.clear()
    }
}
