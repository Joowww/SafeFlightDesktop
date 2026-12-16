import time
from typing import Protocol, cast

from dronekit import Vehicle, connect
from pymavlink import mavutil


class _DroneKitConnect(Protocol):
    """Runtime contract of DroneKit's connect; its stub is too narrow for timeouts."""

    def __call__(
        self,
        connection_string: str,
        *,
        baud: int,
        wait_ready: bool,
        heartbeat_timeout: float,
        timeout: float,
        vehicle_class: type[Vehicle],
    ) -> Vehicle: ...


_connect = cast(_DroneKitConnect, connect)

AUTOPILOT_COMPONENT = 1


class SteadyVehicle(Vehicle):
    """DroneKit vehicle whose own heartbeat does not wait for a quiet moment.

    DroneKit sends it only after emptying the queue of received messages. On a busy computer
    the queue never empties and the autopilot sets off its ground station failsafe.
    """

    def notify_message_listeners(self, name, msg):
        if time.monotonic() - self._heartbeat_lastsent > 1:
            self._heartbeat_lastsent = time.monotonic()
            self._master.mav.heartbeat_send(
                mavutil.mavlink.MAV_TYPE_GCS, mavutil.mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0
            )
        super().notify_message_listeners(name, msg)


class AutopilotVehicle(SteadyVehicle):
    """DroneKit vehicle that only takes heartbeats from the autopilot.

    DroneKit accepts them from any component on board (radio, gimbal...): those reset the
    armed state and the vehicle type, and would hide a lost autopilot.
    """

    def notify_message_listeners(self, name, msg):
        if name == "HEARTBEAT" and msg.get_srcComponent() != AUTOPILOT_COMPONENT:
            return
        super().notify_message_listeners(name, msg)


class DroneConnection:
    def __init__(
        self,
        connection_string,
        baud_rate=57600,
        heartbeat_timeout: float = 30,
        timeout: float = 90,
    ):
        self.connection_string = connection_string
        self.baud_rate = baud_rate
        self.heartbeat_timeout = heartbeat_timeout
        self.timeout = timeout
        self.vehicle = None
        self.is_connected = False

    def connect(self):
        try:
            print(f"Estableciendo enlace MAVLink en {self.connection_string}...")
            print(f"DEBUG DroneConnection.connect() conn_str={self.connection_string}")

            # wait_ready=True es fundamental para el Cube Orange
            # Le da tiempo a descargar los parámetros y entender el estado del dron
            self.vehicle = _connect(
                self.connection_string,
                baud=self.baud_rate,
                wait_ready=False,
                heartbeat_timeout=self.heartbeat_timeout,
                timeout=self.timeout,
                vehicle_class=AutopilotVehicle,
            )

            if self.vehicle:
                # DroneKit stops reading for good after this long without heartbeats. A radio
                # link comes back: keep reading. CommandGuard already stops trusting it at once.
                self.vehicle._heartbeat_error = 0
                self.is_connected = True
                print("Conexión establecida con éxito.")
                return True
            return False
        except Exception as e:
            print(f"Error del enlace: {e}")
            return False

    def disconnect(self):
        if self.vehicle:
            self.vehicle.close()
            self.vehicle = None
            self.is_connected = False
