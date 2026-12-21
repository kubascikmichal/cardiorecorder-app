import json
from dataclasses import replace
from pathlib import Path

from cardiorecorder.application.settings import Settings, Theme
from cardiorecorder.infrastructure.storage.settings_json import JsonSettingsStore
from cardiorecorder.processing.ecg.leads import Electrode, Lead, SingleLead, TwelveLeadSetup
from tests.fakes import stream

LABELS = tuple(f"Ch{i + 1}" for i in range(8))
DEVICE = stream("mini", LABELS, 500.0)


def test_everything_survives_the_file(tmp_path: Path) -> None:
    store = JsonSettingsStore(tmp_path / "new" / "settings.json")
    assert store.load() == Settings()
    other = replace(DEVICE, source_id="other")
    settings = (
        replace(Settings(), language="sk", theme=Theme.DARK)
        .with_ecg(DEVICE, SingleLead(1, None))
        .with_ecg(other, TwelveLeadSetup({Electrode.LA: 3, Electrode.LL: 0}, Lead.AVF))
        .with_rate(DEVICE, 500)
        .with_channel_names(DEVICE, ("C3", "C4"))
    )
    store.save(settings)
    loaded = store.load()
    assert loaded == settings
    assert loaded.use(DEVICE).ecg_setup == SingleLead(1, None)
    assert loaded.ecg_setup(other) == TwelveLeadSetup({Electrode.LA: 3, Electrode.LL: 0}, Lead.AVF)


def test_damaged_entries_are_ignored(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"theme": "pink", "language": "de", "rates": {"a": "X", "b": 500}}))
    loaded = JsonSettingsStore(path).load()
    assert (loaded.language, loaded.theme) == ("de", Theme.SYSTEM)
    assert loaded.rates == {"b": 500}
    path.write_text("{broken")
    assert JsonSettingsStore(path).load() == Settings()


def test_wiring_is_found_by_label_not_position() -> None:
    settings = Settings().with_ecg(DEVICE, SingleLead(2, 5))
    fewer = replace(DEVICE, channel_labels=("Ch3", "Ch6"), channel_count=2)
    assert settings.ecg_setup(fewer) == SingleLead(0, 1)
    without_minus = replace(DEVICE, channel_labels=("Ch3", "Ch4"), channel_count=2)
    # Not "Ch3 against the reference": that would be a different lead than the one saved.
    assert settings.ecg_setup(without_minus) == SingleLead.default(2)


def test_headset_gets_its_rate_and_names() -> None:
    names = ("LA", "LL", "V1", "V2", "V3", "V4", "V5", "V6")
    headset = replace(DEVICE, nominal_srate=250.0, sample_rates=(250, 500))
    settings = Settings()
    assert settings.configured(headset) == headset
    assert settings.with_rate(headset, 500).configured(headset).nominal_srate == 500.0
    assert settings.with_rate(headset, 1000).configured(headset).nominal_srate == 250.0
    named = settings.with_channel_names(headset, names)
    assert named.configured(headset).labels == names
    assert isinstance(named.use(named.configured(headset)).ecg_setup, TwelveLeadSetup)
    fewer = replace(headset, channel_count=4, channel_labels=("Ch1", "Ch2", "Ch3", "Ch4"))
    assert named.configured(fewer) == fewer
