import json

import numpy as np
import pytest
from PIL import Image

pytest.importorskip("cv2")

from safeflight.camera import flight_recording as fr
from safeflight.camera import live_camera as lc
from safeflight.camera import orthomosaic as om

LAT, LON = 41.2756, 1.9866


def gradient_fetch(**kwargs):
    """Orthophoto whose red grows to the east and blue to the north."""
    w, h = kwargs["width_px"], kwargs["height_px"]
    x = np.linspace(0, 255, w, dtype=np.float32)[None, :].repeat(h, 0)
    y = np.linspace(255, 0, h, dtype=np.float32)[:, None].repeat(w, 1)
    rgb = np.dstack([x, np.full_like(x, 128), y]).astype(np.uint8)
    return Image.fromarray(rgb)


def pose(dn_m=0.0, de_m=0.0, alt=20.0, yaw=0.0):
    return lc.CameraPose(LAT + dn_m / 111_320, LON + de_m / (111_320 * 0.7518), alt, yaw)


def test_spacing_leaves_the_requested_overlap():
    spacing = om.photo_spacing_m(20.0, 0.7)
    short_side = 2 * 20.0 * np.tan(np.radians(70 / 2)) * 360 / 640
    assert spacing == pytest.approx(0.3 * short_side, rel=0.02)


def test_photos_are_kept_only_in_flight_and_one_spacing_apart(tmp_path):
    log = om.PhotoLog(tmp_path / "f", "drone_01")
    frame = np.zeros((360, 640, 3), np.uint8)
    assert not log.offer(pose(alt=3.0), frame)  # on the ground
    assert log.offer(pose(), frame)
    assert not log.offer(pose(dn_m=1.0), frame)  # still overlaps too much
    assert log.offer(pose(dn_m=om.photo_spacing_m(20.0, 0.7) + 0.5), frame)
    assert sorted(p.name for p in log.folder.glob("photo-*.png")) == [
        "photo-001.png",
        "photo-002.png",
    ]
    geo = (log.folder / "geo.txt").read_text().splitlines()
    assert geo[0] == "EPSG:4326" and geo[1].startswith(f"photo-001.png {LON:.8f} {LAT:.8f} 20.00")
    index = json.loads((log.folder / "poses.json").read_text())
    assert [p["file"] for p in index["photos"]] == ["photo-001.png", "photo-002.png"]


def test_mosaic_puts_every_photo_where_its_ground_is(tmp_path):
    cache = lc.OrthoCache(fetch=gradient_fetch, size_px=1024)
    log = om.PhotoLog(tmp_path / "f", "drone_01", overlap=0.5)
    for step in range(8):
        p = pose(dn_m=4.0 * step, de_m=3.0 * (step % 2), yaw=20.0 * step)
        log.offer(p, lc.render(p, cache))
    assert len(log.poses) >= 3

    out = om.build_mosaic(log.folder)
    mosaic = np.array(Image.open(out).convert("RGB")).astype(int)
    a, _, _, e, x0, y0 = (float(v) for v in (log.folder / "mosaic.pgw").read_text().split())
    minx, miny, maxx, maxy = cache.bbox
    covered = mosaic.sum(axis=2) > 0
    rows, cols = np.nonzero(covered)
    assert covered.mean() > 0.3
    # Every covered mosaic pixel has the colour of the orthophoto at the same ground point.
    pick = np.random.default_rng(1).choice(len(rows), 300, replace=False)
    for r, c in zip(rows[pick], cols[pick], strict=True):
        x, y = x0 + c * a, y0 + r * e
        red = 255 * (x - minx) / (maxx - minx)
        blue = 255 * (y - miny) / (maxy - miny)
        assert abs(mosaic[r, c, 0] - red) < 6 and abs(mosaic[r, c, 2] - blue) < 6
    bounds = json.loads((log.folder / "mosaic.json").read_text())
    lat0, lon0, lat1, lon1 = bounds["bounds_latlon"]
    assert lat0 < LAT < lat1 and lon0 < LON < lon1


def test_a_camera_that_records_hands_clean_frames_to_the_log(tmp_path):
    camera = lc.LiveCamera(
        "drone_01",
        lambda: pose(),
        cache=lc.OrthoCache(fetch=gradient_fetch, size_px=256),
        publish_rtsp=False,
    )
    camera.recording = fr.FlightRecording(tmp_path / "f", "drone_01", fr.QUICK_MOSAIC)
    labelled = camera._frame()
    photo = np.array(Image.open(tmp_path / "f" / "photo-001.png").convert("RGB"))
    recorded = np.array(Image.open(fr.frame_path(tmp_path / "f", 0)).convert("RGB"))
    # The video keeps the labels (JPEG, so only close to the screen picture).
    assert np.abs(recorded.astype(int) - labelled[:, :, ::-1]).mean() < 4
    # The saved photo has no text: it is the plain render, unlike the frame on screen.
    assert not np.array_equal(photo, labelled[:, :, ::-1])
    assert np.array_equal(photo, lc.render(pose(), camera.cache)[:, :, ::-1])
