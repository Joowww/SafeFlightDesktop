"""Charge estimated from the battery voltage.

ArduPilot's own percentage starts at 100 on every boot, whatever the real charge. The
voltage at rest says more, so it corrects that percentage. Approximate: it assumes a
LiPo and a typical discharge curve.
"""

import math
from dataclasses import dataclass
from itertools import pairwise

from safeflight.link.flight_conditions import converted, finite

FULL_CELL_V = 4.2
REST_CURRENT_A = 5.0  # above this the voltage sags and no longer tells the charge
RESERVE_PERCENT = 20  # the time left ends here, not with the battery empty
SMOOTHING_S = 30  # the current is averaged over about this time
FIRST_READING_S = 10  # armed time before the first estimate
DISAGREEMENT = 15  # points between both percentages worth a warning
WARN_MARGIN_S = 60  # the warning comes this long before the drone has to turn back
RETURN_MARGIN_S = 20  # spare time the automatic return keeps before the landing step
LAND_LEFT_S = 60  # with this little left the drone lands where it is

NORMAL, WARNING, RETURN, LAND = "NORMAL", "WARNING", "RETURN", "LAND"
STAGES = (NORMAL, WARNING, RETURN, LAND)

# Volts per cell at rest -> percent.
CURVE = (
    (3.27, 0),
    (3.61, 5),
    (3.69, 10),
    (3.71, 15),
    (3.73, 20),
    (3.75, 25),
    (3.77, 30),
    (3.79, 35),
    (3.80, 40),
    (3.82, 45),
    (3.84, 50),
    (3.85, 55),
    (3.87, 60),
    (3.91, 65),
    (3.95, 70),
    (3.98, 75),
    (4.02, 80),
    (4.08, 85),
    (4.11, 90),
    (4.15, 95),
    (4.20, 100),
)


def cell_count(full_voltage):
    """Cells in series from MOT_BAT_VOLT_MAX; None when it is unset or not a LiPo value.
    Never guessed from the voltage: an empty 4S reads like a full 3S."""
    if not finite(full_voltage) or full_voltage <= 0:
        return None
    cells = round(full_voltage / FULL_CELL_V)
    return cells if cells and abs(full_voltage / cells - FULL_CELL_V) <= 0.1 else None


def rest_percent(voltage, cells):
    if not finite(voltage) or not cells:
        return None
    cell = voltage / cells
    if not 2.5 <= cell <= 4.4:  # no sensor, or another battery
        return None
    if cell <= CURVE[0][0]:
        return 0.0
    for (v0, p0), (v1, p1) in pairwise(CURVE):
        if cell <= v1:
            return p0 + (p1 - p0) * (cell - v0) / (v1 - v0)
    return 100.0


class ChargeEstimate:
    """Percentage from the voltage at rest; in flight it goes down with the autopilot's one."""

    def __init__(self):
        self.correction = None

    def update(self, voltage, current, level, armed, cells):
        if armed is False and (current is None or current < REST_CURRENT_A):
            percent = rest_percent(voltage, cells)
            self.correction = None if percent is None or level is None else percent - level
            return None if percent is None else round(percent)
        if self.correction is None or level is None:
            return None
        return round(min(100, max(0, level + self.correction)))


def seconds_left(percent, capacity_mah, current_a):
    """Flight time until the reserve at this consumption; None when something is unknown."""
    if not all(finite(v) for v in (percent, capacity_mah, current_a)):
        return None
    if capacity_mah <= 0 or current_a <= 0:
        return None
    usable_mah = max(0, percent - RESERVE_PERCENT) / 100 * capacity_mah
    return usable_mah * 3.6 / current_a


class TimeLeft:
    """Time left in flight, from the average current since the drone armed."""

    def __init__(self):
        self.since = self.last = self.current = None

    def update(self, now, armed, current, percent, capacity_mah):
        if armed is not True:
            self.__init__()
            return None
        if not finite(current) or current <= 0:
            return None
        if self.since is None or self.last is None or self.current is None:
            self.since, self.current = now, current
        else:
            self.current += (current - self.current) * -math.expm1(-(now - self.last) / SMOOTHING_S)
        self.last = now
        if now - self.since < FIRST_READING_S:
            return None
        return seconds_left(percent, capacity_mah, self.current)


def return_seconds(parameters, distance_m, alt_m, fly_alt_m=None, max_speed=None):
    """Time an RTL takes from here: up to the RTL height, home, and down at landing speed.
    With fly_alt_m it is a flight to a landing point at that height instead, at no more than
    max_speed. None when a distance or one of the autopilot's speeds is unknown."""
    try:
        rtl_alt = converted(parameters, "RTL_ALT_M", "RTL_ALT")
        cruise = converted(parameters, "RTL_SPEED_MS", "RTL_SPEED") or converted(
            parameters, "WP_SPD", "WPNAV_SPEED"
        )
        up = converted(parameters, "WP_SPD_UP", "WPNAV_SPEED_UP")
        down = converted(parameters, "LAND_SPD_MS", "LAND_SPEED")
    except ValueError:
        return None
    if fly_alt_m is not None:
        rtl_alt = fly_alt_m
    if cruise is not None and max_speed is not None:
        cruise = min(cruise, max_speed)
    values = (distance_m, alt_m, rtl_alt, cruise, up, down)
    if not all(finite(v) for v in values) or min(cruise, up, down) <= 0:
        return None
    top = max(alt_m, rtl_alt)
    return (top - alt_m) / up + distance_m / cruise + top / down


def return_point(needed):
    """Battery time at which the drone turns back: the way home, a margin, and the last
    minute of the landing step, so a return is never cut short by it."""
    return needed + RETURN_MARGIN_S + LAND_LEFT_S


class ReturnLadder:
    """Warning, automatic return and landing as the flight time runs out.

    Each step comes once per flight and never goes back, so a pilot who takes over
    is not overruled again by the same step."""

    def __init__(self):
        self.stage = NORMAL

    def update(self, armed, time_left, needed):
        """The new stage when it moves up, otherwise None."""
        if armed is not True:
            self.stage = NORMAL
            return None
        if not finite(time_left):
            return None
        if time_left <= LAND_LEFT_S:
            stage = LAND
        elif not finite(needed):
            # Without the way home only the warning is safe to give.
            stage = WARNING if time_left <= LAND_LEFT_S + WARN_MARGIN_S else NORMAL
        elif time_left <= return_point(needed):
            stage = RETURN
        elif time_left <= return_point(needed) + WARN_MARGIN_S:
            stage = WARNING
        else:
            stage = NORMAL
        if STAGES.index(stage) <= STAGES.index(self.stage):
            return None
        self.stage = stage
        return stage


HOME, POINT, HERE = "HOME", "POINT", "HERE"


@dataclass(frozen=True)
class ReturnChoice:
    kind: str  # HOME, POINT or HERE
    name: str | None = None
    point: tuple | None = None
    seconds: float | None = None


def fits(time_left, seconds):
    """The flight there and its landing end before the reserve, with RETURN_MARGIN_S to spare."""
    return finite(time_left) and finite(seconds) and seconds + RETURN_MARGIN_S <= time_left


def choose_return(time_left, home_s, points, home=True):
    """Where a return should go: home while the battery reaches it, else the quickest landing point
    it reaches, else land here. points: [(name, point, seconds)].

    Home also when the battery time or the way home is unknown: then nothing says home is out of
    reach, and the autopilot's own RTL is the best known flight. With home=False (the battery is
    nearly out) home is left out and an unknown battery time means landing here."""
    if home and (not finite(time_left) or not finite(home_s) or fits(time_left, home_s)):
        return ReturnChoice(HOME, seconds=home_s)
    reachable = [p for p in points if fits(time_left, p[2])]
    if reachable:
        name, point, seconds = min(reachable, key=lambda p: p[2])
        return ReturnChoice(POINT, name, point, seconds)
    return ReturnChoice(HERE)
