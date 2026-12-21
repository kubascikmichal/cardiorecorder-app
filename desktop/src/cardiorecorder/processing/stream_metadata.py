"""App-specific part of a recorded stream's header, readable by the tablet app and
by NeuroRehab, which gave the element its name.

    <neurorehab>
      <ecg_lead><plus>LA</plus><minus>RA</minus></ecg_lead>                        one lead
      <ecg_12lead reference="RA" bias="RL"><electrode name="LA">Ch1</electrode>…
          <detection>II</detection></ecg_12lead>                                     12 leads
    </neurorehab>

Everything is stored by channel label, so the file explains itself.
"""

import xml.etree.ElementTree as ET
from collections.abc import Sequence

from cardiorecorder.processing.ecg.leads import (
    EcgSetup,
    Electrode,
    Lead,
    SingleLead,
    TwelveLeadSetup,
)


def _add(parent: ET.Element, tag: str, text: str) -> ET.Element:
    e = ET.SubElement(parent, tag)
    e.text = text
    return e


def metadata_xml(
    channels: Sequence[str],
    ecg: EcgSetup | None = None,
) -> str:
    root = ET.Element("neurorehab")
    if isinstance(ecg, SingleLead):
        lead = ET.SubElement(root, "ecg_lead")
        _add(lead, "plus", channels[ecg.plus])
        _add(lead, "minus", "" if ecg.minus is None else channels[ecg.minus])
    elif ecg is not None:
        twelve = ET.SubElement(root, "ecg_12lead", reference="RA", bias="RL")
        for electrode, label in ecg.labels(channels).items():
            _add(twelve, "electrode", label).set("name", electrode.value)
        _add(twelve, "detection", ecg.detection.name)
    return ET.tostring(root, encoding="unicode")


def read_ecg_setup(metadata: ET.Element | None, channels: Sequence[str]) -> EcgSetup | None:
    """None if there is no ECG setup or it doesn't fit `channels`."""
    if metadata is None:
        return None
    twelve = metadata.find("ecg_12lead")
    if twelve is not None:
        names = {e.value for e in Electrode}
        labels = {
            Electrode(e.get("name", "")): (e.text or "").strip()
            for e in twelve.findall("electrode")
            if e.get("name") in names
        }
        detection = twelve.findtext("detection", "").strip()
        lead = Lead[detection] if detection in Lead.__members__ else Lead.II
        return TwelveLeadSetup.from_labels(labels, channels, lead)
    plus = metadata.findtext("ecg_lead/plus")
    if plus not in channels:
        return None
    minus = metadata.findtext("ecg_lead/minus")
    return SingleLead(
        channels.index(plus), channels.index(minus) if minus and minus in channels else None
    )
