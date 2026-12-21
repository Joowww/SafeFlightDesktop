"""Where the fleet flies, and so how high it may go.

DroneLab: the EETAC net, 10 m (the take-off ceiling the command guard has always used).
Open field: any other place; the operator declares the ceiling, at most 120 m (EU open category).
The ceiling caps take-off, GUIDED points and uploaded missions. A real drone still needs its own
fence above the mission (drone_manager._upload_reason) and a validated ceiling can only lower it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from safeflight.i18n import t

DRONELAB = "dronelab"
FIELD = "field"
DRONELAB_CEILING_M = 10.0
OPEN_CATEGORY_MAX_M = 120.0


@dataclass(frozen=True)
class SiteProfile:
    kind: str = DRONELAB
    field_ceiling_m: float = OPEN_CATEGORY_MAX_M

    def validate(self):
        if self.kind not in (DRONELAB, FIELD):
            raise ValueError(t("Sitio desconocido"))
        if not math.isfinite(self.field_ceiling_m) or not (
            1 <= self.field_ceiling_m <= OPEN_CATEGORY_MAX_M
        ):
            raise ValueError(t("Techo del sitio 1–{m:g} m", m=OPEN_CATEGORY_MAX_M))
        return self

    @property
    def ceiling_m(self):
        return DRONELAB_CEILING_M if self.kind == DRONELAB else self.field_ceiling_m

    def label(self):
        if self.kind == DRONELAB:
            return t("DroneLab · techo {c:g} m", c=DRONELAB_CEILING_M)
        return t("Campo abierto · techo {c:g} m", c=self.field_ceiling_m)

    def to_dict(self):
        return {"kind": self.kind, "field_ceiling_m": self.field_ceiling_m}

    @classmethod
    def from_dict(cls, raw):
        if not raw:
            return cls()
        return cls(
            raw.get("kind", DRONELAB), float(raw.get("field_ceiling_m", OPEN_CATEGORY_MAX_M))
        ).validate()
