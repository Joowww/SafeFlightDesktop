"""SafeFlight's optional fleet view. All flight actions capture a vehicle and
connection generation before running in a worker. Selection cannot retarget
an action already in progress. Default single-drone UI is untouched.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import json
import os
from dataclasses import replace
from datetime import UTC, datetime

import flet as ft
import flet_map as fm
from PIL import Image

from safeflight import i18n
from safeflight.camera.virtual_photo_album import read_photo_report
from safeflight.config import offline_map
from safeflight.config.connection_profiles import ProfileStore, redact_url
from safeflight.config.map_view import MapFollower, MapViewStore, vehicle_position
from safeflight.fleet.fleet import Fleet, VehicleConfig
from safeflight.fleet.fleet_video import FleetVideo
from safeflight.i18n import t
from safeflight.link.isolated_connection import Endpoint
from safeflight.mission.trajectory import Trajectory
from safeflight.safety import command_guard as cg
from safeflight.supervisor.exchange import ExchangeReader
from safeflight.supervisor.fleet_adapter import SupervisorFleetAdapter
from safeflight.supervisor.mission import read_snapshot_file
from safeflight.supervisor.observation import document_relation, parse_observation
from safeflight.ui.connection_profiles_panel import ConnectionProfilesPanel
from safeflight.ui.live_video import LiveVideo
from safeflight.ui.replay_view import ReplayView
from safeflight.ui.screen import (
    ACCENT,
    COLORS,
    GLASS,
    LANDING_MAX_SPEED_MPS,
    MAX_VEHICLES,
    OFF,
    ScreenMixin,
    telemetry,
    vehicle_color,
)

_shared_fleet = None


class FleetApp(ScreenMixin):
    def __init__(self, page, fleet=None):
        global _shared_fleet
        if fleet is None:
            _shared_fleet = _shared_fleet or Fleet.load()
            fleet = _shared_fleet
        self.fleet, self.page = fleet, page
        self.adapter = SupervisorFleetAdapter(fleet)
        self.observation_adapter = SupervisorFleetAdapter(fleet)
        self.closed = False
        self.pending = {}
        self.videos, self.images, self.labels = {}, {}, {}
        # RTSP sources use the native player; its slot in each card never moves (ui/LiveVideo.py).
        self.live, self.media_slots, self.image_layers = {}, {}, {}
        # SITL virtual cameras publishing over RTSP (camera/live_camera.py), per vehicle.
        self.cameras = {}
        # Real cameras shown on request: closed until the operator opens them.
        self.open_cameras: set[str] = set()
        buffer = io.BytesIO()
        Image.new("RGB", (640, 360), "#121e30").save(buffer, "JPEG")
        self.placeholder = buffer.getvalue()
        page.title = "SafeFlight"
        i18n.apply_to_page(page)
        page.theme_mode = ft.ThemeMode.DARK
        page.on_disconnect = self.disconnected
        page.on_close = self.close
        if not page.web:
            page.window.prevent_close = True
            page.window.on_event = self.window_event
        self.message = ft.Text(
            t("Selecciona un vehículo y conecta su enlace."), color="#93c5fd", selectable=True
        )
        self.active_title = ft.Text(size=21, weight=ft.FontWeight.BOLD)
        self.status = ft.Text(selectable=True, size=12)
        self.global_status = ft.Text(size=12, color="#5eead4")
        self.return_status = ft.Text(size=12, selectable=True)
        self.speed_status = ft.Text(size=12, selectable=True)
        self.speed_input = ft.TextField(
            label=t("Consigna horizontal GUIDED (m/s)"),
            value="1.0",
            dense=True,
            on_change=lambda e: self.field_to_slider(self.speed_slider, e.control.value),
        )
        self.photo_data, self.photo_images, self.photo_labels = {}, {}, {}
        self.photo_attributions, self.photo_detail_buttons = {}, {}
        self.photo_load_generation = 0
        self.photo_cards = ft.Row(wrap=True, vertical_alignment=ft.CrossAxisAlignment.START)
        for key, session in fleet.vehicles.items():
            self.add_photo_card(key, session)
        self.photo_path = ft.TextField(
            label=t("Informe de fotografías virtuales (report.json)"), on_change=lambda e: None
        )
        self.photo_status = ft.Text(
            t("OFFLINE · sin fotografías importadas. AGL local no disponible."), selectable=True
        )
        self.replay_view = ReplayView(
            lambda *task: self.page.run_task(*task), names=lambda key: self.vehicle_name(key)
        )
        self.photo_view = ft.Column(
            expand=True,
            visible=False,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                ft.Text(
                    t("Fotografías virtuales · archivos externos"),
                    size=20,
                    weight=ft.FontWeight.BOLD,
                ),
                ft.Text(
                    t(
                        "Solo lectura. Estas imágenes no son vídeo ni telemetría LIVE y no autorizan vuelo."
                    ),
                    color="#fbbf24",
                ),
                self.photo_path,
                ft.Button(t("Cargar fotografías"), on_click=self.load_photos),
                self.photo_status,
                self.photo_cards,
            ],
        )
        self.markers, self.paths = fm.MarkerLayer(markers=[]), fm.PolylineLayer(polylines=[])
        # Saved initial view (as in --single); the map centres once on the selected drone's
        # first trustworthy position and follows it only while "Seguir dron" is on.
        self.map_view_store = MapViewStore().load()
        self.map_follower = MapFollower(follow=False)
        self.follow_key = None
        start = self.map_view_store.saved
        # A tile that failed is asked for again once it has left the screen.
        retry = fm.TileLayerEvictErrorTileStrategy.NOT_VISIBLE_RESPECT_MARGIN
        self.map = fm.Map(
            initial_center=fm.MapLatitudeLongitude(start.lat, start.lon)
            if start
            else fm.MapLatitudeLongitude(41.388, 2.169),
            initial_zoom=start.zoom if start else 17,
            on_tap=self.map_click,
            on_position_change=self.map_moved,
            expand=True,
            layers=[
                # Saved beforehand; seen where the map above has nothing (no internet).
                fm.TileLayer(
                    url_template=offline_map.url_template(), evict_error_tile_strategy=retry
                ),
                fm.TileLayer(
                    url_template="https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                    user_agent_package_name="org.safeflight.desktop",
                    evict_error_tile_strategy=retry,
                ),
                self.paths,
                self.markers,
            ],
        )
        self.draw = ft.Checkbox(
            label=t("Dibujar trayectoria del vehículo seleccionado"), value=False
        )
        self.ask_altitude = ft.Checkbox(label=t("Pedir la altura de cada punto"), value=False)
        self.waypoints = ft.TextField(
            label=t("Trayectoria GUIDED · una línea: lat, lon, altura (m)"),
            multiline=True,
            min_lines=3,
            max_lines=5,
            on_change=lambda e: None,
        )
        self.altitude = ft.TextField(
            label=t("Altura TAKEOFF / punto del mapa (1–{c:g} m)", c=fleet.site.ceiling_m),
            value="3",
            dense=True,
            on_change=lambda e: self.field_to_slider(self.altitude_slider, e.control.value),
        )
        self.supervisor_path = ft.TextField(
            label=t("Archivo de estado del supervisor TFG"), dense=True, on_change=lambda e: None
        )
        self.mission_import_status = ft.Text(t("Sin snapshot de misión importado"), selectable=True)
        exchange_directory = os.environ.get("TFG_SAFEFLIGHT_EXCHANGE_DIR", "")
        self.exchange_path = ft.TextField(
            label=t("Directorio de intercambio TFG"), value=exchange_directory, dense=True
        )
        self.exchange_reader = None
        self.exchange_status = ft.Text(
            t("Observación detenida · solo se lee current.json · sin autoridad ni LIVE"),
            selectable=True,
            size=12,
        )
        self.exchange_updates = 0
        if exchange_directory:
            try:
                self.exchange_reader = ExchangeReader(exchange_directory)
                self.exchange_status.value = t(
                    "Observación configurada por TFG_SAFEFLIGHT_EXCHANGE_DIR · esperando current.json"
                )
            except ValueError as exc:
                self.exchange_status.value = t("Intercambio RECHAZADO · ") + str(exc)
        self.mission_title = ft.Text(size=19, weight=ft.FontWeight.BOLD, selectable=True)
        self.mission_basis = ft.Text(selectable=True, size=12)
        self.mission_vehicle_cards = ft.Row(
            wrap=True, vertical_alignment=ft.CrossAxisAlignment.START
        )
        self.mission_timeline = ft.Text(selectable=True, size=12, font_family="Consolas")
        self.mission_view = ft.Column(
            expand=True,
            visible=False,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                ft.Text(
                    t("Misión del Supervisor · datos externos"), size=20, weight=ft.FontWeight.BOLD
                ),
                ft.Text(
                    t(
                        "SOLO LECTURA · sin autoridad local · ningún snapshot habilita ARM o TAKEOFF"
                    ),
                    color="#fbbf24",
                ),
                self.exchange_path,
                ft.Row(
                    wrap=True,
                    controls=[
                        ft.Button(t("Observar current.json"), on_click=self.start_exchange),
                        ft.Button(t("Detener observación"), on_click=self.stop_exchange),
                    ],
                ),
                self.exchange_status,
                self.supervisor_path,
                ft.Button(t("Cargar estado TFG (solo lectura)"), on_click=self.load_supervisor),
                self.mission_import_status,
                self.mission_title,
                self.mission_basis,
                self.mission_vehicle_cards,
                ft.Text(
                    t("Timeline de evidencias · timestamps originales"),
                    size=16,
                    weight=ft.FontWeight.BOLD,
                ),
                self.mission_timeline,
            ],
        )
        self._mission_render_key = None
        self.observation_path = ft.TextField(
            label=t("Directorio de observaciones TFG"), value=exchange_directory, dense=True
        )
        self.observation_reader = None
        self.observation_updates = 0
        self.observation_accepted_digest = None
        self.observation_status = ft.Text(
            t("Lector detenido · observation.json separado de current.json"),
            selectable=True,
            size=12,
        )
        if exchange_directory:
            try:
                self.observation_reader = ExchangeReader(
                    exchange_directory,
                    filename="observation.json",
                    document_parser=parse_observation,
                )
            except ValueError as exc:
                self.observation_status.value = t("Observación RECHAZADA · ") + str(exc)
        self.observation_title = ft.Text(
            t("Sin observaciones"), size=19, weight=ft.FontWeight.BOLD, selectable=True
        )
        self.observation_clock = ft.Text(selectable=True, size=12)
        self.observation_relation = ft.Text(selectable=True, size=12, color="#fbbf24")
        self.observation_selector = ft.Dropdown(
            label=t("Vehículo observado (solo consulta)"),
            options=[],
            dense=True,
            on_select=lambda e: self.select_observation(e.control.value),
        )
        self.observation_selected = None
        self.observation_widget_cache = {}
        self.observation_cards = ft.Row(wrap=True, vertical_alignment=ft.CrossAxisAlignment.START)
        self.observation_details = ft.Text(selectable=True, size=12)
        self.observation_markers, self.observation_paths = (
            fm.MarkerLayer(markers=[]),
            fm.PolylineLayer(polylines=[]),
        )
        self.observation_map = fm.Map(
            initial_center=fm.MapLatitudeLongitude(0, 0),
            initial_zoom=19,
            height=330,
            layers=[
                fm.TileLayer(
                    url_template="https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                    user_agent_package_name="org.safeflight.desktop",
                ),
                self.observation_paths,
                self.observation_markers,
            ],
        )
        self.observation_map_legend = ft.Text(
            t("Mapa: Esri World Imagery y proveedores · sin posiciones recibidas"), size=11
        )
        self.observation_center_pending = False
        self.observation_centered_run = None
        self.observation_centered_ids = set()
        self._observation_render_key = None
        self.observation_view = ft.Column(
            expand=True,
            visible=False,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                self.observation_title,
                ft.Text(
                    t(
                        "SOLO CONSULTA · no es una conexión operativa · las fotografías sintéticas no pertenecen a este vuelo"
                    ),
                    color="#fbbf24",
                    size=12,
                ),
                ft.Row(
                    wrap=True,
                    controls=[
                        ft.Container(width=400, content=self.observation_path),
                        ft.Button(t("Observar observation.json"), on_click=self.start_observation),
                        ft.Button(
                            t("Detener lector de observaciones"), on_click=self.stop_observation
                        ),
                    ],
                ),
                self.observation_status,
                self.observation_clock,
                self.observation_relation,
                ft.Row(
                    wrap=True,
                    controls=[
                        ft.Container(width=340, content=self.observation_selector),
                        ft.TextButton(
                            t("Centrar observaciones"), on_click=self.request_observation_center
                        ),
                    ],
                ),
                self.observation_map,
                self.observation_map_legend,
                self.observation_cards,
                self.observation_details,
            ],
        )
        self.manual_pad = ft.Row(
            wrap=True,
            controls=[
                ft.TextButton(label, on_click=lambda e, k=key: self.dispatch_manual(k))
                for label, key in [
                    (t("↑ Adelante"), "up"),
                    (t("↓ Atrás"), "down"),
                    (t("← Izquierda"), "left"),
                    (t("→ Derecha"), "right"),
                ]
            ],
        )
        # Keyboard flight of the selected drone (arrows, A/D yaw, W/S climb), as in --single.
        self.keyboard = ft.Switch(
            label=t("Teclado: flechas mueven, A/D giran, W/S suben y bajan"),
            value=False,
            on_change=self.toggle_keyboard,
        )
        self.keyboard_id = None
        self.pressed_keys = set()
        self.key_listener = ft.KeyboardListener(
            autofocus=True,
            content=ft.Container(width=0, height=0),
            on_key_down=self.key_down,
            on_key_up=self.key_up,
        )
        self.speed_slider = ft.Slider(
            min=0.1,
            max=5,
            divisions=49,
            value=1.0,
            label="{value} m/s",
            on_change=lambda e: self.slider_to_field(self.speed_input, e.control.value, 1),
        )
        self.altitude_slider = ft.Slider(
            min=1,
            max=fleet.site.ceiling_m,
            divisions=max(1, int(fleet.site.ceiling_m) - 1),
            value=3,
            label="{value} m",
            on_change=lambda e: self.slider_to_field(self.altitude, e.control.value, 0),
        )
        # Connection profiles (MK32 hotspot, 5G, custom) for the real drone, as in --single.
        self.profile_store = ProfileStore().load()
        self.profiles_panel = ConnectionProfilesPanel(
            store=self.profile_store,
            on_saved=self.profile_saved,
            on_message=lambda message, error: self.show(message),
            on_update=lambda: self.page.update(),
        )
        self.build_screen(page)
        overlay = getattr(page, "overlay", None)
        if overlay is not None:
            overlay.append(self.key_listener)
        # Flight buttons enabled only by the local guard (refresh); TAKEOFF opens the authorisation.
        self.normal_buttons = [self.mission_button]
        self.emergency_buttons = [self.rtl_button]
        for button in self.normal_buttons + self.emergency_buttons:
            button.disabled = True
        services = getattr(page, "services", None)
        if services is not None:
            self.file_picker = ft.FilePicker()
            services.append(self.file_picker)
        self.load_selected()
        for key, session in fleet.vehicles.items():
            if session.config.video_source.startswith(("rtsp://", "rtsps://")):
                self.attach_video(key, session.config.video_source)
        fleet.start()
        page.run_task(self.refresh)
        page.run_task(self.watch_exchange)
        page.run_task(self.watch_observation)

    def make_media_slot(self, key):
        self.labels[key] = ft.Text(key, color="#9aa4b2", size=11, selectable=True)
        self.images[key] = ft.Image(
            src=self.placeholder,
            expand=True,
            fit=ft.BoxFit.COVER,
            # Keep the last frame while the next one decodes; without a GPU the browser
            # decodes slower than frames arrive and would only ever show black.
            gapless_playback=True,
            semantics_label=t("Vídeo ") + key,
        )
        self.image_layers[key] = ft.Container(content=self.images[key], bgcolor="black")
        self.media_slots[key] = ft.Stack(
            expand=True, fit=ft.StackFit.EXPAND, controls=[self.image_layers[key]]
        )

    def attach_video(self, key, source):
        """'sim:' sources are drawn by FleetVideo; RTSP sources use the native player, except
        a real drone's camera while its flights are recorded: then FleetVideo reads the stream
        once and the same pictures are shown and recorded.

        A card's native player, once created, is never removed (that would break the
        client's player engine, see ui/LiveVideo.py): for a synthetic source it is paused
        and the synthetic picture is shown on top of it."""
        for old in (self.videos.pop(key, None), self.cameras.pop(key, None)):
            if old:
                old.close()
        if self.fleet.vehicles[key].config.real and key not in self.open_cameras:
            source = ""
        slot, image_layer = self.media_slots[key], self.image_layers[key]
        if source.startswith("nadir:"):
            source = self.start_virtual_camera(key)
            if key in self.videos:  # web: the browser shows its frames, it cannot play RTSP
                if key in self.live:
                    self.live[key].set_source(None)
                image_layer.visible = True
                self._update_control(image_layer)
                return
        web = bool(getattr(self.page, "web", False))
        if source.startswith(("rtsp://", "rtsps://")) and not web and not self.reads_video(key):
            image_layer.visible = False
            live = self.live.get(key)
            if live is None:
                live = self.live[key] = LiveVideo(
                    updater=self._update_control,
                    fit=ft.BoxFit.CONTAIN,
                    web=web,
                )
                slot.controls.insert(0, live.control)  # under the image layer, never moved again
                self._update_control(slot)  # the player is created once its slot is on the page
            else:
                self._update_control(image_layer)
            live.set_source(source)
        else:
            if key in self.live:
                self.live[key].set_source(None)
            self.images[key].src = self.placeholder
            image_layer.visible = True
            self._update_control(image_layer)
            if source:  # a real drone without a camera shows no picture, never a synthetic one
                video = self.videos[key] = FleetVideo(key, source)
                video.pose = self.pose_reader(key)
                video.start()

    def reads_video(self, key) -> bool:
        """Whether SafeFlight itself reads this drone's camera: a real drone whose flights
        are recorded."""
        return self.fleet.vehicles[key].config.real and self.video_mode(key) != OFF

    def pose_reader(self, key):
        from safeflight.camera.live_camera import session_pose

        def read(k=key):
            session = self.fleet.vehicles.get(k)
            return telemetry(session) if session else {}

        return session_pose(read)

    def start_virtual_camera(self, key):
        """Starts the SITL drone's virtual camera and returns the RTSP address it uses."""
        from safeflight.camera.live_camera import LiveCamera, rtsp_url

        camera = LiveCamera(key, self.pose_reader(key)).start()
        if getattr(self.page, "web", False):
            self.videos[key] = camera
        else:
            self.cameras[key] = camera
        return rtsp_url(key)

    @staticmethod
    def _update_control(control):
        # Not on the page yet: it is sent with the first page update.
        with contextlib.suppress(Exception):
            control.update()

    def selected(self):
        return self.fleet.vehicles[self.fleet.active_id]

    def add_photo_card(self, key, session):
        self.photo_images[key] = ft.Image(
            src=self.placeholder,
            width=320,
            height=240,
            fit=ft.BoxFit.CONTAIN,
            semantics_label=t("Fotografía virtual ") + key,
        )
        self.photo_labels[key] = ft.Text(
            t(
                "{key} · SYSID {system_id}\nImagen no disponible · AGL no observada",
                key=key,
                system_id=session.config.system_id,
            ),
            selectable=True,
            size=12,
        )
        self.photo_attributions[key] = ft.Text(size=11, selectable=True)
        self.photo_detail_buttons[key] = ft.TextButton(
            t("Metadatos ") + key,
            disabled=True,
            on_click=lambda e, k=key: self.show_photo_metadata(k),
        )
        self.photo_cards.controls.append(
            ft.Container(
                width=350,
                padding=12,
                border_radius=10,
                bgcolor="#172336",
                content=ft.Column(
                    tight=True,
                    controls=[
                        self.photo_labels[key],
                        self.photo_images[key],
                        self.photo_attributions[key],
                        self.photo_detail_buttons[key],
                    ],
                ),
            )
        )

    def show_photo_metadata(self, key):
        photo = self.photo_data.get(key)
        if photo:
            self.page.show_dialog(
                ft.AlertDialog(
                    title=ft.Text(t("Metadatos de fotografía · ") + key),
                    content=ft.Container(width=650, content=ft.Text(photo.label, selectable=True)),
                    actions=[ft.TextButton(t("Cerrar"), on_click=lambda e: self.page.pop_dialog())],
                )
            )

    def render_photos(self, reason=None):
        reason = reason or t("Imagen no disponible")
        for key, session in self.fleet.vehicles.items():
            photo = self.photo_data.get(key)
            if photo and photo.system_id != session.config.system_id:
                photo = None
                self.photo_data.pop(key, None)
                reason = t("Conflicto de SYSID con la configuración local")
            self.photo_images[key].src = (
                photo.image_bytes if photo and photo.image_bytes else self.placeholder
            )
            if photo:
                lines = photo.label.splitlines()
                # Identity, data class, observation time and AGL remain visible;
                # the complete provenance and digest have a separate dialog.
                self.photo_labels[key].value = "\n".join([*lines[:3], lines[3].split(" · ")[0]])
            else:
                self.photo_labels[key].value = t(
                    "{key} · SYSID {system_id}\n{reason} · AGL no observada",
                    key=key,
                    system_id=session.config.system_id,
                    reason=reason,
                )
            self.photo_attributions[key].value = (
                photo.attribution if photo and photo.image_bytes else ""
            )
            self.photo_detail_buttons[key].disabled = photo is None

    async def load_photos(self, e=None):
        from pathlib import Path

        self.photo_load_generation += 1
        generation = self.photo_load_generation
        self.photo_data = {}
        self.photo_status.value = t("OFFLINE · leyendo álbum; ninguna fotografía viva")
        self.render_photos(t("Cargando fotografías"))
        try:
            bindings = {key: s.config.system_id for key, s in self.fleet.vehicles.items()}
            data = await asyncio.to_thread(
                read_photo_report, Path(self.photo_path.value or ""), bindings
            )
            if generation != self.photo_load_generation or self.closed:
                return
            # Configuration may have changed while the worker read the album.
            if bindings != {key: s.config.system_id for key, s in self.fleet.vehicles.items()}:
                raise ValueError(t("La configuración local cambió durante la lectura"))
            self.photo_data = data
            self.photo_status.value = t(
                "OFFLINE · {len} capturas importadas · solo integridad local, no telemetría LIVE",
                len=len(data),
            )
            self.render_photos()
        except Exception as exc:
            if generation != self.photo_load_generation or self.closed:
                return
            self.photo_data = {}
            self.photo_status.value = t("Álbum RECHAZADO · ") + str(exc)
            self.render_photos(t("Imagen no disponible: álbum rechazado"))
        if not self.closed:
            self.page.update()

    def show(self, message):
        # The settings window covers the bar, so it repeats the message.
        self.message.value = self.setup_message.value = self.fleet_message.value = str(message)
        if not self.closed:
            self.page.update()

    def load_selected(self):
        s = self.selected()
        c = s.config
        self.active_title.value = c.name + f" · SYSID {c.system_id}"
        self.speed_input.value = str(
            s.manager.requested_speed_mps if s.manager.link else c.requested_speed_mps
        )
        self.waypoints.value = "\n".join(
            f"{p.x:.7f}, {p.y:.7f}, {p.z:g}" for p in s.trajectory.points
        )

    def field_to_slider(self, slider, text):
        with contextlib.suppress(ValueError):
            value = float(text)
            if slider.min <= value <= slider.max:
                slider.value = value
                self._update_control(slider)

    def profile_saved(self, profile):
        self.show(t("Perfil '{name}' guardado y seleccionado.", name=profile.name))
        self.render_cards()

    def slider_to_field(self, field, value, digits):
        field.value = f"{value:.{digits}f}"
        self._update_control(field)

    def toggle_keyboard(self, e=None):
        if not self.keyboard.value:
            self.release_keyboard()
            self.show(t("Teclado desactivado"))
            return
        s = self.selected()
        self.pressed_keys.clear()
        if not s.manager.set_mode_infantil():
            self.keyboard.value = False
            self.show(s.manager.last_error or t("Teclado: conecta y autoriza el dron antes"))
            return
        self.keyboard_id = s.config.vehicle_id
        self.show(t("Teclado activo en ") + self.keyboard_id)
        self.page.run_task(self.key_listener.focus)

    def release_keyboard(self):
        """Stops keyboard flight: keys released and a zero velocity sent once."""
        key, self.keyboard_id = self.keyboard_id, None
        self.pressed_keys.clear()
        self.keyboard.value = False
        session = self.fleet.vehicles.get(key) if key else None
        if session and session.manager.current_mode == session.manager.MODE_MANUAL_KEYBOARD:
            session.manager.stop_active_controller()

    def key_down(self, e):
        if self.keyboard_id:
            self.pressed_keys.add((e.key or "").strip().lower())
            self.push_keys()

    def key_up(self, e):
        if self.keyboard_id:
            self.pressed_keys.discard((e.key or "").strip().lower())
            self.push_keys()

    def push_keys(self):
        session = self.fleet.vehicles.get(self.keyboard_id)
        controller = session.manager.kb_controller if session else None
        if controller is not None:
            controller.set_pressed_keys(self.pressed_keys)

    def select_id(self, key):
        if self.keyboard_id and self.keyboard_id != key:
            self.release_keyboard()
        self.fleet.select(key)
        self.draw.value = False
        self.load_selected()
        self.show(t("Control manual seleccionado: ") + key)

    async def connect(self, e):
        key = self.fleet.active_id
        if key is None:
            raise ValueError(t("Selecciona un vehículo"))
        self.show(t("Conectando ") + key + "…")
        try:
            ok = await asyncio.to_thread(self.fleet.connect, key)
            self.show(
                key
                + (
                    t(" conectado · solo monitorización")
                    if ok
                    else " · " + (self.fleet.vehicles[key].fault or "")
                )
            )
        except Exception as exc:
            self.show(exc)

    async def disconnect(self, e):
        key = self.fleet.active_id
        if key is None:
            raise ValueError(t("Selecciona un vehículo"))
        await asyncio.to_thread(self.fleet.disconnect, key)
        self.show(t("Desconectado ") + key)

    def revoke(self, e):
        s = self.selected()
        s.stop_event.set()
        s.manager.guard.revoke(t("Revocación individual del operador"))
        s.manager._stop_controllers_silently()
        self.show(t("Revocada ") + s.config.vehicle_id)

    def authorize_simulator(self, s=None):
        """One click. CommandGuard itself checks what the operator used to confirm by hand:
        verified local simulator, expected vehicle, pre-arm and ground station failsafe."""
        s = s or self.selected()
        recovery = s.manager.snapshot().armed is True
        decision = self.fleet.authorize(
            s.config.vehicle_id,
            s.connection_id,
            [True] * 5,
            str(s.config.system_id),
            recovery_only=recovery,
        )
        self.show(
            s.config.vehicle_id
            + " · "
            + decision.reason
            + (t(" · solo LAND/RTL") if decision and recovery else "")
        )
        return bool(decision)

    def open_auth(self, e, takeoff=False, mission=None):
        """Simulator: one click. Real drone: the application shows what it has verified and
        one button confirms what only the pilot can see, and then takes off or flies ``mission``."""
        s = self.selected()
        if not s.config.real:
            self.authorize_simulator()
            return
        key, token = s.config.vehicle_id, s.connection_id
        recovery = s.manager.snapshot().armed is True
        rows = ft.Column(tight=True, spacing=8)
        error = ft.Text(color="#fb7185")

        def confirm(e):
            decision = self.fleet.authorize(
                key, token, [True] * 5, str(s.config.system_id), recovery_only=recovery
            )
            if not decision:
                error.value = decision.reason
                refresh()
                return
            self.page.pop_dialog()
            self.show(key + " · " + decision.reason + (t(" · solo LAND/RTL") if recovery else ""))
            if takeoff and not recovery and self.fleet.active_id == key:
                self.dispatch("TAKEOFF")
            elif mission and not recovery and self.fleet.active_id == key:
                self.dispatch("MISSION")

        if recovery or not (takeoff or mission):
            label = t("Confirmo y autorizar")
        else:
            label = t("Confirmo y volar la misión") if mission else t("Confirmo y despegar")
        accept = ft.Button(label, on_click=confirm)

        async def check_again(e):
            error.value = ""
            s.manager.request_provenance()  # read-only: asks for the parameters again
            await asyncio.sleep(1.5)
            refresh()

        def refresh():
            checks = [] if recovery else self.fleet.physical_checks(key)
            rows.controls = [
                ft.Row(
                    [
                        ft.Icon(
                            ft.Icons.CHECK_CIRCLE if c.ok else ft.Icons.CANCEL,
                            color="#22c55e" if c.ok else "#fb7185",
                            size=20,
                        ),
                        ft.Text(c.label + (f" · {c.detail}" if c.detail else ""), expand=True),
                    ]
                )
                for c in checks
            ]
            accept.disabled = not all(c.ok for c in checks)
            self.page.update()

        statement = (
            t("El dron ya está en marcha: solo se autorizan LAND y RTL.")
            if recovery
            else t(
                "Tengo el mando en la mano y puedo tomar el control. La zona está despejada y he revisado hélices y batería."
            )
        )
        if mission and not recovery:
            statement += "\n" + t(
                "Al confirmar, el dron arma, despega y vuela «{name}» en AUTO.",
                name=mission.source_name,
            )
        self.page.show_dialog(
            ft.AlertDialog(
                title=ft.Text(
                    t("Autorizar ") + key + f" · SYSID {s.config.system_id}" + t(" · DRON REAL")
                ),
                content=ft.Column(
                    tight=True,
                    width=540,
                    scroll=ft.ScrollMode.AUTO,
                    controls=[rows, ft.Text(statement, weight=ft.FontWeight.BOLD), error],
                ),
                actions=[
                    ft.TextButton(t("Cancelar"), on_click=lambda e: self.page.pop_dialog()),
                    ft.TextButton(t("Volver a comprobar"), on_click=check_again),
                    accept,
                ],
            )
        )
        refresh()

    def dispatch(self, kind, key=None, point=None, altitude=None):
        s = (
            self.fleet.vehicles[key] if key else self.selected()
        )  # Capture synchronously, before scheduling a worker.
        if s.config.vehicle_id in self.pending and kind not in (
            "LAND",
            "RTL",
            "LANDAT",
            "HOLD",
            "RESUME",
        ):
            self.show(s.config.vehicle_id + t(" · espera la confirmación de la orden pendiente"))
            return
        if kind in ("LAND", "RTL", "LANDAT", "HOLD"):
            s.stop_event.set()
        elif kind in ("TAKEOFF", "MISSION"):
            s.stop_event.clear()
        try:
            if altitude is None:
                altitude = float(self.altitude.value) if kind == "TAKEOFF" else 3.0
        except ValueError:
            self.show(t("Altura inválida"))
            return
        self.pending[s.config.vehicle_id] = kind
        self.fleet.log(s.config.vehicle_id, "PENDING", dict(command=kind, altitude=altitude))
        self.page.run_task(
            self.command, kind, s.config.vehicle_id, s.connection_id, altitude, s.trajectory, point
        )

    async def command(self, kind, key, token, altitude, trajectory, point=None):
        s = self.fleet.vehicles[key]
        manager, ok = s.manager, False
        try:
            ceiling = self.fleet.site.ceiling_m
            if kind == "TAKEOFF" and not math_finite_altitude(altitude, ceiling):
                raise ValueError(t("Altura 1–{c:g} m requerida", c=ceiling))

            def execute():
                with s.operation_lock:
                    if s.connection_id != token or s.manager is not manager:
                        return False
                    if kind == "TAKEOFF":
                        return manager.arm_and_takeoff_safe(
                            altitude, stop_event=s.stop_event, closing_checker=lambda: self.closed
                        )
                    if kind == "MISSION":
                        # Only the .plan that is still the drone's route; never one replaced
                        # by a route drawn on the map.
                        plan = self.active_plan(key)
                        if plan is None:
                            manager.last_error = t(
                                "La ruta del dron ya no es la del .plan: vuela la ruta dibujada"
                            )
                            return False
                        if manager.mission_sha256 != plan.sha256 and not manager.upload_mission(
                            plan
                        ):
                            return False
                        return manager.start_mission(
                            stop_event=s.stop_event, closing_checker=lambda: self.closed
                        )
                    if kind == "PATH":
                        return manager.set_mode_trajectory(trajectory)
                    if kind == "LAND":
                        return manager.land()
                    if kind == "RTL":
                        return manager.return_to_launch()
                    if kind == "HOLD":
                        return manager.hold()
                    if kind == "RESUME":
                        return manager.resume()
                    if kind == "LANDAT":
                        # Flying to the point needs an authorised session; if it cannot go
                        # there it comes down where it is, never somewhere unchecked.
                        speed = min(LANDING_MAX_SPEED_MPS, manager.return_speed())
                        if manager.land_at(*point, speed):
                            return True
                        reason = manager.last_error
                        manager.land()
                        manager.last_error = reason + t(" · aterriza donde está")
                        return False
                    if kind == "GUIDED":
                        return manager.set_vehicle_mode("GUIDED")
                    if kind == "ARM" and manager.guard.request(cg.ARM):
                        manager.link.vehicle.armed = True
                        return manager._wait(
                            lambda: manager.link.vehicle.armed, 8, s.stop_event.is_set
                        )
                    return False

            ok = await asyncio.to_thread(execute)
            if ok and kind in ("HOLD", "RESUME"):
                return True  # the separation message already says what happened
            if kind == "HOLD":
                # Not stopped: forget the wait, so the next refresh asks again.
                self.live_separation.waiting.pop(key, None)
            self.show(
                key
                + " · "
                + {
                    "LANDAT": t("aterrizaje en el punto"),
                    "HOLD": t("espera en el sitio"),
                    "RESUME": t("sigue"),
                }.get(kind, kind)
                + (t(" confirmado / enviado") if ok else " rechazado: " + manager.last_error)
            )
            return bool(ok)
        except Exception as exc:
            self.show(key + " · " + str(exc))
        finally:
            if (
                not ok
                and s.config.real
                and kind in ("TAKEOFF", "MISSION")
                and manager.snapshot().armed is False
            ):
                # It did not leave the ground: the next try asks for the pilot's yes again.
                manager.guard.revoke(t("Despegue o misión sin empezar"))
            if self.pending.get(key) == kind:
                self.pending.pop(key, None)
        return False

    async def apply_speed(self, e):
        s = self.selected()
        token = s.connection_id
        try:
            value = float(self.speed_input.value)
            if not 0.1 <= value <= 5:
                raise ValueError(t("Consigna 0.1–5 m/s"))

            def apply():
                with s.operation_lock:
                    if s.connection_id != token:
                        raise ValueError(t("Conexión sustituida"))
                    s.manager.set_speed(value)

            await asyncio.to_thread(apply)
            s.config = replace(s.config, requested_speed_mps=value)
            self.fleet.save()
            self.show(
                s.config.vehicle_id + t(" · consigna solicitada; comprobar ACK y velocidad medida")
            )
        except Exception as exc:
            self.show(exc)

    def dispatch_manual(self, direction):
        s = self.selected()
        self.page.run_task(self.manual, direction, s.config.vehicle_id, s.connection_id)

    async def manual(self, key, vehicle_id, token):
        s = self.fleet.vehicles[vehicle_id]
        if self.fleet.active_id != vehicle_id or s.connection_id != token:
            return
        if not s.manager.set_mode_infantil():
            self.show(s.manager.last_error)
            return
        controller = s.manager.kb_controller
        controller.set_pressed_keys({key})
        await asyncio.sleep(0.25)
        controller.stop()

    def stop_path(self, e):
        self.selected().manager.stop_active_controller()

    def assign_path(self, e):
        try:
            key = self.fleet.active_id
            if key is None:
                raise ValueError(t("Selecciona un vehículo"))
            points = [
                tuple(float(x.strip()) for x in line.split(","))
                for line in self.waypoints.value.splitlines()
                if line.strip()
            ]
            self.fleet.set_trajectory(key, points)
            self.fleet.save()
            self.show(t("Trayectoria GUIDED asignada a ") + key)
        except Exception as exc:
            self.show(exc)

    def clear_path(self, e):
        self.waypoints.value = ""
        self.assign_path(e)

    def map_click(self, e):
        if getattr(self, "placing_landing", False):
            self.add_landing(e.coordinates.latitude, e.coordinates.longitude)
            return
        if not self.draw.value:
            return
        p = e.coordinates
        if self.ask_altitude.value:
            self.ask_point_altitude(p.latitude, p.longitude)
        else:
            self.add_map_point(p.latitude, p.longitude, self.altitude.value)

    def map_moved(self, e):
        if getattr(e, "has_gesture", False) and self.map_follower.user_moved_map():
            self.show(t("Seguimiento desactivado al mover el mapa"))
            self.render_follow()

    def render_follow(self):
        self.follow_button.bgcolor = ACCENT if self.map_follower.follow else GLASS
        self._update_control(self.follow_button)

    async def toggle_follow(self, e=None):
        view = self.map_follower.set_follow(not self.map_follower.follow)
        self.render_follow()
        if not self.map_follower.follow:
            self.show(t("Seguimiento del dron desactivado"))
        elif view is None:
            self.show(t("Seguir dron: se centrará con su primer GPS 3D válido"))
        else:
            self.show(t("Siguiendo al dron seleccionado"))
            await self.center_map(view)

    async def center_map(self, view):
        """Moves the map; False while it is not mounted (retried on the next update)."""
        try:
            await self.map.center_on(
                point=fm.MapLatitudeLongitude(view.lat, view.lon), zoom=view.zoom
            )
            return True
        except Exception:
            return False

    async def follow_selected(self, key, position):
        if key != self.follow_key:
            self.map_follower.reset()  # a newly selected drone is centred once
            self.follow_key = key
        target = self.map_follower.update(position)
        if target is not None and not await self.center_map(target):
            self.map_follower.centred_on = None

    async def save_map_view(self, e=None):
        try:
            camera = await self.map.get_camera()
            self.map_view_store.save_view(
                camera.center.latitude, camera.center.longitude, camera.zoom
            )
            self.show(t("Vista guardada como ubicación inicial del mapa."))
        except Exception as exc:
            self.show(t("No se pudo guardar la vista del mapa: {exc}", exc=exc))

    async def save_offline_map(self, e=None):
        """Stores the map around the current view and the loaded trajectories."""
        try:
            centre = (await self.map.get_camera()).center
            points = [(centre.latitude, centre.longitude)]
            for session in self.fleet.vehicles.values():
                points += [(p.x, p.y) for p in session.trajectory.points]
            self.show(t("Guardando el mapa de la zona…"))
            stored, failed = await asyncio.to_thread(offline_map.save_area, points)
            self.show(
                t("Mapa incompleto: faltan {n} imágenes. Pulsa otra vez con internet.", n=failed)
                if failed
                else t("Mapa guardado: {n} imágenes. Ya se ve sin internet.", n=stored)
            )
        except Exception as exc:
            self.show(t("No se pudo guardar el mapa: {exc}", exc=exc))

    def clear_map_view(self, e=None):
        self.map_view_store.clear()
        self.show(t("Vista inicial eliminada: el mapa abrirá en la vista por defecto."))

    def add_map_point(self, lat, lon, altitude):
        try:
            points = [(w.x, w.y, w.z) for w in self.selected().trajectory.points]
            points.append((lat, lon, float(altitude)))
            self.fleet.set_trajectory(self.fleet.active_id, points)
            self.fleet.save()
            self.load_selected()
            self.page.update()
        except Exception as exc:
            self.show(exc)

    def ask_point_altitude(self, lat, lon):
        """Variable altitude: each clicked point asks for its own height."""
        value = ft.TextField(
            label=t("Altura de este punto (1–{c:g} m)", c=self.fleet.site.ceiling_m),
            value=self.altitude.value,
            autofocus=True,
        )

        def accept(e=None):
            self.page.pop_dialog()
            self.add_map_point(lat, lon, value.value)

        value.on_submit = accept
        self.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text(t("Nuevo punto")),
                content=ft.Column(
                    tight=True,
                    controls=[ft.Text(f"{lat:.6f}, {lon:.6f}", size=12), value],
                ),
                actions=[
                    ft.TextButton(t("Cancelar"), on_click=lambda e: self.page.pop_dialog()),
                    ft.TextButton(t("Añadir"), on_click=accept),
                ],
            )
        )

    async def save_trajectory(self, e=None):
        s = self.selected()
        if not s.trajectory.points:
            self.show(t("No hay puntos en la trayectoria actual."))
            return
        picker = getattr(self, "file_picker", None)
        if picker is None:
            self.show(t("Selector de archivos no disponible"))
            return
        payload = json.dumps(s.trajectory.to_dict(), indent=2).encode("utf-8")
        try:
            path = await picker.save_file(
                dialog_title=t("Guardar trayectoria"),
                file_name=f"{s.config.vehicle_id}_trayectoria.json",
                file_type=ft.FilePickerFileType.CUSTOM,
                allowed_extensions=["json"],
                src_bytes=payload if self.page.web else None,
            )
            if self.page.web:
                self.show(t("Trayectoria descargada correctamente."))
                return
            if not path:
                return
            with open(path, "wb") as target:
                target.write(payload)
            self.show(t("Trayectoria guardada correctamente."))
        except Exception as exc:
            self.show(t("Error al guardar archivo: {ex}", ex=exc))

    async def load_trajectory(self, e=None):
        picker = getattr(self, "file_picker", None)
        if picker is None:
            self.show(t("Selector de archivos no disponible"))
            return
        try:
            files = await picker.pick_files(
                dialog_title=t("Importar trayectoria"),
                with_data=bool(self.page.web),
                allow_multiple=False,
                file_type=ft.FilePickerFileType.CUSTOM,
                allowed_extensions=["json"],
            )
            if not files:
                return
            chosen = files[0]
            if self.page.web:
                data = chosen.bytes or b""
            else:
                with open(chosen.path, "rb") as source:
                    data = source.read()
            self.apply_trajectory_file(data)
            self.show(t("Trayectoria importada correctamente."))
        except Exception as exc:
            self.show(t("Error de archivo: {ex}", ex=exc))

    def apply_trajectory_file(self, data: bytes):
        """Trajectory files of --single: {"name", "points": [{"x": lat, "y": lon, "z": alt}]}."""
        trajectory = Trajectory.from_dict(json.loads(data.decode("utf-8")))
        points = [(p.x, p.y, p.z) for p in trajectory.points]
        if not points:
            raise ValueError(t("El archivo no tiene puntos"))
        self.fleet.set_trajectory(self.fleet.active_id, points)
        self.fleet.save()
        self.load_selected()

    def add_vehicle(self, e=None):
        try:
            if len(self.fleet.vehicles) >= MAX_VEHICLES:
                raise ValueError(t("Máximo {max} drones", max=MAX_VEHICLES))
            i = 1
            while f"drone_{i:02d}" in self.fleet.vehicles:
                i += 1
            config = VehicleConfig(
                f"drone_{i:02d}",
                t("Dron {i}", i=i),
                i,
                Endpoint(port=15759 + i),
                f"sim:drone_{i:02d}",
            )
            self.fleet.add(config)
            self.add_slot(config.vehicle_id, self.fleet.vehicles[config.vehicle_id])
            self.add_photo_card(config.vehicle_id, self.fleet.vehicles[config.vehicle_id])
            self.fleet.save()
            self.select_id(config.vehicle_id)
            self.render_cards()
            self.setup_layer.visible = True
            self.layout_screen()
            self.page.update()
        except Exception as exc:
            self.show(exc)

    async def load_supervisor(self, e=None):
        if getattr(self, "exchange_reader", None) is not None:
            self.stop_exchange()
        try:
            snapshot = await asyncio.to_thread(read_snapshot_file, self.supervisor_path.value)
            if "observation" in snapshot:
                raise ValueError(
                    t(
                        "Usa el lector independiente de observation.json; esta vista conserva la misión"
                    )
                )
            self.adapter.ingest(snapshot)
            self.mission_import_status.value = t(
                "Snapshot aceptado · integridad estructural comprobada · emisor no autenticado"
            )
            self._mission_render_key = None
            self.render_mission()
            self.show(
                t("Snapshot TFG cargado en solo lectura; el estado operativo local no cambia")
            )
        except Exception as exc:
            self.mission_import_status.value = (
                t("Snapshot RECHAZADO · ") + str(exc) + t(" · se conserva la última vista válida")
            )
            self.page.update()

    def start_exchange(self, e=None):
        try:
            reader = ExchangeReader(self.exchange_path.value)
            self.exchange_reader = reader
            self.exchange_status.value = t(
                "Observando current.json cada 2 s · emisor no autenticado · sin LIVE ni autoridad"
            )
        except ValueError as exc:
            self.exchange_reader = None
            self.exchange_status.value = t("Intercambio RECHAZADO · ") + str(exc)
        self.page.update()

    def stop_exchange(self, e=None):
        self.exchange_reader = None
        self.exchange_status.value = t("Observación detenida · última vista válida conservada")
        if not self.closed:
            self.page.update()

    async def poll_exchange_once(self):
        reader = self.exchange_reader
        if reader is None:
            return
        try:
            result = await asyncio.to_thread(reader.read)
            # A stopped/replaced reader cannot commit its in-flight result.
            if self.closed or reader is not self.exchange_reader:
                return
            if result.document is None:
                return  # unchanged bytes; retain any previous rejection
            self.adapter.ingest(result.document)
            self.exchange_updates += 1
            self.exchange_status.value = t(
                "Intercambio aceptado · actualización {exchange_updates} · {content} · SHA-256 {sha256}\n{access_note} · hash de consistencia, no autentica al productor · NO LIVE",
                exchange_updates=self.exchange_updates,
                content=result.document["exchange"]["content"],
                sha256=result.sha256,
                access_note=result.access_note,
            )
            self.mission_import_status.value = t(
                "Snapshot aceptado desde current.json · solo lectura"
            )
            self._mission_render_key = None
            self.render_mission()
            self.page.update()
        except Exception as exc:
            if not self.closed and reader is self.exchange_reader:
                self.exchange_status.value = (
                    t("Intercambio RECHAZADO · ")
                    + str(exc)[:300]
                    + t(" · se conserva la última vista válida")
                )
                self.page.update()

    async def watch_exchange(self):
        while not self.closed:
            await self.poll_exchange_once()
            await asyncio.sleep(2)

    def start_observation(self, e=None):
        try:
            self.observation_reader = ExchangeReader(
                self.observation_path.value,
                filename="observation.json",
                document_parser=parse_observation,
            )
            self.observation_status.value = t(
                "Observando observation.json cada 0,5 s · fuente externa sin autoridad"
            )
        except ValueError as exc:
            self.observation_reader = None
            self.observation_status.value = t("Observación RECHAZADA · ") + str(exc)
        self.page.update()

    def stop_observation(self, e=None):
        self.observation_reader = None
        self.observation_status.value = t(
            "Lector de observaciones detenido · la última vista caducará por su timestamp"
        )
        if not self.closed:
            self.page.update()

    async def poll_observation_once(self):
        reader = self.observation_reader
        if reader is None:
            return
        try:
            result = await asyncio.to_thread(reader.read)
            if self.closed or reader is not self.observation_reader:
                return
            if result.document is None:
                if (
                    self.observation_accepted_digest == result.sha256
                    and self.observation_status.value.startswith(t("Observación RECHAZADA · "))
                ):
                    self.observation_status.value = t(
                        "Observación sin cambios · archivo idéntico a la última vista válida · sin nueva aceptación"
                    )
                    self.page.update()
                return
            self.observation_adapter.ingest(result.document)
            self.observation_updates += 1
            self.observation_accepted_digest = result.sha256
            self.observation_status.value = t(
                "Observación aceptada · actualización {observation_updates} · hash de consistencia, emisor no autenticado",
                observation_updates=self.observation_updates,
            )
            self._observation_render_key = None
            self.render_observations()
            self.page.update()
        except FileNotFoundError:
            if not self.closed and reader is self.observation_reader:
                self.observation_status.value = (
                    t("Esperando observation.json · aún no publicado")
                    if self.observation_adapter.observation is None
                    else t(
                        "Observación NO DISPONIBLE · archivo ausente · última vista conservada con su antigüedad"
                    )
                )
                self.page.update()
        except Exception as exc:
            if not self.closed and reader is self.observation_reader:
                self.observation_status.value = (
                    t("Observación RECHAZADA · ")
                    + str(exc)[:240]
                    + t(" · última vista válida conservada")
                )
                self.page.update()

    async def watch_observation(self):
        while not self.closed:
            await self.poll_observation_once()
            await asyncio.sleep(0.5)

    def select_observation(self, key):
        self.observation_selected = key
        self._observation_render_key = None
        self.render_observations()
        self.page.update()

    def request_observation_center(self, e=None):
        self.observation_center_pending = True

    async def center_observations(self):
        view = self.observation_adapter.observation_view()
        points = [p for e in view["vehicles"] for p in e["trace"]] if view else []
        if points:
            lat = (min(p["lat"] for p in points) + max(p["lat"] for p in points)) / 2
            lon = (min(p["lon"] for p in points) + max(p["lon"] for p in points)) / 2
            await self.observation_map.move_to(
                destination=fm.MapLatitudeLongitude(lat, lon), zoom=19
            )
            self.observation_center_pending = False
            assert view is not None
            self.observation_centered_run = view["run_id"]
            self.observation_centered_ids = {
                e["vehicle_id"] for e in view["vehicles"] if e["trace"]
            }

    def render_observations(self):
        view = self.observation_adapter.observation_view()
        if view is None:
            return
        key = (
            view["run_id"],
            view["publication_timestamp"],
            int(view["publication_age_s"]),
            self.observation_selected,
            self.adapter.latest_timestamp,
        )
        if key == self._observation_render_key:
            return
        self._observation_render_key = key
        cls = view["source_class"]
        clock = view.get("replay_clock") or {}
        source = {
            "REPLAY": "REPLAY — ARDUPILOT SITL",
            "SYNTHETIC": t("SYNTHETIC — DATOS DE PRUEBA"),
            "LIVE": t("LIVE DECLARADO — EMISOR NO AUTENTICADO"),
        }[cls]
        self.observation_title.value = source + (
            t(" · CADUCADO") if view["stale"] else t(" · recepción de archivos")
        )
        self.observation_title.color = "#94a3b8" if view["stale"] else "#5eead4"
        self.observation_map_legend.value = (
            source
            + (t(" · CADUCADO") if view["stale"] else "")
            + t(
                " · Mapa: Esri World Imagery y proveedores · D1/drone_01, D2/drone_02, R1/rover_01. Trazas muestreadas; gris = posición histórica, no vigente."
            )
        )
        original = (
            clock.get("event_utc")
            or datetime.fromtimestamp(view["publication_timestamp"], UTC).isoformat()
        )
        self.observation_clock.value = t(
            "Vuelo original {original} · velocidad de reproducción {get}×\nÚltima publicación hace {publication_age_s:.1f} s · {value}",
            original=original,
            get=clock.get("speed", t("N/D")),
            publication_age_s=view["publication_age_s"],
            value=t("sin actualizaciones >5 s; datos caducados")
            if view["stale"]
            else t("REPLAY no es LIVE")
            if cls == "REPLAY"
            else t("fuente externa, sin autenticación"),
        )
        ids = [v["vehicle_id"] for v in view["vehicles"]]
        self.observation_selector.options = [
            ft.DropdownOption(
                k,
                text=k
                + f" · SYSID {next(v['sysid'] for v in view['vehicles'] if v['vehicle_id'] == k)}",
            )
            for k in ids
        ]
        if self.observation_selected not in ids:
            self.observation_selected = ids[0]
        self.observation_selector.value = self.observation_selected
        cards = []
        markers = []
        paths = []
        colors = {"drone_01": COLORS[0], "drone_02": COLORS[1], "rover_01": COLORS[2]}
        if not hasattr(self, "observation_widget_cache"):
            self.observation_widget_cache = {}
        for e in view["vehicles"]:
            name = e["vehicle_id"]
            color = colors.get(name, "#94a3b8")
            alt = e["altitudes"]
            widgets = self.observation_widget_cache.setdefault(name, {})
            freshness = (
                t("CADUCADO · valores del último documento")
                if e["stale"]
                else t("Observación recibida, no conexión local")
            )
            position = (
                e["position"]
                if e["field_classes"].get("position") == "OBSERVED" and not e["stale"]
                else None
            )
            historic = position is None
            point = position or (e["trace"][-1] if e["trace"] else None)
            if point:
                short = {"drone_01": "D1", "drone_02": "D2", "rover_01": "R1"}.get(name, name)
                if "marker" not in widgets:
                    widgets["marker"] = fm.Marker(
                        coordinates=fm.MapLatitudeLongitude(point["lat"], point["lon"]),
                        width=34,
                        height=34,
                        content=ft.Container(
                            border_radius=17,
                            alignment=ft.Alignment.CENTER,
                            on_click=lambda _, k=name: self.select_observation(k),
                            content=ft.Text(
                                short or "", size=12, weight=ft.FontWeight.BOLD, color="#09111f"
                            ),
                        ),
                    )
                marker = widgets["marker"]
                marker.coordinates = fm.MapLatitudeLongitude(point["lat"], point["lon"])
                marker.content.bgcolor = "#64748b" if historic else color
                marker.content.tooltip = (
                    name
                    + f" · SYSID {e['sysid']} · "
                    + (t("posición histórica") if historic else t("posición observada en ") + cls)
                )
                markers.append(marker)
            if len(e["trace"]) > 1:
                paths.append(
                    fm.PolylineMarker(
                        coordinates=[
                            fm.MapLatitudeLongitude(p["lat"], p["lon"]) for p in e["trace"]
                        ],
                        color=color,
                        stroke_width=3,
                    )
                )
            armed = t("N/D") if e["armed"] is None else t("SÍ") if e["armed"] else "NO"
            text = (
                t(
                    "{name} · SYSID {sysid} · {state}\n{freshness}\nModo {value} · Armado {armed} · batería {observation_number}\nVelocidad H {observation_number2} · V {observation_number3}\nAMSL {observation_number4} · HOME {observation_number5} · AGL {observation_number6}\n",
                    name=name,
                    sysid=e["sysid"],
                    state=e["state"],
                    freshness=freshness,
                    value=e["mode"] or t("N/D"),
                    armed=armed,
                    observation_number=observation_number(e.get("battery_percent"), "%"),
                    observation_number2=observation_number(e["horizontal_speed_mps"], " m/s"),
                    observation_number3=observation_number(e["vertical_up_mps"], " m/s"),
                    observation_number4=observation_number(alt["msl_m"], " m"),
                    observation_number5=observation_number(alt["relative_home_m"], " m"),
                    observation_number6=observation_number(alt["agl_m"], " m"),
                )
                + (
                    t("Posición {lat:.7f}, {lon:.7f}", lat=position["lat"], lon=position["lon"])
                    if position
                    else t("Posición vigente: N/D")
                )
                + t("\nTraza: {len} posiciones recibidas", len=len(e["trace"]))
            )
            if "card" not in widgets:
                widgets["text"] = ft.Text(size=12, selectable=True)
                widgets["card"] = ft.Container(
                    width=350,
                    padding=10,
                    bgcolor="#172336",
                    border_radius=8,
                    content=ft.Column(
                        tight=True,
                        controls=[
                            ft.TextButton(
                                t("Consultar ") + name,
                                on_click=lambda _, k=name: self.select_observation(k),
                            ),
                            widgets["text"],
                        ],
                    ),
                )
            widgets["text"].value = text
            widgets["text"].color = "#94a3b8" if e["stale"] else color
            cards.append(widgets["card"])
        self.observation_markers.markers, self.observation_paths.polylines = markers, paths
        self.observation_cards.controls = cards
        selected = next(e for e in view["vehicles"] if e["vehicle_id"] == self.observation_selected)
        relation = None
        if (
            self.adapter.source_document
            and self.observation_adapter.source_document
            and self.adapter.mission
        ):
            relation = document_relation(
                self.adapter.source_document, self.observation_adapter.source_document
            )
        record = self.adapter.mission_view()
        self.observation_relation.value = (
            t(
                "Registro histórico {state} · relación {status} · estados de observación independientes",
                state=record["state"],
                status=relation["status"],
            )
            if record and relation
            else t("Sin registro de misión relacionado; observación externa independiente")
        )
        selected_relation = (relation or {}).get("vehicles", {}).get(self.observation_selected, {})
        self.observation_details.value = t(
            "Consulta {vehicle_id} · procedencia {provenance} · COMPID {component}\nÚltima recepción ORIGINAL del vehículo {value} · edad de publicación del dato {publication_age_s:.1f} s\nEstado acreditado por el productor: {task_state} · evento {task_event_id}\nRelación con la misión: {get} · {get2}\nEnlace registrado {link} · errores {errors}\nAterrizaje {value2} · actitud NED/FRD en grados {value3}\nLa misión histórica y la observación del instante son evidencias distintas. El rover puede ser UNKNOWN aunque current.json diga COMPLETED; no se infiere finalización por aterrizar o llegar a la meta.\nLa fecha de publicación no es la fecha del vuelo. No se exporta tiempo individual por campo; no se inventa sincronización ni AGL.",
            vehicle_id=selected["vehicle_id"],
            provenance=selected["provenance"],
            component=selected["component"],
            value=selected["vehicle_event_utc"] or t("sin replay_clock"),
            publication_age_s=selected["publication_age_s"],
            task_state=selected["task_state"],
            task_event_id=selected["task_event_id"],
            get=selected_relation.get("relation", t("sin comparación")),
            get2=selected_relation.get("explanation", t("sin evidencia relacionada")),
            link=selected["link"],
            errors=selected["errors"],
            value2=selected.get("landed_state") or t("N/D"),
            value3=selected["attitude_deg"] if selected["attitude_deg"] is not None else t("N/D"),
        )
        known = {e["vehicle_id"] for e in view["vehicles"] if e["trace"]}
        if markers and (
            view["run_id"] != self.observation_centered_run
            or not known.issubset(getattr(self, "observation_centered_ids", set()))
        ):
            self.observation_center_pending = True

    def render_mission(self):
        view = self.adapter.mission_view()
        if view is None:
            self.mission_title.value = t("Snapshot sin extensión de misión")
            self.mission_basis.value = ""
            self.mission_vehicle_cards.controls = []
            self.mission_timeline.value = ""
            return
        key = (
            view["mission_id"],
            view["execution_id"],
            view["snapshot_timestamp"],
            int(view["age_s"]),
            tuple(
                (v["local_sysid"], v["sysid_conflict"], v["authorization_expired"])
                for v in view["vehicles"]
            ),
        )
        if key == self._mission_render_key:
            return
        self._mission_render_key = key
        self.mission_title.value = (
            f"{t(view['classification'])} · {view['state']} · {view['mission_id']}"
        )
        self.mission_title.color = "#fbbf24" if view["classification"] == "HISTÓRICA" else "#93c5fd"
        verification = view["run_verification"]
        verification_text = (
            t(
                "{status} · {checks} comprobaciones; fallos {failed_checks}",
                status=verification["status"],
                checks=verification["checks"],
                failed_checks=verification["failed_checks"],
            )
            if verification
            else t("sin registro de ejecución")
        )
        self.mission_basis.value = t(
            "Ejecución {value} · versión del plan {plan_version}\nDatos {data_kind} · planificación {planning_data_kind} · antigüedad {age_s:.0f} s · {value2}\nManifiesto SHA-256 {manifest_sha256}\nRetención {hold}\nVerificación declarada por el productor: {verification_text}\nSafeFlight comprueba el documento; no reverifica aquí los archivos del vuelo ni autentica al emisor.\nProcedencia {source}\nDependencias {dependencies}",
            value=view["execution_id"] or t("no iniciada"),
            plan_version=view["plan_version"],
            data_kind=view["data_kind"],
            planning_data_kind=view["planning_data_kind"],
            age_s=view["age_s"],
            value2="OBSOLETO" if view["stale"] else t("reciente, NO LIVE acreditado"),
            manifest_sha256=view["manifest_sha256"],
            hold=view["hold"],
            verification_text=verification_text,
            source=view["source"],
            dependencies=view["dependencies"],
        )
        cards = []
        for vehicle in view["vehicles"]:
            auth = vehicle["authorization"]
            plan = vehicle["plan"]
            conflict = (
                t(
                    "CONFLICTO SYSID: local {local_sysid} / externo {sysid}",
                    local_sysid=vehicle["local_sysid"],
                    sysid=vehicle["sysid"],
                )
                if vehicle["sysid_conflict"]
                else t("Sin conexión local registrada")
                if vehicle["local_sysid"] is None
                else t("Identidad local conservada")
            )
            info = (
                t(
                    "{vehicle_id} · SYSID {sysid} · {state}\nOrigen SYSID {sysid_source} · {conflict}\nRol {role} · {vehicle_class} · origen {source_vehicle_id}\nPlan {id}\nSHA-256 {sha256}\nPerfil {profile}\nEvidencia: {join}\nEstado fuente: {source_status}\nAutorización EXTERNA {status} · firmada {signed}\nVencimiento {value}",
                    vehicle_id=vehicle["vehicle_id"],
                    sysid=vehicle["sysid"],
                    state=vehicle["state"],
                    sysid_source=vehicle["sysid_source"],
                    conflict=conflict,
                    role=vehicle["role"],
                    vehicle_class=vehicle["vehicle_class"],
                    source_vehicle_id=vehicle["source_vehicle_id"],
                    id=plan["id"],
                    sha256=plan["sha256"],
                    profile=plan["profile"],
                    join="; ".join(vehicle["state_basis"]),
                    source_status=vehicle["source_status"],
                    status=auth["status"],
                    signed=auth["signed"],
                    value=auth["valid_until"] or t("sin autorización vigente"),
                )
                + (t(" · VENCIDA") if vehicle["authorization_expired"] else "")
                + t(
                    "\nProblemas {problems}\nSolo informativa: no habilita comandos locales",
                    problems=auth["problems"],
                )
            )
            cards.append(
                ft.Container(
                    width=350,
                    padding=12,
                    bgcolor="#172336",
                    border_radius=10,
                    content=ft.Text(
                        info,
                        selectable=True,
                        size=12,
                        color="#fb7185" if vehicle["sysid_conflict"] else None,
                    ),
                )
            )
        self.mission_vehicle_cards.controls = cards
        self.mission_timeline.value = "\n".join(
            f"{e['at']} · {e['source']} · {e['vehicle_id'] or t('misión')} · {e['kind']} · {e['status']}"
            for e in view["events"]
        )

    async def refresh(self):
        while not self.closed:
            try:
                markers, paths = [], []
                for i, (key, s) in enumerate(self.fleet.vehicles.items()):
                    color = vehicle_color(i)
                    snap = s.manager.snapshot()
                    tc = s.manager.trajectory_controller
                    progress = tc.get_status() if tc else {}
                    armed_text = (
                        "ARM"
                        if snap.armed is True
                        else "DISARM"
                        if snap.armed is False
                        else t("ARMADO DESCONOCIDO")
                    )
                    self.labels[key].value = t(
                        "SYSID {value} · {value2} · {armed_text}\npuntos {get}/{len} · {state}",
                        value=snap.system_id or s.config.system_id,
                        value2=snap.mode or t("SIN ENLACE"),
                        armed_text=armed_text,
                        get=progress.get("current_index", 0),
                        len=len(s.trajectory.points),
                        state=s.manager.guard.state,
                    )
                    live = self.live.get(key)
                    if live is not None:
                        # Also while a synthetic source is shown: it applies the pending pause.
                        await live.poll_once()
                    if (
                        key in self.videos
                    ):  # synthetic source (the card's player, if any, is paused)
                        video = self.videos[key]
                        video_state = video.snapshot()
                        self.labels[key].value += (
                            t("\nVídeo: ") + video_state["status"] + " · " + video_state["source"]
                        )
                        frame = video.display_frame()
                        self.images[key].src = (
                            base64.b64decode(frame) if frame else self.placeholder
                        )
                    elif live is not None:
                        video_state = live.snapshot()
                        reason = " · " + video_state.reason if video_state.reason else ""
                        self.labels[key].value += (
                            t("\nVídeo: ")
                            + video_state.label.upper()
                            + reason
                            + " · "
                            + redact_url(s.config.video_source)
                        )
                    vehicle = s.manager.link.vehicle if s.manager.link else None
                    fresh = (
                        snap.connected
                        and snap.heartbeat_age_s is not None
                        and snap.heartbeat_age_s <= cg.HEARTBEAT_MAX_AGE_S
                        and not s.fault
                    )
                    age = (
                        f"{snap.heartbeat_age_s:.1f}s" if snap.heartbeat_age_s is not None else "—"
                    )
                    alt = vehicle.location.global_relative_frame.alt if vehicle and fresh else None
                    alt_text = f"{alt:.1f}m" if alt is not None else "—"
                    state = progress
                    battery = getattr(vehicle, "battery", None) if vehicle else None
                    level = getattr(battery, "level", None)
                    self.labels[key].value += t(
                        "\nBatería {value} · {value2} · último WP {get}",
                        value=str(level) + "%" if level is not None and level >= 0 else t("N/D"),
                        value2="COMPLETADA"
                        if state.get("finished")
                        else "NAVEGANDO"
                        if state.get("is_active")
                        else t("EN ESPERA"),
                        get=state.get("current_index", 0),
                    )
                    self.labels[
                        key
                    ].value += f"\n{t('ENLACE VIGENTE') if fresh else t('SIN TELEMETRÍA VIGENTE')} · ALT {alt_text} · HB {age}"
                    if vehicle and fresh and snap.armed is False:
                        self.labels[key].value += " · PRE-ARM " + (
                            t("LISTO") if vehicle.is_armable else t("NO LISTO")
                        )
                    if vehicle:
                        loc = vehicle.location.global_relative_frame
                        position = vehicle_position(
                            loc.lat, loc.lon, snap.gps_fix, s.manager.gps_position_age_s()
                        )
                        if position is not None:
                            data = telemetry(s) | {"position": (loc.lat, loc.lon)}
                            markers.append(self.marker(i, key, data))
                            if key == self.fleet.active_id:
                                await self.follow_selected(key, position)
                    points = [fm.MapLatitudeLongitude(p.x, p.y) for p in s.trajectory.points]
                    if points:
                        paths.append(
                            fm.PolylineMarker(coordinates=points, color=color, stroke_width=4)
                        )
                markers.extend(self.landing_markers())
                self.markers.markers, self.paths.polylines = markers, paths
                for key, external in self.adapter.external.items():
                    position = external["position"]
                    if position:
                        markers.append(
                            fm.Marker(
                                coordinates=fm.MapLatitudeLongitude(
                                    position["lat"], position["lon"]
                                ),
                                width=150,
                                height=35,
                                content=ft.Container(
                                    bgcolor="#94a3b8",
                                    padding=4,
                                    content=ft.Text("TFG " + key, color="#09111f"),
                                ),
                            )
                        )
                    points = [
                        fm.MapLatitudeLongitude(p["lat"], p["lon"]) for p in external["trajectory"]
                    ]
                    if points:
                        paths.append(
                            fm.PolylineMarker(coordinates=points, color="#94a3b8", stroke_width=2)
                        )
                    if key in self.labels:
                        state = self.adapter.external_view(key)
                        if state is None:
                            continue
                        self.labels[key].value += (
                            t("\nTFG EXTERNO · ")
                            + t(state["classification"])
                            + " · "
                            + external["state"]
                            + (t(" · ANTIGUO") if state["stale"] else t(" · solo lectura, no LIVE"))
                        )
                if self.mission_view.visible:
                    self.render_mission()
                if self.observation_view.visible:
                    self.render_observations()
                    if self.observation_center_pending:
                        await self.center_observations()
                s = self.selected()
                stats = s.manager.measured_speed()
                h = stats["horizontal_mps"]
                v = stats["vertical_up_mps"]
                self.speed_status.value = (
                    t("H medida {h:.2f} m/s · V {v:+.2f} m/s", h=h, v=v)
                    if h is not None
                    else t("Velocidad medida: N/D")
                ) + t(
                    " · consigna {requested_speed_mps:g} m/s · {request_state}",
                    requested_speed_mps=s.manager.requested_speed_mps,
                    request_state=stats["request_state"],
                )
                if stats["sustained"]:
                    self.speed_status.value += t(" · EXCESO SOSTENIDO")
                prediction = s.manager.return_forecast(
                    max((p.z for p in s.trajectory.points), default=0), s.config.validated_ceiling_m
                )
                self.return_status.value = (
                    (
                        t(
                            "RTL previsto {relative_target_m:.1f} m HOME · ascenso {climb_m:.1f} m · cota conservadora {conservative_upper_m:.1f} m",
                            relative_target_m=prediction.relative_target_m,
                            climb_m=prediction.climb_m,
                            conservative_upper_m=prediction.conservative_upper_m,
                        )
                        if prediction.known
                        else t("RTL DESCONOCIDO")
                    )
                    + "\n"
                    + prediction.reason
                )
                self.return_status.color = (
                    "#fb7185"
                    if not prediction.compatible or (prediction.climb_m or 0) > 2
                    else "#93c5fd"
                )
                armed = sum(
                    x.manager.snapshot().armed is True for x in self.fleet.vehicles.values()
                )
                self.global_status.value = t(
                    "Flota operativa local: {len} vehículos · {armed} armados · órdenes pendientes: {value}",
                    len=len(self.fleet.vehicles),
                    armed=armed,
                    value=self.pending or t("ninguna"),
                )
                self.status.value = s.manager.guard.status_text() + (
                    "\n" + s.fault if s.fault else ""
                )
                if self.keyboard_id:
                    kb = self.fleet.vehicles.get(self.keyboard_id)
                    if (
                        kb is None
                        or kb.manager.guard.state != cg.AUTHORIZED
                        or kb.manager.current_mode != kb.manager.MODE_MANUAL_KEYBOARD
                    ):
                        self.release_keyboard()
                self.render_screen()
                authorized = s.manager.guard.state == cg.AUTHORIZED and not (
                    s.manager.guard.session and s.manager.guard.session.recovery_only
                )
                for button in self.normal_buttons:
                    button.disabled = not authorized
                for button in self.emergency_buttons:
                    button.disabled = s.manager.guard.state != cg.AUTHORIZED
                self.page.update()
            except Exception as exc:
                if not self.closed:
                    self.message.value = t("Actualización: ") + str(exc)
                    with contextlib.suppress(Exception):
                        self.page.update()
            await asyncio.sleep(0.25)

    def disconnected(self, e=None):
        """The browser left (closed tab, reload, lost network): authorisations are revoked
        and trajectories stop, but the screen keeps running for when it reconnects."""
        self.release_keyboard()
        self.fleet.detach_ui()
        self.message.value = t("El navegador se desconectó: autorización revocada")

    def close(self, e=None):
        if self.closed:
            return
        self.closed = True
        self.fleet.detach_ui()
        for video in [*self.videos.values(), *self.cameras.values()]:
            video.close()
        for live in self.live.values():
            live.close()

    async def window_event(self, event):
        if event.type != ft.WindowEventType.CLOSE:
            return
        # A native window close would also end the Python host and its links.
        # Keep the window/host alive while a connected vehicle is armed or its
        # armed state cannot be established. No new authorisation is granted.
        unsafe = any(
            s.manager.link
            and s.manager.link.is_connected
            and s.manager.snapshot().armed is not False
            for s in self.fleet.vehicles.values()
        )
        if unsafe:
            self.fleet.detach_ui()
            self.show(
                t(
                    "Cierre bloqueado: vehículo armado o estado desconocido; enlaces conservados, sesiones revocadas. Autoriza recuperación LAND/RTL."
                )
            )
            return
        self.close()
        # Native players are disposed before the client exits (see LiveVideo.release).
        try:
            await asyncio.gather(*(live.release() for live in self.live.values()))
        finally:
            await self.page.window.destroy()


def math_finite_altitude(value, ceiling=10):
    import math

    return math.isfinite(value) and 1 <= value <= ceiling


def observation_number(value, unit=""):
    return t("N/D") if value is None else f"{value:g}" + unit


def main(page):
    FleetApp(page)
