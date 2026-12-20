"""Do the plans of two drones that fly at once come too close to each other?

Only the drawing of the routes is compared, not when each drone passes: a warning means
they could meet there, not that they will. Wind, drift and the drones themselves are not
considered, and it is not collision avoidance.
"""

import itertools
import math
from dataclasses import dataclass

from safeflight.mission import mission_plan as mp

HORIZONTAL_M = 5.0
VERTICAL_M = 3.0
STEP_M = 1.0
RTL_ALT_M = 15.0  # ArduCopter's own value, when the drone's is not known
EARTH_M = 111_320


@dataclass(frozen=True)
class Conflict:
    first: str
    second: str
    distance_m: float
    lat: float
    lon: float


def route(plan, start, rtl_alt_m):
    """Points (lat, lon, lowest, highest) every STEP_M: climb, waypoints, way back and landing.

    The way back may climb anywhere up to the RTL altitude, so it takes the whole range."""
    here, alt = start, 0.0
    points = []

    def go(to, level, highest=None):
        """Straight to a point, from the present height to `level` or somewhere up to `highest`."""
        nonlocal here
        north = (to[0] - here[0]) * EARTH_M
        east = (to[1] - here[1]) * EARTH_M * math.cos(math.radians(to[0]))
        steps = max(1, math.ceil(math.hypot(north, east) / STEP_M))
        for part in (i / steps for i in range(steps + 1)):
            lat = here[0] + (to[0] - here[0]) * part
            lon = here[1] + (to[1] - here[1]) * part
            height = alt + (level - alt) * part
            points.append((lat, lon, height, height if highest is None else highest))
        here = to

    for item in plan.items:
        target = item.relative_alt if item.relative_alt is not None else alt
        if item.command == mp.NAV_TAKEOFF:
            points.append((*here, 0.0, target))
            alt = target
        elif item.command == mp.NAV_RETURN_TO_LAUNCH:
            top = max(alt, rtl_alt_m)
            go(start, alt, top)
            points.append((*start, 0.0, top))
            break
        elif item.command == mp.NAV_LAND:
            go(item.position or here, alt)
            points.append((*here, 0.0, alt))
            break
        elif item.position is not None:
            go(item.position, target)
            alt = target
    return points


def path_route(start, points):
    """A route drawn on the map, flown in GUIDED: take-off where the drone is to the first
    point's height, then each point at its own height. It ends hovering at the last one."""
    if not points:
        return []
    here, alt = start, points[0][2]
    found = [(*start, 0.0, alt)]
    for lat, lon, height in points:
        north = (lat - here[0]) * EARTH_M
        east = (lon - here[1]) * EARTH_M * math.cos(math.radians(lat))
        steps = max(1, math.ceil(math.hypot(north, east) / STEP_M))
        for part in (i / steps for i in range(steps + 1)):
            level = alt + (height - alt) * part
            found.append(
                (here[0] + (lat - here[0]) * part, here[1] + (lon - here[1]) * part, level, level)
            )
        here, alt = (lat, lon), height
    return found


def closest(first, second):
    """Nearest horizontal pass (metres, point) where the heights are also too close."""
    best = None
    scale = EARTH_M * math.cos(math.radians(first[0][0]))
    for lat, lon, low, high in first:
        for lat2, lon2, low2, high2 in second:
            if max(low2 - high, low - high2) >= VERTICAL_M:
                continue
            distance = math.hypot((lat2 - lat) * EARTH_M, (lon2 - lon) * scale)
            if distance < HORIZONTAL_M and (best is None or distance < best[0]):
                best = distance, lat, lon
    return best


def conflicts(routes):
    """One Conflict for each pair of drones whose routes come too close."""
    found = []
    for (a, first), (b, second) in itertools.combinations(routes.items(), 2):
        near = closest(first, second) if first and second else None
        if near:
            found.append(Conflict(a, b, *near))
    return found
