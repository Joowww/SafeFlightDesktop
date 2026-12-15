"""Map pictures saved beforehand and served from this computer."""

import pytest
import requests

from safeflight.config import offline_map

LAB = (41.2764, 1.9886)


@pytest.fixture(autouse=True)
def config_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("SAFEFLIGHT_CONFIG_DIR", str(tmp_path))


def test_the_area_covers_every_zoom_and_two_near_points_share_tiles():
    one = offline_map.tiles_around([LAB])
    assert {z for z, _, _ in one} == set(offline_map.ZOOMS)
    assert (17, 66260, 49008) in one
    assert len(offline_map.tiles_around([LAB, (41.2765, 1.9887)])) < 1.2 * len(one)


def test_saving_keeps_what_arrived_and_only_asks_for_the_missing_tiles():
    asked = []

    def flaky(tile):
        asked.append(tile)
        if tile[0] == 19:
            raise requests.ConnectionError
        return b"picture"

    total = len(offline_map.tiles_around([LAB]))
    stored, failed = offline_map.save_area([LAB], flaky)
    assert stored + failed == total and failed and stored
    asked.clear()
    assert offline_map.save_area([LAB], lambda t: asked.append(t) or b"picture") == (total, 0)
    assert len(asked) == failed


def test_the_local_server_gives_stored_tiles_and_nothing_else():
    offline_map.save_area([LAB], lambda tile: b"picture")
    url = offline_map.url_template()
    assert url.startswith("http://127.0.0.1:") and url == offline_map.url_template()
    answer = requests.get(url.format(z=17, x=66260, y=49008), timeout=5)
    assert answer.content == b"picture"
    assert answer.headers["Access-Control-Allow-Origin"] == "*"
    assert requests.get(url.format(z=17, x=1, y=1), timeout=5).status_code == 404
    assert requests.get(url.split("/{")[0] + "/..%2f..", timeout=5).status_code == 404
