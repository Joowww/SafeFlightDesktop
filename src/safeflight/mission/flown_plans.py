"""Plans flown whole in the simulator: the only ones a real drone may receive.

The record is a local file without signature. It prevents uploading by mistake a plan that
was never flown or was edited afterwards; it is no protection against someone who writes it.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from safeflight.config.app_paths import user_config_dir
from safeflight.mission import mission_plan as mp

SCHEMA = "safeflight.flown-plan/1"
AUTO_MODE = 3  # ArduCopter custom_mode
LANDED_ALT_M = 1.0
AIRBORNE_ALT_M = 1.0


def digest(items) -> str:
    """Identifies exactly what is sent to the autopilot, not just the file it came from."""
    return hashlib.sha256(json.dumps([list(i) for i in items]).encode()).hexdigest()


def _path(items):
    return user_config_dir() / "flown_plans" / f"{digest(items)}.json"


def backup(stored) -> None:
    """Keeps the mission a real drone already had, before another one replaces it."""
    folder = user_config_dir() / "replaced_missions"
    folder.mkdir(parents=True, exist_ok=True)
    name = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ.json")
    (folder / name).write_text(json.dumps([list(i) for i in stored]), encoding="utf-8")


def save(items, plan_sha256, max_altitude_m):
    path = _path(items)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = dict(
        schema=SCHEMA,
        plan_sha256=plan_sha256,
        items_sha256=digest(items),
        flown_at=datetime.now(UTC).isoformat(timespec="seconds"),
        max_altitude_m=round(max_altitude_m, 2),
    )
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(record, indent=2), encoding="utf-8")
    temp.replace(path)


def find(items, plan_sha256=None):
    """Record of these items (and of this file, when given), or None."""
    try:
        record = json.loads(_path(items).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        return None
    if record.get("items_sha256") != digest(items):
        return None
    if plan_sha256 is not None and record.get("plan_sha256") != plan_sha256:
        return None
    return record


class FlightWatch:
    """Follows one AUTO flight. Complete only if it never left AUTO, reached every waypoint
    and disarmed on the ground."""

    def __init__(self, items, plan_sha256):
        self.items, self.plan_sha256 = items, plan_sha256
        self.missing = {i[0] for i in items[1:] if i[2] in (mp.NAV_WAYPOINT, mp.NAV_LOITER_TIME)}
        self.altitude = None
        self.max_altitude = 0.0

    def on_reached(self, seq):
        self.missing.discard(seq)

    def on_altitude(self, metres):
        self.altitude = metres
        self.max_altitude = max(self.max_altitude, metres)

    def on_heartbeat(self, armed, custom_mode):
        """True: flown whole. False: not valid. None: still flying."""
        if custom_mode != AUTO_MODE:
            return False
        if armed:
            return None
        return (
            not self.missing
            and self.max_altitude >= AIRBORNE_ALT_M
            and self.altitude is not None
            and self.altitude < LANDED_ALT_M
        )
