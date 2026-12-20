"""A route drawn on the map replaces the drone's .plan: the card and the buttons follow it."""

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from safeflight.fleet.fleet import Fleet, default_configs
from safeflight.mission import mission_plan as mplan
from safeflight.mission import separation
from safeflight.ui import screen
from safeflight.ui.screen import split_plan

MISSIONS = Path(__file__).resolve().parents[1] / "desktop" / "fixtures" / "missions"


def plan():
    return mplan.load_plan(MISSIONS / "arducopter_agent_export.plan")


def ui_with_plans(tmp_path):
    from safeflight.ui.fleet_app import FleetApp

    ui = object.__new__(FleetApp)
    ui.fleet = Fleet(default_configs(), log_dir=tmp_path)
    ui.fleet.save = lambda path=None: None
    ui.mission_plan, ui.drone_plans, ui.pending = None, {}, {}
    ui.plan_label = SimpleNamespace(value="")
    ui.load_selected = lambda: None
    ui.shown, ui.tasks = [], []
    ui.show = lambda message: ui.shown.append(str(message))
    ui.page = SimpleNamespace(run_task=lambda f, *a: ui.tasks.append((f.__name__, a)))
    ui.give_plan({"drone_01": plan(), "drone_02": plan()})
    return ui


def test_a_drawn_route_replaces_the_plan_on_the_card_and_in_the_buttons(tmp_path):
    ui = ui_with_plans(tmp_path)
    assert ui.active_plan("drone_01") is ui.drone_plans["drone_01"]
    assert ui.route_text("drone_01").startswith("Plan: ")
    assert ui.drawn_route("drone_01") == []

    lat, lon, _ = split_plan(plan(), 1)[0][0]
    ui.fleet.set_trajectory("drone_01", [(lat + 1e-4, lon, 4.0), (lat + 2e-4, lon, 4.0)])
    assert ui.active_plan("drone_01") is None  # the old .plan is no longer flown
    assert ui.route_text("drone_01") == "Ruta del mapa: 2 puntos"
    assert ui.active_plan("drone_02") is not None  # the other drone keeps its plan
    ui.render_plan_label()
    assert ui.plan_label.value.splitlines()[0] == "drone_01: Ruta del mapa: 2 puntos"

    ui.fleet.active_id = "drone_01"
    ui.dispatch = lambda *a, **k: pytest.fail("the old .plan was sent")
    ui.fly_mission()
    assert ui.tasks == [("fly_drawn", ("drone_01",))]

    ui.fleet.set_trajectory("drone_01", [])
    assert ui.route_text("drone_01") == "Cargar su plan"


def test_the_mission_command_refuses_a_plan_that_is_no_longer_the_route(tmp_path):
    ui = ui_with_plans(tmp_path)
    lat, lon, _ = split_plan(plan(), 1)[0][0]
    ui.fleet.set_trajectory("drone_01", [(lat + 1e-4, lon, 4.0)])
    manager = ui.fleet.vehicles["drone_01"].manager
    manager.upload_mission = lambda p: pytest.fail("the old .plan was uploaded")
    manager.start_mission = lambda **k: pytest.fail("the old .plan was flown")
    session = ui.fleet.vehicles["drone_01"]
    ui.closed = False
    asyncio.run(ui.command("MISSION", "drone_01", session.connection_id, 3.0, session.trajectory))
    assert any("ruta dibujada" in m for m in ui.shown)


def test_fly_all_flies_each_drone_with_its_own_kind_of_route(tmp_path, monkeypatch):
    ui = ui_with_plans(tmp_path)
    home = plan().home
    state = {"fresh": True, "armed": False, "position": home[:2]}
    monkeypatch.setattr(screen, "telemetry", lambda s: state)
    ui.fleet.set_trajectory("drone_02", [(home[0] + 4e-4, home[1] + 4e-4, 6.0)])
    flown = []

    async def own(key):
        flown.append(("plan", key))
        return True

    async def drawn(key, accepted=False):
        flown.append(("drawn", key))
        return True

    async def gps(keys):
        return True

    ui.fly_own_plan, ui.fly_drawn, ui.wait_for_gps = own, drawn, gps
    asyncio.run(ui.fly_all(crossing_accepted=True))
    assert flown == [("plan", "drone_01"), ("drawn", "drone_02")]


def test_mision_warns_before_flying_close_to_a_drone_in_the_air(tmp_path, monkeypatch):
    ui = ui_with_plans(tmp_path)
    lat, lon = 41.2756, 1.9866
    here = {"fresh": True, "armed": True, "position": (lat, lon), "alt": 5.0}
    other = {"fresh": True, "armed": True, "position": (lat + 2e-4, lon), "alt": 5.0}
    ui.fleet.set_trajectory("drone_01", [(lat + 4e-4, lon, 5.0)])  # passes over drone 2
    ui.fleet.set_trajectory("drone_02", [])  # hovering, no route
    monkeypatch.setattr(
        screen, "telemetry", lambda s: here if s.config.vehicle_id == "drone_01" else other
    )
    ui.fleet.active_id = "drone_01"
    sent, warned = [], []
    ui.dispatch = lambda kind, *a, **k: sent.append(kind)
    ui.warn_crossing = lambda near, go: warned.append((near, go))
    ui.mission_pressed()
    assert not sent and warned[0][0][0].second == "drone_02"
    warned[0][1]()  # «Volar igualmente»
    assert sent == ["PATH"]

    other["position"] = (lat, lon + 5e-4)  # 40 m to the side: no warning
    ui.mission_pressed()
    assert sent == ["PATH", "PATH"] and len(warned) == 1


def test_a_drawn_route_climbs_where_the_drone_is_and_ends_at_its_last_point():
    route = separation.path_route((41.0, 2.0), [(41.0001, 2.0, 5.0), (41.0001, 2.0001, 8.0)])
    assert route[0] == (41.0, 2.0, 0.0, 5.0)
    assert route[-1][:3] == pytest.approx((41.0001, 2.0001, 8.0))
    assert separation.path_route((41.0, 2.0), []) == []
