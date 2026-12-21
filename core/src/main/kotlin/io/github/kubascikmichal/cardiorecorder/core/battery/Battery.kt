package io.github.kubascikmichal.cardiorecorder.core.battery

import kotlin.math.floor

/** Charge of a headset; the same as desktop `domain/battery.py`. */
data class Battery(
    val percent: Int,
    val charging: Boolean = false,
    /** Estimate, rounded down; null until the drain is known. */
    val minutesLeft: Int? = null,
    /** How many of [BatteryForecast.ALERTS] were reached; doesn't go back until the headset is charged. */
    val alert: Int = 0,
)

/** What a headset reports: [percent] is null when it is no longer connected. */
data class BatteryReport(val headset: String, val percent: Int?, val charging: Boolean = false)

/**
 * Measures as long as levels come in, and learns the battery curve from every discharge.
 *
 * Levels are whole percent, so only the moments when they drop are exact: a percent counts when
 * both its start and its end were seen. Percent never seen yet are taken as average. The curve
 * ([curve]: seconds from reaching each percent to the next drop) is kept between sessions, so a
 * charged headset gets an estimate at once. Times are seconds of a monotonic clock.
 */
class BatteryForecast(learned: Map<Int, Double> = emptyMap()) {
    private var learned: Map<Int, Double> = learned.toMap()
    private val measured = LinkedHashMap<Int, Double>() // this discharge, in the order measured
    private var level: Int? = null
    private var since = 0.0
    private var exact = false // `since` is the moment of a drop
    private var charging = false
    private var alert = 0
    private var alertLevel = 0

    /** Everything learned so far, to be kept for the next time. */
    val curve: Map<Int, Double>
        get() {
            val merged = learned.toMutableMap()
            for ((percent, seconds) in measured) {
                val old = merged[percent] ?: seconds
                merged[percent] = old + NEW_SHARE * (seconds - old)
            }
            return merged
        }

    /** The headset was away: what it used meanwhile says nothing about its drain. */
    fun interrupt() {
        startAgain()
        level = null
    }

    private fun startAgain() {
        learned = curve
        measured.clear()
    }

    fun add(timeS: Double, percent: Int, charging: Boolean) {
        if (charging || percent >= alertLevel + RISE) alert = 0
        if (alert == 0) alertLevel = percent
        val last = level
        if (charging || this.charging || last == null || percent >= last + RISE) {
            startAgain()
            level = percent; since = timeS; exact = false
        } else if (percent < last) {
            if (exact) {
                val each = (timeS - since) / (last - percent)
                for (i in last downTo percent + 1) measured[i] = each
            }
            level = percent; since = timeS; exact = true
        }
        this.charging = charging
    }

    /** Null before the first level. */
    fun state(timeS: Double): Battery? {
        val percent = level ?: return null
        if (charging) return Battery(percent, charging = true)
        val minutes = secondsLeft(percent, timeS) / 60
        val reached = ALERTS.count { (p, m) -> percent <= p || minutes <= m }
        if (reached > alert) {
            alert = reached
            alertLevel = percent
        }
        val left = if (minutes.isInfinite()) null else rounded(minutes)
        return Battery(percent, false, left, alert)
    }

    private fun secondsLeft(percent: Int, timeS: Double): Double {
        val elapsed = timeS - since
        val recent = measured.entries.toList().takeLast(WINDOW).associate { it.key to it.value }
        var pace = 1.0
        val unknown: Double
        if (enough(recent)) {
            val mean = recent.values.average()
            // The next drop is still to come: when it is overdue, the drain has become slower.
            val present = maxOf(mean, (recent.values.sum() + elapsed) / (recent.size + 1))
            val known = recent.filterKeys { it in learned }
            if (enough(known)) {
                val usual = known.keys.sumOf { learned.getValue(it) }
                pace = (known.values.sum() / usual * present / mean).coerceIn(PACE_MIN, PACE_MAX)
            }
            unknown = present / pace
        } else if (enough(learned)) {
            unknown = learned.values.average()
        } else {
            return Double.POSITIVE_INFINITY
        }
        val steps = (1..percent).map { (learned[it] ?: unknown) * pace }
        return steps.sum() - minOf(elapsed, steps.last())
    }

    companion object {
        /** So many percent, and seconds, must be measured before they are trusted. */
        const val MIN_DROPS = 3
        const val MIN_SPAN_S = 600.0

        /** The present drain is that of the last so many percent. */
        const val WINDOW = 20

        /** A level this much higher means charging or another battery; less is only noise. */
        const val RISE = 2

        /** Weight of this discharge against the earlier ones: batteries age slowly. */
        const val NEW_SHARE = 0.3

        /** Limits for how much faster or slower than usual a headset can drain (rate, channels). */
        const val PACE_MIN = 0.5
        const val PACE_MAX = 2.0

        /** An alert at so many percent, or so many minutes before the end, whichever is first. */
        val ALERTS = listOf(20 to 30, 10 to 15, 5 to 5)

        private fun enough(measured: Map<Int, Double>) =
            measured.size >= MIN_DROPS && measured.values.sum() >= MIN_SPAN_S

        /** No more exact than the estimate can be. */
        private fun rounded(minutes: Double): Int {
            val step = if (minutes < 60) 5 else if (minutes < 180) 15 else 30
            return maxOf(0, (floor(minutes / step) * step).toInt())
        }
    }
}
