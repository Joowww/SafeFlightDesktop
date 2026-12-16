"""Starts and stops the simulated drones of docker/sitl from the screen. SIMULATION ONLY.

Drone N is container safeflight-sitl-N, SYSID N, on tcp:127.0.0.1:(15759+N), the same ones
as scripts/sitl/docker_sitl.py. Each start is a clean one: no mission, no changed parameter.
"""

import math
import os
import subprocess
from pathlib import Path

from safeflight.config.map_view import distance_m
from safeflight.fleet.fleet import VehicleConfig
from safeflight.i18n import t
from safeflight.link.isolated_connection import Endpoint

DOCKER = Path(__file__).resolve().parents[3] / "docker"
FIRST_PORT = 15760
DEFAULT_HOME = (41.2756, 1.9866, 5.0)  # EETAC: the virtual camera only has maps of Catalonia
SPACING_M = 10


def fleet_configs(count):
    """Simulated drones 1..count, each one with its virtual camera."""
    return [
        VehicleConfig(
            f"drone_{i:02d}",
            t("Dron {i}", i=i),
            i,
            Endpoint(port=FIRST_PORT + i - 1),
            f"nadir:drone_{i:02d}",
        )
        for i in range(1, count + 1)
    ]


def east(lon, lat, metres):
    return lon + metres / (111_320 * math.cos(math.radians(lat)))


def spread_homes(homes):
    """One take-off place per drone: its plan's home or, without plan or on top of another
    drone, the first free place further east."""
    placed = []
    for home in homes:
        lat, lon, alt = home or DEFAULT_HOME
        while any(distance_m((lat, lon), (a, b)) < SPACING_M / 2 for a, b, _ in placed):
            lon = east(lon, lat, SPACING_M)
        placed.append((lat, lon, alt))
    return placed


def environment(number, home):
    lat, lon, alt = home
    # docker/sitl/launch.sh moves vehicle N (N-1) x 10 m east of HOME_LOC: taken off here.
    lon = east(lon, lat, -SPACING_M * (number - 1))
    return {
        "SITL_INSTANCE": str(number),
        "SITL_FLEET_PORT": str(FIRST_PORT + number - 1),
        "SITL_TCP_PORT": str(5752 + 10 * number),
        "HOME_LOC": f"{lat:.7f},{lon:.7f},{alt:g},0",
    }


def compose(folder, *args, env=None):
    file = DOCKER / folder / "compose.yaml"
    if not file.exists():
        raise RuntimeError(t("Esta copia de SafeFlight no incluye el simulador (docker/sitl)"))
    try:
        done = subprocess.run(
            ["docker", "compose", "-f", str(file), *args],
            env=os.environ | (env or {}),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except FileNotFoundError:
        raise RuntimeError(t("Falta Docker: es quien ejecuta los drones simulados")) from None
    if done.returncode:
        lines = done.stderr.strip().splitlines() or [t("sin detalle")]
        raise RuntimeError(t("Docker no arranca el simulador: ") + lines[-1])


def start(homes):
    """Starts drone 1, 2… at each (lat, lon, alt), and the RTSP server of their cameras."""
    for number, home in enumerate(homes, 1):
        compose("sitl", "up", "-d", "--force-recreate", env=environment(number, home))
    compose("virtual-camera", "up", "-d")


def stop(count):
    for number in range(1, count + 1):
        compose("sitl", "down", env=environment(number, DEFAULT_HOME))
    compose("virtual-camera", "stop")
