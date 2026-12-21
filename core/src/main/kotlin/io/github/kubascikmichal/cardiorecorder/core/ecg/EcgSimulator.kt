package io.github.kubascikmichal.cardiorecorder.core.ecg

import kotlin.math.PI
import kotlin.math.cbrt
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.ln
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.random.Random

/**
 * Synthetic 12-lead ECG for demo mode and tests (not physiology-grade): the heart as one moving
 * dipole (P, QRS and T waves as Gaussian bursts in fixed directions) seen by the electrodes
 * RA, LA, LL and V1–V6. Output: the 8 channels of a MINI wired as in [TwelveLeadSetup]
 * (LA, LL, V1–V6 against RA), in µV, with noise, mains hum, breathing wander and DC offsets.
 *
 * Coordinates: x to the patient's left, y down (inferior), z forward (anterior).
 */
class EcgSimulator(
    private val segments: List<Segment>,
    seed: Int = 1,
    /** Repeat the segments after the last one ends (demo); otherwise the last one continues. */
    private val loop: Boolean = false,
    private val prSeconds: Double = 0.16,
    /** Added to the QT interval (long-QT test). */
    private val qtExtraSeconds: Double = 0.0,
    /** Dipole during the ST segment (µV), e.g. (0, 60, 0) lifts ST in II, III, aVF. */
    private val stVector: DoubleArray? = null,
    private val noiseUv: Double = 8.0,
    /** Arms swapped (LA ↔ RA) when wiring the electrodes. */
    private val armsSwapped: Boolean = false,
) {
    enum class Rhythm { SINUS, IRREGULAR }

    /** Until [until] s: [rhythm] at [bpm]; every [wideEvery]-th / [prematureEvery]-th beat ectopic; a pause at [pauseAt]. */
    data class Segment(
        val until: Double,
        val rhythm: Rhythm = Rhythm.SINUS,
        val bpm: Double = 70.0,
        val wideEvery: Int = 0,
        val prematureEvery: Int = 0,
        val pauseAt: Double? = null,
        val pauseSeconds: Double = 2.5,
    )

    enum class Kind { NORMAL, PREMATURE, WIDE, NO_P }

    data class SimBeat(val time: Double, val kind: Kind, val rr: Double)

    private val rng = Random(seed)
    private val noiseRng = Random(seed + 1)
    private val beats = ArrayList<SimBeat>()
    private var count = 0
    private val pausesDone = HashSet<Pair<Int, Double>>()
    private val period = segments.last().until

    /** All beats generated so far (truth for tests). */
    val truth: List<SimBeat> get() = beats

    private fun segmentAt(t: Double): Pair<Segment, Int> {
        val tt = if (loop) t % period else t
        val cycle = if (loop) (t / period).toInt() else 0
        return (segments.firstOrNull { tt < it.until } ?: segments.last()) to cycle
    }

    private fun extend(until: Double) {
        if (beats.isEmpty()) beats += SimBeat(0.5, Kind.NORMAL, 60 / segments.first().bpm)
        while (beats.last().time < until) {
            val last = beats.last()
            val (seg, cycle) = segmentAt(last.time)
            val base = 60 / seg.bpm
            count++
            val next = when (seg.rhythm) {
                Rhythm.IRREGULAR -> SimBeat(last.time + base * (0.55 + 0.9 * rng.nextDouble()), Kind.NO_P, base)
                Rhythm.SINUS -> {
                    val rsa = 0.05 * sin(2 * PI * 0.25 * last.time) * base
                    val p = seg.pauseAt
                    val segStart = (if (loop) cycle * period else 0.0)
                    when {
                        p != null && last.time >= segStart + p && (cycle to p) !in pausesDone -> {
                            pausesDone += cycle to p
                            SimBeat(last.time + seg.pauseSeconds, Kind.NORMAL, base)
                        }
                        last.kind == Kind.WIDE -> SimBeat(last.time + 1.4 * base + rsa, Kind.NORMAL, base)
                        // Ectopic beats early; the beat after a wide beat comes after a full compensatory pause.
                        seg.wideEvery > 0 && count % seg.wideEvery == 0 -> SimBeat(last.time + 0.6 * base, Kind.WIDE, base)
                        seg.prematureEvery > 0 && count % seg.prematureEvery == 0 -> SimBeat(last.time + 0.65 * base, Kind.PREMATURE, base)
                        else -> SimBeat(last.time + base + rsa, Kind.NORMAL, base)
                    }
                }
            }
            beats += next
        }
    }

    /** Heart dipole at time [t] (µV). */
    private fun dipole(t: Double, out: DoubleArray) {
        out.fill(0.0)
        extend(t + 1.5)
        var i = beats.binarySearchBy(t - 1.0) { it.time }.let { if (it < 0) -it - 1 else it }
        while (i < beats.size && beats[i].time < t + 0.5) {
            val b = beats[i]
            val x = t - b.time
            val qtScale = cbrt(b.rr / 0.86)
            when (b.kind) {
                Kind.WIDE -> {
                    add(out, WIDE_QRS, 950 * g(x, 0.026))
                    add(out, WIDE_T, 320 * g(x - 0.32 * qtScale, 0.06))
                }
                else -> {
                    if (b.kind == Kind.NORMAL) add(out, P_DIR, 110 * g(x + prSeconds - 0.01, 0.022))
                    if (b.kind == Kind.PREMATURE) add(out, P_ECTOPIC, 90 * g(x + prSeconds - 0.01, 0.02))
                    add(out, SEPTAL, 160 * g(x + 0.028, 0.007))
                    add(out, MAIN, 760 * g(x, 0.0095))
                    add(out, TERMINAL, 260 * g(x - 0.032, 0.008))
                    val tc = (0.235 + qtExtraSeconds) * qtScale
                    add(out, T_DIR, 230 * g(x - tc, 0.042))
                    stVector?.let { v ->
                        val w = smoothStep((x - 0.05) / 0.02) * (1 - smoothStep((x - tc) / 0.06))
                        for (k in 0..2) out[k] += v[k] * w
                    }
                }
            }
            i++
        }
        // Fibrillatory waves while the rhythm is irregular.
        if (segmentAt(t).first.rhythm == Rhythm.IRREGULAR) {
            out[0] += 25 * sin(2 * PI * 6.1 * t + 0.7 * sin(0.9 * t))
            out[1] += 20 * sin(2 * PI * 5.3 * t + 1.3)
        }
    }

    private val d = DoubleArray(3)
    private var sampleIndex = 0L
    private val offsets = DoubleArray(8) { (it - 3.5) * 1800.0 }

    /** The 8 MINI channels (LA, LL, V1–V6 against RA) at time [t]. */
    fun sample(t: Double, out: FloatArray, offset: Int = 0) {
        dipole(t, d)
        fun at(e: DoubleArray) = e[0] * d[0] + e[1] * d[1] + e[2] * d[2]
        var ra = at(RA); var la = at(LA)
        if (armsSwapped) { val tmp = ra; ra = la; la = tmp }
        val ll = at(LL)
        val mains = 300 * sin(2 * PI * 50 * t)
        val wct = (ra + la + ll) / 3
        val values = doubleArrayOf(la - ra, ll - ra) + CHEST.map { at(it) + wct - ra }.toDoubleArray()
        for (c in 0 until 8) {
            val wander = 60 * sin(2 * PI * 0.25 * t + c)
            out[offset + c] = (values[c] + offsets[c] + mains + wander + noiseUv * gauss()).toFloat()
        }
        sampleIndex++
    }

    private fun gauss(): Double {
        var u = 0.0
        while (u == 0.0) u = noiseRng.nextDouble()
        return sqrt(-2 * ln(u)) * cos(2 * PI * noiseRng.nextDouble())
    }

    companion object {
        val CHANNELS = listOf("LA", "LL", "V1", "V2", "V3", "V4", "V5", "V6")

        /** 4.5-minute showcase (demo mode, example recording): normal, ectopic beats, irregular rhythm, fast rate, a pause. */
        val SHOWCASE = listOf(
            Segment(60.0, bpm = 72.0),
            Segment(120.0, bpm = 72.0, wideEvery = 9, prematureEvery = 13),
            Segment(180.0, Rhythm.IRREGULAR, bpm = 95.0),
            Segment(220.0, bpm = 112.0),
            Segment(270.0, bpm = 68.0, pauseAt = 240.0),
        )

        private fun g(x: Double, w: Double) = exp(-x * x / (2 * w * w))
        private fun smoothStep(x: Double) = when { x <= 0 -> 0.0; x >= 1 -> 1.0; else -> x * x * (3 - 2 * x) }
        private fun unit(x: Double, y: Double, z: Double): DoubleArray { val n = sqrt(x * x + y * y + z * z); return doubleArrayOf(x / n, y / n, z / n) }
        private fun add(out: DoubleArray, dir: DoubleArray, a: Double) { for (k in 0..2) out[k] += dir[k] * a }
        private fun frontal(deg: Double) = doubleArrayOf(cos(Math.toRadians(deg)), sin(Math.toRadians(deg)), 0.0)
        private fun chest(deg: Double) = doubleArrayOf(1.5 * cos(Math.toRadians(deg)), 0.15, 1.5 * sin(Math.toRadians(deg)))

        private val RA = frontal(-150.0)
        private val LA = frontal(-30.0)
        private val LL = frontal(90.0)
        private val CHEST = listOf(120.0, 95.0, 75.0, 55.0, 30.0, 5.0).map(::chest)

        private val P_DIR = unit(0.5, 0.85, 0.15)
        private val P_ECTOPIC = unit(0.3, -0.8, 0.2)
        private val SEPTAL = unit(-0.6, 0.2, 0.75)
        private val MAIN = unit(0.55, 0.75, -0.35)
        private val TERMINAL = unit(-0.4, -0.5, -0.75)
        private val T_DIR = unit(0.6, 0.65, 0.35)
        private val WIDE_QRS = unit(-0.5, -0.55, 0.65)
        private val WIDE_T = unit(0.5, 0.5, -0.6)
    }
}
