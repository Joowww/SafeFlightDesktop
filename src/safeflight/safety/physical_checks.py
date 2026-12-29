"""What the application can verify by itself on a real drone before a control session.

It replaces boxes the operator ticked without any check behind. What no message tells
(the pilot holding the RC, a clear area, propellers and battery) stays with the operator.
An unknown value is a failed check.
"""

from dataclasses import dataclass

from safeflight.i18n import t
from safeflight.link.battery import cell_count
from safeflight.safety.command_guard import HEARTBEAT_MAX_AGE_S, MIN_GPS_FIX, Snapshot

PARAMETERS = (
    "FS_THR_ENABLE",
    "BATT_FS_LOW_ACT",
    "BATT_LOW_VOLT",
    "BATT_LOW_MAH",
    "BATT_FS_CRT_ACT",
    "BATT_CRT_VOLT",
    "BATT_CRT_MAH",
)
MIN_FAILSAFE_CELL_V = 3.5  # below this a LiPo has almost nothing left to come down with


@dataclass(frozen=True)
class Check:
    label: str
    ok: bool
    detail: str = ""


def _battery_failsafe(values):
    """Whether it is well set, and the detail to show. An action without a threshold never
    triggers, so both are needed; and one meant for fewer cells triggers too late."""
    set_levels, wrong = [], ""
    cells = cell_count(values.get("MOT_BAT_VOLT_MAX"))
    for level in ("LOW", "CRT"):
        volts, mah = values.get(f"BATT_{level}_VOLT"), values.get(f"BATT_{level}_MAH")
        if values.get(f"BATT_FS_{level}_ACT") and (volts or mah):
            set_levels.append(f"{volts:g} V" if volts else f"{mah:g} mAh")
            if volts and not cells:
                wrong = t("falta MOT_BAT_VOLT_MAX")
            elif volts and volts < MIN_FAILSAFE_CELL_V * cells - 0.01:
                wrong = t("mínimo {v:g} V", v=MIN_FAILSAFE_CELL_V * cells)
    if not set_levels:
        known = "BATT_FS_LOW_ACT" in values or "BATT_FS_CRT_ACT" in values
        return False, t("apagado") if known else t("sin dato")
    return not wrong, " / ".join(set_levels) + (f" · {wrong}" if wrong else "")


def physical_checks(snap: Snapshot, system_id, values, prearm_ok) -> list[Check]:
    def enabled(name):
        value = values.get(name)
        if value is None:
            return False, t("sin dato")
        return value > 0, "" if value > 0 else t("apagado")

    linked = (
        snap.connected
        and snap.system_id == system_id
        and snap.heartbeat_age_s is not None
        and snap.heartbeat_age_s <= HEARTBEAT_MAX_AGE_S
    )
    gps = (snap.gps_fix or 0) >= MIN_GPS_FIX
    return [
        Check(t("Es el dron configurado y la conexión está al día"), linked, f"SYSID {system_id}"),
        Check(t("Motores parados"), snap.armed is False),
        Check(
            t("Pre-arm sin errores"),
            prearm_ok is True,
            t("sin dato") if prearm_ok is None else "",
        ),
        Check(t("GPS 3D"), gps, t("{n} satélites", n=snap.satellites or 0)),
        Check(t("Failsafe del mando"), *enabled("FS_THR_ENABLE")),
        Check(t("Failsafe de batería"), *_battery_failsafe(values)),
        Check(t("Failsafe de la estación (si se corta el PC)"), *enabled("FS_GCS_ENABLE")),
        Check(t("Valla activada"), *enabled("FENCE_ENABLE")),
    ]
