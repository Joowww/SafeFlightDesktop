import contextlib
import math
import os
import socket
import threading
import time

from dotenv import load_dotenv
from dronekit import VehicleMode

from safeflight.config.map_view import distance_m
from safeflight.i18n import t
from safeflight.link import flight_conditions as fc
from safeflight.link.drone_connection import DroneConnection
from safeflight.link.heartbeat_monitor import HeartbeatMonitor
from safeflight.link.keyboard_controller import KeyboardController
from safeflight.link.protocols import mavlink_constants
from safeflight.mission import fence, flown_plans, mission_upload
from safeflight.mission import mission_plan as mp
from safeflight.mission.trajectory import Trajectory
from safeflight.mission.trajectory_controller import TrajectoryController
from safeflight.safety import command_guard as cg
from safeflight.safety import physical_checks
from safeflight.safety import simulation_provenance as sp

OBSERVED = (*fc.PARAMETERS, *physical_checks.PARAMETERS)

FENCE_MARGIN_M = 2.0
MAX_FROM_HOME_M = 5.0  # between a real drone and its plan's take-off place
POLYGON_FENCE = 4  # FENCE_TYPE bit

load_dotenv()


class DroneManager:
    """Capa superior que interactúa con la lógica de negocio y la GUI.

    Todos los comandos al vehículo pasan por ``self.guard`` (CommandGuard):
    sin una sesión de control autorizada por el operador no sale ningún
    comando, aunque se invoquen estos métodos o se use DroneKit directamente.
    """

    MODE_IDLE = "IDLE"
    MODE_GUIDED_STATIONARY = "GUIDED_STATIONARY"
    MODE_MANUAL_KEYBOARD = "MANUAL_KEYBOARD"
    MODE_FOLLOW_TRAJECTORY = "FOLLOW_TRAJECTORY"
    MODE_EMERGENCY = "EMERGENCY"
    CONTROL_KEYBOARD = "KEYBOARD"
    CONTROL_TRAJECTORY = "TRAJECTORY"

    MODE_CHANGE_TIMEOUT_S = 6.0
    ARMABLE_TIMEOUT_S = 60.0
    ARM_TIMEOUT_S = 8.0

    def __init__(self, connection_factory=None):
        self.connection_factory = connection_factory
        self.link = None
        self.health = None
        self.kb_controller = None
        self.trajectory_controller = None
        self.current_mode = self.MODE_IDLE
        self.landing_target = None  # (lat, lon) of a landing point the drone is flying to
        self.held = None  # what a drone stopped to let another by was doing: AUTO, PATH or GUIDED
        self.selected_control_mode = self.CONTROL_TRAJECTORY
        self.home_location = None
        self.guard = cg.CommandGuard()
        self.guard.set_snapshot_source(self.snapshot)
        self.observed_parameters = {}
        self.requested_speed_mps = 1.0
        self._applied_speed_mps = None
        self.speed_request_state = "NOT_REQUESTED"
        self.speed_monitor = fc.SpeedMonitor(time.monotonic)
        self._velocity = None
        self._velocity_at = None
        self._speed_ack = threading.Event()
        self._speed_ack_result = None
        self.home_observed = None
        self._landed_state = None
        self.identity = None  # (sysid, compid, type) of the autopilot heartbeat
        self.last_error = ""
        self.mission_sha256 = None  # plan stored in the autopilot and read back equal
        self.mission_items = []
        self.real = False  # set by the fleet for the physical drone
        # Reason a real drone is not ready to fly; the fleet sets it with the physical checks.
        self.ready_check = lambda: t("Faltan las comprobaciones del dron real")
        self.flight_watch = None  # follows an AUTO flight in the simulator
        self._position_rx = {}  # message type -> monotonic reception time
        self.sim_evidence = sp.SimEvidence()  # SITL provenance, collected read-only from the link
        self.guard.set_provenance_source(self.provenance)

    # ------------------------------------------------------------------ link
    def setup_drone(
        self,
        mode="SIM",
        connection_string=None,
        baud_rate=57600,
        heartbeat_timeout: float = 30,
        connect_timeout: float = 90,
    ):
        """Open the MAVLink link.

        ``connection_string`` comes from the active connection profile.
        When it is omitted the historical behaviour is kept: ``SIM_CONN_STR`` / ``REAL_CONN_STR``
        environment variables or ``udpin:0.0.0.0:14560``.
        """
        if connection_string:
            conn_str = connection_string
        elif mode == "SIM":
            conn_str = os.getenv("SIM_CONN_STR") or "udpin:0.0.0.0:14560"
        elif mode == "REAL":
            conn_str = os.getenv("REAL_CONN_STR") or "udpin:0.0.0.0:14560"
        else:
            print(f"ERROR: Modo desconocido '{mode}'. Usa 'SIM' o 'REAL'.")
            return False
        self.guard.revoke(t("Nueva conexión"))
        self.identity = None
        self.mission_sha256, self.mission_items = None, []
        self.flight_watch = None
        self._position_rx = {}
        self.observed_parameters = {}
        self.home_observed = None
        self._landed_state = None
        self._velocity = None
        self._velocity_at = None
        self._applied_speed_mps = None
        self.speed_request_state = "NOT_REQUESTED"
        self._speed_ack.clear()
        self._speed_ack_result = None
        self.speed_monitor = fc.SpeedMonitor(time.monotonic)
        self.sim_evidence = sp.SimEvidence()
        self.link = (self.connection_factory or DroneConnection)(
            conn_str,
            baud_rate=baud_rate,
            heartbeat_timeout=heartbeat_timeout,
            timeout=connect_timeout,
        )
        print(f"[LINK] Conectando: {conn_str}")
        if self.link.connect():
            vehicle = self.link.vehicle
            if vehicle is None:
                self.link = None
                return False
            # The command filter is installed before any controller exists.
            self.guard.install(vehicle._master)
            vehicle.add_message_listener("HEARTBEAT", self._on_heartbeat)
            vehicle.add_message_listener("COMMAND_ACK", self._on_command_ack)
            vehicle.add_message_listener("GLOBAL_POSITION_INT", self._on_position_message)
            vehicle.add_message_listener("GPS_RAW_INT", self._on_position_message)
            vehicle.add_message_listener("AUTOPILOT_VERSION", self._on_autopilot_version)
            vehicle.add_message_listener("PARAM_VALUE", self._on_param_value)
            vehicle.add_message_listener("SYS_STATUS", self._on_sys_status)
            vehicle.add_message_listener("HOME_POSITION", self._on_home)
            vehicle.add_message_listener("MISSION_ITEM_REACHED", self._on_item_reached)
            vehicle.add_message_listener("EXTENDED_SYS_STATE", self._on_landed_state)
            vehicle.add_message_listener("*", self._on_any_message)
            self.request_provenance()
            self.health = HeartbeatMonitor(self.link)
            self.health.start(on_loss_callback=self._handle_link_loss)
            self.kb_controller = KeyboardController(vehicle, guard=self.guard)
            self.trajectory_controller = TrajectoryController(vehicle, guard=self.guard)
            return True
        print("[LINK] Falló la conexión en DroneConnection")
        return False

    def _on_heartbeat(self, _vehicle, _name, msg):
        # Autopilot heartbeats only (GCS/companion heartbeats use MAV_AUTOPILOT_INVALID).
        if msg.autopilot == 8:
            return
        identity = (msg.get_srcSystem(), msg.get_srcComponent(), int(msg.type))
        if self.identity is None:
            self.identity = identity
        elif identity[:2] != self.identity[:2] and msg.get_srcComponent() == 1:
            print(
                f"[LINK] Heartbeat de otro autopiloto: SYSID {identity[0]} (sesión: {self.identity[0]})"
            )
            self.identity = identity
        self._watch_flight(msg)

    # ------------------------------------------------------- flight of a plan in the simulator
    def _on_item_reached(self, _vehicle, _name, msg):
        if self.flight_watch is not None:
            self.flight_watch.on_reached(int(msg.seq))

    def _watch_flight(self, msg):
        watch = self.flight_watch
        if watch is None or msg.get_srcComponent() != self.identity[1]:
            return
        outcome = watch.on_heartbeat(bool(msg.base_mode & 128), int(msg.custom_mode))
        if outcome is None:
            return
        self.flight_watch = None
        if outcome and self.provenance()[0].verified:
            try:
                flown_plans.save(watch.items, watch.plan_sha256, watch.max_altitude)
                print("[MISSION] Plan volado entero en el simulador")
            except OSError as exc:
                print(f"[MISSION] No se pudo guardar el vuelo: {exc}")

    # ------------------------------------------------------- SITL provenance
    def _on_any_message(self, vehicle, _name, msg):
        # udpin keeps EVERY sender (DroneKit mavudpin_multi.addresses, pymavlink mavudp.clients) and writes
        # (commands included) to all of them, never forgetting one: every sender must be local for a SITL session.
        master = getattr(vehicle, "_master", None)
        senders = list(getattr(master, "addresses", None) or ()) + list(
            getattr(master, "clients", None) or ()
        )
        # tcp:/tcpin: have a single peer, the far end of the connected socket (re-read on
        # every message, since tcp: reconnects). Serial links have no address: provenance stays incomplete.
        port = getattr(master, "port", None)
        if isinstance(port, socket.socket) and port.type == socket.SOCK_STREAM:
            with contextlib.suppress(OSError):  # not connected (yet, or any more)
                senders.append(port.getpeername())
        for address in [*senders, getattr(master, "last_address", None)]:
            if isinstance(address, tuple) and address:
                self.sim_evidence.source_hosts.add(str(address[0]))
        if (
            msg.get_type() == "HEARTBEAT"
            and msg.autopilot != 8
            and int(msg.type) != 6
            and msg.get_srcComponent() == 1
        ):
            self.sim_evidence.autopilots.add((msg.get_srcSystem(), msg.get_srcComponent()))

    def _on_autopilot_version(self, _vehicle, _name, msg):
        ev = self.sim_evidence
        ev.board_version, ev.vendor_id, ev.product_id, ev.uid = (
            int(msg.board_version),
            int(msg.vendor_id),
            int(msg.product_id),
            int(msg.uid),
        )

    def _on_param_value(self, _vehicle, _name, msg):
        name = msg.param_id.rstrip("\x00") if isinstance(msg.param_id, str) else msg.param_id
        if isinstance(name, bytes):
            name = name.decode("ascii", errors="replace").rstrip("\x00")
        if name in OBSERVED:
            self.observed_parameters[name] = float(msg.param_value)
        if name == "SIM_SPEEDUP":
            self.sim_evidence.sim_speedup = float(msg.param_value)
        elif name == "FS_GCS_ENABLE":
            self.sim_evidence.fs_gcs_enable = float(msg.param_value)

    def _on_sys_status(self, _vehicle, _name, msg):
        self.sim_evidence.prearm_ok = bool(
            msg.onboard_control_sensors_health & sp.MAV_SYS_STATUS_PREARM_CHECK
        )

    def request_provenance(self):
        """Read-only requests (MAV_CMD_REQUEST_MESSAGE, PARAM_REQUEST_READ): allowed in MONITOR by CommandGuard."""
        vehicle = self.link.vehicle if self.link else None
        if vehicle is None:
            return
        try:
            mav = mavlink_constants()
            vehicle.send_mavlink(
                vehicle.message_factory.command_long_encode(
                    0,
                    0,
                    mav.MAV_CMD_REQUEST_MESSAGE,
                    0,
                    mav.MAVLINK_MSG_ID_AUTOPILOT_VERSION,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                )
            )
            vehicle.send_mavlink(
                vehicle.message_factory.command_long_encode(
                    0, 0, mav.MAV_CMD_REQUEST_MESSAGE, 0, 242, 0, 0, 0, 0, 0, 0
                )
            )
            for name in (
                b"SIM_SPEEDUP",
                b"FS_GCS_ENABLE",
                *(n.encode("ascii") for n in OBSERVED),
            ):
                vehicle.send_mavlink(
                    vehicle.message_factory.param_request_read_encode(0, 0, name, -1)
                )
        except Exception as exc:
            print(f"[SITL] provenance request failed: {exc}")

    def provenance(self):
        """(Verdict, SimEvidence) for the current link."""
        return sp.assess(self.sim_evidence), self.sim_evidence

    def _on_home(self, _vehicle, _name, msg):
        self.home_observed = dict(
            lat=msg.latitude / 1e7, lon=msg.longitude / 1e7, absolute_m=msg.altitude / 1000.0
        )

    def _on_landed_state(self, _vehicle, _name, msg):
        self._landed_state = int(msg.landed_state)

    def _on_position_message(self, _vehicle, name, _msg):
        self._position_rx[name] = time.monotonic()
        if name == "GLOBAL_POSITION_INT" and self.flight_watch is not None:
            self.flight_watch.on_altitude(_msg.relative_alt / 1000.0)
        if name == "GLOBAL_POSITION_INT" and all(
            hasattr(_msg, field) for field in ("vx", "vy", "vz")
        ):
            self._velocity = (_msg.vx / 100.0, _msg.vy / 100.0, _msg.vz / 100.0)
            self._velocity_at = time.monotonic()

    def gps_position_age_s(self):
        """Age of the oldest of GLOBAL_POSITION_INT and GPS_RAW_INT; None until both arrived.

        A recent heartbeat alone does not make a position recent: the map only
        trusts a position whose own messages are recent.
        """
        times = [self._position_rx.get(n) for n in ("GLOBAL_POSITION_INT", "GPS_RAW_INT")]
        if None in times:
            return None
        return time.monotonic() - min(t for t in times if t is not None)

    def _on_command_ack(self, _vehicle, _name, msg):
        self.guard.on_command_ack(int(msg.command), int(msg.result))
        if int(msg.command) == 178:
            self._speed_ack_result = int(msg.result)
            self._speed_ack.set()

    def snapshot(self) -> cg.Snapshot:
        link = self.link
        vehicle = link.vehicle if link else None
        if vehicle is None or link is None or not link.is_connected:
            return cg.Snapshot()
        gps = getattr(vehicle, "gps_0", None)
        try:
            mode = vehicle.mode.name if vehicle.mode else None
        except Exception:
            mode = None
        ident = self.identity or (None, None, None)
        return cg.Snapshot(
            connected=True,
            system_id=ident[0],
            component_id=ident[1],
            vehicle_type=str(ident[2]) if ident[2] is not None else None,
            heartbeat_age_s=vehicle.last_heartbeat,
            armed=bool(vehicle.armed),
            mode=mode,
            gps_fix=getattr(gps, "fix_type", None),
            satellites=getattr(gps, "satellites_visible", None),
        )

    def parameter_snapshot(self):
        values = dict(self.observed_parameters)
        vehicle = self.link.vehicle if self.link else None
        if vehicle is not None:
            for name in OBSERVED:
                if name not in values:
                    try:
                        value = vehicle.parameters.get(name, wait_ready=False)
                        if value is not None:
                            values[name] = float(value)
                    except Exception:
                        pass
        return values

    def return_forecast(self, navigation_m=0, ceiling_m=None):
        vehicle = self.link.vehicle if self.link else None
        loc = vehicle.location.global_relative_frame if vehicle else None
        distance = None
        if loc and self.home_observed and loc.lat is not None and loc.lon is not None:
            distance = math.hypot(
                (loc.lat - self.home_observed["lat"]) * 111319.5,
                (loc.lon - self.home_observed["lon"]) * 111319.5 * math.cos(math.radians(loc.lat)),
            )
        return fc.forecast(
            self.parameter_snapshot(), getattr(loc, "alt", None), navigation_m, distance, ceiling_m
        )

    def measured_speed(self):
        active = bool(self.trajectory_controller and self.trajectory_controller.is_active)
        fresh = self._velocity_at is not None and time.monotonic() - self._velocity_at <= 2
        result: dict[str, object] = dict(
            self.speed_monitor.observe(self._velocity, self.requested_speed_mps, active, fresh)
        )
        result.update(
            applied_mps=self._applied_speed_mps,
            request_state=self.speed_request_state,
            ack_result=self._speed_ack_result,
        )
        return result

    def apply_navigation_speed(self, speed):
        self.speed_request_state = "PENDING"
        decision = self.guard.request(cg.SPEED, speed=float(speed))
        if not decision:
            self.speed_request_state = "REJECTED"
            return self._fail(decision.reason)
        self._speed_ack.clear()
        self._speed_ack_result = None
        link = self.link
        vehicle = link.vehicle if link else None
        if vehicle is None:
            self.speed_request_state = "REJECTED"
            return self._fail(t("Enlace desconectado o ambiguo"))
        vehicle.send_mavlink(
            vehicle.message_factory.command_long_encode(
                vehicle._master.target_system,
                vehicle._master.target_component,
                178,
                0,
                1,
                float(speed),
                -1,
                0,
                0,
                0,
                0,
            )
        )
        if not self._speed_ack.wait(3) or self._speed_ack_result != 0:
            self.speed_request_state = "UNCONFIRMED"
            return self._fail(t("Velocidad no confirmada por ACK: no se inicia trayectoria"))
        self.requested_speed_mps = float(speed)
        self._applied_speed_mps = float(speed)
        self.speed_request_state = "ACK_ACCEPTED"
        return True

    # -------------------------------------------------------------- commands
    def _fail(self, reason):
        self.last_error = reason
        print(f"[CMD] Secuencia detenida: {reason}")
        return False

    def _wait(self, predicate, timeout, should_stop, period=0.25):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if should_stop():
                return False
            try:
                if predicate():
                    return True
            except Exception:
                pass
            time.sleep(period)
        return False

    def set_vehicle_mode(self, name, should_stop=lambda: False):
        vehicle = self.link.vehicle if self.link else None
        if vehicle is None:
            return self._fail(t("Sin vehículo"))
        kind = name if name in (cg.LAND, cg.RTL) else cg.MODE
        decision = self.guard.request(kind, mode=None if kind != cg.MODE else name)
        if not decision:
            return self._fail(decision.reason)
        vehicle.mode = VehicleMode(name)
        if not self._wait(
            lambda: vehicle.mode is not None and vehicle.mode.name == name,
            self.MODE_CHANGE_TIMEOUT_S,
            should_stop,
        ):
            return self._fail(
                t(
                    "El autopiloto no confirmó el modo {name} (modo actual {name2})",
                    name=name,
                    name2=vehicle.mode.name,
                )
            )
        return True

    def arm_and_takeoff_safe(
        self, altitude=3.0, mode="GUIDED", *, stop_event=None, closing_checker=None
    ):
        """GUIDED → ARM → TAKEOFF with confirmations and timeouts.

        Never bypasses autopilot pre-arm checks. Returns True only when the
        vehicle reports the target altitude.
        """
        vehicle = self.link.vehicle if self.link else None
        if not vehicle:
            return self._fail(t("Sin vehículo"))
        self.last_error = ""

        def should_stop():
            try:
                if stop_event is not None and stop_event.is_set():
                    return True
                if closing_checker is not None and closing_checker():
                    return True
            except Exception:
                pass
            return False

        if self.guard.state != cg.AUTHORIZED:
            return self._fail(t("Sesión de control no autorizada (solo monitorización)"))

        if vehicle.armed and (
            self._landed_state == 2
            or self.current_mode in (self.MODE_GUIDED_STATIONARY, self.MODE_FOLLOW_TRAJECTORY)
        ):
            return self._fail(t("TAKEOFF repetido bloqueado: vehículo ya en vuelo"))

        self.home_location = vehicle.location.global_relative_frame
        if (vehicle.mode is None or vehicle.mode.name != "GUIDED") and not self.set_vehicle_mode(
            "GUIDED", should_stop
        ):
            return False

        # An explicit ARM button may already have armed this same vehicle.
        # Keep the authorised TAKEOFF checks; never request a duplicate ARM.
        if not vehicle.armed:
            if not self._wait(lambda: vehicle.is_armable, self.ARMABLE_TIMEOUT_S, should_stop, 0.5):
                return self._fail(t("El autopiloto no está listo para armar (pre-arm, GPS o EKF)"))

            decision = self.guard.request(cg.ARM)
            if not decision:
                return self._fail(decision.reason)
            vehicle.armed = True
            if not self._wait(lambda: vehicle.armed, self.ARM_TIMEOUT_S, should_stop):
                return self._fail(
                    t("El autopiloto no confirmó el armado (revisar mensajes PreArm)")
                )

        decision = self.guard.request(cg.TAKEOFF, altitude=float(altitude))
        if not decision:
            return self._fail(decision.reason)
        vehicle.simple_takeoff(float(altitude))
        climb_timeout = 15.0 + float(altitude) * 4.0

        def reached():
            alt = vehicle.location.global_relative_frame.alt
            return alt is not None and alt >= altitude * 0.95

        if not self._wait(reached, climb_timeout, should_stop, 0.5):
            return self._fail(
                t(
                    "No se alcanzó {altitude:.1f} m en {climb_timeout:.0f} s",
                    altitude=altitude,
                    climb_timeout=climb_timeout,
                )
            )
        print(f"[CMD] Altitud alcanzada: {vehicle.location.global_relative_frame.alt:.1f} m")
        self.current_mode = self.MODE_GUIDED_STATIONARY
        return True

    def _mission_reason(self, vehicle, plan_sha256, items, home=None):
        """Why a real drone must not keep or fly this plan; empty when it may. ``home`` is
        where it really stands, when it is about to take off."""
        if flown_plans.find(items, plan_sha256) is None:
            return t("Vuela antes este mismo .plan entero en el simulador")
        snap = self.snapshot()
        if snap.armed is not False:
            return t("La misión solo se sube con el vehículo desarmado")
        if self.observed_parameters.get("FENCE_ENABLE") != 1:
            return t("La valla del dron no está activada o no se ha leído")
        if not int(self.observed_parameters.get("FENCE_TYPE") or 0) & POLYGON_FENCE:
            return t("El dron no usa su valla de polígono")
        ceiling = self.observed_parameters.get("FENCE_ALT_MAX")
        points = [i for i in items[1:] if i[2] in mission_upload.POSITIONED]
        if ceiling is None or max(i[11] for i in points) > ceiling - FENCE_MARGIN_M:
            return t("La misión sube demasiado cerca del techo de la valla del dron")
        home = home or (items[0][9] / 1e7, items[0][10] / 1e7)
        route = [home, *((i[9] / 1e7, i[10] / 1e7) for i in points if i[9] or i[10])]
        if items[-1][2] == mp.NAV_RETURN_TO_LAUNCH:
            route.append(home)
        with mission_upload.MissionTransfer(vehicle, self.identity[:2], 1) as transfer:
            margin = fence.clearance(route, transfer.read())
        if margin < FENCE_MARGIN_M:
            return t(
                "La ruta queda a {margin:.1f} m de la valla del dron (mínimo {minimum:g} m)",
                margin=margin,
                minimum=FENCE_MARGIN_M,
            )
        return ""

    def upload_mission(self, plan):
        """Stores the plan in the autopilot and reads it back. It never arms nor starts it.

        A real drone only takes a plan flown whole in the simulator and inside its own fence."""
        vehicle = self.link.vehicle if self.link else None
        if not vehicle or self.identity is None:
            return self._fail(t("Sin vehículo"))
        self.last_error = ""
        self.mission_sha256, self.mission_items = None, []
        try:
            items = mission_upload.mission_items(plan, self.guard.site_ceiling_m)
            if self.real:
                reason = self._mission_reason(vehicle, plan.sha256, items)
                if reason:
                    return self._fail(reason)
                with mission_upload.MissionTransfer(vehicle, self.identity[:2]) as transfer:
                    previous = transfer.read()
                if len(previous) > 1:
                    flown_plans.backup(previous)
                self.guard.mission_check = lambda sent: (
                    "" if sent == items else t("La misión no es la comprobada")
                )
                decision = self.guard.request_upload(items, self.identity[0])
            else:
                decision = self.guard.request(cg.MISSION, mission=items)
            if not decision:
                return self._fail(decision.reason)
            with mission_upload.MissionTransfer(vehicle, self.identity[:2]) as transfer:
                transfer.upload(items)
                self.guard.end_mission()
                changed = mission_upload.differences(items, transfer.read())
        except (ValueError, TimeoutError, OSError) as exc:
            return self._fail(str(exc))
        finally:
            self.guard.end_mission()
        if changed:
            return self._fail(t("La misión guardada no coincide: ") + "; ".join(changed[:3]))
        self.mission_sha256, self.mission_items = plan.sha256, items
        return True

    def _start_reason(self, vehicle):
        """Why a real drone must not start its stored mission now; empty when it may."""
        reason = self.ready_check()
        if reason:
            return reason
        here = vehicle.location.global_relative_frame
        if here.lat is None or here.lon is None:
            return t("Sin posición del dron")
        first = self.mission_items[0]
        distance = distance_m((here.lat, here.lon), (first[9] / 1e7, first[10] / 1e7))
        if distance > MAX_FROM_HOME_M:
            return t(
                "El dron está a {distance:.0f} m de donde despega su plan (máximo {limit:g} m)",
                distance=distance,
                limit=MAX_FROM_HOME_M,
            )
        return self._mission_reason(
            vehicle, self.mission_sha256, self.mission_items, (here.lat, here.lon)
        )

    def start_mission(self, *, stop_event=None, closing_checker=None):
        """GUIDED → ARM → AUTO → start, after checking that the stored mission is still the
        uploaded one. From there the autopilot flies it: LAND and RTL stay available.

        A real drone is checked again just before, and the guard lets AUTO out only meanwhile."""
        try:
            return self._start_mission(stop_event, closing_checker)
        finally:
            self.guard.start_check = self.guard.start_closed

    def _start_mission(self, stop_event, closing_checker):
        vehicle = self.link.vehicle if self.link else None
        if not vehicle or self.identity is None:
            return self._fail(t("Sin vehículo"))
        self.last_error = ""

        def should_stop():
            return bool(
                (stop_event is not None and stop_event.is_set())
                or (closing_checker is not None and closing_checker())
            )

        session = self.guard.session
        if self.guard.state != cg.AUTHORIZED or session is None:
            return self._fail(t("Sesión de control no autorizada (solo monitorización)"))
        real = not session.simulation
        if real and not self.real:
            return self._fail(t("La misión de este dron no está comprobada para arrancar"))
        if vehicle.armed:
            return self._fail(t("La misión solo arranca desde tierra y desarmado"))
        if not self.mission_items:
            return self._fail(t("Sube antes la misión a este dron"))
        try:
            with mission_upload.MissionTransfer(vehicle, self.identity[:2]) as transfer:
                changed = mission_upload.differences(self.mission_items, transfer.read())
            if changed:
                self.mission_sha256, self.mission_items = None, []
                return self._fail(t("La misión guardada no coincide: ") + "; ".join(changed[:3]))
            reason = self._start_reason(vehicle) if real else ""
        except (ValueError, TimeoutError, OSError) as exc:
            return self._fail(str(exc))
        if reason:
            return self._fail(reason)
        if real:
            self.guard.start_check = lambda: ""
        self.stop_active_controller()
        if (vehicle.mode is None or vehicle.mode.name != "GUIDED") and not self.set_vehicle_mode(
            "GUIDED", should_stop
        ):
            return False
        if not self._wait(lambda: vehicle.is_armable, self.ARMABLE_TIMEOUT_S, should_stop, 0.5):
            return self._fail(t("El autopiloto no está listo para armar (pre-arm, GPS o EKF)"))
        decision = self.guard.request(cg.ARM)
        if not decision:
            return self._fail(decision.reason)
        vehicle.armed = True
        if not self._wait(lambda: vehicle.armed, self.ARM_TIMEOUT_S, should_stop):
            return self._fail(t("El autopiloto no confirmó el armado (revisar mensajes PreArm)"))
        if self._fly_stored_mission(vehicle, should_stop):
            return True
        if real and not should_stop():
            # Still on the ground with the motors on. The autopilot refuses this in the air.
            reason = self.last_error
            if self.guard.request(cg.DISARM):
                vehicle.armed = False
                self._wait(lambda: not vehicle.armed, 3.0, should_stop)
            self.last_error = reason
        return False

    def _fly_stored_mission(self, vehicle, should_stop):
        decision = self.guard.request(cg.AUTO)
        if not decision:
            return self._fail(decision.reason)
        vehicle.mode = VehicleMode("AUTO")
        if not self._wait(
            lambda: vehicle.mode is not None and vehicle.mode.name == "AUTO",
            self.MODE_CHANGE_TIMEOUT_S,
            should_stop,
        ):
            return self._fail(t("El autopiloto no confirmó el modo AUTO"))
        self.flight_watch = flown_plans.FlightWatch(self.mission_items, self.mission_sha256)
        decision = self.guard.request(cg.START)
        if not decision:
            return self._fail(decision.reason)
        mav = mavlink_constants()
        vehicle.send_mavlink(
            vehicle.message_factory.command_long_encode(
                *self.identity[:2], mav.MAV_CMD_MISSION_START, 0, 0, 0, 0, 0, 0, 0, 0
            )
        )

        def climbing():
            alt = vehicle.location.global_relative_frame.alt
            return alt is not None and alt >= 0.5

        if not self._wait(climbing, 15.0, should_stop):
            return self._fail(t("La misión no ha despegado"))
        self.current_mode = self.MODE_IDLE
        return True

    def land(self):
        """Pilot-requested landing (allowed also while the session is suspended)."""
        self.stop_active_controller()
        ok = self.set_vehicle_mode("LAND")
        if ok:
            self.current_mode = self.MODE_IDLE
        return ok

    def return_to_launch(self):
        self.stop_active_controller()
        ok = self.set_vehicle_mode("RTL")
        if ok:
            self.current_mode = self.MODE_IDLE
        return ok

    def return_speed(self):
        """The speed of the autopilot's own RTL in m/s, or the last one requested when unknown."""
        parameters = self.parameter_snapshot()
        try:
            speed = fc.converted(parameters, "RTL_SPEED_MS", "RTL_SPEED") or fc.converted(
                parameters, "WP_SPD", "WPNAV_SPEED"
            )
        except ValueError:
            speed = None
        return speed if speed and math.isfinite(speed) and speed > 0 else self.requested_speed_mps

    def hold(self):
        """Stop where it is to let another drone go by; resume() carries on with what it was doing.

        A mission (AUTO) waits in GUIDED and goes back to AUTO, where ArduCopter carries on from the
        same item; a route drawn here waits at its current point."""
        if self.guard.state != cg.AUTHORIZED:
            return self._fail(t("No se puede detener: sesión no autorizada"))
        vehicle = self.link.vehicle if self.link else None
        if vehicle is None or vehicle.mode is None or not self.trajectory_controller:
            return self._fail(t("Sin vehículo"))
        mode = vehicle.mode.name
        if mode == "AUTO":
            was = "AUTO"
            if not self.set_vehicle_mode("GUIDED"):
                return False
        elif mode == "GUIDED":
            was = "PATH" if self.current_mode == self.MODE_FOLLOW_TRAJECTORY else "GUIDED"
            if self.kb_controller:
                self.kb_controller.stop()
            self.trajectory_controller.is_active = False
        else:
            return self._fail(t("Modo {mode}: SafeFlight no lo detiene", mode=mode))
        self.current_mode = self.MODE_GUIDED_STATIONARY
        if not self.trajectory_controller.hold_current_position():
            return self._fail(t("No se pudo pedir que se quede en el sitio"))
        self.held = was
        return True

    def resume(self):
        """Carry on after hold(); nothing to do if the operator gave another order meanwhile."""
        was, self.held = self.held, None
        vehicle = self.link.vehicle if self.link else None
        if was is None or vehicle is None or vehicle.mode is None or vehicle.mode.name != "GUIDED":
            return True
        if self.guard.state != cg.AUTHORIZED:
            return self._fail(t("No se puede seguir: sesión no autorizada"))
        if was == "AUTO":
            decision = self.guard.request(cg.AUTO)
            if not decision:
                return self._fail(decision.reason)
            vehicle.mode = VehicleMode("AUTO")
            if not self._wait(
                lambda: vehicle.mode is not None and vehicle.mode.name == "AUTO",
                self.MODE_CHANGE_TIMEOUT_S,
                lambda: False,
            ):
                return self._fail(t("El autopiloto no confirmó el modo AUTO"))
            self.current_mode = self.MODE_IDLE
        elif was == "PATH":
            if not self.trajectory_controller.start():
                return self._fail(t("No se pudo seguir la ruta"))
            self.current_mode = self.MODE_FOLLOW_TRAJECTORY
        return True

    def land_at(self, lat, lon, alt, speed):
        """Fly to a landing point in GUIDED and land there: tick() sends LAND on arrival.

        This is not the autopilot's RTL, which always goes home. If the session stops being
        authorised on the way, the route stops as any other does and only LAND/RTL remain."""
        if self.guard.state != cg.AUTHORIZED:
            return self._fail(t("Vuelo al punto de aterrizaje bloqueado: sesión no autorizada"))
        vehicle = self.link.vehicle if self.link else None
        if vehicle is None or not self.trajectory_controller:
            return self._fail(t("Sin vehículo"))
        if (vehicle.mode is None or vehicle.mode.name != "GUIDED") and not self.set_vehicle_mode(
            "GUIDED"
        ):
            return False
        route = Trajectory(t("Punto de aterrizaje"))
        route.add_point(lat, lon, alt)
        previous = self.trajectory_controller.speed
        self.trajectory_controller.speed = speed
        try:
            ok = self.set_mode_trajectory(route)
        finally:
            self.trajectory_controller.speed = previous
        if ok:
            self.landing_target = (lat, lon)
        return ok

    # ------------------------------------------------------------ controllers
    def select_control_mode(self, control_mode):
        if control_mode not in (self.CONTROL_KEYBOARD, self.CONTROL_TRAJECTORY):
            print(f"Modo de control desconocido: {control_mode}")
            return False
        self.selected_control_mode = control_mode
        print(f"Modo de control seleccionado: {control_mode}")
        return True

    def start_selected_controller(self, trajectory=None):
        if self.selected_control_mode == self.CONTROL_KEYBOARD:
            return self.set_mode_infantil()
        if self.selected_control_mode == self.CONTROL_TRAJECTORY:
            return self.set_mode_trajectory(trajectory)
        return False

    def set_mode_infantil(self):
        if self.guard.state != cg.AUTHORIZED:
            return self._fail(t("Control por teclado bloqueado: sesión no autorizada"))
        if self.link and self.link.is_connected:
            if self.kb_controller is None:
                return False
            self.stop_active_controller()
            self.current_mode = self.MODE_MANUAL_KEYBOARD
            self.kb_controller.start()
            print("Control por teclado activado.")
            return True
        return False

    def set_mode_trajectory(self, trajectory):
        if self.guard.state != cg.AUTHORIZED:
            return self._fail(t("Trayectoria bloqueada: sesión no autorizada"))
        vehicle = self.link.vehicle if self.link else None
        if not vehicle or not self.trajectory_controller:
            return False
        mode = vehicle.mode.name if vehicle.mode else None
        if mode != "GUIDED":
            print(f"No se puede activar trayectoria en modo {mode or 'UNKNOWN'}")
            return False
        if trajectory is None or not getattr(trajectory, "points", None):
            print("No hay trayectoria válida para seguir.")
            return False
        self.stop_active_controller()
        position_age = self.gps_position_age_s()
        if position_age is None or position_age > 2:
            return self._fail(t("Posición antigua: no se prepara navegación"))
        if not self.trajectory_controller.hold_current_position():
            return self._fail(t("No se pudo solicitar posición actual antes de aplicar velocidad"))
        if not self.apply_navigation_speed(self.trajectory_controller.speed):
            return False
        self.trajectory_controller.load_trajectory(trajectory)
        if not self.trajectory_controller.start():
            return False
        self.current_mode = self.MODE_FOLLOW_TRAJECTORY
        print("Modo seguimiento de trayectoria activado.")
        return True

    def _handle_link_loss(self):
        """Heartbeat lost for a long time: never sends commands.

        Earlier versions sent LAND here. A command sent over a lost or
        degraded link is unreliable and could arrive late; recovery is left to
        the autopilot failsafes and to the RC pilot. The session is suspended
        so that only pilot-requested LAND/RTL can be sent.
        """
        print("[LINK] Pérdida de enlace: controladores detenidos, sin comandos automáticos.")
        self.guard.suspend(t("Pérdida de enlace"))
        self._stop_controllers_silently()
        self.current_mode = self.MODE_EMERGENCY

    # Kept for compatibility with older callers.
    _handle_emergency = _handle_link_loss

    def retain_link_on_ui_close(self, reason: str = "") -> bool:
        """Called when the UI page closes. True = keep this manager, its link and supervision alive.

        The link is kept when the vehicle reports ARMED or a control session exists: dropping it would leave the
        vehicle flying with no ground station attached. Controllers stop silently (no command) and an
        authorised session is suspended (LAND/RTL only). An idle, disarmed, monitor-only link is released.
        """
        vehicle = self.link.vehicle if self.link else None
        if vehicle is None:
            return False
        try:
            armed = bool(vehicle.armed)
        except Exception:
            armed = True  # unknown state is treated as flying
        if not armed and self.guard.state == cg.MONITOR:
            return False
        self._stop_controllers_silently()
        if self.current_mode in (self.MODE_MANUAL_KEYBOARD, self.MODE_FOLLOW_TRAJECTORY):
            self.current_mode = self.MODE_GUIDED_STATIONARY
        self.guard.suspend(
            t("Interfaz cerrada o recargada ({reason}) durante el vuelo", reason=reason)
        )
        return True

    def _stop_controllers_silently(self):
        if self.kb_controller:
            self.kb_controller.is_active = False
            self.kb_controller.pressed_keys.clear()
        if self.trajectory_controller:
            self.trajectory_controller.is_active = False

    def tick(self):
        """Bucle principal de lógica de control."""
        self.guard.tick()
        if self.guard.state != cg.AUTHORIZED:
            self.landing_target = None
            if self.current_mode in (self.MODE_MANUAL_KEYBOARD, self.MODE_FOLLOW_TRAJECTORY):
                self._stop_controllers_silently()
                self.current_mode = self.MODE_IDLE
            return
        if self.current_mode == self.MODE_MANUAL_KEYBOARD:
            if self.kb_controller and self.kb_controller.is_active:
                self.kb_controller.update()
        elif self.current_mode == self.MODE_FOLLOW_TRAJECTORY:  # noqa: SIM102
            if self.trajectory_controller and self.trajectory_controller.is_active:
                self.trajectory_controller.update()
                if getattr(self.trajectory_controller, "finished", False):
                    print("Trayectoria finalizada. Quedando en GUIDED_STATIONARY.")
                    self.current_mode = self.MODE_GUIDED_STATIONARY
                    if self.landing_target is not None:
                        self.land()

    def stop_active_controller(self):
        self.landing_target = None
        self.held = None
        if self.kb_controller:
            self.kb_controller.stop()
        if self.trajectory_controller:
            self.trajectory_controller.stop()
        try:
            guided = bool(
                self.link
                and self.link.vehicle
                and self.link.vehicle.mode
                and self.link.vehicle.mode.name == "GUIDED"
            )
        except Exception:
            guided = False
        self.current_mode = self.MODE_GUIDED_STATIONARY if guided else self.MODE_IDLE

    def set_speed(self, speed):
        self.requested_speed_mps = float(speed)
        if self.kb_controller:
            self.kb_controller.speed = speed
        if self.trajectory_controller:
            self.trajectory_controller.set_speed(speed)
            if self.trajectory_controller.is_active and self._applied_speed_mps != float(speed):  # noqa: SIM102
                if not self.apply_navigation_speed(speed):
                    self.trajectory_controller.stop()
