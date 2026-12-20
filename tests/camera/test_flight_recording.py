"""A flight's video with its positions, and watching it again."""

import asyncio
import json

import numpy as np
import pytest

pytest.importorskip("cv2")

from safeflight.camera import flight_recording as fr
from safeflight.camera.live_camera import CameraPose


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def record(folder, frames=4, clock=None, **kwargs):
    clock = clock or Clock()
    recording = fr.FlightRecording(folder, "drone_01", clock=clock, **kwargs)
    for i in range(frames):
        picture = np.full((360, 640, 3), 40 * i, np.uint8)
        pose = None if i == 1 else CameraPose(41.2756 + i * 1e-4, 1.9866, 10.0 + i, 90.0)
        assert recording.add(picture, pose, picture)
        clock.now += 0.2
    return recording


def test_every_frame_is_kept_with_where_the_drone_was(tmp_path):
    recording = record(tmp_path / "r")
    recording.close()
    replay = fr.read_recording(tmp_path / "r")
    assert replay.frames == 4 and replay.duration_s == pytest.approx(0.6)
    assert [line["t"] for line in replay.track] == pytest.approx([0, 0.2, 0.4, 0.6])
    assert replay.pose_at(1)["lat"] == pytest.approx(41.2756)  # no position: the last one known
    assert replay.pose_at(2)["alt_m"] == 12.0
    assert len(replay.path()) == 3
    assert replay.video.stat().st_size > 0 and replay.frame(3).exists()


def test_frames_faster_than_the_rate_are_skipped_and_big_ones_shrunk(tmp_path):
    clock = Clock()
    recording = fr.FlightRecording(tmp_path / "r", "drone_01", clock=clock)
    big = np.zeros((1080, 1920, 3), np.uint8)
    assert recording.add(big, None)
    clock.now += 0.05
    assert not recording.add(big, None)
    import cv2

    assert cv2.imread(str(fr.frame_path(tmp_path / "r", 0))).shape == (720, 1280, 3)


def test_a_recording_cut_short_still_plays_until_it_stopped(tmp_path):
    record(tmp_path / "r")  # never closed: the application went away in flight
    with open(tmp_path / "r" / fr.TRACK, "a") as track:
        track.write('{"frame": 4, "t"')  # a line half written
    replay = fr.read_recording(tmp_path / "r")
    assert replay.frames == 4 and replay.duration_s == pytest.approx(0.6)
    assert fr.recordings(tmp_path) == [tmp_path / "r"]
    assert fr.write_video(tmp_path / "r").exists()


def test_the_quick_mosaic_gets_the_photos(tmp_path):
    recording = record(tmp_path / "r", mosaic=fr.QUICK_MOSAIC)
    recording.close()
    info = json.loads((tmp_path / "r" / fr.INFO).read_text())
    assert info["mosaic"] == fr.QUICK_MOSAIC and info["photos"] >= 1
    assert (tmp_path / "r" / "photo-001.png").exists()


def test_newest_recordings_come_first(tmp_path):
    for stamp in ("20261220T100000Z", "20261221T090000Z"):
        record(tmp_path / f"drone_02-{stamp}", frames=1).close()
    (tmp_path / "not-a-recording").mkdir()
    assert [p.name for p in fr.recordings(tmp_path)] == [
        "drone_02-20261221T090000Z",
        "drone_02-20261220T100000Z",
    ]


def test_the_replay_moves_the_picture_the_map_and_the_clock_together(tmp_path, monkeypatch):
    from safeflight.ui import replay_view as rv

    record(tmp_path / "drone_01-20261220T100000Z").close()
    view = rv.ReplayView(lambda *task: None, root=tmp_path)
    view.control.update = lambda: None
    view.refresh()
    assert len(view.list.controls) == 1 and not view.empty.visible
    view.open(tmp_path / "drone_01-20261220T100000Z")
    assert view.slider.max == 3 and view.time_text.value == "0:00 / 0:00"
    view.show_frame(2)
    marker = view.marker.markers[0].coordinates
    assert marker.latitude == pytest.approx(41.2758)
    assert "12.0 m" in view.pose_text.value
    assert view.image.src == fr.frame_path(tmp_path / "drone_01-20261220T100000Z", 2).read_bytes()

    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(rv.asyncio, "sleep", sleep)
    view.next_speed()  # ×2
    view.show_frame(0)
    view.playing = True
    asyncio.run(view.play())
    assert view.index == 3 and not view.playing
    assert waits == pytest.approx([0.1, 0.1, 0.1])
