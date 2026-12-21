"""Electrode placement guides: a drawing and numbered steps."""

from collections.abc import Callable

from PySide6.QtCore import QCoreApplication, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from cardiorecorder.presentation.plots import Plot
from cardiorecorder.presentation.theme import colors, with_alpha
from cardiorecorder.presentation.widgets import label, scrolled

translate = QCoreApplication.translate
W, H = 900.0, 1040.0
"""The drawings are made on this canvas and scaled to the widget."""

# Half width of the leg at heights, both as fractions of the leg length.
# IEC colour code of ECG electrodes (AHA uses other colours).
_IEC = {
    "RA": "#e53935",
    "LA": "#fdd835",
    "LL": "#43a047",
    "RL": "#212121",
    "V1": "#e53935",
    "V2": "#fdd835",
    "V3": "#43a047",
    "V4": "#795548",
    "V5": "#212121",
    "V6": "#8e24aa",
}


class _Drawing(Plot):
    def __init__(self, draw: Callable[[QPainter], None]) -> None:
        super().__init__(420)
        self.setMinimumWidth(380)
        self.draw = draw

    def paint(self, p: QPainter) -> None:
        scale = min(self.width() / W, self.height() / H)
        p.translate((self.width() - W * scale) / 2, (self.height() - H * scale) / 2)
        p.scale(scale, scale)
        self.draw(p)


def _text(
    p: QPainter,
    text: str,
    at: tuple[float, float],
    color: str,
    size: int = 24,
    *,
    bold: bool = False,
    align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft,
) -> None:
    font = QFont(p.font())
    font.setPixelSize(size)
    font.setBold(bold)
    p.setFont(font)
    p.setPen(QPen(QColor(color)))
    x, y = at
    left = {Qt.AlignmentFlag.AlignLeft: 0.0, Qt.AlignmentFlag.AlignHCenter: -400.0}.get(
        align, -800.0
    )
    p.drawText(QRectF(x + left, y - size, 800, size * 1.4), align, text)


def _electrode(p: QPainter, at: tuple[float, float], color: str, r: float = 13) -> None:
    p.setPen(QPen(QColor(colors().text), 2.5))
    p.setBrush(QColor(color))
    p.drawEllipse(QPointF(*at), r, r)
    p.setBrush(Qt.BrushStyle.NoBrush)


def _draw_torso(p: QPainter) -> None:
    """Front of the torso (the patient's left is on the viewer's right)."""
    c = colors()

    def o(x: float, y: float) -> QPointF:
        return QPointF(x * W, y * H)

    body = QPainterPath(o(0.43, 0.02))
    body.lineTo(o(0.43, 0.09))
    body.cubicTo(o(0.30, 0.10), o(0.14, 0.11), o(0.10, 0.18))
    for x, y in ((0.06, 0.48), (0.13, 0.49), (0.17, 0.32)):
        body.lineTo(o(x, y))
    body.cubicTo(o(0.19, 0.55), o(0.22, 0.75), o(0.20, 0.98))
    body.lineTo(o(0.80, 0.98))
    body.cubicTo(o(0.78, 0.75), o(0.81, 0.55), o(0.83, 0.32))
    for x, y in ((0.87, 0.49), (0.94, 0.48), (0.90, 0.18)):
        body.lineTo(o(x, y))
    body.cubicTo(o(0.86, 0.11), o(0.70, 0.10), o(0.57, 0.09))
    body.lineTo(o(0.57, 0.02))
    body.closeSubpath()
    p.setPen(QPen(QColor(c.muted), 3))
    p.setBrush(with_alpha(c.muted, 0.15))
    p.drawPath(body)
    # Collarbones and sternum.
    p.setPen(QPen(QColor(c.muted), 4))
    p.drawLine(o(0.47, 0.15), o(0.24, 0.13))
    p.drawLine(o(0.53, 0.15), o(0.76, 0.13))
    p.setPen(QPen(QColor(c.muted), 6))
    p.drawLine(o(0.5, 0.15), o(0.5, 0.50))
    # Intercostal spaces 2-6 on both sides of the sternum.
    for i, y in enumerate((0.215, 0.27, 0.325, 0.38, 0.435)):
        p.setPen(QPen(with_alpha(c.muted, 0.5), 2, Qt.PenStyle.DashLine))
        p.drawLine(o(0.25, y + 0.01 * i), o(0.48, y))
        p.drawLine(o(0.52, y), o(0.82, y + 0.012 * i))
        at = (0.235 * W, (y + 0.01 * i + 0.006) * H)
        _text(p, str(i + 2), at, c.muted, 18, align=Qt.AlignmentFlag.AlignHCenter)
    # Mid-clavicular, anterior and mid-axillary line on the patient's left.
    p.setPen(QPen(with_alpha(c.muted, 0.4), 2, Qt.PenStyle.DotLine))
    for x in (0.645, 0.745, 0.81):
        p.drawLine(o(x, 0.16), o(x, 0.60))
    _text(p, translate("Guide", "patient’s right"), (0.02 * W, 0.06 * H), c.muted, 22)
    _text(
        p,
        translate("Guide", "patient’s left"),
        (0.98 * W, 0.06 * H),
        c.muted,
        22,
        align=Qt.AlignmentFlag.AlignRight,
    )


def _draw_twelve_leads(p: QPainter) -> None:
    _draw_torso(p)
    # Position, and where the name goes so that neighbours don't collide.
    places = {
        "V1": ((0.465, 0.325), (-34, 8)),
        "V2": ((0.535, 0.325), (0, 42)),
        "V3": ((0.59, 0.36), (-4, -20)),
        "V4": ((0.645, 0.395), (0, 42)),
        "V5": ((0.745, 0.40), (0, 42)),
        "V6": ((0.81, 0.405), (36, 8)),
        "RA": ((0.25, 0.19), (20, -20)),
        "LA": ((0.75, 0.19), (0, -20)),
        "RL": ((0.30, 0.86), (0, 42)),
        "LL": ((0.70, 0.86), (0, 42)),
    }
    names = {"RA": "RA · REF", "RL": "RL · bias"}
    for name, ((x, y), (dx, dy)) in places.items():
        _electrode(p, (x * W, y * H), _IEC[name])
        at = (x * W + dx, y * H + dy)
        centre = Qt.AlignmentFlag.AlignHCenter
        _text(p, names.get(name, name), at, colors().text, bold=True, align=centre)


def _draw_one_lead(p: QPainter) -> None:
    _draw_torso(p)
    minus, plus = (0.27 * W, 0.20 * H), (0.68 * W, 0.62 * H)
    p.setPen(QPen(with_alpha(colors().muted, 0.7), 2, Qt.PenStyle.DashLine))
    p.drawLine(QPointF(*minus), QPointF(*plus))
    for at, color, sign in ((minus, "#e53935", "−"), (plus, "#43a047", "+")):
        _electrode(p, at, color, 20)
        centre = Qt.AlignmentFlag.AlignHCenter
        _text(p, sign, (at[0], at[1] + 11), "#ffffff", 32, bold=True, align=centre)
    for y, color, name in ((0.66, "#ffffff", "REF"), (0.74, "#212121", "bias")):
        _electrode(p, (0.30 * W, y * H), color)
        _text(p, name, (0.30 * W + 24, y * H + 8), colors().text, bold=True)


class EcgGuide(QDialog):
    def __init__(self, twelve_lead: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(translate("Guide", "ECG electrodes"))
        self.resize(1000, 640)
        self.drawing = _Drawing(_draw_twelve_leads)
        self.steps = label()
        self.steps.setAlignment(Qt.AlignmentFlag.AlignTop)
        row = QHBoxLayout()
        row.addWidget(self.drawing, 1)
        row.addWidget(scrolled(self.steps), 1)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.button(QDialogButtonBox.StandardButton.Close).setText(translate("Guide", "Close"))
        close.rejected.connect(self.reject)
        choice = QHBoxLayout()
        self._modes = QButtonGroup(self)
        names = (translate("Guide", "12 leads"), translate("Guide", "One lead"))
        for i, name in enumerate(names):
            button = QPushButton(name)
            button.setCheckable(True)
            button.setChecked((i == 0) == twelve_lead)
            self._modes.addButton(button, i)
            choice.addWidget(button)
        choice.addStretch(1)
        self._modes.idClicked.connect(lambda i: self._show(i == 0))
        box = QVBoxLayout(self)
        box.addLayout(choice)
        box.addLayout(row, 1)
        box.addWidget(close)
        self._show(twelve_lead)

    def _show(self, twelve: bool) -> None:
        self.drawing.draw = _draw_twelve_leads if twelve else _draw_one_lead
        self.drawing.update()
        skin = translate(
            "Guide",
            "Skin: shave chest hair where needed, clean with alcohol and let dry. Gel electrodes "
            "(Ag/AgCl). Colours in the drawing follow the IEC code (AHA uses other colours).",
        )
        still = translate(
            "Guide",
            "Check the impedance in Devices (below 20 kΩ). The patient lies or sits "
            "relaxed and still during the measurement; talking and moving show as noise.",
        )
        steps = [skin, *(_twelve_steps() if twelve else _one_lead_steps()), still]
        items = "".join(f'<li style="margin-bottom:8px">{s}</li>' for s in steps)
        self.steps.setText(f"<ol>{items}</ol>")


def _twelve_steps() -> list[str]:
    return [
        translate(
            "Guide",
            "Find the sternal angle (the ridge below the notch at the top of the sternum): the "
            "2nd rib joins there. The space below it is the 2nd intercostal space; count down to "
            "the 4th and 5th.",
        ),
        translate(
            "Guide",
            "V1: 4th intercostal space just right of the sternum. V2: 4th space just left. V4: "
            "5th space on the mid-clavicular line. V3: halfway between V2 and V4. V5: anterior "
            "axillary line, V6: mid-axillary line, both at the height of V4. In women, V4–V6 go "
            "under the breast.",
        ),
        translate(
            "Guide",
            "Limbs: the headset REF electrode is RA (right arm), the bias electrode is RL (right "
            "leg). LA on the left arm, LL on the left leg. Wrists and ankles give the standard "
            "limb leads; below the collarbones and on the lower abdomen (Mason–Likar, as drawn) "
            "is steadier when the patient moves, but changes the limb leads and axis a little.",
        ),
        translate(
            "Guide",
            "Channels: LA, LL and V1–V6 on the 8 channels. In the ECG tab, choose “12 leads” and "
            "set which channel holds which electrode (default: channels 1–8 = LA, LL, V1…V6).",
        ),
    ]


def _one_lead_steps() -> list[str]:
    return [
        translate(
            "Guide",
            "One lead: “−” just below the right collarbone, “+” on the left lower ribs (like "
            "lead II: large, upright R waves). Below the left collarbone instead gives a "
            "lead-I-like trace with smaller waves.",
        ),
        translate(
            "Guide",
            "Headset REF and bias also on the body, on the right lower ribs, a few cm apart "
            "(they are not part of the lead but needed for a clean signal).",
        ),
        translate(
            "Guide",
            "In the ECG tab, choose “One lead” and pick the channels of the + and − electrodes. "
            "With only “+” connected, choose “reference electrode” for −: the lead is then + "
            "against REF.",
        ),
    ]
