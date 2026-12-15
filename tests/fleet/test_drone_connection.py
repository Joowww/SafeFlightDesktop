"""Only the autopilot's heartbeat counts; other components on board also send theirs."""

from types import SimpleNamespace

from safeflight.link.drone_connection import AutopilotVehicle


def test_another_component_on_board_does_not_replace_the_autopilot():
    vehicle = object.__new__(AutopilotVehicle)
    heard = []
    vehicle._message_listeners = {
        kind: [lambda _v, name, msg: heard.append((name, msg.get_srcComponent()))]
        for kind in ("HEARTBEAT", "SYS_STATUS")
    }
    for name, component in (("HEARTBEAT", 1), ("HEARTBEAT", 154), ("SYS_STATUS", 154)):
        msg = SimpleNamespace(get_srcComponent=lambda c=component: c)
        vehicle.notify_message_listeners(name, msg)
    assert heard == [("HEARTBEAT", 1), ("SYS_STATUS", 154)]
