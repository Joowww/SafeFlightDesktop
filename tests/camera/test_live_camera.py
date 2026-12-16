import math

import numpy as np
import pytest
from PIL import Image

pytest.importorskip("cv2")

from safeflight.camera import live_camera as lc

POSE = lc.CameraPose(41.2756, 1.9885, 30.0, 0.0)


def fake_fetch(calls):
    def fetch(**kwargs):
        calls.append(kwargs["bbox_3857"])
        picture = Image.new("RGB", (kwargs["width_px"], kwargs["height_px"]), "white")
        # Left half red, right half blue: east is to the right of a north-up camera.
        picture.paste((255, 0, 0), (0, 0, kwargs["width_px"] // 2, kwargs["height_px"]))
        picture.paste((0, 0, 255), (kwargs["width_px"] // 2, 0, *picture.size))
        return picture

    return fetch


def test_footprint_has_ground_size_in_mercator_units():
    points = lc.footprint(POSE)
    ground_width = 2 * POSE.alt_m * math.tan(math.radians(lc.CAMERA.hfov_deg / 2))
    mercator_width = np.ptp(points[:, 0])
    assert mercator_width == pytest.approx(ground_width / math.cos(math.radians(POSE.lat)), 0.01)


def test_footprint_turns_with_heading():
    north, east = lc.footprint(POSE), lc.footprint(lc.CameraPose(POSE.lat, POSE.lon, 30.0, 90.0))
    assert np.ptp(north[:, 0]) > np.ptp(north[:, 1])
    assert np.ptp(east[:, 1]) > np.ptp(east[:, 0])


def test_orthophoto_is_fetched_again_only_when_the_camera_leaves_it():
    calls = []
    cache = lc.OrthoCache(fetch=fake_fetch(calls), size_px=256)
    for step in range(5):
        lc.render(lc.CameraPose(POSE.lat + step * 1e-5, POSE.lon, 30.0, step * 30.0), cache)
    assert len(calls) == 1
    lc.render(lc.CameraPose(POSE.lat + 0.01, POSE.lon, 30.0, 0.0), cache)
    assert len(calls) == 2


def test_rendered_picture_keeps_east_on_the_right():
    frame = lc.render(POSE, lc.OrthoCache(fetch=fake_fetch([]), size_px=256))
    assert frame.shape == (lc.CAMERA.height_px, lc.CAMERA.width_px, 3)
    left, right = frame[180, 20], frame[180, 620]  # BGR
    assert left[2] > 200 and left[0] < 50
    assert right[0] > 200 and right[2] < 50


def test_without_position_the_frame_says_so_and_fetches_nothing():
    calls = []
    camera = lc.LiveCamera(
        "drone_01",
        lambda: None,
        cache=lc.OrthoCache(fetch=fake_fetch(calls)),
        publish_rtsp=False,
    )
    frame = camera._frame()
    assert frame.shape == (lc.CAMERA.height_px, lc.CAMERA.width_px, 3)
    assert calls == []


def test_a_map_failure_keeps_the_stream_alive():
    def broken(**kwargs):
        raise OSError("sin red")

    camera = lc.LiveCamera(
        "drone_01", lambda: POSE, cache=lc.OrthoCache(fetch=broken), publish_rtsp=False
    )
    frame = camera._frame()
    assert frame.shape == (lc.CAMERA.height_px, lc.CAMERA.width_px, 3)
    assert "sin red" in camera.error


def test_session_pose_needs_fresh_position_and_altitude():
    pose = lc.session_pose(lambda: dict(fresh=True, position=(41.0, 2.0), alt=12.5, heading=270))
    assert pose() == lc.CameraPose(41.0, 2.0, 12.5, 270.0)
    assert lc.session_pose(lambda: dict(fresh=False, position=(41.0, 2.0), alt=1))() is None
    assert lc.session_pose(lambda: dict(fresh=True, position=None, alt=1))() is None


def test_rtsp_address_and_encoder_stay_local(monkeypatch):
    monkeypatch.setattr(lc.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    url = lc.rtsp_url("drone_02")
    assert url == "rtsp://127.0.0.1:18555/drone_02"
    command = lc.ffmpeg_command(url)
    assert command[0] == "/usr/bin/ffmpeg" and command[-1] == url
    assert "640x360" in command


def test_without_ffmpeg_here_the_one_in_the_container_sends_the_camera(monkeypatch):
    found = {"docker": "/usr/bin/docker"}
    monkeypatch.setattr(lc.shutil, "which", found.get)
    command = lc.ffmpeg_command(lc.rtsp_url("drone_02"))
    assert command[:5] == ["/usr/bin/docker", "exec", "-i", lc.CONTAINER, "ffmpeg"]
    assert command[-1] == "rtsp://127.0.0.1:8554/drone_02"
    found.clear()
    with pytest.raises(RuntimeError):
        lc.ffmpeg_command(lc.rtsp_url("drone_02"))


def test_a_camera_that_cannot_be_sent_is_not_retried_with_every_picture(monkeypatch):
    starts = []

    class Finished:
        def poll(self):
            return 1

        class stdin:
            write = staticmethod(lambda data: None)
            flush = staticmethod(lambda: None)

    monkeypatch.setattr(lc, "ffmpeg_command", lambda url, fps: ["ffmpeg"])
    monkeypatch.setattr(lc.subprocess, "Popen", lambda *a, **k: starts.append(1) or Finished())
    camera = lc.LiveCamera("drone_01", lambda: None)
    for _ in range(10):
        camera._send(np.zeros((2, 2, 3), np.uint8))
    assert len(starts) == 1
