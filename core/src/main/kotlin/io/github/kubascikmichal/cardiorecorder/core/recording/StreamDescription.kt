package io.github.kubascikmichal.cardiorecorder.core.recording

import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgSetup
import io.github.kubascikmichal.cardiorecorder.core.ecg.EcgSetupXml

/**
 * `<desc>` content of a recorded stream: the device, and what offline analysis needs (ECG lead or
 * 12-lead wiring). Same for live recordings and the example recordings.
 *
 * The element is called `<neurorehab>` on purpose: NeuroRehab reads the same files.
 */
object StreamDescription {
    fun xml(model: String, channels: List<String>, ecg: EcgSetup? = null): String = buildString {
        append("<acquisition><manufacturer>Neurotechnology</manufacturer><model>${Xdf.escape(model)}</model></acquisition>")
        append("<neurorehab>")
        ecg?.let { append(EcgSetupXml.write(it, channels)) }
        append("</neurorehab>")
    }
}
