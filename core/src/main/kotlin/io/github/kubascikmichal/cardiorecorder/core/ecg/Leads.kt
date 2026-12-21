package io.github.kubascikmichal.cardiorecorder.core.ecg

import io.github.kubascikmichal.cardiorecorder.core.domain.SampleChunk

/** The 12 standard ECG leads. */
enum class Lead(val label: String) {
    I("I"), II("II"), III("III"), AVR("aVR"), AVL("aVL"), AVF("aVF"),
    V1("V1"), V2("V2"), V3("V3"), V4("V4"), V5("V5"), V6("V6");

    val isLimb: Boolean get() = ordinal <= AVF.ordinal
}

/**
 * Electrodes of a 12-lead ECG measured against the headset's reference electrode on the
 * **right arm (RA)**; the bias (driven-right-leg) electrode goes on the right leg (RL).
 * That needs exactly 8 channels, so a BrainAccess MINI is enough.
 */
enum class Electrode { LA, LL, V1, V2, V3, V4, V5, V6 }

/**
 * How the ECG leads are formed from the channels of a stream. Same for live data and recordings.
 * Implementations: [EcgLead] (one lead) and [TwelveLeadSetup].
 */
sealed interface EcgSetup {
    /** Names of the derived leads, in the order [derive] writes them. */
    fun leadNames(channels: List<String>): List<String>

    val leadCount: Int

    /** Index (into the derived leads) of the lead used for beat detection and the rhythm strip. */
    val detectionLead: Int

    /** Standard leads, when known (12-lead setup), in the order [derive] writes them. */
    val standardLeads: List<Lead>? get() = null

    /** Writes the leads of sample [s] of [chunk] into [out] (µV). */
    fun derive(chunk: SampleChunk, s: Int, out: DoubleArray)

    /** Same for interleaved raw data (`data[sample * channels + channel]`). */
    fun derive(data: FloatArray, channels: Int, s: Int, out: DoubleArray)

    fun check(channelCount: Int)
}

/**
 * 12-lead ECG from electrodes measured against RA (the headset reference):
 *
 *     I = LA − RA = LA          II = LL          III = LL − LA
 *     aVR = RA − (LA + LL)/2 = −(LA + LL)/2
 *     aVL = LA − (RA + LL)/2 = LA − LL/2         aVF = LL − LA/2
 *     Vn = Vn − WCT,  WCT = (RA + LA + LL)/3 = (LA + LL)/3   (Wilson central terminal)
 *
 * [channel] maps electrodes to stream channels. LA and LL are required; missing chest electrodes
 * leave their V lead out.
 */
data class TwelveLeadSetup(
    val channel: Map<Electrode, Int>,
    val detection: Lead = Lead.II,
) : EcgSetup {
    init {
        require(Electrode.LA in channel && Electrode.LL in channel) { "12-lead ECG needs LA and LL" }
    }

    override val standardLeads: List<Lead> =
        Lead.entries.filter { it.isLimb || Electrode.valueOf(it.name) in channel }

    override val leadCount get() = standardLeads.size
    override val detectionLead get() = standardLeads.indexOf(detection).coerceAtLeast(0)

    override fun leadNames(channels: List<String>) = standardLeads.map { it.label }

    private val la = channel.getValue(Electrode.LA)
    private val ll = channel.getValue(Electrode.LL)
    private val chest = standardLeads.filter { !it.isLimb }.map { channel.getValue(Electrode.valueOf(it.name)) }.toIntArray()

    override fun derive(chunk: SampleChunk, s: Int, out: DoubleArray) =
        derive(chunk.data, chunk.channelCount, s, out)

    override fun derive(data: FloatArray, channels: Int, s: Int, out: DoubleArray) {
        val o = s * channels
        val a = data[o + la].toDouble()
        val f = data[o + ll].toDouble()
        out[0] = a; out[1] = f; out[2] = f - a
        out[3] = -(a + f) / 2; out[4] = a - f / 2; out[5] = f - a / 2
        val wct = (a + f) / 3
        for (k in chest.indices) out[6 + k] = data[o + chest[k]] - wct
    }

    override fun check(channelCount: Int) {
        require(channel.values.all { it in 0 until channelCount }) { "electrode outside $channelCount channels" }
        require(channel.values.toSet().size == channel.size) { "two electrodes on one channel" }
    }

    /** Electrode → channel label, for saving and for the recording header. */
    fun labels(channels: List<String>): Map<Electrode, String> = channel.mapValues { channels[it.value] }

    companion object {
        /**
         * By channel labels when they name the electrodes (LA, LL, V1…), otherwise channels in the
         * order LA, LL, V1…V6. Null with fewer than 2 channels.
         */
        fun default(channels: List<String>): TwelveLeadSetup? {
            val byName = Electrode.entries.mapNotNull { e ->
                channels.indexOfFirst { it.equals(e.name, ignoreCase = true) }.takeIf { it >= 0 }?.let { e to it }
            }.toMap()
            if (Electrode.LA in byName && Electrode.LL in byName) return TwelveLeadSetup(byName)
            if (channels.size < 2) return null
            return TwelveLeadSetup(Electrode.entries.take(channels.size).withIndex().associate { (i, e) -> e to i })
        }

        /** From saved electrode → channel labels; null if LA or LL can't be found. */
        fun fromLabels(map: Map<Electrode, String>, channels: List<String>, detection: Lead = Lead.II): TwelveLeadSetup? {
            val idx = map.mapNotNull { (e, l) -> channels.indexOf(l).takeIf { it >= 0 }?.let { e to it } }.toMap()
            if (Electrode.LA !in idx || Electrode.LL !in idx) return null
            return TwelveLeadSetup(idx, detection)
        }
    }
}
