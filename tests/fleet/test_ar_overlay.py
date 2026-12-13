from types import SimpleNamespace

from safeflight.mission.trajectory import Trajectory
from safeflight.video import ar_overlay
from safeflight.video import ar_projection as arp


def vehicle(fix=3):
    return SimpleNamespace(
        location=SimpleNamespace(
            global_relative_frame=SimpleNamespace(lat=41.2750, lon=1.9870, alt=10.0)
        ),
        heading=0,
        gps_0=SimpleNamespace(fix_type=fix),
        attitude=SimpleNamespace(pitch=0.0, roll=0.0),
    )


def texts(shapes):
    return [s.value for s in shapes if hasattr(s, "value")]


def test_points_ahead_of_the_drone_are_drawn_with_their_names():
    camera, _ = arp.load_camera()
    route = Trajectory("ruta")
    route.add_point(41.2755, 1.9870, 10.0, "P1")
    home = SimpleNamespace(lat=41.2750, lon=1.9870)
    shapes = ar_overlay.shapes(vehicle(), home, route.points, camera, (380, 214), 0.1)
    assert any("P1" in value for value in texts(shapes))
    assert any("AR" in value for value in texts(shapes))


def test_without_a_3d_fix_only_the_warning_is_drawn():
    camera, _ = arp.load_camera()
    shapes = ar_overlay.shapes(vehicle(fix=1), None, [], camera, (380, 214), 0.1)
    assert len(shapes) == 1 and "SIN POSICION" in texts(shapes)[0]
    assert ar_overlay.shapes(None, None, [], camera, (380, 214), 0.1) == []
