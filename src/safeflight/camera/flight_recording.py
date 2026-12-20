"""The video of one flight, with where the drone was at every frame, to watch again later.

A recording is a folder under the photos folder (camera/orthomosaic.py ``photos_dir``):

- ``frames/NNNNNN.jpg``: the frames as they were shown, one file each, written as they arrive,
  so a recording cut short (the application closed in flight) keeps every frame until then;
- ``video.avi``: the same frames as one video (Motion JPEG), made when the recording closes;
- ``track.jsonl``: one line per frame, ``{"frame", "t", "lat", "lon", "alt_m", "yaw_deg"}``,
  with ``t`` in seconds from the first frame and no position when the drone did not report one;
- ``recording.json``: vehicle, start time, frames, duration and the orthomosaic mode;
- with the quick orthomosaic, the photos of camera/orthomosaic.py and one mosaic per lens:
  ``mosaic.png``, or ``mosaic-<lens>.png`` for each lens when the camera's is not known, so
  the one whose photos fit together tells which lens the camera has.

The frames are kept at the rate they arrive, up to ``fps``; the video plays at that rate,
so its clock and the track's agree within one frame.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np

from safeflight.camera.live_camera import CameraPose
from safeflight.camera.orthomosaic import (
    VIRTUAL_LENS,
    Lens,
    PhotoLog,
    build_mosaic,
    photos_dir,
    spec,
)

VIDEO, TRACK, INFO, FRAMES = "video.avi", "track.jsonl", "recording.json", "frames"
JPEG_QUALITY = 85
MAX_WIDTH_PX = 1280  # bigger frames (a 1080p camera) are kept at this width
FPS = 5
# What happens with the pictures besides the video, chosen before the flight.
NO_MOSAIC, QUICK_MOSAIC = "none", "quick"


def shrink(picture: np.ndarray) -> np.ndarray:
    if picture.shape[1] <= MAX_WIDTH_PX:
        return picture
    scale = MAX_WIDTH_PX / picture.shape[1]
    return cv2.resize(picture, (MAX_WIDTH_PX, round(picture.shape[0] * scale)))


class FlightRecording:
    """Frames and poses of one flight, written as they arrive."""

    def __init__(
        self,
        folder: Path,
        vehicle_id: str,
        mosaic: str = NO_MOSAIC,
        fps: int = FPS,
        clock=time.monotonic,
        lenses: tuple[Lens, ...] = (VIRTUAL_LENS,),
    ):
        self.folder, self.vehicle_id, self.mosaic, self.fps = folder, vehicle_id, mosaic, fps
        self.clock = clock
        folder.mkdir(parents=True, exist_ok=True)
        self.lenses = lenses
        # Photos spaced for the narrowest lens overlap enough for every other one.
        narrowest = min(lenses, key=lambda lens: lens.hfov_deg)
        self.photos = (
            PhotoLog(folder, vehicle_id, lens=narrowest) if mosaic == QUICK_MOSAIC else None
        )
        self.mosaics: list[dict] = []
        self.started = datetime.now(UTC)
        self.lock = threading.Lock()
        (folder / FRAMES).mkdir(exist_ok=True)
        self.track = open(folder / TRACK, "w", encoding="utf-8")  # noqa: SIM115 - open while recording
        self.frames = 0
        self.first_at: float | None = None
        self.last_at: float | None = None
        self.closed = False
        self._write_info()

    @classmethod
    def new(
        cls,
        vehicle_id: str,
        mosaic: str = NO_MOSAIC,
        root: Path | None = None,
        lenses: tuple[Lens, ...] = (VIRTUAL_LENS,),
    ) -> FlightRecording:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        folder = (root or photos_dir()) / f"{vehicle_id}-{stamp}"
        return cls(folder, vehicle_id, mosaic, lenses=lenses)

    def add(
        self, frame: np.ndarray, pose: CameraPose | None, photo: np.ndarray | None = None
    ) -> bool:
        """Keeps the frame, and offers ``photo`` (the same picture without labels) to the mosaic.
        Frames closer than 1/fps to the last one are skipped."""
        now = self.clock()
        with self.lock:
            if self.closed or (self.last_at is not None and now - self.last_at < 0.95 / self.fps):
                return False
            if self.first_at is None:
                self.first_at = now
            frame = shrink(frame)
            cv2.imwrite(
                str(self.folder / FRAMES / f"{self.frames:06d}.jpg"),
                frame,
                [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY],
            )
            line = {"frame": self.frames, "t": round(now - self.first_at, 3)}
            if pose is not None:
                line |= {k: round(v, 7) for k, v in asdict(pose).items()}
            self.track.write(json.dumps(line) + "\n")
            self.track.flush()
            self.frames += 1
            self.last_at = now
        if self.photos is not None and pose is not None and photo is not None:
            self.photos.offer(pose, shrink(photo))
        return True

    def close(self) -> Path:
        with self.lock:
            if self.closed:
                return self.folder
            self.closed = True
            self.track.close()
        self._write_info()
        write_video(self.folder, self.fps)
        return self.folder

    def _write_info(self):
        duration = 0.0 if self.first_at is None else round(self.last_at - self.first_at, 1)
        (self.folder / INFO).write_text(
            json.dumps(
                {
                    "vehicle_id": self.vehicle_id,
                    "started": self.started.isoformat(timespec="seconds"),
                    "frames": self.frames,
                    "duration_s": duration,
                    "fps": self.fps,
                    "mosaic": self.mosaic,
                    "photos": 0 if self.photos is None else len(self.photos.poses),
                    "mosaics": self.mosaics,
                },
                indent=2,
            )
            + "\n"
        )

    def build_mosaics(self) -> list[dict]:
        """One mosaic per lens from the photos kept; none without photos."""
        if self.photos is None or not self.photos.poses:
            return []
        width, height = self.photos.size
        for lens in self.lenses:
            name = "mosaic" if len(self.lenses) == 1 else f"mosaic-{lens.key}"
            build_mosaic(self.folder, spec(lens, width, height), name)
            self.mosaics.append({"file": f"{name}.png", "lens": lens.label})
        self._write_info()
        return self.mosaics


def frame_path(folder: Path, index: int) -> Path:
    return folder / FRAMES / f"{index:06d}.jpg"


def write_video(folder: Path, fps: int = FPS) -> Path | None:
    """Joins the frames into video.avi, to share or open in any player; None without frames."""
    files = sorted((folder / FRAMES).glob("*.jpg"))
    first = cv2.imread(str(files[0])) if files else None
    if first is None:
        return None
    height, width = first.shape[:2]
    out = folder / VIDEO
    writer = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"MJPG"), fps, (width, height))
    try:
        for file in files:
            image = cv2.imread(str(file))
            if image is None:
                break  # the last frame of a recording cut short may be incomplete
            if image.shape[:2] != (height, width):
                image = cv2.resize(image, (width, height))
            writer.write(image)
    finally:
        writer.release()
    return out


@dataclass(frozen=True)
class Recording:
    folder: Path
    vehicle_id: str
    started: str
    frames: int
    duration_s: float
    fps: int
    mosaic: str
    track: list[dict]

    @property
    def video(self) -> Path:
        return self.folder / VIDEO

    def frame(self, index: int) -> Path:
        return frame_path(self.folder, index)

    @property
    def mosaic_image(self) -> Path | None:
        images = self.mosaic_images
        return images[0][1] if images else None

    @property
    def mosaic_images(self) -> list[tuple[str, Path]]:
        """(lens, image) of each mosaic built from this flight."""
        info = json.loads((self.folder / INFO).read_text(encoding="utf-8"))
        found = [(m["lens"], self.folder / m["file"]) for m in info.get("mosaics", [])]
        if not found and (self.folder / "mosaic.png").exists():
            found = [("", self.folder / "mosaic.png")]
        return [(lens, path) for lens, path in found if path.exists()]

    def pose_at(self, frame: int) -> dict | None:
        """Where the drone was at that frame; the last known position when it did not say."""
        for line in reversed(self.track[: max(0, frame) + 1]):
            if "lat" in line:
                return line
        return None

    def path(self) -> list[tuple[float, float]]:
        return [(line["lat"], line["lon"]) for line in self.track if "lat" in line]


def read_recording(folder: Path) -> Recording:
    info = json.loads((folder / INFO).read_text(encoding="utf-8"))
    track = []
    if (folder / TRACK).exists():
        for raw in (folder / TRACK).read_text(encoding="utf-8").splitlines():
            try:
                track.append(json.loads(raw))
            except ValueError:
                break  # a recording cut short: keep what was written
    return Recording(
        folder,
        info["vehicle_id"],
        info["started"],
        len(track),
        float(info.get("duration_s") or (track[-1]["t"] if track else 0.0)),
        int(info.get("fps") or FPS),
        info.get("mosaic", NO_MOSAIC),
        track,
    )


def recordings(root: Path | None = None) -> list[Path]:
    """Recording folders, newest first."""
    base = root or photos_dir()
    if not base.is_dir():
        return []
    found = [p for p in base.iterdir() if (p / INFO).is_file() and (p / FRAMES).is_dir()]
    return sorted(found, key=lambda p: p.name.rsplit("-", 1)[-1], reverse=True)
