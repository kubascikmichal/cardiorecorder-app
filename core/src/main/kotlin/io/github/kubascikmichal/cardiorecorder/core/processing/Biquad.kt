package io.github.kubascikmichal.cardiorecorder.core.processing

import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

/**
 * One second-order IIR section (RBJ audio-EQ cookbook), transposed direct form II.
 * Stateful: feeding a signal in chunks gives the same output as feeding it at once.
 */
class Biquad private constructor(
    private val b0: Double, private val b1: Double, private val b2: Double,
    private val a1: Double, private val a2: Double,
) {
    private var z1 = 0.0
    private var z2 = 0.0

    fun process(x: Double): Double {
        val y = b0 * x + z1
        z1 = b1 * x - a1 * y + z2
        z2 = b2 * x - a2 * y
        return y
    }

    fun reset() {
        z1 = 0.0
        z2 = 0.0
    }

    companion object {
        private const val BUTTERWORTH_Q = 0.7071067811865476

        private fun make(b0: Double, b1: Double, b2: Double, a0: Double, a1: Double, a2: Double) =
            Biquad(b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0)

        private fun check(f: Double, fs: Double) =
            require(f > 0 && f < fs / 2) { "cut-off $f Hz must be between 0 and fs/2 = ${fs / 2} Hz" }

        fun lowPass(f: Double, fs: Double, q: Double = BUTTERWORTH_Q): Biquad {
            check(f, fs)
            val w = 2 * PI * f / fs; val c = cos(w); val alpha = sin(w) / (2 * q)
            return make((1 - c) / 2, 1 - c, (1 - c) / 2, 1 + alpha, -2 * c, 1 - alpha)
        }

        fun highPass(f: Double, fs: Double, q: Double = BUTTERWORTH_Q): Biquad {
            check(f, fs)
            val w = 2 * PI * f / fs; val c = cos(w); val alpha = sin(w) / (2 * q)
            return make((1 + c) / 2, -(1 + c), (1 + c) / 2, 1 + alpha, -2 * c, 1 - alpha)
        }

        /** Band-pass with 0 dB gain at [f]; bandwidth = f / q. */
        fun bandPass(f: Double, fs: Double, q: Double): Biquad {
            check(f, fs)
            val w = 2 * PI * f / fs; val c = cos(w); val alpha = sin(w) / (2 * q)
            return make(alpha, 0.0, -alpha, 1 + alpha, -2 * c, 1 - alpha)
        }

        fun notch(f: Double, fs: Double, q: Double = 30.0): Biquad {
            check(f, fs)
            val w = 2 * PI * f / fs; val c = cos(w); val alpha = sin(w) / (2 * q)
            return make(1.0, -2 * c, 1.0, 1 + alpha, -2 * c, 1 - alpha)
        }
    }
}

/** Biquads in series. */
class FilterChain(private val sections: List<Biquad>) {
    fun process(x: Double): Double = sections.fold(x) { v, s -> s.process(v) }

    companion object {
        /**
         * 4th-order band-pass with about −3 dB at [lo] and [hi] and ~0 dB inside.
         * Wide bands (hi/lo ≥ 4, e.g. 1–40 Hz, 20–225 Hz): 2 × high-pass + 2 × low-pass Butterworth.
         * Narrow bands (mu 8–13, beta 13–30): high/low-pass pairs would overlap and lose half the
         * passband, so two resonators at the geometric centre are used, each −1.5 dB at the edges.
         */
        fun bandPass(lo: Double, hi: Double, fs: Double): FilterChain {
            require(lo < hi) { "band $lo..$hi Hz" }
            if (hi / lo >= 4) {
                return FilterChain(
                    listOf(Biquad.highPass(lo, fs), Biquad.highPass(lo, fs), Biquad.lowPass(hi, fs), Biquad.lowPass(hi, fs)),
                )
            }
            val centre = kotlin.math.sqrt(lo * hi)
            // |H|² = 1 / (1 + Q²x²) with Q₀x = 1 at the edges; −1.5 dB per section → Q = Q₀·√(10^0.15 − 1).
            val q = centre / (hi - lo) * kotlin.math.sqrt(Math.pow(10.0, 0.15) - 1)
            return FilterChain(listOf(Biquad.bandPass(centre, fs, q), Biquad.bandPass(centre, fs, q)))
        }

        /** Mains notch, only when 50 Hz is below Nyquist. */
        fun mainsNotch(fs: Double, mainsHz: Double = 50.0): FilterChain =
            FilterChain(if (fs > 2 * mainsHz) listOf(Biquad.notch(mainsHz, fs)) else emptyList())
    }
}

/** Mean over the last [size] values, O(1) per sample. */
class MovingAverage(val size: Int) {
    private val buf = DoubleArray(size)
    private var next = 0
    private var count = 0
    private var sum = 0.0

    init { require(size > 0) }

    fun add(x: Double) {
        if (count == size) sum -= buf[next] else count++
        buf[next] = x
        sum += x
        next = (next + 1) % size
    }

    val isFull: Boolean get() = count == size
    val mean: Double get() = if (count == 0) 0.0 else sum / count
}

/** Running mean / standard deviation (Welford). */
class RunningStats {
    var n = 0L
        private set
    var mean = 0.0
        private set
    private var m2 = 0.0

    fun add(x: Double) {
        n++
        val d = x - mean
        mean += d / n
        m2 += d * (x - mean)
    }

    val sd: Double get() = if (n < 2) 0.0 else kotlin.math.sqrt(m2 / (n - 1))

    fun reset() {
        n = 0; mean = 0.0; m2 = 0.0
    }

    fun copyFrom(other: RunningStats) {
        n = other.n; mean = other.mean; m2 = other.m2
    }
}
