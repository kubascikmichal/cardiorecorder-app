package io.github.kubascikmichal.cardiorecorder.core.ecg

import io.github.kubascikmichal.cardiorecorder.core.domain.SampleChunk
import io.github.kubascikmichal.cardiorecorder.core.processing.WindowExtreme
import io.github.kubascikmichal.cardiorecorder.core.processing.Biquad
import io.github.kubascikmichal.cardiorecorder.core.processing.FilterChain
import io.github.kubascikmichal.cardiorecorder.core.processing.MovingAverage
import kotlin.math.roundToInt
import kotlin.math.sqrt

/**
 * One ECG lead: `plus − minus` (bipolar), or [plus] alone against the headset's reference
 * electrode when [minus] is null. Indices into the stream's channels.
 */
data class EcgLead(val plus: Int, val minus: Int? = null) : EcgSetup {
    fun label(channels: List<String>): String =
        channels[plus] + (minus?.let { " − " + channels[it] } ?: "")

    override fun leadNames(channels: List<String>) = listOf(label(channels))
    override val leadCount get() = 1
    override val detectionLead get() = 0

    override fun derive(chunk: SampleChunk, s: Int, out: DoubleArray) =
        derive(chunk.data, chunk.channelCount, s, out)

    override fun derive(data: FloatArray, channels: Int, s: Int, out: DoubleArray) {
        val o = s * channels
        out[0] = data[o + plus].toDouble() - (minus?.let { data[o + it].toDouble() } ?: 0.0)
    }

    override fun check(channelCount: Int) =
        require(plus in 0 until channelCount && (minus == null || minus in 0 until channelCount)) {
            "lead $this outside $channelCount channels"
        }

    companion object {
        /** First two channels as a bipolar pair, or the only channel. */
        fun default(channelCount: Int) = if (channelCount >= 2) EcgLead(0, 1) else EcgLead(0)
    }
}

enum class EcgQuality {
    /** Not enough data yet (first 2 s). */
    STARTING,
    OK,
    /** Almost no signal: electrode off or not connected. */
    FLAT,
    /** Saturated or very noisy: movement, loose electrode. */
    NOISY,
    /** Signal present but no heartbeat found for 3 s. */
    NO_BEATS,
}

/** How a beat compares with the patient's usual beat in this session. Descriptive, not a diagnosis. */
enum class BeatClass {
    /** Usual shape, on time. */
    NORMAL,
    /** Usual shape, early (supraventricular-like premature beat). */
    PREMATURE,
    /** Different or wider shape (ventricular-like beat). */
    WIDE,
    /** Noisy signal or no reference yet. */
    UNCLASSIFIED,
}

data class ClassifiedBeat(val beat: Beat, val kind: BeatClass, val qrsMs: Double?, val correlation: Double?)

/** Filtered leads of one chunk (for plotting) and the beats confirmed while processing it. */
class EcgUpdate(val times: DoubleArray, val leads: Array<FloatArray>, val beats: List<Beat>, detectionLead: Int) {
    /** The detection lead (the single lead in single-lead mode). */
    val lead: FloatArray = leads[detectionLead]
}

/**
 * ECG pipeline, the same for live data and recordings:
 *
 *  - leads from the channels ([EcgSetup]: one lead, or 12 leads from 8 electrodes);
 *  - per lead a monitoring filter (50 Hz notch + 0.5–40 Hz) for display and beat detection, and a
 *    measurement filter (notch + 0.05–40 Hz, so the ST segment is kept) for the beat shapes;
 *  - [RPeakDetector] on the detection lead → heart rate, HRV, signal quality per lead;
 *  - every beat is compared with the session's usual beat ([BeatClass]);
 *  - every 10 s a median beat of the normal beats is measured ([EcgMeasurements]);
 *  - [findings]: values outside [limits] and rhythm patterns, for a qualified person to review.
 *
 * Informative only: findings describe measurements, they are not diagnoses.
 */
class EcgProcessor(
    channelCount: Int,
    private val fs: Double,
    val setup: EcgSetup = EcgLead.default(channelCount),
    mainsHz: Double = 50.0,
    val limits: EcgLimits = EcgLimits(),
    /** Channel labels, for the lead names in findings. */
    channels: List<String> = List(channelCount) { "${it + 1}" },
    /** Keep the median-beat curves in [measurementHistory] (recordings; costs memory live). */
    private val keepMedianBeats: Boolean = false,
) {
    private val nCh = channelCount
    val leadCount = setup.leadCount
    val leadNames: List<String> = setup.leadNames(channels)
    private val det = setup.detectionLead

    private class Chain(fs: Double, mainsHz: Double, measurement: Boolean) {
        val notch = FilterChain.mainsNotch(fs, mainsHz)
        val band: FilterChain = if (measurement) FilterChain(listOf(Biquad.highPass(0.05, fs), Biquad.lowPass(40.0, fs)))
        else FilterChain.bandPass(0.5, 40.0, fs)
        fun process(x: Double) = band.process(notch.process(x))
    }

    private val monitor = Array(leadCount) { Chain(fs, mainsHz, measurement = false) }
    private val measure = Array(leadCount) { Chain(fs, mainsHz, measurement = true) }

    /** First sample of each lead: subtracted so that electrode DC offsets don't ring in the filters. */
    private var offset: DoubleArray? = null
    private val raw = DoubleArray(leadCount)
    private val detector = RPeakDetector(fs)

    private inner class LeadQuality {
        val sum = MovingAverage(qWin); val sq = MovingAverage(qWin)
        val lo = WindowExtreme(qWin, min = true); val hi = WindowExtreme(qWin, min = false)
        fun add(x: Double) { sum.add(x); sq.add(x * x); lo.add(x); hi.add(x) }
        fun value(): EcgQuality {
            if (samples < qWin) return EcgQuality.STARTING
            val sd = sqrt((sq.mean - sum.mean * sum.mean).coerceAtLeast(0.0))
            return when {
                sd < FLAT_SD_UV -> EcgQuality.FLAT
                hi.value - lo.value > NOISY_PTP_UV -> EcgQuality.NOISY
                else -> EcgQuality.OK
            }
        }
    }

    private val qWin = (2.0 * fs).toInt().coerceAtLeast(2)
    private val leadQ = Array(leadCount) { LeadQuality() }
    private var samples = 0L
    private var lastTime = Double.NaN
    private var firstTime = Double.NaN

    // Measurement-filtered leads of the last seconds, for cutting out beats.
    private val ringN = (RING_S * fs).roundToInt()
    private val ringT = DoubleArray(ringN)
    private val ringM = Array(leadCount) { FloatArray(ringN) }
    private val pre = (BeatWindow.PRE_S * fs).roundToInt()
    private val post = (BeatWindow.POST_S * fs).roundToInt()
    private val waiting = ArrayDeque<Beat>()
    private val windows = ArrayDeque<Pair<BeatWindow, BeatClass>>()

    private val _beats = ArrayList<Beat>()
    private val _classified = ArrayList<ClassifiedBeat>()
    private var lastBeatTime = Double.NaN
    private var badSinceLastBeat = false

    // Usual beat: QRS of each lead (mean removed), and its width.
    private val qrsHalf = (0.08 * fs).roundToInt()
    private val template = arrayOfNulls<DoubleArray>(leadCount)
    private var templateWidth = Double.NaN
    private val learning = ArrayList<Pair<Array<DoubleArray>, Double?>>()
    private var wideRun = 0

    val findings = FindingTracker()
    private var nextSecond = Double.NaN
    private var nextRhythm = Double.NaN
    private var nextMeasure = Double.NaN

    /** All beats so far, oldest first. */
    val beats: List<Beat> get() = _beats

    /** Beats with their class, about 0.6 s behind [beats]. */
    val classified: List<ClassifiedBeat> get() = _classified

    /** Latest median-beat measurements (every [MEASURE_S]), null until there are enough normal beats. */
    var measurements: EcgMeasurements? = null
        private set

    private val history = ArrayList<EcgMeasurements>()

    /** Every measurement so far (median-beat curves only with keepMedianBeats). */
    val measurementHistory: List<EcgMeasurements> get() = history

    var irregularity: RhythmIrregularity? = null
        private set

    init {
        setup.check(nCh)
    }

    fun process(chunk: SampleChunk): EcgUpdate {
        require(chunk.channelCount == nCh) { "expected $nCh channels, got ${chunk.channelCount}" }
        val out = Array(leadCount) { FloatArray(chunk.sampleCount) }
        val found = ArrayList<Beat>(2)
        for (s in 0 until chunk.sampleCount) {
            setup.derive(chunk, s, raw)
            val off = offset ?: raw.copyOf().also { offset = it }
            val slot = (samples % ringN).toInt()
            val t = chunk.timestamps[s]
            for (l in 0 until leadCount) {
                val x = raw[l] - off[l]
                val m = monitor[l].process(x)
                out[l][s] = m.toFloat()
                leadQ[l].add(m)
                ringM[l][slot] = measure[l].process(x).toFloat()
            }
            ringT[slot] = t
            samples++
            lastTime = t
            if (firstTime.isNaN()) { firstTime = t; nextSecond = t + 1; nextRhythm = t + RHYTHM_S; nextMeasure = t + MEASURE_S }
            detector.process(out[det][s].toDouble(), t)?.let { onBeat(it); found += it }
            while (waiting.isNotEmpty() && t >= waiting.first().time + BeatWindow.POST_S) cut(waiting.removeFirst())
            if (t >= nextSecond) { everySecond(t); nextSecond += 1.0 }
            if (t >= nextRhythm) { rhythm(t); nextRhythm += RHYTHM_S }
            if (t >= nextMeasure) { measureNow(t); nextMeasure += MEASURE_S }
        }
        return EcgUpdate(chunk.timestamps, out, found, det)
    }

    private fun onBeat(b: Beat) {
        _beats += b
        waiting += b
        val gap = if (lastBeatTime.isNaN()) Double.NaN else b.time - lastBeatTime
        if (!gap.isNaN() && gap > limits.pauseSeconds && !badSinceLastBeat) {
            findings.event(FindingKind.PAUSE, lastBeatTime, gap * 1000, severity = Severity.REVIEW)
        }
        lastBeatTime = b.time
        badSinceLastBeat = false
    }

    /** Detection-lead quality, plus NO_BEATS. */
    val quality: EcgQuality
        get() {
            val q = leadQ[det].value()
            return when {
                q != EcgQuality.OK -> q
                samples > 5 * fs && (_beats.isEmpty() || lastTime - _beats.last().time > 3.0) -> EcgQuality.NO_BEATS
                else -> q
            }
        }

    /** Signal quality of every lead. */
    val leadQuality: List<EcgQuality> get() = leadQ.map { it.value() }

    /** Beats per minute from the median of the last 5 normal RR intervals; null if unknown. */
    val heartRate: Double?
        get() {
            if (quality != EcgQuality.OK) return null
            val rr = _beats.takeLast(8).mapNotNull { it.rr }
            val ok = Hrv.normal(rr)
            val nn = rr.filterIndexed { i, _ -> ok[i] }.takeLast(5).sorted()
            return if (nn.isEmpty()) null else 60.0 / nn[nn.size / 2]
        }

    /** HRV over the beats of the last [seconds] (all beats when null). */
    fun hrv(seconds: Double? = null): HrvSummary? {
        val from = if (seconds == null) Double.NEGATIVE_INFINITY else lastTime - seconds
        return Hrv.summary(_beats.filter { it.time >= from }.mapNotNull { it.rr })
    }

    /** Beats of each class so far. */
    fun classCounts(): Map<BeatClass, Int> = _classified.groupingBy { it.kind }.eachCount()

    /** Ends the analysis (recordings): closes open findings. */
    fun finish() {
        while (waiting.isNotEmpty() && lastTime >= waiting.first().time + BeatWindow.POST_S) cut(waiting.removeFirst())
        findings.finish()
    }

    // ---- beats ----

    private fun cut(b: Beat) {
        // R sample: the newest ring sample at or before the beat time.
        var back = -1
        for (k in 0 until ringN) {
            val i = samples - 1 - k
            if (i < 0) break
            if (ringT[(i % ringN).toInt()] <= b.time) { back = k; break }
        }
        if (back < 0) return
        val rAbs = samples - 1 - back
        if (rAbs - pre < maxOf(0L, samples - ringN) || rAbs + post > samples - 1) return
        val leads = Array(leadCount) { l -> FloatArray(pre + post + 1) { ringM[l][((rAbs - pre + it) % ringN).toInt()] } }
        val w = BeatWindow(b.time, b.rr, leads, pre)
        val kind = classify(w, b)
        windows.addLast(w to kind.kind)
        while (windows.size > MAX_WINDOWS) windows.removeFirst()
        _classified += kind
        onClassified(kind)
    }

    private fun qrsVectors(w: BeatWindow): Array<DoubleArray> = Array(leadCount) { l ->
        val x = w.leads[l]
        val seg = DoubleArray(2 * qrsHalf + 1) { x[w.r - qrsHalf + it].toDouble() }
        val m = seg.average()
        for (i in seg.indices) seg[i] -= m
        seg
    }

    private fun classify(w: BeatWindow, b: Beat): ClassifiedBeat {
        val good = leadQ.map { it.value() == EcgQuality.OK }
        if (!good[det]) return ClassifiedBeat(b, BeatClass.UNCLASSIFIED, null, null)
        val use = (0 until leadCount).filter { good[it] }
        val width = Delineation.qrs(use.map { w.leads[it] }, w.r, fs)?.let { (it.last - it.first) * 1000 / fs }
        val vec = qrsVectors(w)
        if (template[det] == null) {
            learning += vec to width
            if (learning.size >= LEARN_BEATS) {
                for (l in 0 until leadCount) {
                    template[l] = DoubleArray(vec[l].size) { i -> learning.map { it.first[l][i] }.sorted()[learning.size / 2] }
                }
                templateWidth = learning.mapNotNull { it.second }.sorted().let { if (it.isEmpty()) Double.NaN else it[it.size / 2] }
                learning.clear()
            }
            return ClassifiedBeat(b, BeatClass.NORMAL, width, null)
        }
        var ab = 0.0; var aa = 0.0; var bb = 0.0
        for (l in use) {
            val tp = template[l] ?: continue
            val v = vec[l]
            for (i in v.indices) { ab += v[i] * tp[i]; aa += v[i] * v[i]; bb += tp[i] * tp[i] }
        }
        val corr = if (aa > 0 && bb > 0) ab / sqrt(aa * bb) else 0.0
        val wide = corr < MIN_CORRELATION ||
            (width != null && width >= limits.qrsWideMs && !templateWidth.isNaN() && width > templateWidth + WIDER_MS)
        // Usual RR: median of the last 8 intervals of narrow beats. Premature ones included, so a
        // lasting rate change (exercise, end of an arrhythmia) becomes the new usual within a few beats.
        val ref = _classified.takeLast(8).filter { it.kind == BeatClass.NORMAL || it.kind == BeatClass.PREMATURE }
            .mapNotNull { it.beat.rr }.sorted()
        val premature = !wide && w.rr != null && ref.size >= 3 && w.rr < PREMATURE_FRACTION * ref[ref.size / 2]
        val kind = when {
            wide -> BeatClass.WIDE
            premature -> BeatClass.PREMATURE
            else -> BeatClass.NORMAL
        }
        if (kind == BeatClass.NORMAL) {
            for (l in use) { val tp = template[l] ?: continue; for (i in tp.indices) tp[i] = 0.95 * tp[i] + 0.05 * vec[l][i] }
            if (width != null && !templateWidth.isNaN()) templateWidth = 0.95 * templateWidth + 0.05 * width
        }
        return ClassifiedBeat(b, kind, width, corr)
    }

    private fun onClassified(c: ClassifiedBeat) {
        val t = c.beat.time
        val irregular = findings.active.any { it.kind == FindingKind.IRREGULAR_RHYTHM }
        when (c.kind) {
            BeatClass.WIDE -> { wideRun++; findings.event(FindingKind.WIDE_BEATS, t, c.qrsMs) }
            else -> {
                if (wideRun >= 3) findings.event(FindingKind.WIDE_BEAT_RUN, t, wideRun.toDouble(), severity = Severity.REVIEW)
                wideRun = 0
                if (c.kind == BeatClass.PREMATURE && !irregular) findings.event(FindingKind.PREMATURE_BEATS, t)
            }
        }
    }

    // ---- periodic checks ----

    private fun everySecond(t: Double) {
        val q = quality
        if (q == EcgQuality.FLAT || q == EcgQuality.NOISY) badSinceLastBeat = true
        val lq = leadQuality
        val bad = lq.indices.filter { lq[it] == EcgQuality.FLAT || lq[it] == EcgQuality.NOISY }
        findings.state(FindingKind.LEAD_SIGNAL, t, bad.isNotEmpty(), bad.size.toDouble(), bad.map { leadNames[it] }, Severity.NOTE, minSeconds = 3.0)

        // Rate over the last 10 s from the beat count (robust to irregular rhythms).
        val recent = _beats.filter { it.time > t - limits.rateSeconds }
        val rate = if (q == EcgQuality.OK && recent.size >= 3) 60.0 * (recent.size - 1) / (recent.last().time - recent.first().time) else null
        val fast = rate != null && rate > limits.tachycardiaBpm
        val slow = rate != null && rate < limits.bradycardiaBpm
        findings.state(FindingKind.FAST_RATE, t, fast, rate, severity = if (fast && rate!! > 150) Severity.REVIEW else Severity.NOTE, minSeconds = limits.rateSeconds)
        findings.state(FindingKind.SLOW_RATE, t, slow, rate, severity = if (slow && rate!! < 40) Severity.REVIEW else Severity.NOTE, minSeconds = limits.rateSeconds)

        // Beats during an irregular rhythm are "premature" all the time: leave them out.
        val irregularEnd = findings.all.filter { it.kind == FindingKind.IRREGULAR_RHYTHM }.maxOfOrNull { it.end } ?: Double.NEGATIVE_INFINITY
        val minute = _classified.filter { it.beat.time > maxOf(t - 60, irregularEnd) && it.kind != BeatClass.UNCLASSIFIED }
        val ectopic = minute.count { it.kind == BeatClass.PREMATURE || it.kind == BeatClass.WIDE }
        val pct = if (minute.size >= 20) 100.0 * ectopic / minute.size else 0.0
        val irregular = findings.active.any { it.kind == FindingKind.IRREGULAR_RHYTHM }
        findings.state(FindingKind.FREQUENT_ECTOPY, t, pct > limits.frequentEctopyPct && !irregular, pct, severity = Severity.REVIEW)
        findings.tick(t)
    }

    private fun rhythm(t: Double) {
        val rr = _classified.filter { it.kind == BeatClass.NORMAL || it.kind == BeatClass.PREMATURE }.mapNotNull { it.beat.rr }
        val r = if (quality == EcgQuality.OK) Rhythm.irregularity(rr) else null
        irregularity = r
        findings.state(FindingKind.IRREGULAR_RHYTHM, t, r?.irregular == true, r?.nRmssd?.times(100), minSeconds = 10.0)
    }

    private fun measureNow(t: Double) {
        val good = BooleanArray(leadCount) { leadQ[it].value() == EcgQuality.OK }
        val recent = windows.filter { it.first.time > t - MEASURE_S - BeatWindow.POST_S }
        val beats = recent.filter { it.second == BeatClass.NORMAL }.map { it.first }
        // Regular enough for intervals: RR variation between usual beats that follow usual beats
        // (isolated ectopic beats and their pauses left out; an irregular rhythm has no such order).
        val nn = recent.indices.drop(1).filter { recent[it].second == BeatClass.NORMAL && recent[it - 1].second == BeatClass.NORMAL }
            .mapNotNull { recent[it].first.rr }
        val cv = if (nn.size < 3) Double.MAX_VALUE else nn.average().let { mean -> sqrt(nn.sumOf { (it - mean) * (it - mean) } / (nn.size - 1)) / mean }
        val narrow = recent.count { it.second == BeatClass.NORMAL || it.second == BeatClass.PREMATURE }
        val irregular = findings.active.any { it.kind == FindingKind.IRREGULAR_RHYTHM }
        val regular = cv <= MAX_RR_CV && beats.size >= MIN_NORMAL_FRACTION * narrow && !irregular
        val m = if (beats.size >= MIN_MEASURE_BEATS) {
            MedianBeat.measure(beats, fs, leadNames, setup.standardLeads, good, det, regular = regular)
        } else null
        measurements = m
        if (m != null) history += if (keepMedianBeats) m else m.copy(median = emptyList())
        measurementFindings(m, t)
    }

    private fun measurementFindings(m: EcgMeasurements?, t: Double) {
        val lim = limits
        fun st(kind: FindingKind, present: Boolean, value: Double? = null, leads: List<String> = emptyList(), sev: Severity = Severity.NOTE) =
            findings.state(kind, t, m != null && present, value, leads, sev)
        val irregular = findings.active.any { it.kind == FindingKind.IRREGULAR_RHYTHM }
        st(FindingKind.NO_P_WAVE, m?.pWave == false && !irregular)
        st(FindingKind.LONG_PR, (m?.prMs ?: 0.0) > lim.prLongMs, m?.prMs)
        st(FindingKind.SHORT_PR, m?.prMs != null && m.prMs < lim.prShortMs, m?.prMs)
        st(FindingKind.WIDE_QRS, m != null && m.qrsMs >= lim.qrsWideMs, m?.qrsMs, sev = Severity.REVIEW)
        val qtc = m?.qtcBazettMs
        st(FindingKind.LONG_QTC, qtc != null && qtc > lim.qtcLongMs, qtc, sev = Severity.REVIEW)
        st(FindingKind.SHORT_QTC, qtc != null && qtc < lim.qtcShortMs, qtc)
        val axis = m?.qrsAxis
        st(FindingKind.EXTREME_AXIS, axis != null && axis < -90, axis, sev = Severity.REVIEW)
        st(FindingKind.LEFT_AXIS, axis != null && axis >= -90 && axis < lim.axisLeftDeg, axis)
        st(FindingKind.RIGHT_AXIS, axis != null && axis > lim.axisRightDeg, axis)
        st(FindingKind.LOW_VOLTAGE, (m?.limbQrsMaxPtp ?: Double.MAX_VALUE) < lim.lowVoltageUv, m?.limbQrsMaxPtp)
        st(FindingKind.HIGH_VOLTAGE, (m?.sokolowLyon ?: 0.0) >= lim.sokolowLyonUv, m?.sokolowLyon)

        // Arm electrodes swapped (or a rare anatomy): lead I upside down, negative P and QRS.
        val std = setup.standardLeads
        val leadI = std?.indexOf(Lead.I)?.takeIf { it >= 0 }?.let { m?.leads?.get(it) }
        st(FindingKind.ARM_ELECTRODES_SWAPPED,
            m?.pWave == true && leadI != null && leadI.qrsNet < 0 && leadI.pAmp < 0, sev = Severity.REVIEW)

        // ST: per lead against its limit; two leads of one region → review, one lead → note.
        val good = leadQuality
        val ms = m?.leads.orEmpty()
        fun elevationLimit(i: Int) = if (std?.get(i) == Lead.V2 || std?.get(i) == Lead.V3) lim.stElevationV2V3Uv else lim.stElevationUv
        val usable = if (m?.regular != true) emptyList() else ms.indices.filter { good.getOrNull(it) == EcgQuality.OK && std?.get(it) != Lead.AVR }
        val up = usable.filter { ms[it].stJ >= elevationLimit(it) }
        val down = usable.filter { ms[it].stJ <= -lim.stDepressionUv }
        fun severity(idx: List<Int>): Severity {
            if (std == null) return Severity.NOTE
            val leads = idx.map { std[it] }.toSet()
            return if (REGIONS.any { r -> leads.count { it in r } >= 2 }) Severity.REVIEW else Severity.NOTE
        }
        st(FindingKind.ST_ELEVATION, up.isNotEmpty(), up.maxOfOrNull { ms[it].stJ }, up.map { ms[it].lead }, severity(up))
        st(FindingKind.ST_DEPRESSION, down.isNotEmpty(), down.minOfOrNull { ms[it].stJ }, down.map { ms[it].lead }, severity(down))
    }

    companion object {
        /** Standard deviation below this over 2 s (µV): no ECG. A real ECG has R waves of ~0.5–2 mV. */
        const val FLAT_SD_UV = 5.0

        /** Peak-to-peak above this over 2 s (µV): saturation or movement artefact. */
        const val NOISY_PTP_UV = 10_000.0

        const val MEASURE_S = 10.0
        const val RHYTHM_S = 5.0
        const val MIN_MEASURE_BEATS = 4
        const val LEARN_BEATS = 8
        const val MIN_CORRELATION = 0.80
        const val WIDER_MS = 30.0
        const val PREMATURE_FRACTION = 0.80

        /** NN-interval coefficient of variation above which a 10-s window is too irregular for PR, QT and ST. */
        const val MAX_RR_CV = 0.12

        /** …and at least this share of the narrow beats must be usual ones (not premature). */
        const val MIN_NORMAL_FRACTION = 0.75
        private const val RING_S = 4.0
        private const val MAX_WINDOWS = 40

        /** Neighbouring leads that look at the same region of the heart. */
        val REGIONS = listOf(
            setOf(Lead.II, Lead.III, Lead.AVF),
            setOf(Lead.I, Lead.AVL, Lead.V5, Lead.V6),
            setOf(Lead.V1, Lead.V2, Lead.V3, Lead.V4),
        )
    }
}
