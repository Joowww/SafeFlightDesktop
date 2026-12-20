from PIL import Image
from test_fleet import authorize, wait

from safeflight.fleet.fleet_video import FleetVideo


def test_old_picture_is_removed_and_identical_frames_are_only_possible_freeze():
    clock = [0.0]
    video = FleetVideo("drone_01", "sim:test", clock=lambda: clock[0])
    assert video.snapshot()["stale"] and video.display_frame() is None
    video._publish(Image.new("RGB", (30, 20), "red"))
    clock[0] = 1
    assert video.display_frame() and not video.snapshot()["stale"]
    clock[0] = 3
    assert video.snapshot()["stale"] and video.display_frame() is None
    video._publish(Image.new("RGB", (30, 20), "red"))
    clock[0] = 6
    video._publish(Image.new("RGB", (30, 20), "red"))
    assert video.snapshot()["frozen"] and not video.snapshot()["stale"]
    video._publish(Image.new("RGB", (30, 20), "blue"))
    assert not video.snapshot()["frozen"]


def test_one_video_loss_does_not_revoke_mavlink_or_other_video(pair):
    fleet, _ = pair
    authorize(fleet, "drone_01")
    authorize(fleet, "drone_02")
    videos = [FleetVideo(k, "sim:" + k, stale_s=0.1).start() for k in fleet.vehicles]
    try:
        assert wait(lambda: all(v.frame_count > 1 for v in videos))
        videos[1].paused.set()
        assert wait(lambda: videos[1].snapshot()["stale"])
        previous = videos[0].frame_count
        assert wait(lambda: videos[0].frame_count > previous)
        assert all(s.manager.guard.state == "AUTHORIZED" for s in fleet.vehicles.values())
        assert all(s.manager.snapshot().heartbeat_age_s < 1 for s in fleet.vehicles.values())
    finally:
        for v in videos:
            v.close()


def test_synthetic_source_after_rtsp_shows_its_frames_again(tmp_path, monkeypatch):
    """A card that played RTSP keeps its (paused) native player; switching back to a
    synthetic source must show the synthetic frames and status, not the player's."""
    import asyncio
    import base64
    import importlib
    from types import SimpleNamespace

    from safeflight.fleet.fleet import Fleet, default_configs

    module = importlib.import_module("safeflight.ui.fleet_app")
    frame = base64.b64encode(b"synthetic-frame").decode()

    class Video:
        def __init__(self, key, source):
            self.source = source

        def start(self):
            return self

        def snapshot(self):
            return dict(status="SIMULADO", source=self.source)

        def display_frame(self):
            return frame

        def close(self):
            pass

    monkeypatch.setattr(module, "FleetVideo", Video)
    fleet = Fleet(default_configs(), log_dir=tmp_path / "logs")
    monkeypatch.setattr(fleet, "start", lambda: None)
    holder = {}
    page = SimpleNamespace(
        web=True,
        add=lambda *args: None,
        run_task=lambda *_: None,
        update=lambda: setattr(holder["ui"], "closed", True),
    )  # one refresh pass
    ui = module.FleetApp(page, fleet)
    holder["ui"] = ui
    ui.attach_video("drone_02", "rtsp://127.0.0.1:18554/test")
    # A browser cannot play RTSP: the application reads the camera and sends pictures.
    assert not ui.live and ui.videos["drone_02"].source == "rtsp://127.0.0.1:18554/test"
    page.web = False
    ui.attach_video("drone_02", "rtsp://127.0.0.1:18554/test")
    assert "drone_02" in ui.live and not ui.image_layers["drone_02"].visible
    ui.attach_video("drone_02", "sim:vuelta")
    asyncio.run(ui.refresh())
    assert ui.image_layers["drone_02"].visible
    assert ui.images["drone_02"].src == b"synthetic-frame"
    assert "Vídeo: SIMULADO · sim:vuelta" in ui.labels["drone_02"].value


def test_window_close_releases_native_players_before_destroying_the_window():
    """A client that exits with live players can crash in libmpv (LiveVideo.release)."""
    import asyncio
    from types import SimpleNamespace

    import flet as ft

    from safeflight.ui.fleet_app import FleetApp

    order = []

    class Live:
        def __init__(self, key):
            self.key = key

        async def release(self):
            order.append("release " + self.key)

    async def destroy():
        order.append("destroy")

    app = object.__new__(FleetApp)
    app.fleet = SimpleNamespace(vehicles={})
    app.live = {"drone_01": Live("drone_01"), "drone_02": Live("drone_02")}
    app.close = lambda: order.append("close")
    app.page = SimpleNamespace(window=SimpleNamespace(destroy=destroy))
    asyncio.run(app.window_event(SimpleNamespace(type=ft.WindowEventType.CLOSE)))
    assert order == ["close", "release drone_01", "release drone_02", "destroy"]


def test_a_real_camera_is_shown_only_while_the_operator_has_it_open(tmp_path, monkeypatch):
    import asyncio
    import importlib
    from types import SimpleNamespace

    from safeflight.fleet.fleet import Fleet, VehicleConfig, default_configs
    from safeflight.link.isolated_connection import Endpoint

    module = importlib.import_module("safeflight.ui.fleet_app")
    closed = []

    class Video:
        def __init__(self, key, source):
            self.source = source

        def start(self):
            return self

        def close(self):
            closed.append(self.source)

    monkeypatch.setattr(module, "FleetVideo", Video)
    camera = "rtsp://192.168.144.25:8554/main.264"
    fleet = Fleet(default_configs(), log_dir=tmp_path / "logs")
    fleet.add(
        VehicleConfig(
            "drone_03", "Real", 3, Endpoint(port=15790), camera, link="udpin:0.0.0.0:14550"
        )
    )
    monkeypatch.setattr(fleet, "start", lambda: None)
    page = SimpleNamespace(
        web=True, add=lambda *args: None, run_task=lambda *_: None, update=lambda: None
    )
    ui = module.FleetApp(page, fleet)
    assert "drone_01" in ui.videos and "drone_03" not in ui.videos
    ui.render_camera_button("drone_01")
    assert not ui.camera_button.visible  # simulated drones keep their picture

    fleet.select("drone_03")
    ui.render_camera_button("drone_03")
    assert ui.camera_button.visible and ui.camera_button.tooltip == "Abrir cámara"
    asyncio.run(ui.toggle_camera())
    assert ui.videos["drone_03"].source == camera
    assert ui.camera_button.tooltip == "Cerrar cámara"
    assert not ui.camera_text.visible  # a small icon: it must not cover the picture
    asyncio.run(ui.toggle_camera())
    assert "drone_03" not in ui.videos and camera in closed
    assert ui.camera_button.tooltip == "Abrir cámara" and not ui.camera_button.disabled


def test_a_recorded_real_camera_is_read_once_and_the_same_pictures_recorded(tmp_path, monkeypatch):
    """Recording a real drone's camera must not open a second stream over the radio: the
    stream SafeFlight reads is shown and recorded; only watching it uses the smooth player."""
    import time
    from dataclasses import replace
    from types import SimpleNamespace

    import numpy as np
    import pytest

    cv2 = pytest.importorskip("cv2")
    from safeflight.camera import flight_recording as fr
    from safeflight.camera.live_camera import CameraPose
    from safeflight.fleet.fleet import Fleet, default_configs
    from safeflight.ui import fleet_app as module
    from safeflight.ui.screen import OFF

    opened = []

    class Capture:
        def __init__(self, source, *args):
            opened.append(source)
            self.left = 3

        def grab(self):
            time.sleep(0.11)  # a camera's pace, slower than the 10 pictures/s shown
            self.left -= 1
            return self.left >= 0

        def retrieve(self):
            return True, np.full((360, 640, 3), 80, np.uint8)

        def release(self):
            pass

    configs = default_configs()
    configs[0] = replace(
        configs[0],
        link="udpout:192.168.144.12:19856",
        video_source="rtsp://192.168.144.25:8554/main.264",
    )
    fleet = Fleet(configs, log_dir=tmp_path / "logs")
    monkeypatch.setattr(fleet, "start", lambda: None)
    page = SimpleNamespace(
        web=False, window=SimpleNamespace(), add=lambda *a: None, run_task=lambda *a: None
    )
    ui = module.FleetApp(page, fleet)
    key = configs[0].vehicle_id
    ui.open_cameras.add(key)

    ui.video_modes[key] = OFF
    ui.attach_video(key, configs[0].video_source)
    assert key in ui.live and key not in ui.videos  # only watched: the smooth player

    ui.video_modes.pop(key)  # recorded, the default
    video = FleetVideo(key, configs[0].video_source)
    video.start = lambda: video
    monkeypatch.setattr(module, "FleetVideo", lambda *a: video)
    ui.attach_video(key, configs[0].video_source)
    assert ui.videos[key] is video and ui.recorder(key) is video
    assert not ui.live[key].playing_source  # the player is paused, not a second reader

    video.pose = lambda: CameraPose(41.2756, 1.9866, 12.0, 0.0)
    clock = iter(range(100))
    video.recording = fr.FlightRecording(
        tmp_path / "r", key, fr.NO_MOSAIC, clock=lambda: next(clock)
    )
    monkeypatch.setattr(cv2, "VideoCapture", Capture)
    video._read_camera()
    video.recording.close()
    replay = fr.read_recording(tmp_path / "r")
    assert opened == [configs[0].video_source]  # one connection for both
    assert replay.frames == video.frame_count == 3
    assert replay.pose_at(2)["alt_m"] == 12.0
