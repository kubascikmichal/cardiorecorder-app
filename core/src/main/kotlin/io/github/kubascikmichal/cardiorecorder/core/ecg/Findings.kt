package io.github.kubascikmichal.cardiorecorder.core.ecg

/**
 * Limits for the automatic findings. Common adult reference values, **placeholders to be agreed
 * with the clinicians**. µV, ms, bpm, degrees.
 */
data class EcgLimits(
    val tachycardiaBpm: Double = 100.0,
    val bradycardiaBpm: Double = 50.0,
    /** A rate must stay outside its limits this long to be reported. */
    val rateSeconds: Double = 10.0,
    val pauseSeconds: Double = 2.0,
    val prLongMs: Double = 200.0,
    val prShortMs: Double = 120.0,
    val qrsWideMs: Double = 120.0,
    val qtcLongMs: Double = 470.0,
    val qtcShortMs: Double = 340.0,
    val axisLeftDeg: Double = -30.0,
    val axisRightDeg: Double = 90.0,
    val stElevationUv: Double = 100.0,
    /** V2–V3 have higher ST in healthy people. */
    val stElevationV2V3Uv: Double = 200.0,
    val stDepressionUv: Double = 50.0,
    val lowVoltageUv: Double = 500.0,
    val sokolowLyonUv: Double = 3500.0,
    /** Premature or wide beats above this % of all beats in the last minute. */
    val frequentEctopyPct: Double = 10.0,
)

enum class Severity { NOTE, REVIEW }

/**
 * What a finding is about. [event]: counted occurrences (beats, pauses) rather than a condition
 * that lasts. [higherIsWorse] picks the value kept for an episode.
 */
enum class FindingKind(val event: Boolean = false, val higherIsWorse: Boolean = true) {
    // Signal
    LEAD_SIGNAL,
    ARM_ELECTRODES_SWAPPED,

    // Rate and rhythm
    FAST_RATE,
    SLOW_RATE(higherIsWorse = false),
    PAUSE(event = true),
    IRREGULAR_RHYTHM,
    NO_P_WAVE,
    PREMATURE_BEATS(event = true),
    WIDE_BEATS(event = true),
    WIDE_BEAT_RUN(event = true),
    FREQUENT_ECTOPY,

    // Median-beat measurements
    LONG_PR,
    SHORT_PR(higherIsWorse = false),
    WIDE_QRS,
    LONG_QTC,
    SHORT_QTC(higherIsWorse = false),
    LEFT_AXIS(higherIsWorse = false),
    RIGHT_AXIS,
    EXTREME_AXIS,
    ST_ELEVATION,
    ST_DEPRESSION(higherIsWorse = false),
    LOW_VOLTAGE(higherIsWorse = false),
    HIGH_VOLTAGE,
}

/**
 * Something in the ECG worth a look, **not a diagnosis**: a measured value outside the limits,
 * or a pattern, with where it happened. [value] is the worst value seen (unit depends on [kind]),
 * [count] how many times an event happened. [end] is the last time it was seen; [active] while
 * it is still going on.
 */
data class Finding(
    val kind: FindingKind,
    val severity: Severity,
    val start: Double,
    val end: Double,
    val value: Double?,
    val leads: List<String> = emptyList(),
    val count: Int = 1,
    val active: Boolean = true,
)

/**
 * Collects findings into episodes. A condition ([state]) opens an episode, it closes when the
 * condition has been absent for [holdSeconds]; it is reported only after lasting [minSeconds].
 * Events ([event]) within [mergeSeconds] of each other are counted in one episode.
 */
class FindingTracker(private val holdSeconds: Double = 12.0, private val mergeSeconds: Double = 60.0) {
    private data class Key(val kind: FindingKind)
    private class Open(var f: Finding, val minSeconds: Double)

    private val open = LinkedHashMap<Key, Open>()
    private val closed = ArrayList<Finding>()

    /** Reports whether [kind] holds at time [t]. */
    fun state(
        kind: FindingKind, t: Double, present: Boolean, value: Double? = null,
        leads: List<String> = emptyList(), severity: Severity = Severity.REVIEW, minSeconds: Double = 0.0,
    ) {
        val key = Key(kind)
        val o = open[key]
        if (present) {
            if (o == null) {
                open[key] = Open(Finding(kind, severity, t, t, value, leads), minSeconds)
            } else {
                val f = o.f
                o.f = f.copy(
                    end = t,
                    value = worse(kind, f.value, value),
                    leads = (f.leads + leads).distinct(),
                    severity = maxOf(f.severity, severity),
                )
            }
        } else if (o != null && t - o.f.end > holdSeconds) {
            close(key)
        }
    }

    /** Something happened at [t] (a pause, a premature beat). */
    fun event(kind: FindingKind, t: Double, value: Double? = null, leads: List<String> = emptyList(), severity: Severity = Severity.NOTE) {
        val key = Key(kind)
        val o = open[key]
        if (o != null && t - o.f.end <= mergeSeconds) {
            val f = o.f
            o.f = f.copy(end = t, value = worse(kind, f.value, value), count = f.count + 1, severity = maxOf(f.severity, severity), leads = (f.leads + leads).distinct())
        } else {
            if (o != null) close(key)
            open[key] = Open(Finding(kind, severity, t, t, value, leads), 0.0)
        }
    }

    /** Closes event episodes older than [mergeSeconds] (call regularly with the current time). */
    fun tick(t: Double) {
        open.entries.filter { it.key.kind.event && t - it.value.f.end > mergeSeconds }.map { it.key }.forEach(::close)
    }

    /** Closes every episode, e.g. at the end of a recording. */
    fun finish() = open.keys.toList().forEach(::close)

    private fun close(key: Key) {
        val o = open.remove(key) ?: return
        if (o.f.end - o.f.start >= o.minSeconds) closed += o.f.copy(active = false)
    }

    /** Ongoing findings (that already lasted long enough), most severe first. */
    val active: List<Finding>
        get() = open.values.filter { it.f.end - it.f.start >= it.minSeconds }.map { it.f }
            .sortedWith(compareByDescending<Finding> { it.severity }.thenBy { it.kind.ordinal })

    /** Everything, oldest first. */
    val all: List<Finding> get() = (closed + active).sortedBy { it.start }

    private fun worse(kind: FindingKind, a: Double?, b: Double?): Double? = when {
        a == null -> b
        b == null -> a
        kind.higherIsWorse -> maxOf(a, b)
        else -> minOf(a, b)
    }
}
