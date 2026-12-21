from pathlib import Path

import pytest

from cardiorecorder.application import messages as m
from cardiorecorder.domain.battery import Battery, BatteryForecast
from cardiorecorder.infrastructure.bus.codec import decode, encode
from cardiorecorder.infrastructure.storage.battery_json import JsonBatteryCurves


class Discharge:
    """Feeds a forecast; the first level is met in the middle of its percent."""

    def __init__(self, forecast: BatteryForecast, start: int) -> None:
        self.forecast, self.now, self.level = forecast, 0.0, start
        forecast.add(0.0, start, False)

    def to(self, end: int, seconds: float) -> "Discharge":
        """`seconds` for each percent."""
        while self.level > end:
            self.now += seconds
            self.level -= 1
            self.forecast.add(self.now, self.level, False)
        return self

    def state(self, later: float = 0.0) -> Battery | None:
        return self.forecast.state(self.now + later)


def test_first_discharge_goes_on_as_measured() -> None:
    d = Discharge(BatteryForecast(), 80).to(60, 300)
    assert d.state() == Battery(60, False, 300)
    assert d.state(60) == Battery(60, False, 270)  # 299 min, rounded down


def test_no_estimate_from_too_little() -> None:
    assert BatteryForecast().state(0.0) is None
    assert Discharge(BatteryForecast(), 80).to(77, 300).state() == Battery(77)  # two whole percent
    assert Discharge(BatteryForecast(), 80).to(74, 60).state() == Battery(74)  # in five minutes


def minutes(state: Battery | None) -> int:
    assert state is not None
    assert state.minutes_left is not None
    return state.minutes_left


def test_an_overdue_drop_means_a_slower_drain() -> None:
    d = Discharge(BatteryForecast(), 80).to(60, 300)
    one, four = (minutes(d.state(hours * 3600)) for hours in (1, 4))
    assert 240 < one < four


def test_learns_the_curve_of_the_battery() -> None:
    # The last 20 % go three times as fast.
    first = Discharge(BatteryForecast(), 100).to(20, 300).to(1, 100)
    learned = first.forecast.curve
    assert learned[50] == 300
    assert learned[10] == 100
    again = Discharge(BatteryForecast(learned), 60)
    # 40 % at 5 min and 20 % at 100 s (1 % was never finished, so it counts as average).
    assert again.state() == Battery(60, False, 210)
    # A straight line from here would promise 250 min.
    assert again.to(50, 300).state() == Battery(50, False, 180)
    # Twice as slow today: the rest of the curve is stretched too.
    slow = Discharge(BatteryForecast(learned), 60).to(50, 600).state()
    assert slow == Battery(50, False, 360)


def test_a_new_discharge_changes_the_curve_a_little() -> None:
    f = BatteryForecast({50: 300.0})
    Discharge(f, 52).to(49, 400)
    assert f.curve[50] == pytest.approx(330)
    assert f.curve == f.curve  # asking doesn't learn twice
    f.interrupt()
    assert f.curve[50] == pytest.approx(330)


def test_charging_and_breaks_measure_anew_but_remember() -> None:
    d = Discharge(BatteryForecast(), 80).to(60, 300)
    f = d.forecast
    f.add(d.now + 1, 61, False)  # noise
    assert f.state(d.now + 1) == Battery(60, False, 270)
    f.add(d.now + 2, 60, True)
    assert f.state(d.now + 2) == Battery(60, True)
    f.add(d.now + 900, 90, False)
    assert f.state(d.now + 900) == Battery(90, False, 450)
    f.interrupt()
    assert f.state(d.now + 900) is None
    f.add(d.now + 9000, 40, False)
    assert f.state(d.now + 9000) == Battery(40, False, 180)


def alerts(d: Discharge, seconds: float) -> list[tuple[int, int]]:
    """Level and number of each new alert."""
    found, last = [], 0
    while d.level > 1:
        s = d.to(d.level - 1, seconds).state()
        assert s is not None
        if s.alert != last:
            found.append((s.percent, s.alert))
            last = s.alert
    return found


def test_alerts_come_by_percent_or_by_time_whichever_is_first() -> None:
    slow = Discharge(BatteryForecast(), 50)  # 5 min for each percent
    assert alerts(slow, 300) == [(20, 1), (10, 2), (5, 3)]
    fast = Discharge(BatteryForecast(), 99)  # 1 min: 30, 15 and 5 min left
    assert alerts(fast, 60) == [(30, 1), (15, 2), (5, 3)]


def alert(d: Discharge) -> int:
    state = d.state()
    return -1 if state is None else state.alert


def test_an_alert_stays_until_the_headset_is_charged() -> None:
    d = Discharge(BatteryForecast(), 30).to(20, 300)
    d.forecast.add(d.now, 21, False)
    assert alert(d) == 1
    d.forecast.interrupt()
    d.forecast.add(d.now, 20, False)
    assert alert(d) == 1
    d.forecast.add(d.now, 20, True)
    d.forecast.add(d.now, 60, False)
    assert alert(d) == 0


def test_curves_are_kept_for_each_headset(tmp_path: Path) -> None:
    path = tmp_path / "battery.json"
    curves = JsonBatteryCurves(path)
    assert curves.load("A") == {}
    curves.save("A", {80: 300.0, 79: 310.04})
    curves.save("B", {5: 60.0})
    again = JsonBatteryCurves(path)
    assert again.load("A") == {80: 300.0, 79: 310.0}
    assert again.load("B") == {5: 60.0}
    path.write_text('{"A": {"80": -1, "x": 3, "300": 5, "7": 50}, "B": []}')
    broken = JsonBatteryCurves(path)
    assert broken.load("A") == {7: 50.0}
    assert broken.load("B") == {}
    path.write_text("not json")
    assert JsonBatteryCurves(path).load("A") == {}


def test_batteries_can_be_sent_to_the_window() -> None:
    status = m.BatteryStatus((("BA EXG8 001", Battery(20, False, 55, 1)),))
    assert decode(encode(status)) == status
    signal = m.SignalStatus(battery=Battery(64, True))
    assert decode(encode(signal)) == signal
