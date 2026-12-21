"""Translated names of things that appear on several screens."""

from PySide6.QtCore import QCoreApplication

from cardiorecorder.application.messages import LinkState
from cardiorecorder.domain.battery import Battery
from cardiorecorder.presentation.theme import colors
from cardiorecorder.presentation.widgets import number
from cardiorecorder.processing.ecg.findings import EcgLimits, Finding, FindingKind
from cardiorecorder.processing.ecg.processor import BeatClass, EcgQuality
from cardiorecorder.processing.impedance import ImpedanceLevel

translate = QCoreApplication.translate


def already_running() -> str:
    return translate("Texts", "CardioRecorder is already running on this computer.")


def error(message: str) -> str:
    return translate("Texts", "Error: {message}").format(message=message)


def link(state: LinkState | None, message: str) -> str:
    """Empty while the stream is fine."""
    if message:
        return translate("Texts", "Signal stopped: {message}").format(message=message)
    if state is LinkState.CONNECTING:
        return translate("Texts", "Connecting…")
    if state is LinkState.NO_DATA:
        return translate(
            "Texts", "No data is arriving: check that the headset is on and streaming."
        )
    return ""


def _duration(minutes: int) -> str:
    if minutes < 5:
        return translate("Texts", "less than 5 min")
    if minutes < 60:
        return translate("Texts", "about {m} min").format(m=minutes)
    if minutes % 60:
        return translate("Texts", "about {h} h {m} min").format(h=minutes // 60, m=minutes % 60)
    return translate("Texts", "about {h} h").format(h=minutes // 60)


def battery(b: Battery) -> str:
    """Rich text: charge and how long it will last."""
    text = translate("Texts", "Battery: {percent} %").format(percent=b.percent)
    if b.charging:
        return text + " · " + translate("Texts", "charging")
    if b.minutes_left is None:
        text += " · " + translate("Texts", "measuring time left…")
    else:
        text += " · " + translate("Texts", "{time} left").format(time=_duration(b.minutes_left))
    return f'<span style="color:{colors().warning}">⚠ {text}</span>' if b.alert else text


def battery_low(name: str, b: Battery) -> str:
    text = translate("Texts", "{name}: battery {percent} %").format(name=name, percent=b.percent)
    if b.minutes_left is None:
        return text
    left = translate("Texts", "{time} left").format(time=_duration(b.minutes_left))
    return f"{text}, {left}"


def impedance(level: ImpedanceLevel) -> tuple[str, str]:
    """Text and colour."""
    c = colors()
    return {
        ImpedanceLevel.GOOD: (translate("Texts", "good"), c.good),
        ImpedanceLevel.FAIR: (translate("Texts", "usable"), c.warning),
        ImpedanceLevel.POOR: (translate("Texts", "poor: press the electrode or add gel"), c.bad),
        ImpedanceLevel.NO_CONTACT: (translate("Texts", "no contact"), c.bad),
    }[level]


def ecg_quality(q: EcgQuality) -> tuple[str, str]:
    """Text and colour."""
    c = colors()
    return {
        EcgQuality.STARTING: (translate("Texts", "Starting…"), c.neutral),
        EcgQuality.OK: (translate("Texts", "Signal OK"), c.good),
        EcgQuality.FLAT: (translate("Texts", "No signal: check the electrodes"), c.bad),
        EcgQuality.NOISY: (
            translate("Texts", "Noisy signal: keep still, check the electrodes"),
            c.warning,
        ),
        EcgQuality.NO_BEATS: (
            translate("Texts", "No heartbeat detected: check the electrodes and the lead"),
            c.warning,
        ),
    }[q]


def beat_class(b: BeatClass) -> str:
    return {
        BeatClass.NORMAL: translate("Texts", "usual"),
        BeatClass.PREMATURE: translate("Texts", "premature"),
        BeatClass.WIDE: translate("Texts", "wide / different"),
        BeatClass.UNCLASSIFIED: translate("Texts", "not classified"),
    }[b]


def finding(f: Finding, limits: EcgLimits) -> str:  # noqa: PLR0911, PLR0912 - one per kind
    """One finding as a sentence with its numbers."""
    k, v = FindingKind, f.value
    leads = ", ".join(f.leads)

    def text(template: str, limit: float | None = None, scale: float = 1.0, digits: int = 0) -> str:
        shown = None if v is None else v / scale
        bound = None if limit is None else limit / scale
        return template.format(
            value=number(shown, digits), limit=number(bound, digits), leads=leads
        )

    match f.kind:
        case k.LEAD_SIGNAL:
            return text(translate("Texts", "Poor signal in {leads}"))
        case k.ARM_ELECTRODES_SWAPPED:
            return translate(
                "Texts",
                "Lead I upside down (negative P and QRS): check the arm electrodes "
                "(LA and RA swapped?)",
            )
        case k.FAST_RATE:
            return text(
                translate("Texts", "Fast heart rate, up to {value} bpm (limit {limit})"),
                limits.tachycardia_bpm,
            )
        case k.SLOW_RATE:
            return text(
                translate("Texts", "Slow heart rate, down to {value} bpm (limit {limit})"),
                limits.bradycardia_bpm,
            )
        case k.PAUSE:
            return text(
                translate("Texts", "Pause between beats, longest {value} s (limit {limit} s)"),
                limits.pause_seconds * 1000,
                1000,
                1,
            )
        case k.IRREGULAR_RHYTHM:
            return translate(
                "Texts",
                "Irregular RR intervals without a pattern, as seen in atrial fibrillation or "
                "frequent premature beats: review the trace",
            )
        case k.NO_P_WAVE:
            return translate("Texts", "No clear P wave in the median beat")
        case k.PREMATURE_BEATS:
            return translate("Texts", "Premature beats with the usual shape")
        case k.WIDE_BEATS:
            return translate("Texts", "Beats with a wide or different shape")
        case k.WIDE_BEAT_RUN:
            return text(translate("Texts", "Run of {value} wide beats in a row"))
        case k.FREQUENT_ECTOPY:
            return text(
                translate(
                    "Texts",
                    "Premature or wide beats: {value} % of beats in a minute (limit {limit} %)",
                ),
                limits.frequent_ectopy_pct,
            )
        case k.LONG_PR:
            return text(
                translate("Texts", "PR interval {value} ms (above {limit})"), limits.pr_long_ms
            )
        case k.SHORT_PR:
            return text(
                translate("Texts", "PR interval {value} ms (below {limit})"), limits.pr_short_ms
            )
        case k.WIDE_QRS:
            return text(
                translate("Texts", "QRS duration {value} ms ({limit} or more)"), limits.qrs_wide_ms
            )
        case k.LONG_QTC:
            return text(
                translate("Texts", "QTc (Bazett) {value} ms (above {limit})"), limits.qtc_long_ms
            )
        case k.SHORT_QTC:
            return text(
                translate("Texts", "QTc (Bazett) {value} ms (below {limit})"), limits.qtc_short_ms
            )
        case k.LEFT_AXIS:
            return text(
                translate("Texts", "QRS axis {value}° (left of {limit}°)"), limits.axis_left_deg
            )
        case k.RIGHT_AXIS:
            return text(
                translate("Texts", "QRS axis {value}° (right of {limit}°)"), limits.axis_right_deg
            )
        case k.EXTREME_AXIS:
            return text(translate("Texts", "QRS axis {value}° (between −90° and ±180°)"))
        case k.ST_ELEVATION:
            return text(
                translate("Texts", "ST elevation up to {value} mV in {leads}"), None, 1000, 2
            )
        case k.ST_DEPRESSION:
            return text(
                translate("Texts", "ST depression down to {value} mV in {leads}"), None, 1000, 2
            )
        case k.LOW_VOLTAGE:
            return text(
                translate(
                    "Texts",
                    "Low QRS voltage in the limb leads, largest {value} mV (below {limit})",
                ),
                limits.low_voltage_uv,
                1000,
                2,
            )
        case k.HIGH_VOLTAGE:
            return text(
                translate("Texts", "High QRS voltage: Sokolow–Lyon {value} mV ({limit} or more)"),
                limits.sokolow_lyon_uv,
                1000,
                1,
            )
