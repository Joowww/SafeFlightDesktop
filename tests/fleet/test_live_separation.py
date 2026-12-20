"""In flight: who waits for whom, and when it carries on."""

import math
from types import SimpleNamespace

from safeflight.link.drone_manager import DroneManager
from safeflight.mission import live_separation as ls
from safeflight.safety import command_guard as cg

LAT, LON = 41.2750, 1.9870
M_LAT = 1 / 111195.0  # degrees per metre north
M_LON = M_LAT / math.cos(math.radians(LAT))
ORDER = ["drone_01", "drone_02", "drone_03"]


def at(key, north=0.0, east=0.0, alt=10.0, vn=0.0, ve=0.0, mode="AUTO", returning=False):
    return ls.Track(key, LAT + north * M_LAT, LON + east * M_LON, alt, vn, ve, 0.0, mode, returning)


def head_on(mode_1="AUTO", mode_2="AUTO", alt_2=10.0):
    """drone_01 flies north at 3 m/s, drone_02 comes south at 3 m/s, 30 m apart."""
    return [
        at("drone_01", vn=3, mode=mode_1),
        at("drone_02", north=30, alt=alt_2, vn=-3, mode=mode_2),
    ]


def crossing(mode_1="AUTO", mode_2="AUTO"):
    """drone_01 flies north at 3 m/s; drone_02 flies west at 3 m/s towards the same spot."""
    return [
        at("drone_01", vn=3, mode=mode_1),
        at("drone_02", north=15, east=15, ve=-3, mode=mode_2),
    ]


def test_the_forecast_sees_them_meet_and_ignores_a_safe_height():
    a, b = head_on()
    assert ls.meets(a, b) == 4.5  # 30 m closing at 6 m/s, within 5 m after 4.5 s
    assert ls.meets(*head_on(alt_2=14.0)) is None  # 4 m above
    assert ls.meets(at("a"), at("b", east=20)) is None  # side by side, standing still


def test_the_later_drone_waits_once():
    watch = ls.LiveSeparation()
    (action,) = watch.update(crossing(), ORDER)
    assert (action.kind, action.key, action.other) == (ls.HOLD, "drone_02", "drone_01")
    assert watch.update(crossing(), ORDER) == []  # already waiting
    assert watch.waiting == {"drone_02": "drone_01"}


def test_the_earlier_one_waits_when_the_later_would_still_be_in_its_way():
    tracks = [at("drone_01", north=15, east=-15, ve=3), at("drone_02", vn=3)]
    (action,) = ls.LiveSeparation().update(tracks, ORDER)
    assert action.key == "drone_02"  # standing at its spot it is out of drone_01's way
    in_the_way = [at("drone_01", east=-12, ve=3), at("drone_02", north=-3, vn=1)]
    (action,) = ls.LiveSeparation().update(in_the_way, ORDER)
    assert action.key == "drone_01"  # drone_02 stopped would still be hit


def test_head_on_both_stop_and_the_operator_is_told():
    watch = ls.LiveSeparation()
    assert [(a.kind, a.key) for a in watch.update(head_on(), ORDER)] == [(ls.HOLD, "drone_02")]
    closer = [at("drone_01", north=12, vn=3), at("drone_02", north=30, vn=-1)]  # still braking
    kinds = [(a.kind, a.key) for a in watch.update(closer, ORDER)]
    assert kinds == [(ls.HOLD, "drone_01"), (ls.BLOCKED, "drone_01")]
    stopped = [at("drone_01", north=14), at("drone_02", north=30)]
    assert watch.update(stopped, ORDER) == []  # nobody moves until the operator does


def test_a_waiting_drone_does_not_carry_on_while_the_other_still_comes_at_it():
    watch = ls.LiveSeparation()
    far_head_on = [at("drone_01", vn=3), at("drone_02", north=33, vn=-3)]
    assert [(a.kind, a.key) for a in watch.update(far_head_on, ORDER)] == [(ls.HOLD, "drone_02")]
    braking = [at("drone_01", north=1.5, vn=3), at("drone_02", north=32, vn=-1)]
    assert [a.kind for a in watch.update(braking, ORDER)] != [ls.RESUME]  # 30.5 m, still coming
    assert watch.waiting.get("drone_02") == "drone_01"


def test_a_drone_coming_back_never_waits():
    (action,) = ls.LiveSeparation().update(crossing(mode_2="RTL"), ORDER)
    assert action.key == "drone_01"
    tracks = [
        at("drone_01", vn=3),
        at("drone_02", north=15, east=15, ve=-3, mode="GUIDED", returning=True),
    ]
    (action,) = ls.LiveSeparation().update(tracks, ORDER)
    assert action.key == "drone_01"  # on its way to a landing point


def test_without_a_drone_it_can_stop_it_only_warns_once():
    watch = ls.LiveSeparation()
    (action,) = watch.update(crossing(mode_1="RTL", mode_2="LOITER"), ORDER)
    assert action.kind == ls.WARN
    assert watch.update(crossing(mode_1="RTL", mode_2="LOITER"), ORDER) == []
    assert not watch.waiting


def test_it_carries_on_once_the_other_has_gone_by():
    watch = ls.LiveSeparation()
    watch.update(crossing(), ORDER)
    waiting = at("drone_02", north=15, east=15, mode="GUIDED")
    assert watch.update([at("drone_01", north=12, vn=3), waiting], ORDER) == []  # still coming
    (action,) = watch.update(
        [at("drone_01", north=20, vn=3), waiting], ORDER
    )  # gone by, moving away
    assert (action.kind, action.key) == (ls.RESUME, "drone_02")
    assert not watch.waiting


def test_it_keeps_waiting_while_the_other_hovers_nearby():
    watch = ls.LiveSeparation()
    watch.update(crossing(), ORDER)
    waiting = at("drone_02", north=15, east=15, mode="GUIDED")
    assert watch.update([at("drone_01", north=20), waiting], ORDER) == []
    (action,) = watch.update([at("drone_01", north=50), waiting], ORDER)  # 39 m away
    assert action.kind == ls.RESUME


def test_a_third_drone_heading_for_one_that_waits_is_stopped_too():
    watch = ls.LiveSeparation()
    watch.update(crossing(), ORDER)
    waiting = at("drone_02", north=15, east=15, mode="GUIDED")
    third = at("drone_03", north=15, east=35, ve=-4)
    (action,) = watch.update([at("drone_01", vn=0), waiting, third], ORDER)
    assert (action.kind, action.key, action.other) == (ls.HOLD, "drone_03", "drone_02")


def test_landing_or_being_brought_back_ends_the_wait_without_resuming():
    watch = ls.LiveSeparation()
    watch.update(crossing(), ORDER)
    assert (
        watch.update([at("drone_01", vn=3), at("drone_02", north=15, east=15, mode="RTL")], ORDER)
        == []
    )
    assert not watch.waiting


def held_manager(mode, current=None):
    m = DroneManager()
    m.guard = SimpleNamespace(
        state=cg.AUTHORIZED, tick=lambda: None, request=lambda kind, **k: True
    )
    vehicle = SimpleNamespace(mode=SimpleNamespace(name=mode))
    m.link = SimpleNamespace(vehicle=vehicle)
    m.holds, m.starts = [], []
    m.trajectory_controller = SimpleNamespace(
        is_active=True,
        stop=lambda: None,
        hold_current_position=lambda: m.holds.append(True) or True,
        start=lambda: m.starts.append(True) or True,
    )
    m.kb_controller = None

    def set_mode(name, should_stop=None):
        vehicle.mode = SimpleNamespace(name=name)
        return True

    m.set_vehicle_mode = set_mode
    if current:
        m.current_mode = current
    return m, vehicle


def test_a_mission_waits_in_guided_and_goes_back_to_auto():
    m, vehicle = held_manager("AUTO")
    assert m.hold() and vehicle.mode.name == "GUIDED" and m.holds and m.held == "AUTO"
    import safeflight.link.drone_manager as dm

    dm.VehicleMode = lambda name: SimpleNamespace(name=name)
    assert m.resume() and vehicle.mode.name == "AUTO" and m.held is None


def test_a_route_waits_at_its_point_and_carries_on():
    m, _ = held_manager("GUIDED", DroneManager.MODE_FOLLOW_TRAJECTORY)
    assert m.hold() and not m.trajectory_controller.is_active and m.held == "PATH"
    assert m.resume() and m.starts and m.current_mode == m.MODE_FOLLOW_TRAJECTORY


def test_an_operator_order_meanwhile_is_not_undone():
    m, vehicle = held_manager("AUTO")
    m.hold()
    vehicle.mode = SimpleNamespace(name="RTL")  # the operator pressed RTL
    assert m.resume() and vehicle.mode.name == "RTL"
    m, _ = held_manager("LOITER")
    assert not m.hold() and "LOITER" in m.last_error
    m, _ = held_manager("AUTO")
    m.guard.state = cg.MONITOR
    assert not m.hold()
