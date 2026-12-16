"""Only the autopilot's heartbeat counts; other components on board also send theirs."""

from types import SimpleNamespace

import pytest

from safeflight.link import drone_connection
from safeflight.link.drone_connection import AutopilotVehicle
from safeflight.link.isolated_connection import FleetVehicle


def test_another_component_on_board_does_not_replace_the_autopilot():
    vehicle = object.__new__(AutopilotVehicle)
    vehicle._heartbeat_lastsent = float("inf")
    heard = []
    vehicle._message_listeners = {
        kind: [lambda _v, name, msg: heard.append((name, msg.get_srcComponent()))]
        for kind in ("HEARTBEAT", "SYS_STATUS")
    }
    for name, component in (("HEARTBEAT", 1), ("HEARTBEAT", 154), ("SYS_STATUS", 154)):
        msg = SimpleNamespace(get_srcComponent=lambda c=component: c)
        vehicle.notify_message_listeners(name, msg)
    assert heard == [("HEARTBEAT", 1), ("SYS_STATUS", 154)]


@pytest.mark.parametrize("kind", [AutopilotVehicle, FleetVehicle])
def test_the_heartbeat_goes_out_even_if_messages_never_stop(monkeypatch, kind):
    now, sent = [100.0], []
    monkeypatch.setattr(drone_connection.time, "monotonic", lambda: now[0])
    vehicle = object.__new__(kind)
    vehicle._message_listeners, vehicle._heartbeat_lastsent = {}, 0
    vehicle._master = SimpleNamespace(
        mav=SimpleNamespace(heartbeat_send=lambda *a: sent.append(now[0]))
    )
    msg = SimpleNamespace(get_srcComponent=lambda: 1)
    for _ in range(1000):  # 10 s without one empty queue
        vehicle.notify_message_listeners("ATTITUDE", msg)
        now[0] += 0.01
    assert 9 <= len(sent) <= 10
