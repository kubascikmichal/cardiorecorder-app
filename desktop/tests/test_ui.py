"""The window with a fake engine: what the user does and which commands reach the engine."""

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QPushButton
from pytestqt.qtbot import QtBot

from cardiorecorder.application import messages as m
from cardiorecorder.application.settings import Settings, Theme
from cardiorecorder.domain.battery import Battery
from cardiorecorder.domain.engine import Heartbeat
from cardiorecorder.infrastructure.storage.examples import ensure_examples
from cardiorecorder.infrastructure.storage.library import FileLibrary
from cardiorecorder.infrastructure.storage.settings_json import JsonSettingsStore
from cardiorecorder.presentation import devices as devices_module
from cardiorecorder.presentation import recording_controls
from cardiorecorder.presentation.headset_controls import ChannelNamesDialog
from cardiorecorder.presentation.i18n import I18N_DIR, LanguageManager
from cardiorecorder.presentation.main_window import MainWindow
from cardiorecorder.presentation.model import AppModel
from cardiorecorder.presentation.recording_controls import RecordingControls, StartRecordingDialog
from cardiorecorder.presentation.theme import apply_theme
from cardiorecorder.processing.ecg.leads import SingleLead, TwelveLeadSetup
from cardiorecorder.processing.simulation.ecg import TWELVE_LEAD_CHANNELS
from tests.fakes import stream

pytestmark = pytest.mark.gui

ECG = stream("ecg", TWELVE_LEAD_CHANNELS, 250.0)
HEADSET = replace(
    stream("BA EXG8 003", tuple(f"Ch{i + 1}" for i in range(8)), 250.0),
    hostname="Bluetooth",
    sample_rates=(250, 500, 1000, 2000),
)
RECORDING = m.RecordingStatus(id="r1", elapsed_s=65.0, markers=2)


class FakeEngine:
    def __init__(self) -> None:
        self.sent: list[Any] = []
        self.events: list[Any] = []
        self.running = True

    def send(self, command: m.Command) -> None:
        self.sent.append(command)

    def poll(self) -> list[Any]:
        events, self.events = self.events, []
        return events

    def is_running(self) -> bool:
        return self.running

    def stop(self) -> None:
        self.running = False

    def last(self, kind: type) -> Any:
        return next(c for c in reversed(self.sent) if isinstance(c, kind))


@pytest.fixture(scope="module")
def examples(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("examples")
    ensure_examples(folder)
    return folder


class Rig:
    def __init__(self, qtbot: QtBot, folder: Path, examples: Path) -> None:
        app = QApplication.instance()
        assert isinstance(app, QApplication)
        self.languages = LanguageManager(app)
        self.engine = FakeEngine()
        self.store = JsonSettingsStore(folder / "settings.json")
        self.model = AppModel(self.engine, FileLibrary(folder / "rec", examples), self.store)

        def apply() -> None:
            self.languages.set_language(self.model.settings.language or "en")
            apply_theme(app, self.model.settings.theme)

        self.apply = apply
        apply()
        self.window = MainWindow(self.model, "runtime", apply)
        qtbot.addWidget(self.window)
        self.window.show()

    def happen(self, *events: Any) -> None:
        self.engine.events += events
        self.model.poll()


@pytest.fixture
def rig(qtbot: QtBot, tmp_path: Path, examples: Path) -> Iterator[Rig]:
    r = Rig(qtbot, tmp_path, examples)
    r.happen(m.SearchResult((ECG, HEADSET)))
    yield r
    r.model.recording = m.RecordingStatus()  # so closing doesn't ask
    r.model.close()
    r.languages.set_language("en")


def button(parent: Any, text: str) -> QPushButton:
    return next(b for b in parent.findChildren(QPushButton) if text in b.text())


def test_shows_engine_state(rig: Rig) -> None:
    assert "starting" in rig.window.engine_label.text()
    rig.happen(Heartbeat(pid=42, version="t", time=0.0, seq=7))
    assert "PID 42" in rig.window.engine_label.text()
    rig.engine.running = False
    rig.happen()
    assert "stopped" in rig.window.engine_label.text()


def test_headset_is_set_up_in_devices(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    devices = rig.window.devices
    rig.happen(m.SearchResult((HEADSET, ECG), "", "no adapter"))
    assert "no adapter" in devices._bluetooth.text()
    assert not devices.impedance.isVisibleTo(devices)
    devices.table.selectRow(0)
    assert devices.impedance.isVisibleTo(devices)
    t = np.arange(500) / 250.0
    rig.happen(m.SignalData(HEADSET, t, np.zeros((500, 8), np.float32)))
    assert devices._buffer is not None
    assert len(devices._buffer.times) == 500

    rate = devices.table.cellWidget(0, 2)
    assert isinstance(rate, QComboBox)
    rate.setCurrentIndex(1)
    assert rig.engine.last(m.ShowSignal).use.stream.nominal_srate == 500.0

    def accept(dialog: ChannelNamesDialog) -> QDialog.DialogCode:
        dialog.names[0].setText("LL")
        dialog.names[1].setText("ll")
        assert not dialog.save.isEnabled()
        dialog.names[0].setText("LA")
        assert dialog.save.isEnabled()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(devices_module.ChannelNamesDialog, "exec", accept)
    devices.names.click()
    shown = rig.engine.last(m.ShowSignal).use.stream
    assert shown.labels[:3] == ("LA", "ll", "Ch3")
    assert shown.nominal_srate == 500.0
    assert rig.store.load().configured(HEADSET) == shown
    for battery, text in (
        (Battery(64), "Battery: 64 % · measuring time left…"),
        (Battery(64, True), "Battery: 64 % · charging"),
        (Battery(64, False, 210), "Battery: 64 % · about 3 h 30 min left"),
        (Battery(12, False, 60, 1), "⚠ Battery: 12 % · about 1 h left"),
    ):
        rig.happen(m.SignalStatus(shown, m.LinkState.OK, battery=battery))
        assert text in devices._battery.text()


def test_battery_alerts_only_at_a_new_level(rig: Rig) -> None:
    alerts = rig.window.battery_alerts

    def report(*args: Any) -> bool:
        rig.happen(m.BatteryStatus((("H1", Battery(*args)),)))
        return alerts.isVisible()

    assert not report(21, False, 60)
    assert report(20, False, 60, 1)
    assert "H1: battery 20 %, about 1 h left" in alerts.message.text()
    button(alerts, "OK").click()
    assert not report(19, False, 55, 1)
    assert report(10, False, 25, 2)
    assert not report(12, True)  # on the charger
    assert report(20, False, None, 1)


def test_impedance_is_shown_until_the_headset_is_needed(rig: Rig) -> None:
    devices = rig.window.devices
    rig.happen(m.SearchResult((HEADSET,)))
    devices.table.selectRow(0)
    devices.impedance.click()
    assert rig.engine.last(m.ShowImpedance).stream == HEADSET
    kohm = (5.0, 30.0, 200.0, 2000.0, float("inf"), 1.0, 1.0, 1.0)
    rig.happen(m.ImpedanceStatus(HEADSET, kohm, m.LinkState.OK))
    shown = [w.text() for w in devices.contacts.values]
    for text, expected in zip(shown, ("good", "usable", "poor", "no contact"), strict=False):
        assert expected in text
    assert "no contact" in shown[4]
    rig.happen(RECORDING, m.ImpedanceStatus())
    assert not devices.impedance.isChecked()
    assert not devices.impedance.isEnabled()
    assert rig.engine.sent[-1] == m.ShowSignal(rig.model.settings.use(HEADSET))
    rate = devices.table.cellWidget(0, 2)
    assert rate is not None
    assert not rate.isEnabled()
    rig.happen(m.RecordingStatus())
    assert rate.isEnabled()


def test_ecg_wiring_is_edited_and_remembered(rig: Rig) -> None:
    ecg = rig.window.ecg
    rig.window.tabs.setCurrentWidget(ecg)
    ecg.twelve.click()
    ecg.start.click()
    assert isinstance(rig.engine.last(m.StartEcg).use.ecg_setup, TwelveLeadSetup)
    ecg.one.click()
    ecg.wiring.plus.setCurrentIndex(3)
    ecg.start.click()
    setup = rig.engine.last(m.StartEcg).use.ecg_setup
    assert isinstance(setup, SingleLead)
    assert setup.plus == 3
    assert rig.store.load().use(ECG).ecg_setup == setup


def test_records_the_chosen_streams(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    def fill_in(dialog: StartRecordingDialog) -> int:
        dialog.label.setText(" P01 ")
        dialog._streams[0][0].setChecked(False)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(recording_controls.StartRecordingDialog, "exec", fill_in)
    controls = rig.window.findChild(RecordingControls)
    assert isinstance(controls, RecordingControls)
    controls.start.click()
    command = rig.engine.last(m.StartRecording)
    assert command.label == "P01"
    assert [u.stream for u in command.streams] == [HEADSET]
    rig.happen(RECORDING)
    assert controls.status.isVisible()
    assert "1:05" in controls.status.text()
    controls.marker_text.setText("stand up")
    controls.marker.click()
    assert rig.engine.last(m.AddMarker).text == "stand up"
    controls.stop.click()
    assert rig.engine.last(m.StopRecording) == m.StopRecording()
    rig.happen(m.RecordingStatus(error="disk full"))
    assert controls.start.isVisible()
    assert "disk full" in controls.status.text()


def test_closing_while_recording_asks(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    rig.happen(RECORDING)
    monkeypatch.setattr(rig.window, "confirm_close", lambda: False)
    assert not rig.window.close()
    assert rig.window.isVisible()
    monkeypatch.setattr(rig.window, "confirm_close", lambda: True)
    assert rig.window.close()


def test_opens_and_analyses_every_example(rig: Rig, qtbot: QtBot) -> None:
    tab = rig.window.recordings
    rig.window.tabs.setCurrentWidget(tab)
    rows = [i for i in range(tab.list.count()) if "Example ·" in tab.list.item(i).text()]
    assert len(rows) == 2
    for row in rows:
        tab.list.setCurrentRow(row)
        qtbot.waitUntil(lambda: tab._loaded is not None, timeout=10000)
        tab.analysis.click()
        qtbot.waitUntil(lambda: tab._analyses.get(0) is not None, timeout=20000)
        assert not isinstance(tab._analyses[0], str), tab._analyses[0]
        rig.window.grab()  # paints without errors
        tab.signal.click()
        tab.go_to(60.0)
        rig.window.grab()


def test_unwritable_settings_are_reported(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(settings: Settings) -> None:
        raise OSError("read-only")

    monkeypatch.setattr(rig.store, "save", fail)
    rig.model.set_rate(HEADSET, 500)
    assert "read-only" in rig.window.engine_label.text()


@pytest.mark.skipif(not (I18N_DIR / "cardiorecorder_sk.qm").exists(), reason="no .qm files")
def test_language_and_theme_change_at_once(rig: Rig) -> None:
    def choose(change: Callable[[Settings], Settings]) -> None:
        rig.model.change_settings(change)
        rig.apply()
        QApplication.processEvents()

    choose(lambda s: replace(s, language="sk", theme=Theme.DARK))
    assert rig.window.tabs.tabText(0) == "Zariadenia"
    assert button(rig.window, "Nahrávať")
    assert rig.window.palette().window().color().lightness() < 60
    choose(lambda s: replace(s, language="en", theme=Theme.LIGHT))
    assert rig.window.tabs.tabText(0) == "Devices"
    assert rig.window.palette().window().color().lightness() > 200
