"""A real link that goes silent for long must be read again when it comes back."""

import asyncio
from types import SimpleNamespace

from safeflight.i18n import t
from safeflight.link import drone_connection
from safeflight.ui.fleet_app import FleetApp


def test_dronekit_never_gives_up_reading(monkeypatch):
    vehicle = SimpleNamespace(_heartbeat_error=30)
    monkeypatch.setattr(drone_connection, "_connect", lambda *a, **k: vehicle)
    assert drone_connection.DroneConnection("udpout:127.0.0.1:1").connect()
    assert vehicle._heartbeat_error == 0


def test_clicks_while_connecting_do_not_queue_a_disconnection():
    shown, calls = [], []
    ui = object.__new__(FleetApp)
    session = SimpleNamespace(busy=True, manager=SimpleNamespace(link=None))
    ui.fleet = SimpleNamespace(
        vehicles={"drone_01": session}, connect=calls.append, disconnect=calls.append
    )
    ui.show = shown.append
    asyncio.run(ui.toggle_connection("drone_01"))
    assert not calls and shown == [t("Conectando ") + "drone_01…"]
