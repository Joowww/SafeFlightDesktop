"""Checks a route against the fence stored in the autopilot, before uploading it."""

from __future__ import annotations

import math
from itertools import pairwise

from safeflight.i18n import t

INCLUSION_POLYGON, EXCLUSION_POLYGON, INCLUSION_CIRCLE, EXCLUSION_CIRCLE = 5001, 5002, 5003, 5004
RETURN_POINT = 5000
STEP_M = 0.5
METRES_PER_DEGREE = 111319.5


def zones(items) -> list[tuple[bool, list, float]]:
    """(inclusion, points, radius) from the stored MISSION_FIELDS items; radius 0 = polygon."""
    found, index = [], 0
    while index < len(items):
        command, value = items[index][2], items[index][5]
        if command in (INCLUSION_POLYGON, EXCLUSION_POLYGON):
            count = int(value)
            block = items[index : index + count]
            if count < 3 or len(block) != count or any(i[2] != command for i in block):
                raise ValueError(t("La valla del dron no se entiende"))
            points = [(i[9] / 1e7, i[10] / 1e7) for i in block]
            found.append((command == INCLUSION_POLYGON, points, 0.0))
            index += count
            continue
        if command in (INCLUSION_CIRCLE, EXCLUSION_CIRCLE):
            centre = (items[index][9] / 1e7, items[index][10] / 1e7)
            found.append((command == INCLUSION_CIRCLE, [centre], float(value)))
        elif command != RETURN_POINT:
            raise ValueError(t("La valla del dron no se entiende"))
        index += 1
    return found


def _metres(point, origin):
    return (
        (point[1] - origin[1]) * METRES_PER_DEGREE * math.cos(math.radians(origin[0])),
        (point[0] - origin[0]) * METRES_PER_DEGREE,
    )


def _inside_by(point, points, radius):
    """Metres to the edge: positive inside, negative outside."""
    corners = [_metres(p, point) for p in points]  # the point is the origin
    if radius:
        return radius - math.hypot(*corners[0])
    inside, nearest = False, math.inf
    for (x1, y1), (x2, y2) in pairwise([*corners, corners[0]]):
        if (y1 > 0) != (y2 > 0) and x1 + (x2 - x1) * -y1 / (y2 - y1) > 0:
            inside = not inside
        length = (x2 - x1) ** 2 + (y2 - y1) ** 2
        k = max(0.0, min(1.0, -(x1 * (x2 - x1) + y1 * (y2 - y1)) / length)) if length else 0.0
        nearest = min(nearest, math.hypot(x1 + k * (x2 - x1), y1 + k * (y2 - y1)))
    return nearest if inside else -nearest


def clearance(route, stored) -> float:
    """Smallest distance in metres from the whole route to the limits; negative = outside."""
    limits = zones(stored)
    if not any(inclusion for inclusion, _, _ in limits):
        raise ValueError(t("El dron no tiene guardada una valla de inclusión"))
    samples = list(route[:1])
    for start, end in pairwise(route):
        steps = max(1, math.ceil(math.hypot(*_metres(end, start)) / STEP_M))
        samples += [
            tuple(a + (b - a) * n / steps for a, b in zip(start, end, strict=True))
            for n in range(1, steps + 1)
        ]
    return min(
        _inside_by(point, points, radius) * (1 if inclusion else -1)
        for point in samples
        for inclusion, points, radius in limits
    )
