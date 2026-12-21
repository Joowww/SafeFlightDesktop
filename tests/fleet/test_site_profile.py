"""Site profile: DroneLab keeps 10 m; an open field takes the ceiling the operator declares."""

import pytest
from test_mission_upload import plan

from safeflight.fleet.fleet import Fleet, VehicleConfig
from safeflight.link.isolated_connection import Endpoint
from safeflight.mission import mission_upload as mu
from safeflight.safety import site_profile as sp


def fleet(tmp_path):
    return Fleet([VehicleConfig("drone_01", "Dron 1", 1, Endpoint(port=15760))], log_dir=tmp_path)


def test_dronelab_is_the_default_and_keeps_ten_metres(tmp_path):
    f = fleet(tmp_path)
    assert f.site.kind == sp.DRONELAB and f.site.ceiling_m == 10
    assert f.vehicles["drone_01"].manager.guard.site_ceiling_m == 10
    with pytest.raises(ValueError):
        f.set_trajectory("drone_01", [(41.3, 2.06, 12)])


def test_an_open_field_takes_the_declared_ceiling(tmp_path):
    f = fleet(tmp_path)
    f.set_site(sp.SiteProfile(sp.FIELD, 40))
    assert f.vehicles["drone_01"].manager.guard.site_ceiling_m == 40
    f.set_trajectory("drone_01", [(41.3, 2.06, 35)])
    with pytest.raises(ValueError):
        f.set_trajectory("drone_01", [(41.3, 2.06, 41)])


@pytest.mark.parametrize("ceiling", [0, 121, float("nan")])
def test_the_declared_ceiling_stays_within_the_open_category(ceiling):
    with pytest.raises(ValueError):
        sp.SiteProfile(sp.FIELD, ceiling).validate()


def test_going_back_to_dronelab_is_refused_while_a_route_is_above_ten_metres(tmp_path):
    f = fleet(tmp_path)
    f.set_site(sp.SiteProfile(sp.FIELD, 40))
    f.set_trajectory("drone_01", [(41.3, 2.06, 30)])
    with pytest.raises(ValueError):
        f.set_site(sp.SiteProfile())
    assert f.site.kind == sp.FIELD


def test_the_site_is_saved_with_the_fleet(tmp_path):
    f = fleet(tmp_path)
    f.set_site(sp.SiteProfile(sp.FIELD, 60))
    f.save(tmp_path / "fleet.json")
    again = Fleet.load(tmp_path / "fleet.json", log_dir=tmp_path)
    assert again.site == sp.SiteProfile(sp.FIELD, 60)
    assert again.vehicles["drone_01"].manager.guard.site_ceiling_m == 60


def test_an_uploaded_mission_follows_the_site_ceiling():
    high = plan((2, 6, 30))
    with pytest.raises(ValueError):
        mu.mission_items(high)
    assert max(item[-1] for item in mu.mission_items(high, 40)) == 30
