"""Main screen helpers: .plan shared among the drones, MAVLink text, removing a drone."""

from dataclasses import replace
from pathlib import Path

import pytest

from safeflight.fleet.fleet import Fleet, default_configs
from safeflight.link.isolated_connection import Endpoint
from safeflight.mission import mission_plan as mplan
from safeflight.ui.screen import endpoint_text, parse_endpoint, split_plan

MISSIONS = Path(__file__).resolve().parents[1] / "desktop" / "fixtures" / "missions"


def copter_plan():
    return mplan.load_plan(MISSIONS / "arducopter_agent_export.plan")


def test_the_plan_waypoints_are_shared_in_order_without_the_takeoff():
    shares = split_plan(copter_plan(), 2)
    assert [len(s) for s in shares] == [2, 1]
    assert all(alt == 5.0 for share in shares for _, _, alt in share)
    assert shares[0][0] == (41.27502694933525, 1.987, 5.0)


def test_more_drones_than_waypoints_is_refused():
    with pytest.raises(ValueError):
        split_plan(copter_plan(), 4)


def test_mavlink_text_round_trip_keeps_the_udp_local_port():
    previous = Endpoint("udp", "127.0.0.1", 15860, 15870)
    assert endpoint_text(previous) == "udp:127.0.0.1:15860"
    assert parse_endpoint("udp:127.0.0.1:15861", previous) == Endpoint(
        "udp", "127.0.0.1", 15861, 15870
    )
    assert parse_endpoint("tcp:127.0.0.1:5760", previous).local_port == 0
    with pytest.raises(ValueError):
        parse_endpoint("udpin:0.0.0.0:14550:1", previous)


def test_a_drone_is_removed_only_when_disconnected_and_never_the_last(tmp_path):
    fleet = Fleet(default_configs(), log_dir=tmp_path)
    fleet.select("drone_02")
    fleet.remove("drone_02")
    assert list(fleet.vehicles) == ["drone_01"] and fleet.active_id == "drone_01"
    with pytest.raises(ValueError):
        fleet.remove("drone_01")


def test_a_plan_that_does_not_fit_leaves_every_trajectory_as_it_was(tmp_path):
    from types import SimpleNamespace

    from safeflight.ui.fleet_app import FleetApp

    fleet = Fleet(default_configs(), log_dir=tmp_path)
    fleet.set_trajectory("drone_01", [(41.0, 2.0, 3.0)])
    ui = object.__new__(FleetApp)
    ui.fleet = fleet
    plan = copter_plan()
    last = max(i for i, item in enumerate(plan.items) if item.name == "WAYPOINT")
    plan.items[last] = replace(plan.items[last], relative_alt=25.0)  # above the 1–10 m limit
    with pytest.raises(ValueError):
        ui.apply_plan(plan)
    assert [(p.x, p.y, p.z) for p in fleet.vehicles["drone_01"].trajectory.points] == [
        (41.0, 2.0, 3.0)
    ]
    assert not fleet.vehicles["drone_02"].trajectory.points
    ui.show = lambda message: None
    ui.load_selected = lambda: None
    ui.plan_label = SimpleNamespace(value="")
    fleet.save = lambda: None
    ui.apply_plan(copter_plan())
    assert len(fleet.vehicles["drone_01"].trajectory.points) == 2
    assert "2" in ui.plan_label.value


def real_drone(vehicle_id="drone_03", system_id=3, link="udpin:0.0.0.0:14550"):
    from safeflight.fleet.fleet import VehicleConfig

    return VehicleConfig(vehicle_id, "Dron real", system_id, Endpoint(port=15790), "", link=link)


def test_only_one_real_drone_and_its_link_must_be_a_mavlink_string(tmp_path):
    fleet = Fleet(default_configs(), log_dir=tmp_path)
    fleet.add(real_drone())
    with pytest.raises(ValueError):
        fleet.add(real_drone("drone_04", 4))
    with pytest.raises(ValueError):
        real_drone("drone_05", 5, "COM3").validate()


def test_the_real_drone_link_survives_save_and_load(tmp_path):
    fleet = Fleet(default_configs(), log_dir=tmp_path)
    fleet.add(replace(real_drone(), camera="imx708_wide"))
    fleet.save(tmp_path / "fleet.json")
    loaded = Fleet.load(tmp_path / "fleet.json", log_dir=tmp_path)
    assert loaded.vehicles["drone_03"].config.link == "udpin:0.0.0.0:14550"
    assert loaded.vehicles["drone_03"].config.camera == "imx708_wide"
    assert loaded.vehicles["drone_03"].config.real
    assert not loaded.vehicles["drone_01"].config.real


def test_a_real_drone_gets_the_physical_checklist_never_a_simulation_session(tmp_path):
    from safeflight.safety.physical_checks import Check

    fleet = Fleet([real_drone()], log_dir=tmp_path)
    guard = fleet.vehicles["drone_03"].manager.guard
    calls = []
    guard.authorize = lambda *a, **k: calls.append(("physical", k["recovery_only"])) or "ok"
    guard.authorize_simulation = lambda *a, **k: calls.append("simulation") or "ok"
    fleet.flight_reason = lambda *a: ""
    token = fleet.vehicles["drone_03"].connection_id
    # Nothing connected: every box confirmed by hand is not enough.
    assert not fleet.authorize("drone_03", token, [True] * 5, "3")
    assert calls == []
    fleet.physical_checks = lambda key: [Check("battery failsafe", False)]
    refused = fleet.authorize("drone_03", token, [True] * 5, "3")
    assert not refused and "battery failsafe" in refused.reason
    # Already flying: LAND/RTL stay available whatever is missing.
    assert fleet.authorize("drone_03", token, [True] * 5, "3", recovery_only=True) == "ok"
    fleet.physical_checks = lambda key: [Check("battery failsafe", True)]
    assert fleet.authorize("drone_03", token, [True] * 5, "3") == "ok"
    assert calls == [("physical", True), ("physical", False)]


def card_ui(tmp_path, **values):
    from types import SimpleNamespace

    from safeflight.ui.fleet_app import FleetApp

    ui = object.__new__(FleetApp)
    ui.fleet = Fleet(default_configs(), log_dir=tmp_path)
    config = ui.fleet.vehicles["drone_01"].config
    fields = dict(
        kind="sitl",
        mavlink=endpoint_text(config.endpoint),
        local="",
        sysid=str(config.system_id),
        video=config.video_source,
        ceiling="",
    )
    fields.update(values)
    ui.card_fields = {"drone_01": {k: SimpleNamespace(value=v) for k, v in fields.items()}}
    return ui


def test_the_card_sets_the_udp_local_port_or_leaves_it_free(tmp_path):
    ui = card_ui(tmp_path, mavlink="udp:127.0.0.1:15860", local="15870")
    assert ui.config_from_card("drone_01").endpoint == Endpoint("udp", "127.0.0.1", 15860, 15870)
    ui = card_ui(tmp_path, mavlink="udp:127.0.0.1:15860", local="")
    assert ui.config_from_card("drone_01").endpoint.local_port == 0
    with pytest.raises(ValueError):
        card_ui(tmp_path, mavlink="udp:127.0.0.1:15860", local="abc").config_from_card("drone_01")


class FakeController:
    def __init__(self):
        self.keys = set()

    def set_pressed_keys(self, keys):
        self.keys = set(keys)


def keyboard_ui(tmp_path):
    from types import SimpleNamespace

    from safeflight.ui.fleet_app import FleetApp

    ui = object.__new__(FleetApp)
    ui.fleet = Fleet(default_configs(), log_dir=tmp_path)
    ui.keyboard = SimpleNamespace(value=True)
    ui.pressed_keys = set()
    ui.keyboard_id = "drone_01"
    manager = ui.fleet.vehicles["drone_01"].manager
    manager.kb_controller = FakeController()
    manager.current_mode = manager.MODE_MANUAL_KEYBOARD
    stops = []
    manager.stop_active_controller = lambda: stops.append(True)
    return ui, manager, stops


def test_held_keys_reach_the_selected_drone_and_release_stops_it(tmp_path):
    from types import SimpleNamespace

    ui, manager, stops = keyboard_ui(tmp_path)
    ui.key_down(SimpleNamespace(key="Arrow Up"))
    ui.key_down(SimpleNamespace(key="A"))
    assert manager.kb_controller.keys == {"arrow up", "a"}
    ui.key_up(SimpleNamespace(key="Arrow Up"))
    assert manager.kb_controller.keys == {"a"}
    ui.release_keyboard()
    assert stops == [True] and ui.keyboard_id is None and ui.keyboard.value is False
    ui.key_down(SimpleNamespace(key="Arrow Up"))  # ignored once released
    assert ui.pressed_keys == set()


def test_trajectory_files_of_the_classic_view_load_into_the_selected_drone(tmp_path):
    import json

    from safeflight.mission.trajectory import Trajectory
    from safeflight.ui.fleet_app import FleetApp

    ui = object.__new__(FleetApp)
    ui.fleet = Fleet(default_configs(), log_dir=tmp_path)
    ui.fleet.select("drone_02")
    ui.load_selected = lambda: None
    saved = Trajectory("ruta")
    saved.add_point(41.2751, 1.9871, 4.0)
    saved.add_point(41.2752, 1.9873, 6.0)
    ui.apply_trajectory_file(json.dumps(saved.to_dict()).encode())
    points = ui.fleet.vehicles["drone_02"].trajectory.points
    assert [(p.x, p.y, p.z) for p in points] == [(41.2751, 1.9871, 4.0), (41.2752, 1.9873, 6.0)]
    assert ui.fleet.vehicles["drone_01"].trajectory.points == []
    with pytest.raises(ValueError):
        ui.apply_trajectory_file(b'{"name": "vacia", "points": []}')


def test_the_altitude_chart_keeps_two_minutes_per_drone_with_gaps(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from safeflight.ui import screen
    from safeflight.ui.fleet_app import FleetApp

    ui = object.__new__(FleetApp)
    ui.alt_history, ui.time_history, ui.alt_sampled_at, ui.ladders = {}, {}, 0.0, {}
    ui.alt_chart = SimpleNamespace(data_series=[], max_y=10)
    ui.alt_title = SimpleNamespace(value="")
    ui.fleet = SimpleNamespace(active_id="drone_01")
    clock = iter(range(1000, 2000))
    monkeypatch.setattr(screen.time, "monotonic", lambda: next(clock))
    for i in range(screen.ALT_SAMPLES + 5):
        ui.sample_altitudes({"drone_01": float(i % 20), "drone_02": None if i % 2 else 3.0}, {})
    assert len(ui.alt_history["drone_01"]) == screen.ALT_SAMPLES
    ui.render_alt_chart(["drone_01", "drone_02"])
    first, second = ui.alt_chart.data_series
    assert len(first.points) == screen.ALT_SAMPLES
    assert len(second.points) == screen.ALT_SAMPLES // 2  # no point where the link said nothing
    assert ui.alt_chart.max_y >= 21
    ui.sample_altitudes({"drone_01": 1.0}, {})
    assert "drone_02" not in ui.alt_history  # a removed drone leaves the chart


def test_a_battery_warning_turns_the_chart_into_time_left(monkeypatch):
    from types import SimpleNamespace

    from safeflight.link.battery import WARNING, ReturnLadder, return_point
    from safeflight.ui import screen
    from safeflight.ui.fleet_app import FleetApp

    ui = object.__new__(FleetApp)
    ui.alt_history, ui.time_history, ui.alt_sampled_at = {}, {}, 0.0
    ui.ladders = {"drone_02": ReturnLadder()}
    ui.alt_chart = SimpleNamespace(data_series=[], max_y=10)
    ui.alt_title = SimpleNamespace(value="")
    ui.fleet = SimpleNamespace(active_id="drone_01")
    clock = iter(range(1000, 2000))
    monkeypatch.setattr(screen.time, "monotonic", lambda: next(clock))
    for left in (240, 180, None, 120):
        ui.sample_altitudes({"drone_01": 5.0, "drone_02": 5.0}, {"drone_02": (left, 60)})
    ui.render_alt_chart(["drone_01", "drone_02"])
    assert ui.alt_title.value.startswith("Altura")
    ui.ladders["drone_02"].stage = WARNING
    ui.render_alt_chart(["drone_01", "drone_02"])
    assert ui.alt_title.value.startswith("Dron 2")
    left, needed = ui.alt_chart.data_series
    assert [p.y for p in left.points] == [4, 3, 2]  # minutes, with a gap
    assert {p.y for p in needed.points} == {return_point(60) / 60}


def test_a_sitl_result_is_shown_and_never_unlocks_anything(tmp_path):
    from types import SimpleNamespace

    from safeflight.mission import sitl_result as sitl
    from safeflight.ui.fleet_app import FleetApp

    fixtures = MISSIONS.parent / "sitl" / "arducopter_pass"
    plan = copter_plan()
    result = sitl.load_result(fixtures / "result.json", plan)  # no shared key: unverified
    dialogs, messages = [], []
    ui = object.__new__(FleetApp)
    ui.fleet = Fleet(default_configs(), log_dir=tmp_path)
    ui.page = SimpleNamespace(show_dialog=dialogs.append, pop_dialog=lambda: None)
    ui.show = messages.append
    ui.show_sitl_result(result, sitl.mission_status(plan, result))
    texts = [c.value for c in dialogs[0].content.content.controls]
    assert texts[0].endswith(mplan.STATUS_LABELS[sitl.mission_status(plan, result)])
    assert any("no autoriza ninguna ejecución física" in line for line in texts)
    assert all(s.manager.guard.state != "AUTHORIZED" for s in ui.fleet.vehicles.values())


def test_the_map_centres_once_on_each_selected_drone_and_follows_only_when_asked():
    import asyncio

    from safeflight.config.map_view import MapFollower
    from safeflight.ui.fleet_app import FleetApp

    moves = []

    class FakeMap:
        async def center_on(self, point, zoom):
            moves.append((round(point.latitude, 5), round(point.longitude, 5)))

    ui = object.__new__(FleetApp)
    ui.map, ui.map_follower, ui.follow_key = FakeMap(), MapFollower(follow=False), None
    run = asyncio.run
    run(ui.follow_selected("drone_01", (41.0, 2.0)))
    run(ui.follow_selected("drone_01", (41.001, 2.0)))  # ~110 m away: not followed
    assert moves == [(41.0, 2.0)]
    run(ui.follow_selected("drone_02", (41.2, 2.1)))  # another drone: centred once
    assert moves[-1] == (41.2, 2.1)
    ui.map_follower.set_follow(True)
    run(ui.follow_selected("drone_02", (41.201, 2.1)))
    assert moves[-1] == (41.201, 2.1)


def test_flight_time_runs_while_armed_and_restarts_after_landing(monkeypatch):
    from safeflight.ui import screen
    from safeflight.ui.fleet_app import FleetApp

    now = [100.0]
    monkeypatch.setattr(screen.time, "monotonic", lambda: now[0])
    ui = object.__new__(FleetApp)
    ui.armed_since = {}
    assert ui.with_flight_time("drone_01", {"armed": False})["flight_time"] is None
    ui.with_flight_time("drone_01", {"armed": True})
    now[0] = 175.0
    data = ui.with_flight_time("drone_01", {"armed": True})
    assert screen.clock(data["flight_time"]) == "01:15"
    assert ui.with_flight_time("drone_01", {"armed": None})["flight_time"] == 75.0  # link silent
    ui.with_flight_time("drone_01", {"armed": False})
    assert ui.with_flight_time("drone_01", {"armed": True})["flight_time"] == 0.0


def test_a_real_drone_takes_mavlink_and_video_from_the_chosen_profile(tmp_path):
    from types import SimpleNamespace

    from safeflight.config.connection_profiles import ProfileStore
    from safeflight.ui.fleet_app import FleetApp

    ui = object.__new__(FleetApp)
    ui.profile_store = ProfileStore(config_dir=tmp_path, environ={}).load()
    ui.page = SimpleNamespace(update=lambda: None)
    fields = {k: SimpleNamespace(value="") for k in ("profile", "mavlink", "video")}
    ui.card_fields = {"drone_01": fields}
    fields["profile"].value = "mk32-hotspot"
    ui.choose_profile("drone_01")
    mk32 = ui.profile_store.get("mk32-hotspot")
    assert fields["mavlink"].value == mk32.mavlink_connection_string()
    assert fields["video"].value == mk32.video.rtsp_url
    fields["profile"].value = "no-existe"
    ui.choose_profile("drone_01")  # unknown profile: nothing changes
    assert fields["mavlink"].value == mk32.mavlink_connection_string()


def test_video_diagnostics_name_the_source_and_the_generator_state(tmp_path):
    from safeflight.fleet.fleet_video import FleetVideo
    from safeflight.ui.fleet_app import FleetApp

    ui = object.__new__(FleetApp)
    ui.fleet = Fleet(default_configs(), log_dir=tmp_path)
    ui.live, ui.videos, ui.cameras = {}, {}, {}
    lines = ui.video_diagnostics("drone_01")
    assert lines[0].endswith(ui.fleet.vehicles["drone_01"].config.video_source)
    assert lines[-1] == "Sin vídeo"
    video = FleetVideo("drone_01", "sim:drone_01")
    video.error = "sin red"
    ui.videos["drone_01"] = video
    lines = ui.video_diagnostics("drone_01")
    assert "0 frames" in lines[1] and lines[-1].endswith("sin red")


def test_camera_tabs_survive_refreshes_so_a_click_is_not_lost():
    import flet as ft

    from safeflight.ui.fleet_app import FleetApp
    from safeflight.ui.screen import vehicle_color

    ui = object.__new__(FleetApp)
    ui.camera_tabs = ft.Row()
    ui.drone_tabs = {}
    ui.diag_button = ui.ar_button = ui.record_menu = ft.Container()
    ui.render_camera_tabs(["drone_01", "drone_02"], "drone_01")
    first = ui.camera_tabs.controls[3]
    ui.render_camera_tabs(["drone_01", "drone_02"], "drone_02")
    assert ui.camera_tabs.controls[3] is first
    assert first.bgcolor != vehicle_color(0)
    assert ui.drone_tabs["drone_02"].bgcolor == vehicle_color(1)
    ui.render_camera_tabs(["drone_01"], "drone_01")
    assert list(ui.drone_tabs) == ["drone_01"] and len(ui.camera_tabs.controls) == 4
    assert ui.drone_tabs["drone_01"].border == ft.Border.all(1, vehicle_color(0))


def test_each_flight_is_recorded_as_chosen_and_ends_in_a_mosaic(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from PIL import Image

    pytest.importorskip("cv2")
    from safeflight.camera import flight_recording as fr
    from safeflight.camera import live_camera as lc
    from safeflight.ui.fleet_app import FleetApp
    from safeflight.ui.screen import OFF, QUICK

    def fetch(**kwargs):
        return Image.new("RGB", (kwargs["width_px"], kwargs["height_px"]), (90, 140, 60))

    monkeypatch.setenv("SAFEFLIGHT_PHOTOS_DIR", str(tmp_path))
    where = {"lat": 41.2756}
    camera = lc.LiveCamera(
        "drone_01",
        lambda: lc.CameraPose(where["lat"], 1.9866, 20.0, 0.0),
        cache=lc.OrthoCache(fetch=fetch, size_px=256),
        publish_rtsp=False,
    )
    ui = object.__new__(FleetApp)
    config = SimpleNamespace(real=False, camera="", name="Dron 1")
    ui.fleet = SimpleNamespace(
        active_id="drone_01", vehicles={"drone_01": SimpleNamespace(config=config)}
    )
    ui.cameras, ui.videos, ui.flight_recordings, ui.video_modes = {"drone_01": camera}, {}, {}, {}
    ui.open_cameras = set()
    shown, tasks = [], []
    ui.show = shown.append
    ui.page = SimpleNamespace(run_task=lambda f, *a: tasks.append(f(*a)))
    ui.video_modes["drone_01"] = QUICK

    ui.watch_recording("drone_01", None, {"armed": False})
    assert not ui.flight_recordings  # nothing before take-off
    ui.watch_recording("drone_01", None, {"armed": True})
    recording = ui.flight_recordings["drone_01"]
    assert camera.recording is recording and "grabando" in shown[-1]
    for _ in range(3):
        recording.last_at = None  # frames as if 1/fps apart
        camera._frame()
        where["lat"] += 10 / 111_320
    ui.watch_recording("drone_01", None, {"armed": False})
    asyncio.run(tasks.pop())
    assert camera.recording is None and not ui.flight_recordings
    assert "vuelo grabado" in shown[-1] and "3 fotos" in shown[-1]
    folder = next(tmp_path.iterdir())
    assert (folder / "mosaic.png").exists() and (folder / fr.VIDEO).exists()
    assert fr.read_recording(folder).frames == 3

    ui.video_modes["drone_01"] = OFF
    ui.watch_recording("drone_01", None, {"armed": True})
    assert not ui.flight_recordings


def test_a_real_camera_of_unknown_lens_gets_one_mosaic_per_lens(tmp_path):
    from types import SimpleNamespace

    import numpy as np

    pytest.importorskip("cv2")
    from safeflight.camera import flight_recording as fr
    from safeflight.camera.live_camera import CameraPose
    from safeflight.ui.fleet_app import FleetApp

    ui = object.__new__(FleetApp)
    config = SimpleNamespace(real=True, camera="")
    ui.fleet = SimpleNamespace(vehicles={"drone_01": SimpleNamespace(config=config)})
    assert [lens.hfov_deg for lens in ui.lenses("drone_01")] == [66.0, 102.0]

    clock = iter(range(100))
    recording = fr.FlightRecording(
        tmp_path / "r",
        "drone_01",
        fr.QUICK_MOSAIC,
        clock=lambda: next(clock),
        lenses=ui.lenses("drone_01"),
    )
    picture = np.full((1080, 1920, 3), 120, np.uint8)
    for step in range(3):
        pose = CameraPose(41.2756 + step * 8 / 111_320, 1.9866, 10.0, 0.0)
        recording.add(picture, pose, picture)
    recording.close()
    assert recording.photos.size == (1280, 720)  # 1080p kept at the recording's width
    assert len(recording.photos.poses) == 3  # 8 m apart: more than the 66° lens spacing
    mosaics = recording.build_mosaics()
    assert [m["lens"] for m in mosaics] == ["IMX708 normal", "IMX708 gran angular"]
    replay = fr.read_recording(tmp_path / "r")
    assert [lens for lens, _ in replay.mosaic_images] == ["IMX708 normal", "IMX708 gran angular"]

    config.camera = "imx708_wide"
    assert [lens.hfov_deg for lens in ui.lenses("drone_01")] == [102.0]


def one_click_ui(tmp_path, configs, decision):
    from safeflight.ui.fleet_app import FleetApp

    fleet = Fleet(configs, log_dir=tmp_path)
    calls = []
    fleet.authorize = lambda *a, **k: calls.append("authorize") or decision
    ui = object.__new__(FleetApp)
    ui.fleet, ui.mission_plan, ui.drone_plans = fleet, copter_plan(), {}
    for key in fleet.vehicles:  # the route of every drone is the plan's, as after loading it
        fleet.set_trajectory(key, split_plan(ui.mission_plan, 1)[0])
    ui.show = lambda message: None
    ui.dispatch = calls.append
    ui.open_auth = lambda e, takeoff=False, mission=None: calls.append(
        "checklist to fly" if mission else "checklist"
    )
    return ui, calls


def test_one_click_authorises_and_flies_only_in_the_simulator(tmp_path, monkeypatch):
    from safeflight.safety.command_guard import Decision
    from safeflight.ui import screen

    monkeypatch.setattr(screen, "telemetry", lambda s: {"armed": False, "fresh": True})
    yes, no = Decision(True, "ok"), Decision(False, "not verified")
    ui, calls = one_click_ui(tmp_path, default_configs(), yes)
    ui.fly_mission()
    ui.takeoff_or_land()
    assert calls == ["authorize", "MISSION", "authorize", "TAKEOFF"]
    ui, calls = one_click_ui(tmp_path, default_configs(), no)
    ui.fly_mission()
    ui.takeoff_or_land()
    assert calls == ["authorize", "authorize"]
    ui, calls = one_click_ui(tmp_path, [real_drone()], yes)
    ui.fly_mission()
    ui.takeoff_or_land()
    assert calls == ["checklist to fly", "checklist"]  # never without the checks
    ui, calls = one_click_ui(tmp_path, [real_drone()], yes)
    ui.mission_plan = None
    ui.fly_mission()
    monkeypatch.setattr(screen, "telemetry", lambda s: {"armed": True, "fresh": True})
    ui, _ = one_click_ui(tmp_path, [real_drone()], yes)
    ui.fly_mission()
    assert calls == []


@pytest.mark.parametrize(
    ("kind", "real", "armed", "works", "closed"),
    [
        ("MISSION", True, False, False, True),
        ("TAKEOFF", True, False, False, True),
        ("MISSION", True, True, False, False),  # in the air LAND must stay at hand
        ("MISSION", True, True, True, False),
        ("MISSION", False, False, False, False),
    ],
)
def test_a_real_drone_that_did_not_start_asks_again(
    tmp_path, kind, real, armed, works, closed, monkeypatch
):
    import asyncio
    from types import SimpleNamespace

    ui = fleet_ui(tmp_path)
    key = "drone_03" if real else "drone_01"
    ui.fleet = Fleet([real_drone()] if real else default_configs(), log_dir=tmp_path)
    s, revoked = ui.fleet.vehicles[key], []
    s.manager = SimpleNamespace(
        guard=SimpleNamespace(revoke=revoked.append),
        snapshot=lambda: SimpleNamespace(armed=armed),
        last_error="no",
        mission_sha256="a",
        arm_and_takeoff_safe=lambda *a, **k: works,
        start_mission=lambda **k: works,
    )
    ui.plan_for = lambda key: SimpleNamespace(sha256="a")
    ui.active_plan = lambda key: SimpleNamespace(sha256="a")
    ui.closed = False
    ok = asyncio.run(ui.command(kind, key, s.connection_id, 3.0, s.trajectory))
    assert ok is works
    assert bool(revoked) is closed


def fleet_ui(tmp_path, count=2):
    from types import SimpleNamespace

    from safeflight.ui.fleet_app import FleetApp

    ui = object.__new__(FleetApp)
    ui.fleet = Fleet(default_configs()[:count], log_dir=tmp_path)
    ui.fleet.save = lambda path=None: None
    ui.mission_plan, ui.drone_plans, ui.pending = None, {}, {}
    ui.plan_label = SimpleNamespace(value="")
    ui.load_selected = lambda: None
    ui.shown = []
    ui.show = lambda message: ui.shown.append(str(message))
    return ui


def test_several_plans_give_each_drone_its_own(tmp_path):
    ui = fleet_ui(tmp_path)
    first, second = copter_plan(), copter_plan()
    with pytest.raises(ValueError):
        ui.assign_plans([first])
    assert not ui.drone_plans
    ui.assign_plans([first, second])
    assert ui.plan_for("drone_01") is first and ui.plan_for("drone_02") is second
    assert len(ui.fleet.vehicles["drone_02"].trajectory.points) == 3
    ui.apply_plan(first)  # one plan shared: nobody has its own any more
    assert not ui.drone_plans


def test_all_fly_only_when_every_drone_is_ready_with_its_plan(tmp_path, monkeypatch):
    import asyncio

    from safeflight.ui import screen

    plan = copter_plan()
    state = {"fresh": True, "armed": False, "position": plan.home[:2]}
    monkeypatch.setattr(screen, "telemetry", lambda s: state)
    ui = fleet_ui(tmp_path)
    flown = []

    async def fly(key):
        flown.append(key)
        return True

    async def gps(keys):
        return True

    ui.fly_own_plan, ui.wait_for_gps = fly, gps
    ui.drone_plans = {"drone_01": plan}
    asyncio.run(ui.fly_all())
    assert "drone_02" in ui.shown[-1] and not flown
    ui.drone_plans["drone_02"] = copter_plan()
    for key, given in ui.drone_plans.items():
        ui.fleet.set_trajectory(key, split_plan(given, 1)[0])
    for wrong in ({"fresh": False}, {"armed": True}, {"position": (41.0, 2.0)}):
        monkeypatch.setattr(screen, "telemetry", lambda s, wrong=wrong: state | wrong)
        asyncio.run(ui.fly_all())
    assert not flown
    monkeypatch.setattr(screen, "telemetry", lambda s: state)
    warned = []
    ui.warn_crossing = lambda near, go: warned.extend(near)
    asyncio.run(ui.fly_all())  # the same plan twice: they would collide
    assert warned and not flown
    asyncio.run(ui.fly_all(crossing_accepted=True))
    assert flown == ["drone_01", "drone_02"]


def test_a_real_drone_is_never_among_those_that_fly_at_once(tmp_path):
    import asyncio

    ui = fleet_ui(tmp_path)
    ui.fleet = Fleet([real_drone()], log_dir=tmp_path)
    ui.drone_plans = {"drone_03": copter_plan()}
    ui.fly_own_plan = lambda key: pytest.fail("a real drone was started")
    asyncio.run(ui.fly_all())
    assert "simulador" in ui.shown[-1]


def test_changing_the_fleet_keeps_the_old_one_if_the_new_is_not_valid(tmp_path):
    from safeflight.fleet.simulator import fleet_configs

    fleet = Fleet([real_drone()], log_dir=tmp_path)
    same = fleet_configs(1)[0]
    with pytest.raises(ValueError):
        fleet.replace([same, same])
    assert list(fleet.vehicles) == ["drone_03"] and fleet.active_id == "drone_03"
    fleet.replace(fleet_configs(3))
    assert [s.config.system_id for s in fleet.vehicles.values()] == [1, 2, 3]
    assert fleet.active_id == "drone_01"


def test_a_low_tile_keeps_the_most_important_rows(tmp_path):
    from safeflight.ui.screen import telemetry

    ui = fleet_ui(tmp_path)
    session = ui.fleet.vehicles["drone_01"]
    data = telemetry(session)
    every = ui.tile_rows(data, session)
    few = ui.tile_rows(data, session, 6)
    assert len(few) == 6 < len(every)
    assert [r.controls[0].value for r in few] == [r.controls[0].value for r in every[:6]]


def test_flying_waits_for_the_position_of_every_simulator(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from safeflight.ui import screen

    ui = fleet_ui(tmp_path)
    ui.closed = False
    fixes = {"drone_01": iter([0, 3, 3]), "drone_02": iter([0, 3])}
    for key, fix in fixes.items():
        ui.fleet.vehicles[key].manager.snapshot = lambda f=fix: SimpleNamespace(gps_fix=next(f))
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(screen.asyncio, "sleep", sleep)
    assert asyncio.run(ui.wait_for_gps(["drone_01", "drone_02"]))
    assert len(waits) == 2


def test_landing_points_come_from_the_plans_and_from_the_map_without_repeats(tmp_path):
    from dataclasses import replace as copy_with

    ui = fleet_ui(tmp_path)
    plan = copy_with(copter_plan(), landing_points=[(41.2755, 1.9875, 10.0)])
    ui.assign_plans([plan, copter_plan()])
    assert ui.landing_points() == [(41.2755, 1.9875)]
    ui.placing_landing = True
    ui.map_click(SimpleClick(41.2755, 1.9875))  # the same place: counted once
    ui.map_click(SimpleClick(41.2760, 1.9880))
    assert ui.landing_points() == [(41.2755, 1.9875), (41.276, 1.988)]
    assert len(ui.fleet.vehicles["drone_01"].trajectory.points) == 3  # the click drew no route
    assert round(ui.nearest_landing_m((41.2755, 1.9876))) == 8
    assert len(ui.landing_markers()) == 2


def test_a_landing_point_far_from_every_route_is_not_added(tmp_path):
    ui = fleet_ui(tmp_path)
    shown = []
    ui.show = shown.append
    ui.assign_plans([copter_plan(), copter_plan()])
    ui.add_landing(41.30, 1.987)
    assert ui.landing_points() == [] and "no añadido" in shown[-1] and "máximo es 1 km" in shown[-1]
    ui.add_landing(41.2755, 1.9875)
    assert ui.landing_points() == [(41.2755, 1.9875)]


def test_loading_a_plan_without_landing_points_asks_for_them(tmp_path):
    from types import SimpleNamespace

    ui = fleet_ui(tmp_path)
    dialogs = []
    ui.page = SimpleNamespace(show_dialog=dialogs.append, pop_dialog=lambda: None)
    ui.assign_plans([copter_plan(), copter_plan()])
    ui.ask_landing()
    assert len(dialogs) == 1
    ui.added_landing = [(41.2755, 1.9875)]
    ui.ask_landing()
    assert len(dialogs) == 1


def test_the_card_shows_the_nearest_landing_point_only_when_there_is_one(tmp_path):
    from safeflight.ui.screen import telemetry

    ui = fleet_ui(tmp_path)
    session = ui.fleet.vehicles["drone_01"]
    data = telemetry(session) | {"position": (41.2755, 1.9876), "time_left": None, "needed": None}
    labels = lambda: [r.controls[0].value for r in ui.tile_rows(data, session)]  # noqa: E731
    assert "Aterrizaje más cercano" not in labels()
    ui.added_landing = [(41.2755, 1.9875)]
    assert "Aterrizaje más cercano" in labels()


class SimpleClick:
    def __init__(self, lat, lon):
        from types import SimpleNamespace

        self.coordinates = SimpleNamespace(latitude=lat, longitude=lon)
