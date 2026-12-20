"""Live virtual camera of a SITL drone (``nadir:<vehicle>`` video sources).

Every frame is what a gimbal-stabilised nadir camera would see from the drone's
current pose, drawn by the nadircam flat renderer on an orthophoto fetched once
over WMS and reused while the footprint stays inside it. Frames go two ways:
to the screen as pictures (web mode, where browsers cannot play RTSP) and, through
ffmpeg, to an RTSP server, so the desktop app plays them exactly like a real
drone's camera. The picture is synthetic and is always labelled as such.
"""

import contextlib
import math
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from nadircam.config.sources import DEFAULT_ORTHOPHOTO_SOURCE, OrthophotoSource
from nadircam.rendering.nadir import (
    CameraSpec,
    camera_to_world_rotation,
    intersect_ray_with_ground,
    latlon_to_webmercator,
    pixel_to_camera_ray,
    world_xy_to_image_px,
)
from nadircam.rendering.wms import fetch_wms_image
from safeflight.fleet.fleet_video import FleetVideo
from safeflight.i18n import t

# RTSP server of docker/virtual-camera/compose.yaml.
RTSP_BASE = "rtsp://127.0.0.1:18555"
CONTAINER = "safeflight-virtual-camera"
RETRY_S = 2.0
CAMERA = CameraSpec(width_px=640, height_px=360, hfov_deg=70.0)
FPS = 5
# Below this the drone is on the ground: the picture is drawn from here so it stays usable.
MIN_ALT_M = 5.0


def rtsp_url(vehicle_id: str) -> str:
    return f"{RTSP_BASE}/{vehicle_id}"


@dataclass(frozen=True)
class CameraPose:
    lat: float
    lon: float
    alt_m: float
    yaw_deg: float


def footprint(pose: CameraPose, cam: CameraSpec = CAMERA) -> np.ndarray:
    """Ground corners (EPSG:3857) seen by the camera, in image corner order.

    Web Mercator stretches distances by 1/cos(lat), so the height is scaled the same
    way; otherwise the footprint would be about 25 % too small in Catalonia."""
    x, y = latlon_to_webmercator(pose.lat, pose.lon)
    height = max(pose.alt_m, MIN_ALT_M) / math.cos(math.radians(pose.lat))
    position = np.array([x, y, height], dtype=np.float64)
    rotation = camera_to_world_rotation(0.0, 0.0, pose.yaw_deg)
    w, h = cam.width_px - 1, cam.height_px - 1
    corners = [(0, 0), (w, 0), (w, h), (0, h)]
    return np.array(
        [
            intersect_ray_with_ground(position, rotation @ pixel_to_camera_ray(u, v, cam))[:2]
            for u, v in corners
        ]
    )


class OrthoCache:
    """One orthophoto around the drone, fetched again only when the camera leaves it."""

    def __init__(
        self,
        source: OrthophotoSource = DEFAULT_ORTHOPHOTO_SOURCE,
        fetch: Callable[..., Image.Image] = fetch_wms_image,
        span_m: float = 400.0,
        size_px: int = 2048,
    ):
        self.source, self.fetch, self.span_m, self.size_px = source, fetch, span_m, size_px
        self.image: np.ndarray | None = None
        self.bbox: tuple[float, float, float, float] | None = None
        self.fetches = 0

    def covers(self, points: np.ndarray) -> bool:
        if self.bbox is None:
            return False
        minx, miny, maxx, maxy = self.bbox
        return bool(
            (points[:, 0] >= minx).all()
            and (points[:, 0] <= maxx).all()
            and (points[:, 1] >= miny).all()
            and (points[:, 1] <= maxy).all()
        )

    def ensure(self, points: np.ndarray, lat: float) -> None:
        if self.covers(points):
            return
        cx, cy = points.mean(axis=0)
        extent = float(np.ptp(points, axis=0).max())
        half = max(self.span_m / 2 / math.cos(math.radians(lat)), extent)
        bbox = (cx - half, cy - half, cx + half, cy + half)
        picture = self.fetch(
            wms_url=self.source.wms_url,
            layer=self.source.layer,
            bbox_3857=bbox,
            width_px=self.size_px,
            height_px=self.size_px,
            image_format=self.source.image_format,
            version=self.source.wms_version,
            timeout_s=20.0,
        )
        self.image = cv2.cvtColor(np.array(picture.convert("RGB")), cv2.COLOR_RGB2BGR)
        self.bbox = bbox
        self.fetches += 1


def render(pose: CameraPose, cache: OrthoCache, cam: CameraSpec = CAMERA) -> np.ndarray:
    """The camera picture (BGR) for one pose."""
    points = footprint(pose, cam)
    cache.ensure(points, pose.lat)
    assert cache.image is not None and cache.bbox is not None
    height, width = cache.image.shape[:2]
    source = world_xy_to_image_px(points, cache.bbox, width, height)
    w, h = cam.width_px - 1, cam.height_px - 1
    target = np.array([(0, 0), (w, 0), (w, h), (0, h)], dtype=np.float32)
    matrix = cv2.getPerspectiveTransform(source, target)
    return cv2.warpPerspective(
        cache.image,
        matrix,
        (cam.width_px, cam.height_px),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )


def font(size: int = 16):
    for name in ("DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf"):
        with contextlib.suppress(OSError):
            return ImageFont.truetype(name, size)
    return ImageFont.load_default(size)


FONT = font()


def label(frame: np.ndarray, lines: list[str]) -> np.ndarray:
    """Writes the lines on the picture (Pillow: OpenCV fonts have no accents)."""
    picture = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    draw = ImageDraw.Draw(picture)
    # On the right and above the screen's own chips: the fleet view has its data on the left.
    top = picture.height - 95 - 22 * len(lines)
    for i, text in enumerate(lines):
        draw.text(
            (picture.width - 24, top + 22 * i),
            text,
            fill="white",
            font=FONT,
            anchor="ra",
            stroke_width=2,
            stroke_fill="black",
        )
    return cv2.cvtColor(np.array(picture), cv2.COLOR_RGB2BGR)


def ffmpeg_command(url: str, cam: CameraSpec = CAMERA, fps: int = FPS) -> list[str]:
    """ffmpeg of this computer or, if it has none, the one in the RTSP server's container."""
    if executable := shutil.which("ffmpeg"):
        program = [executable]
    elif docker := shutil.which("docker"):
        program = [docker, "exec", "-i", CONTAINER, "ffmpeg"]
        url = url.replace(RTSP_BASE, "rtsp://127.0.0.1:8554")
    else:
        raise RuntimeError(t("Falta ffmpeg para emitir la cámara virtual por RTSP"))
    return [
        *program,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{cam.width_px}x{cam.height_px}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-tune",
        "zerolatency",
        "-profile:v",
        "baseline",
        "-g",
        str(fps * 2),
        "-pix_fmt",
        "yuv420p",
        "-f",
        "rtsp",
        "-rtsp_transport",
        "tcp",
        url,
    ]


class LiveCamera(FleetVideo):
    """A FleetVideo whose frames come from the renderer and are also sent over RTSP."""

    def __init__(
        self,
        vehicle_id: str,
        pose: Callable[[], CameraPose | None],
        *,
        cache: OrthoCache | None = None,
        publish_rtsp: bool = True,
        fps: int = FPS,
    ):
        super().__init__(vehicle_id, "nadir:" + vehicle_id)
        self.pose, self.fps = pose, fps
        self.cache = cache or OrthoCache()
        self.url = rtsp_url(vehicle_id)
        self.publish_rtsp = publish_rtsp
        self.process: subprocess.Popen | None = None
        self.next_start = 0.0
        # Set while the flight is recorded (camera/flight_recording.py FlightRecording).
        self.recording: Any = None
        self.error = ""
        self.status = t("CÁMARA VIRTUAL")

    def _frame(self) -> np.ndarray:
        pose = self.pose()
        if pose is None:
            frame = np.full((CAMERA.height_px, CAMERA.width_px, 3), 40, np.uint8)
            return label(frame, [self.vehicle_id + t(" · SIN POSICIÓN"), t("CÁMARA VIRTUAL")])
        clean = None
        try:
            frame = clean = render(pose, self.cache)
            self.error = ""
        except Exception as exc:
            self.error = str(exc)
            frame = np.full((CAMERA.height_px, CAMERA.width_px, 3), 40, np.uint8)
        # Below MIN_ALT_M the picture is drawn as seen from MIN_ALT_M.
        ground = t(" · vista a {m:g} m", m=MIN_ALT_M) if pose.alt_m < MIN_ALT_M else ""
        lines = [
            f"{self.vehicle_id} · {pose.alt_m:.1f} m · {pose.yaw_deg:03.0f}°{ground}",
            t("CÁMARA VIRTUAL · ortofoto ICGC"),
        ]
        if self.error:
            lines.append(t("SIN MAPA: ") + self.error[:60])
        shown = label(frame, lines)
        recording = self.recording
        if recording is not None:
            # The video keeps the labels that say it is synthetic; the mosaic gets the clean picture.
            recording.add(shown, pose, clean)
        return shown

    def _send(self, frame: np.ndarray) -> None:
        if not self.publish_rtsp:
            return
        if self.process is None or self.process.poll() is not None:
            if time.monotonic() < self.next_start:
                return
            self.next_start = time.monotonic() + RETRY_S
            self.process = subprocess.Popen(
                ffmpeg_command(self.url, fps=self.fps),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        assert self.process.stdin is not None
        try:
            self.process.stdin.write(frame.tobytes())
            self.process.stdin.flush()
        except BrokenPipeError, OSError:
            self.process.kill()
            self.process = None
            self.error = t("el servidor RTSP no acepta el vídeo")

    def _run(self):
        period = 1 / self.fps
        while not self.stop_event.is_set():
            started = time.monotonic()
            frame = self._frame()
            try:
                self._send(frame)
            except Exception as exc:
                self.error = str(exc)
            if not self.paused.is_set():
                self._publish(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
            with self.lock:
                self.status = t("CÁMARA VIRTUAL")
            self.stop_event.wait(max(0.0, period - (time.monotonic() - started)))
        if self.process is not None:
            with contextlib.suppress(Exception):
                if self.process.stdin:
                    self.process.stdin.close()
                self.process.wait(timeout=3)
            if self.process.poll() is None:
                self.process.kill()


def session_pose(read: Callable[[], dict]) -> Callable[[], CameraPose | None]:
    """Pose reader over the screen's telemetry dictionary of one vehicle."""

    def pose() -> CameraPose | None:
        data = read()
        if not data.get("fresh") or data.get("position") is None or data.get("alt") is None:
            return None
        lat, lon = data["position"]
        return CameraPose(lat, lon, float(data["alt"]), float(data.get("heading") or 0.0))

    return pose
