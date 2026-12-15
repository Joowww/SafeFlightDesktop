"""Map pictures kept on this computer, for flying without internet.

The operator saves an area beforehand. The pictures come from the PNOA orthophoto of the
Instituto Geográfico Nacional (CC BY 4.0, Spain only): the Esri pictures of the normal map
may not be stored. A small server on this computer hands them to the map, which draws them
under the normal one: they are seen wherever the normal map has nothing to show.
"""

from __future__ import annotations

import math
import os
import re
import tempfile
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests

from safeflight.config.app_paths import user_config_dir

ZOOMS = range(14, 20)  # 19 is about 0.2 m per pixel, the detail of the orthophoto
RADIUS_M = 300.0
MIN_TILES = 3  # each side, so that a zoomed-out map also fills the screen
MAX_TILES = 4000
SOURCE = (
    "https://www.ign.es/wmts/pnoa-ma?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0"
    "&LAYER=OI.OrthoimageCoverage&STYLE=default&FORMAT=image/jpeg"
    "&TILEMATRIXSET=GoogleMapsCompatible&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}"
)
Tile = tuple[int, int, int]


def tile_dir() -> Path:
    return user_config_dir() / "map_tiles"


def tiles_around(points: Iterable[tuple[float, float]], radius_m: float = RADIUS_M) -> set[Tile]:
    """Web Mercator tiles (z, x, y) covering radius_m around each (lat, lon)."""
    tiles = set()
    for lat, lon in points:
        for z in ZOOMS:
            n = 2**z
            x = int((lon + 180) / 360 * n)
            y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
            size_m = 40075016.7 * math.cos(math.radians(lat)) / n
            reach = max(MIN_TILES, math.ceil(radius_m / size_m))
            tiles |= {
                (z, i % n, j)
                for i in range(x - reach, x + reach + 1)
                for j in range(max(0, y - reach), min(n, y + reach + 1))
            }
    return tiles


def _download(tile: Tile) -> bytes:
    z, x, y = tile
    response = requests.get(SOURCE.format(z=z, x=x, y=y), timeout=15)
    response.raise_for_status()
    if not response.headers.get("content-type", "").startswith("image/"):
        raise ValueError("not a picture")
    return response.content


def save_area(
    points: Iterable[tuple[float, float]], download: Callable[[Tile], bytes] = _download
) -> tuple[int, int]:
    """Stores the missing tiles around the points. Returns (stored, failed); a repeated
    call only asks for the ones that are missing."""
    tiles = tiles_around(points)
    if len(tiles) > MAX_TILES:
        raise ValueError(f"{len(tiles)} > {MAX_TILES}")
    root = tile_dir()

    def store(tile: Tile) -> bool:
        path = root.joinpath(*map(str, tile)).with_suffix(".jpg")
        if path.exists():
            return True
        try:
            content = download(tile)
        except requests.RequestException, ValueError:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=path.parent)
        with os.fdopen(handle, "wb") as file:
            file.write(content)
        os.replace(temporary, path)
        return True

    with ThreadPoolExecutor(max_workers=4) as pool:
        stored = sum(pool.map(store, sorted(tiles)))
    return stored, len(tiles) - stored


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        match = re.fullmatch(r"/(\d{1,2})/(\d{1,8})/(\d{1,8})", self.path)
        path = tile_dir().joinpath(*match.groups()).with_suffix(".jpg") if match else None
        try:
            content = path.read_bytes() if path else b""
        except OSError:
            content = b""
        self.send_response(200 if content else 404)
        self.send_header("Access-Control-Allow-Origin", "*")  # the browser view is another origin
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, format, *args):
        pass


_server: ThreadingHTTPServer | None = None
_lock = threading.Lock()


def url_template() -> str:
    """Address of the stored tiles; the server starts on first use, for this computer only."""
    global _server
    with _lock:
        if _server is None:
            _server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            threading.Thread(target=_server.serve_forever, daemon=True, name="offline-map").start()
        return f"http://127.0.0.1:{_server.server_address[1]}/{{z}}/{{x}}/{{y}}"
