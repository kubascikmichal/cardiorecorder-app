package io.github.kubascikmichal.cardiorecorder.core.quality

/** Electrode impedance per channel, in kΩ, as measured by the headset. */
data class ImpedanceReading(val labels: List<String>, val kOhm: List<Double>)

enum class ImpedanceLevel { GOOD, FAIR, POOR, NO_CONTACT }

/**
 * Traffic light per electrode. The default limits for gelled electrodes are **placeholders**:
 * compare with BrainAccess Board for the same headset and electrodes, then adjust.
 */
data class ImpedanceLimits(val goodBelow: Double, val fairBelow: Double, val noContactAbove: Double) {
    fun level(kOhm: Double): ImpedanceLevel = when {
        kOhm.isNaN() || kOhm >= noContactAbove -> ImpedanceLevel.NO_CONTACT
        kOhm < goodBelow -> ImpedanceLevel.GOOD
        kOhm < fairBelow -> ImpedanceLevel.FAIR
        else -> ImpedanceLevel.POOR
    }

    companion object {
        val GEL = ImpedanceLimits(goodBelow = 20.0, fairBelow = 50.0, noContactAbove = 1000.0)
    }
}
