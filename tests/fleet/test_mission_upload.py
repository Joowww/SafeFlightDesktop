"""Mission upload: exactly the authorised plan, only to a verified simulator, read back."""

import json
from types import SimpleNamespace

import pytest
from pymavlink.dialects.v20 import ardupilotmega as mav

from safeflight.link.drone_manager import DroneManager
from safeflight.mission import mission_upload as mu
from safeflight.mission.mission_plan import parse_plan_bytes
from safeflight.safety import command_guard as cg


def plan(*changes):
    def item(seq, command, frame, params):
        return dict(
            type="SimpleItem", autoContinue=True, command=command, frame=frame, params=params
        ) | dict(doJumpId=seq)

    items = [
        item(1, 22, 3, [0, 0, 0, None, 41.2764, 1.9886, 5]),
        item(2, 178, 2, [1, 2, -1, 0, 0, 0, 0]),
        item(3, 16, 3, [0, 0, 0, None, 41.2765, 1.9887, 5]),
        item(4, 21, 3, [0, 0, 0, None, 41.2764, 1.9886, 0]),
    ]
    for index, position, value in changes:
        items[index]["params"][position] = value
    doc = dict(
        fileType="Plan",
        version=1,
        groundStation="QGroundControl",
        mission=dict(
            version=2,
            firmwareType=3,
            vehicleType=2,
            plannedHomePosition=[41.2764, 1.9886, 0],
            items=items,
        ),
    )
    return parse_plan_bytes(json.dumps(doc).encode())


def guard(simulation=True, armed=False, mode="STABILIZE", gps=3):
    g = cg.CommandGuard(clock=lambda: 100.0, log=lambda _: None)
    snap = cg.Snapshot(True, 1, 1, "2", 0.1, armed, mode, gps, 10)
    g.set_snapshot_source(lambda: snap)
    g.session = cg.Session(1, 1, "2", 100.0, 1000.0, simulation=simulation)
    g.state = cg.AUTHORIZED
    g.tick = lambda: None  # provenance has its own tests
    return g


def wire(message):
    return message.pack(mav.MAVLink(None, srcSystem=255))


def item_message(values, target=(1, 1)):
    return mav.MAVLink_mission_item_int_message(*target, *values)


def test_the_items_keep_the_plan_and_start_with_home():
    items = mu.mission_items(plan())
    assert [i[0] for i in items] == [0, 1, 2, 3, 4]
    assert items[0][2] == 16
    assert items[3][9:] == (412765000, 19887000, 5.0)


@pytest.mark.parametrize(
    "bad",
    [
        plan((2, 6, 10.5)),  # above the ceiling
        plan((1, 1, 9)),  # too fast
        plan((2, 6, 0.2)),  # below the ground margin
        SimpleNamespace(errors=[], vehicle="ArduRover", home=(1, 1, 0), items=[]),
    ],
)
def test_a_plan_out_of_limits_is_not_converted(bad):
    with pytest.raises(ValueError):
        mu.mission_items(bad)


def test_only_the_authorised_items_leave_and_as_often_as_asked():
    g, items = guard(), mu.mission_items(plan())
    count = wire(mav.MAVLink_mission_count_message(1, 1, len(items)))
    assert g.filter_bytes(count) == b""
    assert g.request(cg.MISSION, mission=items)
    assert g.filter_bytes(count) == count
    good = wire(item_message(items[3]))
    assert g.filter_bytes(good) == good
    assert g.filter_bytes(good) == good
    moved = list(items[3])
    moved[9] += 1
    assert g.filter_bytes(wire(item_message(moved))) == b""
    assert g.filter_bytes(wire(item_message(items[3], target=(2, 1)))) == b""
    assert g.filter_bytes(wire(mav.MAVLink_mission_count_message(1, 1, 2))) == b""
    assert g.filter_bytes(wire(mav.MAVLink_mission_count_message(1, 1, len(items), 1))) == b""
    assert g.filter_bytes(wire(mav.MAVLink_mission_clear_all_message(1, 1))) == b""
    g.end_mission()
    assert g.filter_bytes(good) == b""


def test_a_real_or_armed_vehicle_never_gets_a_mission():
    items = mu.mission_items(plan())
    assert not guard(simulation=False).request(cg.MISSION, mission=items)
    assert not guard(armed=True).request(cg.MISSION, mission=items)
    g = guard()
    g.validated_altitude_limit_m = 4
    assert not g.request(cg.MISSION, mission=items)


def test_only_the_value_ardupilot_fills_in_may_differ():
    sent = mu.mission_items(plan())

    def stored(index, field, value):
        item = list(sent[index])
        item[cg.MISSION_FIELDS.index(field)] = value
        return [*sent[:index], tuple(item), *sent[index + 1 :]]

    assert mu.differences(sent, stored(0, "x", 1)) == []  # home belongs to the autopilot
    assert mu.differences(sent, stored(4, "param4", 1)) == []  # LAND, seen in SITL
    assert mu.differences(sent, stored(3, "param4", 1))
    assert mu.differences(sent, stored(3, "z", 6))
    assert mu.differences(sent, sent[:-1])


class Autopilot:
    """Answers the mission protocol; optionally keeps something else."""

    def __init__(self, change=None, result=0):
        self.listeners, self.stored, self.change, self.result = {}, {}, change, result
        self.message_factory = mav.MAVLink(None)

    def add_message_listener(self, name, fn):
        self.listeners[name] = fn

    def remove_message_listener(self, name, fn):
        del self.listeners[name]

    def reply(self, msg):
        self.listeners[msg.get_type()](self, msg.get_type(), msg)

    def send_mavlink(self, msg):
        kind = msg.get_type()
        if kind == "MISSION_COUNT":
            self.count = msg.count
            self.reply(mav.MAVLink_mission_request_message(255, 0, 0))
        elif kind == "MISSION_ITEM_INT":
            self.stored[msg.seq] = msg
            if msg.seq + 1 < self.count:
                self.reply(mav.MAVLink_mission_request_message(255, 0, msg.seq + 1))
            else:
                self.reply(mav.MAVLink_mission_ack_message(255, 0, self.result))
        elif kind == "MISSION_REQUEST_LIST":
            self.reply(mav.MAVLink_mission_count_message(255, 0, self.count))
        elif kind == "MISSION_REQUEST_INT":
            msg = self.stored[msg.seq]
            if self.change == msg.seq:
                msg.x += 5
            self.reply(msg)


@pytest.mark.parametrize(
    ("vehicle", "ok"),
    [(Autopilot(), True), (Autopilot(change=3), False), (Autopilot(result=5), False)],
)
def test_the_manager_accepts_only_a_mission_read_back_equal(vehicle, ok):
    manager = DroneManager()
    manager.link = SimpleNamespace(vehicle=vehicle)
    manager.identity = (1, 1, 2)
    manager.guard = guard()
    loaded = plan()
    assert manager.upload_mission(loaded) is ok
    assert manager.mission_sha256 == (loaded.sha256 if ok else None)
    assert not manager.guard._permits and not vehicle.listeners


def test_the_manager_sends_nothing_to_a_real_drone():
    manager, vehicle = DroneManager(), Autopilot()
    manager.link = SimpleNamespace(vehicle=vehicle)
    manager.identity = (1, 1, 2)
    manager.guard = guard(simulation=False)
    assert manager.upload_mission(plan()) is False
    assert vehicle.stored == {} and not hasattr(vehicle, "count")


def command(number, *params):
    values = [*params, *[0] * (7 - len(params))]
    return wire(mav.MAVLink_command_long_message(1, 1, number, 0, *values))


def test_auto_and_start_leave_once_and_only_when_asked_for():
    auto, start = command(176, 1, 3), command(300)
    g = guard(armed=True, mode="GUIDED")
    assert g.filter_bytes(auto) == b""
    assert not g.request(cg.MODE, mode="AUTO")  # the general mode request never gives AUTO
    assert not g.request(cg.START)  # not in AUTO yet
    assert g.request(cg.AUTO)
    assert g.filter_bytes(auto) == auto
    assert g.filter_bytes(auto) == b""
    g = guard(armed=True, mode="AUTO")
    assert g.request(cg.START)
    assert g.filter_bytes(command(300, 3)) == b""  # from the middle of the mission
    assert g.filter_bytes(start) == start


@pytest.mark.parametrize(
    "state",
    [dict(simulation=False, armed=True), dict(armed=False), dict(armed=True, gps=1)],
)
def test_a_mission_never_starts_on_hardware_disarmed_or_without_gps(state):
    assert not guard(mode="GUIDED", **state).request(cg.AUTO)
    assert not guard(mode="AUTO", **state).request(cg.START)


def test_the_manager_does_not_arm_when_the_mission_is_missing_changed_or_on_hardware():
    vehicle = Autopilot()
    vehicle.armed = False
    manager = DroneManager()
    manager.link = SimpleNamespace(vehicle=vehicle)
    manager.identity = (1, 1, 2)
    manager.guard = guard()
    assert not manager.start_mission()
    assert manager.upload_mission(plan())
    manager.guard.session.simulation = False
    assert not manager.start_mission()
    manager.guard.session.simulation = True
    vehicle.change = 3  # another ground station replaced an item
    assert not manager.start_mission()
    assert vehicle.armed is False
    assert manager.mission_sha256 is None


def test_landing_points_never_reach_the_autopilot():
    import copy

    with_points = copy.copy(plan())
    with_points.landing_points = [(41.2766, 1.9888, 5.0)]
    assert mu.mission_items(with_points) == mu.mission_items(plan())
    assert all(i[2] in mu.COMMANDS or i[2] == 16 for i in mu.mission_items(with_points))
