"""Warning before flying two plans whose routes come too close."""

import json
import math

import pytest

from safeflight.mission import mission_plan as mp
from safeflight.mission.separation import conflicts, route

LAT, LON = 41.2756, 1.9866


def at(north, east):
    return LAT + north / 111_320, LON + east / (111_320 * math.cos(math.radians(LAT)))


def plan(home, points, alt=5.0, last=mp.NAV_LAND):
    def item(command, position, height, frame=3):
        return {
            "type": "SimpleItem",
            "autoContinue": True,
            "command": command,
            "frame": frame,
            "params": [0, 0, 0, None, *position, height],
        }

    items = [item(mp.NAV_TAKEOFF, home, alt)]
    items += [item(mp.NAV_WAYPOINT, p, alt) for p in points]
    items.append(item(last, home, 0) if last == mp.NAV_LAND else item(last, (0, 0), 0, 2))
    mission = {
        "version": 2,
        "firmwareType": 3,
        "vehicleType": 2,
        "plannedHomePosition": [*home, 5],
        "items": items,
    }
    data = {"fileType": "Plan", "version": 1, "groundStation": "QGroundControl", "mission": mission}
    parsed = mp.parse_plan_bytes(json.dumps(data).encode())
    assert not parsed.errors
    return parsed


def check(first, second, rtl=15.0):
    return conflicts(
        {"a": route(first, first.home[:2], rtl), "b": route(second, second.home[:2], rtl)}
    )


def test_parallel_routes_are_fine_and_crossing_ones_are_reported_with_the_place():
    north = plan(at(0, 0), [at(40, 0)])
    assert check(north, plan(at(0, 20), [at(40, 20)])) == []
    (found,) = check(north, plan(at(20, -20), [at(20, 20)]))
    assert (found.first, found.second) == ("a", "b")
    assert found.distance_m < 1
    assert abs((found.lat - LAT) * 111_320 - 20) < 5


def test_enough_height_between_both_is_not_a_conflict():
    north = plan(at(0, 0), [at(40, 0)], alt=3)
    assert check(north, plan(at(20, -20), [at(20, 20)], alt=9)) == []
    assert check(north, plan(at(20, -20), [at(20, 20)], alt=5))


def test_two_drones_on_the_same_spot_or_landing_on_it_are_reported():
    assert check(plan(at(0, 0), [at(40, 0)]), plan(at(0, 2), [at(0, 40)], alt=9))


@pytest.mark.parametrize("rtl, expected", [(15.0, 1), (5.0, 0)])
def test_the_climb_of_the_way_back_counts(rtl, expected):
    low = plan(at(0, 0), [at(0, -90), at(40, 0)], alt=5, last=mp.NAV_RETURN_TO_LAUNCH)
    high = plan(at(20, -20), [at(20, 20)], alt=10)
    # Outward the low one is never near in height; coming back it climbs to the RTL altitude.
    found = check(low, high, rtl)
    assert len(found) == expected
