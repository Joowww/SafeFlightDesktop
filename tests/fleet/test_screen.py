"""Main screen helpers: .plan shared among the drones, MAVLink text, removing a drone."""

from dataclasses import replace
from pathlib import Path

import pytest

from safeflight.fleet.fleet import Fleet, default_configs
from safeflight.link.isolated_connection import Endpoint
from safeflight.mission import mission_plan as mplan
from safeflight.ui.screen import endpoint_text, parse_endpoint, split_plan

MISSIONS = Path(__file__).resolve().parents[1] / "desktop" / "fixtures" / "missions"


def copter_plan():
    return mplan.load_plan(MISSIONS / "arducopter_agent_export.plan")


def test_the_plan_waypoints_are_shared_in_order_without_the_takeoff():
    shares = split_plan(copter_plan(), 2)
    assert [len(s) for s in shares] == [2, 1]
    assert all(alt == 5.0 for share in shares for _, _, alt in share)
    assert shares[0][0] == (41.27502694933525, 1.987, 5.0)


def test_more_drones_than_waypoints_is_refused():
    with pytest.raises(ValueError):
        split_plan(copter_plan(), 4)


def test_mavlink_text_round_trip_keeps_the_udp_local_port():
    previous = Endpoint("udp", "127.0.0.1", 15860, 15870)
    assert endpoint_text(previous) == "udp:127.0.0.1:15860"
    assert parse_endpoint("udp:127.0.0.1:15861", previous) == Endpoint(
        "udp", "127.0.0.1", 15861, 15870
    )
    assert parse_endpoint("tcp:127.0.0.1:5760", previous).local_port == 0
    with pytest.raises(ValueError):
        parse_endpoint("udpin:0.0.0.0:14550:1", previous)


def test_a_drone_is_removed_only_when_disconnected_and_never_the_last(tmp_path):
    fleet = Fleet(default_configs(), log_dir=tmp_path)
    fleet.select("drone_02")
    fleet.remove("drone_02")
    assert list(fleet.vehicles) == ["drone_01"] and fleet.active_id == "drone_01"
    with pytest.raises(ValueError):
        fleet.remove("drone_01")


def test_a_plan_that_does_not_fit_leaves_every_trajectory_as_it_was(tmp_path):
    from types import SimpleNamespace

    from safeflight.ui.fleet_app import FleetApp

    fleet = Fleet(default_configs(), log_dir=tmp_path)
    fleet.set_trajectory("drone_01", [(41.0, 2.0, 3.0)])
    ui = object.__new__(FleetApp)
    ui.fleet = fleet
    plan = copter_plan()
    last = max(i for i, item in enumerate(plan.items) if item.name == "WAYPOINT")
    plan.items[last] = replace(plan.items[last], relative_alt=25.0)  # above the 1–10 m limit
    with pytest.raises(ValueError):
        ui.apply_plan(plan)
    assert [(p.x, p.y, p.z) for p in fleet.vehicles["drone_01"].trajectory.points] == [
        (41.0, 2.0, 3.0)
    ]
    assert not fleet.vehicles["drone_02"].trajectory.points
    ui.show = lambda message: None
    ui.load_selected = lambda: None
    ui.plan_label = SimpleNamespace(value="")
    fleet.save = lambda: None
    ui.apply_plan(copter_plan())
    assert len(fleet.vehicles["drone_01"].trajectory.points) == 2
    assert "2" in ui.plan_label.value


def real_drone(vehicle_id="drone_03", system_id=3, link="udpin:0.0.0.0:14550"):
    from safeflight.fleet.fleet import VehicleConfig

    return VehicleConfig(vehicle_id, "Dron real", system_id, Endpoint(port=15790), "", link=link)


def test_only_one_real_drone_and_its_link_must_be_a_mavlink_string(tmp_path):
    fleet = Fleet(default_configs(), log_dir=tmp_path)
    fleet.add(real_drone())
    with pytest.raises(ValueError):
        fleet.add(real_drone("drone_04", 4))
    with pytest.raises(ValueError):
        real_drone("drone_05", 5, "COM3").validate()


def test_the_real_drone_link_survives_save_and_load(tmp_path):
    fleet = Fleet(default_configs(), log_dir=tmp_path)
    fleet.add(real_drone())
    fleet.save(tmp_path / "fleet.json")
    loaded = Fleet.load(tmp_path / "fleet.json", log_dir=tmp_path)
    assert loaded.vehicles["drone_03"].config.link == "udpin:0.0.0.0:14550"
    assert loaded.vehicles["drone_03"].config.real
    assert not loaded.vehicles["drone_01"].config.real


def test_a_real_drone_gets_the_physical_checklist_never_a_simulation_session(tmp_path):
    fleet = Fleet([real_drone()], log_dir=tmp_path)
    guard = fleet.vehicles["drone_03"].manager.guard
    calls = []
    guard.authorize = lambda *a, **k: calls.append("physical") or "ok"
    guard.authorize_simulation = lambda *a, **k: calls.append("simulation") or "ok"
    fleet.flight_reason = lambda *a: ""
    session = fleet.vehicles["drone_03"]
    assert fleet.authorize("drone_03", session.connection_id, [True] * 5, "3") == "ok"
    assert calls == ["physical"]
