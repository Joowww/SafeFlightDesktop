"""Flying to a landing point: GUIDED there, then LAND, never without an authorised session."""

from types import SimpleNamespace

from safeflight.link.drone_manager import DroneManager
from safeflight.safety import command_guard as cg


def manager(state=cg.AUTHORIZED, mode="GUIDED"):
    m = DroneManager()
    m.guard = SimpleNamespace(state=state, tick=lambda: None)
    m.link = SimpleNamespace(vehicle=SimpleNamespace(mode=SimpleNamespace(name=mode)))
    m.trajectory_controller = SimpleNamespace(
        speed=0.5, is_active=False, finished=False, stop=lambda: None
    )
    m.kb_controller = None
    m.routes = []

    def follow(route):
        m.routes.append((route.points[0], m.trajectory_controller.speed))
        m.trajectory_controller.is_active = True
        m.current_mode = m.MODE_FOLLOW_TRAJECTORY
        return True

    m.set_mode_trajectory = follow
    return m


def test_it_flies_to_the_point_at_the_given_speed_and_keeps_the_operator_speed():
    m = manager()
    assert m.land_at(41.2752, 1.987, 10.0, 5.0)
    ((point, speed),) = m.routes
    assert (point.x, point.y, point.z, speed) == (41.2752, 1.987, 10.0, 5.0)
    assert m.trajectory_controller.speed == 0.5
    assert m.landing_target == (41.2752, 1.987)


def test_on_arrival_it_lands_there():
    m = manager()
    landed = []
    m.land = lambda: landed.append(True) or True
    m.land_at(41.2752, 1.987, 10.0, 5.0)

    def arrive():
        m.trajectory_controller.finished = True
        m.trajectory_controller.is_active = False

    m.trajectory_controller.update = arrive
    m.tick()
    assert landed == [True]


def test_it_switches_to_guided_first_and_never_flies_unauthorised():
    m = manager(mode="RTL")
    modes = []
    m.set_vehicle_mode = lambda name: modes.append(name) or True
    assert m.land_at(41.2752, 1.987, 10.0, 5.0) and modes == ["GUIDED"]
    m = manager(state=cg.MONITOR)
    assert not m.land_at(41.2752, 1.987, 10.0, 5.0)
    assert m.routes == [] and "no autorizada" in m.last_error


def test_another_order_or_a_lost_session_forgets_the_point():
    m = manager()
    m.land_at(41.2752, 1.987, 10.0, 5.0)
    m.stop_active_controller()
    assert m.landing_target is None
    m.land_at(41.2752, 1.987, 10.0, 5.0)
    m.guard.state = cg.SUSPENDED
    m.tick()
    assert m.landing_target is None


def test_the_return_speed_is_the_autopilot_one():
    m = manager()
    m.parameter_snapshot = lambda: {"RTL_SPEED": 0, "WPNAV_SPEED": 800}
    assert m.return_speed() == 8.0
    m.parameter_snapshot = lambda: {}
    assert m.return_speed() == m.requested_speed_mps
