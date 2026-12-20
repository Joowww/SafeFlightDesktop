"""Nadir photos taken during a flight and the georeferenced mosaic built from them.

While recording, the camera keeps one clean frame (no labels) each time the drone has
moved far enough for the next picture to overlap the previous one by ``overlap``.
Every photo is stored with its pose, so the mosaic places it on the ground by its
footprint, without matching image features. The folder also holds ``geo.txt`` for
OpenDroneMap and the ``photo-NNN.png`` names of ``nadircam.workflows.stitch``.

Altitudes are relative to Home, as the autopilot reports them, and the ground is flat:
the mosaic is a quick survey view, not a measured orthophoto.
"""

import json
import math
import os
import threading
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np

from nadircam.rendering.nadir import CameraSpec
from safeflight.camera.live_camera import CAMERA, MIN_ALT_M, CameraPose, footprint

PHOTOS_DIR_ENV = "SAFEFLIGHT_PHOTOS_DIR"
EARTH_RADIUS_M = 6_371_000.0
MAX_MOSAIC_PX = 6000


def photos_dir() -> Path:
    """Where flight photos are saved: the user's Pictures folder unless overridden."""
    override = os.environ.get(PHOTOS_DIR_ENV)
    return Path(override).expanduser() if override else Path.home() / "Pictures" / "SafeFlight"


def ground_distance_m(a: CameraPose, b: CameraPose) -> float:
    lat = math.radians((a.lat + b.lat) / 2)
    dx = math.radians(b.lon - a.lon) * math.cos(lat) * EARTH_RADIUS_M
    dy = math.radians(b.lat - a.lat) * EARTH_RADIUS_M
    return math.hypot(dx, dy)


@dataclass(frozen=True)
class Lens:
    """A camera's horizontal field of view; the picture size comes from the pictures."""

    key: str
    label: str
    hfov_deg: float


VIRTUAL_LENS = Lens("virtual", "Cámara virtual", CAMERA.hfov_deg)
# Raspberry Pi Camera Module 3 and Camera Module 3 Wide (Sony IMX708), horizontal field of
# view from the Raspberry Pi camera hardware specifications.
REAL_LENSES = {
    "imx708": Lens("imx708", "IMX708 normal", 66.0),
    "imx708_wide": Lens("imx708_wide", "IMX708 gran angular", 102.0),
}


def spec(lens: Lens, width_px: int, height_px: int) -> CameraSpec:
    return CameraSpec(width_px=width_px, height_px=height_px, hfov_deg=lens.hfov_deg)


def photo_spacing_m(alt_m: float, overlap: float, cam: CameraSpec = CAMERA) -> float:
    """Distance between photos for the given overlap along the short side of the picture."""
    hfov = math.radians(cam.hfov_deg)
    vfov = 2 * math.atan(math.tan(hfov / 2) * cam.height_px / cam.width_px)
    return (1 - overlap) * 2 * alt_m * math.tan(vfov / 2)


class PhotoLog:
    """Photos of one flight in one folder, with their poses."""

    def __init__(
        self, folder: Path, vehicle_id: str, overlap: float = 0.7, lens: Lens = VIRTUAL_LENS
    ):
        if not 0 <= overlap < 1:
            raise ValueError("overlap must be in [0, 1)")
        self.folder, self.vehicle_id, self.overlap = folder, vehicle_id, overlap
        self.lens = lens
        self.size = (CAMERA.width_px, CAMERA.height_px)  # of the first photo kept
        self.poses: list[CameraPose] = []
        self.lock = threading.Lock()
        folder.mkdir(parents=True, exist_ok=True)

    @classmethod
    def new(cls, vehicle_id: str, overlap: float = 0.7, root: Path | None = None) -> PhotoLog:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        return cls((root or photos_dir()) / f"{vehicle_id}-{stamp}", vehicle_id, overlap)

    def offer(self, pose: CameraPose, frame: np.ndarray) -> bool:
        """Keeps the frame if the drone is flying and has moved one photo spacing."""
        if pose.alt_m < MIN_ALT_M:
            return False
        with self.lock:
            if not self.poses:
                self.size = (frame.shape[1], frame.shape[0])
            elif (frame.shape[1], frame.shape[0]) != self.size:
                frame = cv2.resize(frame, self.size)
            last = self.poses[-1] if self.poses else None
            cam = spec(self.lens, *self.size)
            if last and ground_distance_m(last, pose) < photo_spacing_m(
                pose.alt_m, self.overlap, cam
            ):
                return False
            self.poses.append(pose)
            index = len(self.poses)
        cv2.imwrite(str(self.folder / f"photo-{index:03d}.png"), frame)
        self._write_index()
        return True

    def _write_index(self) -> None:
        with self.lock:
            poses = list(self.poses)
        names = [f"photo-{i:03d}.png" for i in range(1, len(poses) + 1)]
        (self.folder / "poses.json").write_text(
            json.dumps(
                {
                    "vehicle_id": self.vehicle_id,
                    "camera": {
                        "width_px": self.size[0],
                        "height_px": self.size[1],
                        "hfov_deg": self.lens.hfov_deg,
                    },
                    "altitude": "relative to Home",
                    "photos": [{"file": n, **asdict(p)} for n, p in zip(names, poses, strict=True)],
                },
                indent=2,
            )
            + "\n"
        )
        # OpenDroneMap image geolocation file: name, longitude, latitude, altitude.
        lines = ["EPSG:4326"] + [
            f"{n} {p.lon:.8f} {p.lat:.8f} {p.alt_m:.2f}" for n, p in zip(names, poses, strict=True)
        ]
        (self.folder / "geo.txt").write_text("\n".join(lines) + "\n")


def build_mosaic(folder: Path, cam: CameraSpec | None = None, name: str = "mosaic") -> Path:
    """Places every photo of the folder on its ground footprint; returns ``<name>.png``.

    Writes next to it ``<name>.pgw`` (world file, EPSG:3857) and ``<name>.json``
    (bounds in EPSG:3857 and in latitude/longitude). Later photos cover earlier ones.
    Without ``cam``, the camera written with the photos is used."""
    index = json.loads((folder / "poses.json").read_text())
    if cam is None:
        cam = CameraSpec(**index["camera"]) if "camera" in index else CAMERA
    photos = index["photos"]
    if not photos:
        raise ValueError("no photos to build a mosaic from")
    feet = [
        footprint(CameraPose(p["lat"], p["lon"], p["alt_m"], p["yaw_deg"]), cam) for p in photos
    ]
    every = np.vstack(feet)
    minx, miny = every.min(axis=0)
    maxx, maxy = every.max(axis=0)
    # Finest ground resolution among the photos, coarsened if the canvas would be too big.
    pixel = min(float(np.linalg.norm(f[1] - f[0])) / (cam.width_px - 1) for f in feet)
    pixel = max(pixel, max(maxx - minx, maxy - miny) / MAX_MOSAIC_PX)
    width = math.ceil((maxx - minx) / pixel) + 1
    height = math.ceil((maxy - miny) / pixel) + 1
    canvas = np.zeros((height, width, 3), np.uint8)
    w, h = cam.width_px - 1, cam.height_px - 1
    corners = np.array([(0, 0), (w, 0), (w, h), (0, h)], dtype=np.float32)
    for photo, foot in zip(photos, feet, strict=True):
        image = cv2.imread(str(folder / photo["file"]), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"could not read {photo['file']}")
        target = np.column_stack([(foot[:, 0] - minx) / pixel, (maxy - foot[:, 1]) / pixel])
        # Warp only into the photo's own box of the canvas, not the whole canvas.
        x0, y0 = np.floor(target.min(axis=0)).astype(int)
        x1 = min(int(np.ceil(target[:, 0].max())) + 1, width)
        y1 = min(int(np.ceil(target[:, 1].max())) + 1, height)
        x0, y0 = max(x0, 0), max(y0, 0)
        local = (target - (x0, y0)).astype(np.float32)
        matrix = cv2.getPerspectiveTransform(corners, local)
        size = (x1 - x0, y1 - y0)
        warped = cv2.warpPerspective(image, matrix, size, flags=cv2.INTER_LINEAR)
        mask = cv2.warpPerspective(
            np.full(image.shape[:2], 255, np.uint8), matrix, size, flags=cv2.INTER_NEAREST
        )
        # The outer pixel is blended with the black border: dropping it avoids dark seams.
        mask = cv2.erode(mask, np.ones((3, 3), np.uint8)) > 0
        canvas[y0:y1, x0:x1][mask] = warped[mask]
    out = folder / f"{name}.png"
    cv2.imwrite(str(out), canvas)
    # World file: pixel size, rotations, centre of the upper-left pixel.
    (folder / f"{name}.pgw").write_text(
        f"{pixel:.6f}\n0\n0\n{-pixel:.6f}\n{minx + pixel / 2:.3f}\n{maxy - pixel / 2:.3f}\n"
    )
    (folder / f"{name}.json").write_text(
        json.dumps(
            {
                "photos": len(photos),
                "crs": "EPSG:3857",
                "bounds_3857": [minx, miny, maxx, maxy],
                "bounds_latlon": [*_latlon(minx, miny), *_latlon(maxx, maxy)],
                "pixel_m_3857": pixel,
                "size_px": [width, height],
            },
            indent=2,
        )
        + "\n"
    )
    return out


def _latlon(x: float, y: float) -> tuple[float, float]:
    lon = math.degrees(x / 6_378_137.0)
    lat = math.degrees(2 * math.atan(math.exp(y / 6_378_137.0)) - math.pi / 2)
    return lat, lon
