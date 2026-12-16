"""Charge estimated from the voltage, and what the screen shows with it."""

from types import SimpleNamespace

from safeflight.link.battery import ChargeEstimate, TimeLeft, cell_count, rest_percent, seconds_left
from safeflight.ui.fleet_app import FleetApp
from safeflight.ui.screen import battery_text


def test_the_cells_come_from_the_autopilot_parameter_and_are_never_guessed():
    assert cell_count(16.8) == 4
    assert cell_count(12.8) == 3
    for unknown in (None, 0, 15.0, float("nan")):
        assert cell_count(unknown) is None


def test_the_curve_agrees_with_the_battery_checker():
    # 15/12: the checker showed 24 % at 15.04 V on the 4S pack.
    assert abs(rest_percent(15.04, 4) - 24) < 5
    assert rest_percent(16.8, 4) == 100
    assert rest_percent(13.0, 4) == 0
    assert rest_percent(0, 4) is None
    assert rest_percent(15.04, None) is None


def test_in_flight_it_goes_down_with_the_autopilot_and_ignores_the_sag():
    charge = ChargeEstimate()
    at_rest = charge.update(15.0, 1.9, 92, False, 4)
    assert charge.update(13.9, 30.0, 82, True, 4) == at_rest - 10
    assert charge.update(13.9, 30.0, 10, True, 4) == 0


def test_without_a_reading_at_rest_there_is_no_estimate():
    charge = ChargeEstimate()
    assert charge.update(15.0, 20.0, 92, True, 4) is None
    assert charge.update(15.0, 1.9, 92, None, 4) is None


def test_the_screen_marks_the_estimate_and_falls_back_to_the_drone():
    ui = object.__new__(FleetApp)
    ui.charges, ui.times_left = {}, {}
    parameters = {"MOT_BAT_VOLT_MAX": 16.8}
    session = SimpleNamespace(
        manager=SimpleNamespace(parameter_snapshot=lambda: parameters), fault=None
    )
    data = {"fresh": True, "armed": False, "voltage": 15.0, "current": 1.9, "battery": 92}
    data |= dict.fromkeys(("alt", "speed", "climb", "home", "mode", "sats", "heartbeat"))
    shown = ui.with_charge("drone_01", session, data)
    assert battery_text(shown) == "≈25%"
    rows = [[text.value for text in row.controls] for row in ui.tile_rows(shown, session)]
    assert [row[1] for row in rows[:2]] == ["≈25% · 15.0 V", "92%"]
    agreed = ui.tile_rows(shown | {"battery": 27}, session)
    assert len(agreed) == len(rows) - 1
    parameters.clear()
    assert battery_text(ui.with_charge("drone_01", session, data)) == "92%"


def test_the_time_left_keeps_the_reserve_and_needs_every_value():
    assert seconds_left(70, 5000, 25) == 360  # 50 % of 5 Ah at 25 A
    assert seconds_left(15, 5000, 25) == 0
    for unknown in ((None, 5000, 25), (70, None, 25), (70, 5000, None), (70, 0, 25), (70, 5000, 0)):
        assert seconds_left(*unknown) is None


def test_the_time_left_starts_in_flight_and_follows_the_average_current():
    left = TimeLeft()
    assert left.update(0, False, 2, 100, 5000) is None
    assert left.update(1, True, 20, 100, 5000) is None  # too early
    steady = left.update(12, True, 20, 100, 5000)
    assert steady == seconds_left(100, 5000, 20)
    peak = left.update(13, True, 60, 100, 5000)
    assert 0.85 * steady < peak < steady  # one peak hardly moves it
    assert left.update(14, False, 2, 100, 5000) is None
    assert left.update(15, True, 20, 100, 5000) is None
