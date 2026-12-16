"""Simulated drones started from the screen: places, ports and Docker errors."""

import subprocess

import pytest

from safeflight.config.map_view import distance_m
from safeflight.fleet import simulator


def test_each_drone_starts_at_its_plan_home_and_never_on_top_of_another():
    home = (41.27, 1.98, 5.0)
    places = simulator.spread_homes([home, home, None])
    assert places[0] == home
    assert 9 < distance_m(places[0][:2], places[1][:2]) < 11
    assert places[2] == simulator.DEFAULT_HOME


def test_the_container_offset_is_taken_off_so_the_home_is_exact():
    home = (41.27, 1.98, 5.0)
    env = simulator.environment(3, home)
    assert (env["SITL_INSTANCE"], env["SITL_FLEET_PORT"], env["SITL_TCP_PORT"]) == (
        "3",
        "15762",
        "5782",
    )
    lat, lon, _, _ = env["HOME_LOC"].split(",")
    # launch.sh adds (N-1) x 10 m east.
    assert distance_m((float(lat), simulator.east(float(lon), 41.27, 20)), home[:2]) < 0.05


def test_the_ports_are_the_ones_the_fleet_connects_to():
    for number, config in enumerate(simulator.fleet_configs(6), 1):
        config.validate()
        env = simulator.environment(number, simulator.DEFAULT_HOME)
        assert str(config.endpoint.port) == env["SITL_FLEET_PORT"]
        assert config.system_id == number and not config.real


def test_docker_problems_are_explained(monkeypatch):
    def missing(*a, **k):
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "run", missing)
    with pytest.raises(RuntimeError, match="Docker"):
        simulator.start([simulator.DEFAULT_HOME])
    failed = subprocess.CompletedProcess([], 1, "", "first\nport is already allocated")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: failed)
    with pytest.raises(RuntimeError, match="already allocated"):
        simulator.start([simulator.DEFAULT_HOME])
