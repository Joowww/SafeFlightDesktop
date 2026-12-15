"""A real drone only takes a plan flown whole in the simulator, inside its own fence."""

from types import SimpleNamespace

import pytest
from pymavlink.dialects.v20 import ardupilotmega as mav
from test_mission_upload import Autopilot, guard, item_message, plan, wire

from safeflight.link.drone_manager import DroneManager
from safeflight.mission import fence, flown_plans
from safeflight.mission import mission_upload as mu
from safeflight.safety import command_guard as cg

SQUARE = [(41.2760, 1.9880), (41.2760, 1.9892), (41.2770, 1.9892), (41.2770, 1.9880)]


def polygon(points, command=5001):
    return [
        (n, 0, command, 0, 1, float(len(points)), 0.0, 0.0, 0.0, round(a * 1e7), round(b * 1e7), 0)
        for n, (a, b) in enumerate(points)
    ]


class RealDrone(Autopilot):
    """Keeps a fence and an earlier mission."""

    def __init__(self, corners=SQUARE):
        super().__init__()
        self.fence = polygon(corners)
        self.count = 2
        self.uploads = 0
        for n in range(2):
            self.stored[n] = item_message((n, 3, 16, 0, 1, 0, 0, 0, 0, 1, 1, 5))

    def send_mavlink(self, msg):
        kind = msg.get_type()
        self.uploads += kind in ("MISSION_COUNT", "MISSION_ITEM_INT")
        if getattr(msg, "mission_type", 0) != 1:
            return super().send_mavlink(msg)
        if kind == "MISSION_REQUEST_LIST":
            self.reply(mav.MAVLink_mission_count_message(255, 0, len(self.fence), 1))
        elif kind == "MISSION_REQUEST_INT":
            self.reply(mav.MAVLink_mission_item_int_message(255, 0, *self.fence[msg.seq], 1))


@pytest.fixture(autouse=True)
def config_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(flown_plans, "user_config_dir", lambda: tmp_path)
    return tmp_path


def real_manager(vehicle, **state):
    manager = DroneManager()
    manager.real = True
    manager.link = SimpleNamespace(vehicle=vehicle)
    manager.identity = (1, 1, 2)
    manager.guard = guard(simulation=False, **state)
    manager.guard.session, manager.guard.state = None, cg.MONITOR  # no control session needed
    manager.snapshot = manager.guard.snapshot
    manager.observed_parameters = dict(FENCE_ENABLE=1.0, FENCE_TYPE=7.0, FENCE_ALT_MAX=10.0)
    return manager


def flown(loaded):
    flown_plans.save(mu.mission_items(loaded), loaded.sha256, 5.0)


def test_a_flown_plan_is_stored_and_the_old_mission_kept(config_dir):
    loaded, vehicle = plan(), RealDrone()
    flown(loaded)
    manager = real_manager(vehicle)
    assert manager.upload_mission(loaded), manager.last_error
    assert manager.mission_sha256 == loaded.sha256
    assert len(list((config_dir / "replaced_missions").iterdir())) == 1
    assert not manager.guard._permits and not vehicle.listeners
    assert not manager.start_mission()  # storing it gives no right to fly it


@pytest.mark.parametrize(
    "case",
    ["never flown", "edited", "armed", "fence off", "no polygon", "low ceiling", "outside"],
)
def test_anything_missing_leaves_the_real_drone_untouched(case):
    loaded = plan()
    if case != "never flown":
        flown(loaded)
    if case == "edited":
        loaded = plan((2, 6, 5.5))
    vehicle = RealDrone([(a + 0.01, b) for a, b in SQUARE] if case == "outside" else SQUARE)
    manager = real_manager(vehicle, armed=case == "armed")
    changes = {
        "fence off": dict(FENCE_ENABLE=0.0),
        "no polygon": dict(FENCE_TYPE=1.0),
        "low ceiling": dict(FENCE_ALT_MAX=6.0),
    }
    manager.observed_parameters |= changes.get(case, {})
    assert manager.upload_mission(loaded) is False
    assert manager.last_error
    assert vehicle.uploads == 0


def test_the_permit_lets_out_only_the_checked_items_and_nothing_else():
    items = mu.mission_items(plan())
    g = guard(simulation=False)
    g.session, g.state = None, cg.MONITOR
    count = wire(mav.MAVLink_mission_count_message(1, 1, len(items)))
    assert not g.request_upload(items, 1)  # closed until a check is installed
    g.mission_check = lambda sent: ""
    assert not g.request_upload(items, 2)
    assert g.request_upload(items, 1)
    assert g.filter_bytes(count) == count
    assert g.filter_bytes(wire(item_message(items[2]))) == wire(item_message(items[2]))
    moved = (*items[2][:11], 6.0)
    assert g.filter_bytes(wire(item_message(moved))) == b""
    arm = mav.MAVLink_command_long_message(1, 1, 400, 0, 1, 0, 0, 0, 0, 0, 0)
    assert g.filter_bytes(wire(arm)) == b""
    assert not g.request(cg.ARM) and not g.request(cg.AUTO)
    g.end_mission()
    assert g.filter_bytes(count) == b""


def test_the_fence_clearance_covers_the_whole_route():
    inside = [(41.2765, 1.9886), (41.2766, 1.9886)]
    assert fence.clearance(inside, polygon(SQUARE)) == pytest.approx(44.5, abs=1)
    hole = polygon([(41.27654, 1.98855), (41.27654, 1.98865), (41.27656, 1.9886)], 5002)
    assert fence.clearance(inside, polygon(SQUARE) + hole) < 0  # between two valid points
    with pytest.raises(ValueError):
        fence.clearance(inside, [])
    with pytest.raises(ValueError):
        fence.clearance(inside, polygon(SQUARE)[:-1])


def fly(*heartbeats, reached=(3,), altitudes=(5.0, 0.0)):
    watch = flown_plans.FlightWatch(mu.mission_items(plan()), "a" * 64)
    for seq in reached:
        watch.on_reached(seq)
    for metres in altitudes:
        watch.on_altitude(metres)
    outcome = None
    for armed, mode in heartbeats:
        outcome = watch.on_heartbeat(armed, mode)
        if outcome is not None:
            break
    return outcome


def test_only_a_whole_auto_flight_counts():
    assert fly((True, 3), (False, 3)) is True
    assert fly((True, 3)) is None
    assert fly((True, 3), (True, 9), (False, 3)) is False  # landed by hand
    assert fly((True, 3), (False, 3), reached=()) is False
    assert fly((True, 3), (False, 3), altitudes=(0.1, 0.0)) is False
    assert fly((True, 3), (False, 3), altitudes=(5.0, 4.0)) is False
