"""A validated ``.plan`` as the MAVLink mission ArduCopter stores, and its read-back.

Only what can be checked against the plan is accepted: positions relative to home, up to
the application ceiling, starting with TAKEOFF and ending with RTL or LAND. Geofence and
rally points are never sent: the ones in the autopilot stay as they are.

CommandGuard lets a mission through to a verified simulator, or to a disarmed real drone when
exactly those items were flown whole in the simulator.
"""

from __future__ import annotations

import struct
from queue import Empty, Queue

from safeflight.i18n import t
from safeflight.mission import mission_plan as mp
from safeflight.safety.command_guard import MAX_TAKEOFF_ALT_M
from safeflight.safety.command_guard import MISSION_FIELDS as FIELDS

DO_CHANGE_SPEED, CONDITION_YAW = 178, 115
MAX_SPEED_MPS = 5.0
COMMANDS = {
    mp.NAV_WAYPOINT,
    mp.NAV_LOITER_TIME,
    mp.NAV_RETURN_TO_LAUNCH,
    mp.NAV_LAND,
    mp.NAV_TAKEOFF,
    mp.NAV_DELAY,
    DO_CHANGE_SPEED,
    CONDITION_YAW,
}
POSITIONED = mp.POSITION_REQUIRED | mp.POSITION_OPTIONAL

# ArduCopter does not store these: it fills them with its own value when read back.
NOT_STORED = {mp.NAV_LAND: {"param4"}}
REPLY_TIMEOUT_S = 1.5
RETRIES = 4


def float32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def mission_items(plan, ceiling_m=MAX_TAKEOFF_ALT_M) -> list[tuple]:
    """Items to send, as FIELDS tuples. Item 0 is home: ArduPilot replaces it with its own."""
    if plan.errors:
        raise ValueError(str(plan.errors[0]))
    if plan.vehicle != mp.ARDUCOPTER or plan.home is None:
        raise ValueError(t("Solo se suben misiones de ArduCopter con home"))
    navigation = [i for i in plan.items if i.command < 100]
    if not navigation or navigation[0].command != mp.NAV_TAKEOFF:
        raise ValueError(t("La misión debe empezar con TAKEOFF"))
    if navigation[-1].command not in (mp.NAV_RETURN_TO_LAUNCH, mp.NAV_LAND):
        raise ValueError(t("La misión debe terminar con RTL o LAND"))
    lat, lon, alt = plan.home
    items = [(0, 0, mp.NAV_WAYPOINT, 0, 1, 0.0, 0.0, 0.0, 0.0, round(lat * 1e7), round(lon * 1e7))]
    items[0] += (float32(alt),)
    for item in plan.items:
        if item.command not in COMMANDS:
            raise ValueError(
                str(mp.Issue(mp.ERROR, t("{name} no se sube", name=item.name), item.seq))
            )
        params = [float32(p or 0.0) for p in item.params]
        x = y = 0
        if item.command in POSITIONED:
            if item.frame not in mp.FRAME_RELATIVE:
                raise ValueError(
                    str(mp.Issue(mp.ERROR, t("la altitud debe ser relativa al home"), item.seq))
                )
            if not 0 <= params[6] <= ceiling_m:
                raise ValueError(
                    str(mp.Issue(mp.ERROR, t("altitud fuera de 0–{c:g} m", c=ceiling_m), item.seq))
                )
            if item.position:
                x, y = (round(v * 1e7) for v in item.position)
        if item.command == DO_CHANGE_SPEED and not 0 < params[1] <= MAX_SPEED_MPS:
            raise ValueError(str(mp.Issue(mp.ERROR, t("velocidad fuera de 0–5 m/s"), item.seq)))
        items.append((item.seq, item.frame, item.command, 0, 1, *params[:4], x, y, params[6]))
    return items


def differences(sent, stored) -> list[str]:
    """What the autopilot kept differently. Home (item 0) is its own and is not compared."""
    if len(sent) != len(stored):
        return [t("{a} ítems enviados, {b} guardados", a=len(sent), b=len(stored))]
    found = []
    for wanted, got in zip(sent[1:], stored[1:], strict=True):
        a, b = dict(zip(FIELDS, wanted, strict=True)), dict(zip(FIELDS, got, strict=True))
        names = ["seq", "command", "param1", "param2", "param3", "param4"]
        if a["command"] in POSITIONED:
            names += ["frame", "x", "y", "z"]
        for name in names:
            if name in NOT_STORED.get(a["command"], ()):
                continue
            if abs(a[name] - b[name]) > (0.011 if name.startswith(("param", "z")) else 0):
                found.append(f"#{a['seq']} {name}: {a[name]:g} → {b[name]:g}")
    return found


class MissionTransfer:
    """Mission protocol over a DroneKit vehicle. Every wait is bounded."""

    KINDS = (
        "MISSION_REQUEST",
        "MISSION_REQUEST_INT",
        "MISSION_ACK",
        "MISSION_COUNT",
        "MISSION_ITEM_INT",
    )

    def __init__(self, vehicle, target, mission_type=0):
        self.vehicle, self.target, self.inbox = vehicle, target, Queue()
        self.mission_type = mission_type  # 0 mission, 1 fence (only read here)

    def __enter__(self):
        for kind in self.KINDS:
            self.vehicle.add_message_listener(kind, self._receive)
        return self

    def __exit__(self, *_):
        for kind in self.KINDS:
            self.vehicle.remove_message_listener(kind, self._receive)

    def _receive(self, _vehicle, _name, msg):
        self.inbox.put(msg)

    def _send(self, name, *args):
        encode = getattr(self.vehicle.message_factory, name + "_encode")
        self.vehicle.send_mavlink(encode(*self.target, *args, mission_type=self.mission_type))

    def _wait(self, *kinds):
        try:
            while True:
                msg = self.inbox.get(timeout=REPLY_TIMEOUT_S)
                if msg.get_type() in kinds and getattr(msg, "mission_type", 0) == self.mission_type:
                    return msg
        except Empty:
            return None

    def upload(self, items):
        self._send("mission_count", len(items))
        silent = 0
        started = False
        while silent < RETRIES:
            msg = self._wait("MISSION_REQUEST", "MISSION_REQUEST_INT", "MISSION_ACK")
            if msg is None:
                silent += 1  # the autopilot repeats its request; only the count is ours to repeat
                if not started:
                    self._send("mission_count", len(items))
                continue
            silent = 0
            if msg.get_type() == "MISSION_ACK":
                if msg.type != 0:
                    raise ValueError(t("El autopiloto rechazó la misión ({code})", code=msg.type))
                return
            started = True
            if not 0 <= msg.seq < len(items):
                raise ValueError(t("El autopiloto pidió un ítem inexistente"))
            self._send("mission_item_int", *items[msg.seq])
        raise TimeoutError(t("El autopiloto no confirmó la misión"))

    def _ask(self, accept, *request):
        for _ in range(RETRIES):
            self._send(*request)
            while (msg := self._wait("MISSION_COUNT", "MISSION_ITEM_INT")) is not None:
                if accept(msg):
                    return msg
        raise TimeoutError(t("El autopiloto no devolvió la misión"))

    def read(self):
        count = self._ask(lambda m: m.get_type() == "MISSION_COUNT", "mission_request_list").count
        stored = []
        for seq in range(count):
            msg = self._ask(
                lambda m, s=seq: m.get_type() == "MISSION_ITEM_INT" and m.seq == s,
                "mission_request_int",
                seq,
            )
            stored.append(tuple(getattr(msg, name) for name in FIELDS))
        self._send("mission_ack", 0)
        return stored
