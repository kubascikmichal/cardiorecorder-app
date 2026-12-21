package io.github.kubascikmichal.cardiorecorder.core.ecg

import io.github.kubascikmichal.cardiorecorder.core.recording.Xdf
import io.github.kubascikmichal.cardiorecorder.core.recording.child
import io.github.kubascikmichal.cardiorecorder.core.recording.children
import org.w3c.dom.Element

/**
 * The ECG setup in a recording's stream header (`<desc><neurorehab>…`), by channel label so the
 * file explains itself:
 *
 *     <ecg_lead><plus>LA</plus><minus>RA</minus></ecg_lead>                    one lead
 *     <ecg_12lead reference="RA"><electrode name="LA">Ch1</electrode>…
 *         <detection>II</detection></ecg_12lead>                                 12-lead
 */
object EcgSetupXml {
    fun write(setup: EcgSetup, channels: List<String>): String = when (setup) {
        is EcgLead -> "<ecg_lead><plus>${Xdf.escape(channels[setup.plus])}</plus>" +
            "<minus>${Xdf.escape(setup.minus?.let(channels::get) ?: "")}</minus></ecg_lead>"
        is TwelveLeadSetup -> buildString {
            append("<ecg_12lead reference=\"RA\" bias=\"RL\">")
            setup.labels(channels).forEach { (e, l) -> append("<electrode name=\"${e.name}\">${Xdf.escape(l)}</electrode>") }
            append("<detection>${setup.detection.name}</detection></ecg_12lead>")
        }
    }

    /** From the `<neurorehab>` element; null if the header has no ECG setup or it doesn't fit [channels]. */
    fun read(neurorehab: Element?, channels: List<String>): EcgSetup? {
        neurorehab?.child("ecg_12lead")?.let { x ->
            val map = x.children("electrode").mapNotNull { e ->
                runCatching { Electrode.valueOf(e.getAttribute("name")) }.getOrNull()?.let { it to e.textContent.trim() }
            }.toMap()
            val detection = runCatching { Lead.valueOf(x.child("detection")?.textContent?.trim().orEmpty()) }.getOrDefault(Lead.II)
            return TwelveLeadSetup.fromLabels(map, channels, detection)
        }
        val lead = neurorehab?.child("ecg_lead") ?: return null
        val plus = lead.child("plus")?.textContent?.let(channels::indexOf)?.takeIf { it >= 0 } ?: return null
        val minus = lead.child("minus")?.textContent?.takeIf { it.isNotEmpty() }?.let(channels::indexOf)?.takeIf { it >= 0 }
        return EcgLead(plus, minus)
    }
}
