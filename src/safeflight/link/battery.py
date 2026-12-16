"""Charge estimated from the battery voltage.

ArduPilot's own percentage starts at 100 on every boot, whatever the real charge. The
voltage at rest says more, so it corrects that percentage. Approximate: it assumes a
LiPo and a typical discharge curve.
"""

import math
from itertools import pairwise

from safeflight.link.flight_conditions import finite

FULL_CELL_V = 4.2
REST_CURRENT_A = 5.0  # above this the voltage sags and no longer tells the charge
RESERVE_PERCENT = 20  # the time left ends here, not with the battery empty
SMOOTHING_S = 30  # the current is averaged over about this time
FIRST_READING_S = 10  # armed time before the first estimate
DISAGREEMENT = 15  # points between both percentages worth a warning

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
