"""Keep simulated drones apart while they fly: one waits in place until the other has gone by.

Each drone's present position and velocity are carried forward in a straight line for a few
seconds. When two would come within HORIZONTAL_M and VERTICAL_M of each other, one of them is
told to hold where it is:

- a drone that is coming back or landing (RTL, LAND or on its way to a landing point) never
  waits; the other one does;
- between two drones on their tasks, the one later in the fleet list waits, unless standing
  still it would still be in the other's way; then the other one waits;
- when neither standing still clears the way (they come head on), both stop and the operator
  is told to move one of them;
- a drone in a mode SafeFlight does not steer (for example LOITER) is never stopped: only a
  warning is given.

The drone that waits carries on once the other is RESUME_M away, nothing is predicted to come
close, and the other is moving away (or is CLEAR_M away and not coming towards it). While the
other hovers nearby the waiting drone keeps waiting, so it does not stop and start again and
again: the operator decides.

This is a straight-line forecast from the telemetry, not collision avoidance: wind, turns and
the link delay are not modelled.
"""

import itertools
import math
from dataclasses import dataclass

from safeflight.mission.separation import HORIZONTAL_M, VERTICAL_M

LOOKAHEAD_S = 6.0  # how far ahead the straight-line forecast looks
STEP_S = 0.5
RESUME_M = 10.0  # the waiting drone carries on beyond this, when the other is moving away
CLEAR_M = 30.0  # ...or beyond this, unless the other is still coming towards it
CLOSING_MPS = 0.5  # the other "comes towards it" above this speed along the line between them
AIRBORNE_M = 1.0  # below this the drone is taking off or landing at its own home
EARTH_M = 6371000.0

RETURNING_MODES = ("RTL", "LAND", "SMART_RTL")
STEERED_MODES = ("AUTO", "GUIDED")

HOLD, RESUME, WARN, BLOCKED = "HOLD", "RESUME", "WARN", "BLOCKED"


@dataclass(frozen=True)
class Track:
    key: str
    lat: float
    lon: float
    alt: float
    north: float  # m/s
    east: float  # m/s
    climb: float  # m/s, up
    mode: str | None
    returning: bool = False  # also on its way to a landing point

    @property
    def coming_back(self):
        return self.returning or self.mode in RETURNING_MODES


@dataclass(frozen=True)
class Action:
    kind: str  # HOLD, RESUME, WARN (nothing SafeFlight can stop) or BLOCKED (both stopped)
    key: str
    other: str
    distance_m: float


def _offset(a, b):
    """(north, east, up) metres from a to b."""
    north = math.radians(b.lat - a.lat) * EARTH_M
    east = math.radians(b.lon - a.lon) * EARTH_M * math.cos(math.radians(a.lat))
    return north, east, b.alt - a.alt


def distance_m(a, b):
    north, east, _ = _offset(a, b)
    return math.hypot(north, east)


def meets(a, b, lookahead=LOOKAHEAD_S):
    """The first moment (s) within the lookahead when both are too close, or None."""
    north, east, up = _offset(a, b)
    vn, ve, vu = b.north - a.north, b.east - a.east, b.climb - a.climb
    steps = int(lookahead / STEP_S)
    for i in range(steps + 1):
        s = i * STEP_S
        if (
            math.hypot(north + vn * s, east + ve * s) < HORIZONTAL_M
            and abs(up + vu * s) < VERTICAL_M
        ):
            return s
    return None


def moving_away(waiting, other):
    """The distance between them is growing."""
    north, east, _ = _offset(waiting, other)
    vn, ve = other.north - waiting.north, other.east - waiting.east
    return north * vn + east * ve > 0


def closing(waiting, other):
    """The other comes towards the waiting drone faster than CLOSING_MPS."""
    north, east, _ = _offset(waiting, other)
    far = math.hypot(north, east)
    vn, ve = other.north - waiting.north, other.east - waiting.east
    return far > 0 and -(north * vn + east * ve) / far > CLOSING_MPS


def still(track):
    """The same drone, stopped where it is."""
    return Track(
        track.key, track.lat, track.lon, track.alt, 0.0, 0.0, 0.0, track.mode, track.returning
    )


def _can_wait(track):
    return not track.coming_back and track.mode in STEERED_MODES


class LiveSeparation:
    """Which drones wait, and for whom. update() is called with every refresh."""

    def __init__(self):
        self.waiting: dict[str, str] = {}  # waiting drone -> the one it lets by
        self.warned: set[frozenset] = set()

    def update(self, tracks, order):
        """tracks: the drones in the air; order: every drone key in fleet order."""
        # A drone told to wait is taken as stopped, even while it is still braking.
        by_key = {
            t.key: still(t) if t.key in self.waiting else t for t in tracks if t.alt >= AIRBORNE_M
        }
        actions = []
        for key, other in list(self.waiting.items()):
            me, them = by_key.get(key), by_key.get(other)
            if me is None or me.coming_back:
                del self.waiting[key]  # landed, or the operator brought it back
            elif them is None or self._clear(me, them, by_key):
                del self.waiting[key]
                far = 0.0 if them is None else distance_m(me, them)
                actions.append(Action(RESUME, key, other, far))
        warned = set()
        ordered = sorted(by_key.values(), key=lambda t: order.index(t.key))
        for a, b in itertools.combinations(ordered, 2):
            if meets(a, b) is None:
                continue
            pair = frozenset((a.key, b.key))
            warned.add(pair)
            moving = [t for t in (a, b) if t.key not in self.waiting]
            if not moving:
                continue
            # The later drone first; one already stopped cannot make way any more.
            can = [t for t in reversed(moving) if _can_wait(t)]
            if not can:
                if pair not in self.warned:
                    actions.append(Action(WARN, a.key, b.key, distance_m(a, b)))
                continue
            clears = [t for t in can if meets(still(t), b if t is a else a) is None]
            for drone in clears[:1] or can:
                other = b if drone is a else a
                self.waiting[drone.key] = other.key
                by_key[drone.key] = still(drone)
                actions.append(Action(HOLD, drone.key, other.key, distance_m(a, b)))
            if self.waiting.get(a.key) == b.key and self.waiting.get(b.key) == a.key:
                actions.append(Action(BLOCKED, a.key, b.key, distance_m(a, b)))
            elif not clears:
                actions.append(Action(WARN, a.key, b.key, distance_m(a, b)))
        self.warned = warned
        return actions

    @staticmethod
    def _clear(me, them, by_key):
        """Nothing is predicted to come close and the other has gone by."""
        if any(meets(me, t) is not None for t in by_key.values() if t.key != me.key):
            return False
        far = distance_m(me, them)
        if far >= CLEAR_M and not closing(me, them):
            return True
        return far >= RESUME_M and moving_away(me, them)
