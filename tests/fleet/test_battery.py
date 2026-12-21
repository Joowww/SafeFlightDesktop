"""Charge estimated from the voltage, and what the screen shows with it."""

from types import SimpleNamespace

from safeflight.link.battery import (
    HERE,
    HOME,
    LAND,
    NORMAL,
    POINT,
    RETURN,
    WARNING,
    ChargeEstimate,
    ReturnLadder,
    TimeLeft,
    cell_count,
    choose_return,
    rest_percent,
    return_seconds,
    seconds_left,
)
from safeflight.safety.site_profile import SiteProfile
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


# ArduPilot defaults in the old units: cm and cm/s.
SPEEDS = {
    "RTL_ALT": 1500,
    "RTL_SPEED": 0,
    "WPNAV_SPEED": 500,
    "WPNAV_SPEED_UP": 250,
    "LAND_SPEED": 50,
}


def test_the_way_home_climbs_flies_and_lands_at_the_autopilot_speeds():
    # 5 m up to 15 m at 2.5 m/s, 100 m at 5 m/s, 15 m down at 0.5 m/s.
    assert return_seconds(SPEEDS, 100, 10) == 2 + 20 + 30
    above = return_seconds(SPEEDS, 0, 20)  # already higher than the RTL height
    assert above == 20 / 0.5
    assert return_seconds(SPEEDS | {"RTL_SPEED": 1000}, 100, 15) == 10 + 30


def test_without_a_speed_or_a_distance_the_way_home_is_unknown():
    assert return_seconds(SPEEDS, None, 10) is None
    for name in ("RTL_ALT", "WPNAV_SPEED", "WPNAV_SPEED_UP", "LAND_SPEED"):
        speeds = {k: v for k, v in SPEEDS.items() if k != name}
        assert return_seconds(speeds, 100, 10) is None
    assert return_seconds(SPEEDS | {"LAND_SPEED": 0}, 100, 10) is None


def test_the_ladder_warns_returns_and_lands_once_each():
    ladder = ReturnLadder()
    # Way home 60 s: it turns back with 140 s left (60 + 20 margin + the last minute).
    assert ladder.update(True, 210, 60) is None
    assert ladder.update(True, 190, 60) == WARNING
    assert ladder.update(True, 185, 60) is None  # not again
    assert ladder.update(True, 140, 60) == RETURN
    assert ladder.update(True, 200, 10) is None  # a better reading never undoes a step
    assert ladder.stage == RETURN
    assert ladder.update(True, 60, 10) == LAND
    assert ladder.update(False, 60, 10) is None
    assert ladder.stage == NORMAL


def test_a_late_first_reading_goes_straight_to_the_step_it_needs():
    assert ReturnLadder().update(True, 130, 60) == RETURN
    assert ReturnLadder().update(True, 30, 60) == LAND


def test_without_the_way_home_it_only_warns_and_lands():
    ladder = ReturnLadder()
    assert ladder.update(True, 200, None) is None
    assert ladder.update(True, 110, None) == WARNING
    assert ladder.update(True, 70, None) is None
    assert ladder.update(True, 50, None) == LAND
    assert ReturnLadder().update(True, None, 60) is None


def ladder_ui(real, landing=()):
    ui = object.__new__(FleetApp)
    ui.ladders, ui.last_data, sent, shown = {}, {}, [], []
    manager = SimpleNamespace(landing_target=None, parameter_snapshot=lambda: dict(SPEEDS))
    session = SimpleNamespace(config=SimpleNamespace(real=real, name="Dron 1"), manager=manager)
    ui.fleet = SimpleNamespace(
        log=lambda *a: None,
        vehicles={"drone_01": session},
        active_id="drone_01",
        site=SiteProfile(),
    )
    ui.alt_panel = SimpleNamespace(visible=False)
    ui.dispatch = lambda kind, key, point=None: sent.append(
        (kind, key) + ((point,) if point else ())
    )
    ui.show = shown.append
    ui.landing_points = lambda: list(landing)
    return ui, session, sent, shown


def test_the_simulated_drone_returns_and_the_real_one_lands():
    for real, command in ((False, "RTL"), (True, "LAND")):
        ui, session, sent, shown = ladder_ui(real)
        data = {"armed": True, "mode": "AUTO", "time_left": 190, "needed": 60}
        ui.watch_battery("drone_01", session, data, "Dron 1")
        assert sent == [] and ui.alt_panel.visible
        ui.watch_battery("drone_01", session, data | {"time_left": 130}, "Dron 1")
        assert sent == [(command, "drone_01")]
        ui.watch_battery("drone_01", session, data | {"time_left": 50, "mode": "LAND"}, "Dron 1")
        assert sent == [(command, "drone_01")]  # already landing
        assert len(shown) == 3


def test_a_drone_already_coming_back_is_left_alone():
    ui, session, sent, _ = ladder_ui(False)
    ui.watch_battery(
        "drone_01",
        session,
        {"armed": True, "mode": "RTL", "time_left": 130, "needed": 60},
        "Dron 1",
    )
    assert sent == []


HERE_ = (41.2750, 1.9870)
NEAR = (41.2752, 1.9870)  # about 22 m north
FAR = (41.2840, 1.9870)  # about 1 km north


def flying(**extra):
    return {"armed": True, "mode": "AUTO", "position": HERE_, "alt": 10.0} | extra


def test_a_landing_flight_takes_the_height_and_speed_it_is_given():
    # Already at 10 m, 100 m at no more than 2 m/s, 10 m down at 0.5 m/s.
    assert return_seconds(SPEEDS, 100, 10, fly_alt_m=10, max_speed=2) == 50 + 20


def test_the_return_goes_home_while_the_battery_reaches_it():
    points = [("H1", NEAR, 30)]
    assert choose_return(200, 60, points).kind == HOME
    assert choose_return(None, 60, points).kind == HOME  # battery unknown: the autopilot's RTL
    assert choose_return(200, None, points).kind == HOME  # way home unknown: the same
    choice = choose_return(70, 60, points)
    assert (choice.kind, choice.name) == (POINT, "H1")
    assert choose_return(40, 60, points).kind == HERE  # 30 s + 20 s margin do not fit in 40 s


def test_the_quickest_landing_point_in_reach_is_chosen():
    points = [("H1", FAR, 300), ("H2", NEAR, 30), ("H3", NEAR, 25)]
    assert choose_return(60, 500, points).name == "H3"
    assert choose_return(60, 500, [("H1", NEAR, None)]).kind == HERE  # its time is unknown


def test_nearly_out_of_battery_it_never_heads_home():
    points = [("H1", NEAR, 30)]
    assert choose_return(55, 10, points, home=False).name == "H1"
    assert choose_return(None, 10, points, home=False).kind == HERE


def test_rtl_goes_to_a_landing_point_only_when_home_is_out_of_reach():
    ui, _, sent, shown = ladder_ui(False, [NEAR])
    ui.last_data["drone_01"] = flying(time_left=300, needed=60)
    ui.smart_return("drone_01")
    assert sent == [("RTL", "drone_01")]
    ui.last_data["drone_01"] = flying(time_left=70, needed=200)
    ui.smart_return("drone_01")
    assert sent[-1][:2] == ("LANDAT", "drone_01") and sent[-1][2][:2] == NEAR
    assert "va a H1" in shown[-1]
    ui.last_data["drone_01"] = flying(time_left=10, needed=200)
    ui.smart_return("drone_01")
    assert sent[-1] == ("LAND", "drone_01")


def test_the_last_battery_step_heads_for_a_landing_point_in_reach():
    ui, session, sent, _ = ladder_ui(False, [NEAR])
    ui.ladders["drone_01"] = ReturnLadder()
    ui.ladders["drone_01"].stage = RETURN
    ui.watch_battery("drone_01", session, flying(mode="RTL", time_left=55, needed=200), "Dron 1")
    assert sent[-1][:2] == ("LANDAT", "drone_01")


def test_the_landing_flight_climbs_to_the_rtl_height_within_the_ceiling():
    ui, session, _, _ = ladder_ui(False, [NEAR])
    ((name, point, seconds),) = ui.landing_options(session, flying(alt=4.0))
    assert name == "H1" and point[2] == 10.0  # RTL_ALT 15 m, capped at the 10 m ceiling
    assert seconds is not None
    assert ui.landing_options(session, {"position": None, "alt": 4.0}) == []


def test_the_selector_goes_back_home_after_each_use():
    ui, _, sent, _ = ladder_ui(False, [NEAR])
    asked = []
    ui.ask_return_to = lambda key, target: asked.append(target)
    ui.return_choice = SimpleNamespace(value="H1")
    ui.return_pressed()
    assert asked == ["H1"] and ui.return_choice.value == HOME
    ui.last_data["drone_01"] = flying(time_left=300, needed=60)
    ui.return_pressed()
    assert sent == [("RTL", "drone_01")]


def test_the_last_battery_step_lets_a_drone_that_reaches_home_carry_on():
    ui, session, sent, shown = ladder_ui(False, [NEAR])
    ui.ladders["drone_01"] = ReturnLadder()
    ui.ladders["drone_01"].stage = RETURN
    ui.watch_battery("drone_01", session, flying(mode="RTL", time_left=55, needed=20), "Dron 1")
    assert sent == [] and "vuelve a casa" in shown[-1]
    ui.ladders["drone_01"].stage = RETURN
    ui.watch_battery("drone_01", session, flying(mode="RTL", time_left=55, needed=None), "Dron 1")
    assert sent[-1][:2] == ("LANDAT", "drone_01")  # way home unknown: only the point is checked
