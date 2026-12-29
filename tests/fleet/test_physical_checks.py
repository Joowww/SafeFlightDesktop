"""What is verified by itself on a real drone: an unknown value never passes."""

from dataclasses import replace

import pytest

from safeflight.safety import command_guard as cg
from safeflight.safety.physical_checks import physical_checks

READY = cg.Snapshot(True, 1, 1, "2", 0.2, False, "LOITER", 3, 12)
VALUES = {
    "FS_THR_ENABLE": 1,
    "FS_GCS_ENABLE": 1,
    "FENCE_ENABLE": 1,
    "BATT_FS_LOW_ACT": 2,
    "BATT_LOW_VOLT": 14.4,
    "BATT_FS_CRT_ACT": 1,
    "BATT_CRT_VOLT": 14.0,
    "MOT_BAT_VOLT_MAX": 16.8,
}


def failed(snap=READY, values=VALUES, prearm=True):
    return [i for i, c in enumerate(physical_checks(snap, 1, values, prearm)) if not c.ok]


def test_a_ready_drone_passes_and_an_empty_link_passes_nothing():
    assert failed() == []
    assert len(failed(cg.Snapshot(), {}, None)) == 8


@pytest.mark.parametrize(
    ("change", "row"),
    [
        (dict(system_id=2), 0),
        (dict(heartbeat_age_s=30.0), 0),
        (dict(armed=True), 1),
        (dict(armed=None), 1),
        (dict(gps_fix=2), 3),
    ],
)
def test_each_wrong_state_fails_its_own_row(change, row):
    assert failed(replace(READY, **change)) == [row]


@pytest.mark.parametrize(
    ("name", "row"), [("FS_THR_ENABLE", 4), ("FS_GCS_ENABLE", 6), ("FENCE_ENABLE", 7)]
)
def test_a_failsafe_off_or_unread_fails(name, row):
    assert failed(values=VALUES | {name: 0}) == [row]
    assert failed(values={k: v for k, v in VALUES.items() if k != name}) == [row]


def test_the_battery_failsafe_needs_an_action_and_a_threshold():
    no_action = VALUES | {"BATT_FS_LOW_ACT": 0, "BATT_FS_CRT_ACT": 0}
    no_threshold = VALUES | {"BATT_LOW_VOLT": 0, "BATT_CRT_VOLT": 0}
    assert failed(values=no_action) == failed(values=no_threshold) == [5]
    assert failed(values=no_threshold | {"BATT_LOW_MAH": 1000}) == []


def test_a_battery_threshold_for_fewer_cells_does_not_pass():
    assert failed(values=VALUES | {"BATT_LOW_VOLT": 10.5}) == [5]  # ArduPilot's default, for 3S
    assert failed(values=VALUES | {"BATT_CRT_VOLT": 13.2}) == [5]
    assert failed(values=VALUES | {"MOT_BAT_VOLT_MAX": 0}) == [5]
    three = {"MOT_BAT_VOLT_MAX": 12.6, "BATT_LOW_VOLT": 10.8, "BATT_CRT_VOLT": 10.5}
    assert failed(values=VALUES | three) == []


def test_prearm_errors_or_silence_fail():
    assert failed(prearm=False) == failed(prearm=None) == [2]


def test_a_drone_already_flying_only_accepts_land_and_rtl():
    guard = cg.CommandGuard(clock=lambda: 100.0, log=lambda _: None)
    guard.set_snapshot_source(lambda: replace(READY, armed=True))
    assert guard.authorize([True] * 5, "1", recovery_only=True)
    assert guard.request(cg.LAND) and guard.request(cg.RTL)
    assert not guard.request(cg.MODE, mode="GUIDED")
    assert not guard.request(cg.TAKEOFF, altitude=3)
