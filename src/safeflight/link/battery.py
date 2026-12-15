"""Charge estimated from the battery voltage.

ArduPilot's own percentage starts at 100 on every boot, whatever the real charge. The
voltage at rest says more, so it corrects that percentage. Approximate: it assumes a
LiPo and a typical discharge curve.
"""

from itertools import pairwise

from safeflight.link.flight_conditions import finite

FULL_CELL_V = 4.2
REST_CURRENT_A = 5.0  # above this the voltage sags and no longer tells the charge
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
