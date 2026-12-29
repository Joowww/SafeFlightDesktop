"""Main screen: map with the drones, the selected drone's camera, the fleet grid
and the ☰ setup sheet (one card per drone, fleet actions on the right).

Video players are created once in a fixed slot and never moved (ui/live_video.py):
each drone's slot lives in one layer and only its geometry changes between the
camera over the map, its tile in the fleet grid and hidden.
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import time
from collections import deque
from dataclasses import replace
from typing import Any

import flet as ft
import flet.canvas as cv
import flet_charts as fch
import flet_map as fm

from safeflight.config.app_paths import user_config_dir
from safeflight.config.connection_profiles import builtin_default, redact_url
from safeflight.config.map_view import distance_m, valid_coordinates
from safeflight.fleet import simulator
from safeflight.fleet.fleet import Fleet, VehicleConfig
from safeflight.i18n import t
from safeflight.link import flight_conditions as fc
from safeflight.link.battery import (
    DISAGREEMENT,
    HOME,
    LAND,
    NORMAL,
    POINT,
    RETURN,
    WARNING,
    ChargeEstimate,
    ReturnLadder,
    TimeLeft,
    cell_count,
    choose_return,
    fits,
    return_point,
    return_seconds,
)
from safeflight.link.isolated_connection import Endpoint
from safeflight.mission import live_separation as ls
from safeflight.mission import mission_plan as mplan
from safeflight.mission import separation
from safeflight.mission import sitl_result as sitl
from safeflight.safety import command_guard as cg
from safeflight.safety import site_profile as sp
from safeflight.safety import sitl_trust
from safeflight.video import ar_overlay
from safeflight.video import ar_projection as arp

BG, PANEL, PANEL2, LINE = "#0e1116", "#161b22", "#1d232c", "#2a323d"
TEXT, MUTED = "#e6e9ee", "#9aa4b2"
ACCENT, OK, WARN, BAD = "#3b82f6", "#22c55e", "#f59e0b", "#ef4444"
GLASS = "#E00E1116"
COLORS = ["#38bdf8", "#f472b6", "#facc15", "#a78bfa", "#fb923c", "#34d399"]
MAX_VEHICLES = 6
READY_TIMEOUT_S = 90  # a simulator just started needs GPS and EKF before it can arm
MAX_FROM_HOME_M = 50  # between a simulated drone and its plan's take-off place
ALT_SAMPLES = 120  # one per second: the last two minutes
LANDING_MAX_SPEED_MPS = 5.0  # the command guard refuses faster speed requests
OFF, RECORD, QUICK = "off", "record", "quick"
# Lens of a real drone's camera, for the quick mosaic (camera/orthomosaic.py REAL_LENSES).
LENS_CHOICES = (
    ("imx708", t("Cámara IMX708 normal (66°)")),
    ("imx708_wide", t("Cámara IMX708 gran angular (102°)")),
    ("", t("No sé qué cámara: ortomosaico con las dos")),
)
VIDEO_MODES = (
    (OFF, t("Solo ver, sin grabar")),
    (RECORD, t("Grabar el vídeo del vuelo")),
    (QUICK, t("Grabar y ortomosaico rápido (del vídeo)")),
)

CAM_W, CAM_H, CAM_RIGHT, CAM_BOTTOM = 380, 214, 20, 96
PAD, HEADER, GAP = 20, 52, 14
DEFAULT_SIZE = (1366, 768)
TILE_ROW_H = 24
SITL, REAL = "sitl", "real"


def mk32_link():
    """MAVLink of the MK32 hotspot profile."""
    profile = builtin_default("mk32-hotspot")
    return profile.mavlink_connection_string() if profile else ""


def mk32_video():
    profile = builtin_default("mk32-hotspot")
    return profile.video.rtsp_url if profile else ""


def vehicle_color(index):
    return COLORS[index % len(COLORS)]


def endpoint_text(endpoint):
    return f"{endpoint.transport}:{endpoint.host}:{endpoint.port}"


def parse_endpoint(text, previous):
    parts = text.strip().split(":")
    if len(parts) != 3 or not parts[2].isdigit():
        raise ValueError(t("MAVLink: usa tcp:127.0.0.1:5760 o udp:127.0.0.1:14550"))
    transport, host, port = parts
    local_port = previous.local_port if transport == "udp" else 0
    return Endpoint(transport, host, int(port), local_port)


def split_plan(plan, count):
    """Contiguous share of the plan's waypoints for each drone, in order."""
    points = [
        (item.lat, item.lon, item.relative_alt)
        for item in plan.waypoints
        if item.command in (mplan.NAV_WAYPOINT, mplan.NAV_SPLINE_WAYPOINT)
        and item.relative_alt is not None
    ]
    if not points:
        raise ValueError(t("El .plan no tiene puntos de paso con altura relativa"))
    if count > len(points):
        raise ValueError(
            t("Hay más drones ({count}) que puntos de paso ({len})", count=count, len=len(points))
        )
    size = math.ceil(len(points) / count)
    return [points[i * size : (i + 1) * size] for i in range(count)]


def same_points(first, second) -> bool:
    return len(first) == len(second) and all(
        abs(a[0] - b[0]) < 1e-7 and abs(a[1] - b[1]) < 1e-7 and abs(a[2] - b[2]) < 1e-3
        for a, b in zip(first, second, strict=True)
    )


def glass(content, **kwargs):
    return ft.Container(
        content=content,
        bgcolor=GLASS,
        border=ft.Border.all(1, LINE),
        **kwargs,
    )


def icon_button(icon, tooltip, on_click, size=52):
    return ft.Container(
        width=size,
        height=size,
        border_radius=14,
        bgcolor=GLASS,
        border=ft.Border.all(1, LINE),
        alignment=ft.Alignment.CENTER,
        tooltip=tooltip,
        on_click=on_click,
        content=ft.Icon(icon, color=TEXT, size=22),
    )


def button(text, on_click, bgcolor=PANEL2, color=TEXT, icon=None, width=None):
    return ft.Button(
        content=text,
        icon=icon,
        on_click=on_click,
        width=width,
        height=44,
        style=ft.ButtonStyle(
            bgcolor=bgcolor,
            color=color,
            icon_color=color,
            shape=ft.RoundedRectangleBorder(radius=12),
            side=ft.BorderSide(1, bgcolor if bgcolor != PANEL2 else LINE),
            text_style=ft.TextStyle(weight=ft.FontWeight.BOLD),
        ),
    )


def field(label, value, *, width=None, expand=None, disabled=False):
    return ft.TextField(
        label=label,
        value=value,
        dense=True,
        width=width,
        expand=expand,
        disabled=disabled,
        text_style=ft.TextStyle(font_family="Consolas", size=13),
        bgcolor=PANEL,
        on_change=lambda e: None,
    )


def telemetry(session):
    """What the screen shows for one drone; None where the link does not say."""
    snap = session.manager.snapshot()
    vehicle = session.manager.link.vehicle if session.manager.link else None
    fresh = (
        bool(snap.connected)
        and snap.heartbeat_age_s is not None
        and snap.heartbeat_age_s <= cg.HEARTBEAT_MAX_AGE_S
        and not session.fault
    )
    data: dict[str, Any] = dict(
        fresh=fresh,
        armed=snap.armed,
        mode=snap.mode,
        heartbeat=snap.heartbeat_age_s,
        battery=None,
        voltage=None,
        current=None,
        alt=None,
        speed=None,
        climb=None,
        home=None,
        sats=None,
        heading=None,
        position=None,
        velocity=None,
    )
    if vehicle is None:
        return data
    battery = getattr(vehicle, "battery", None)
    level = getattr(battery, "level", None)
    data["battery"] = level if level is not None and level >= 0 else None
    voltage = getattr(battery, "voltage", None)
    data["voltage"] = voltage if voltage and voltage < 65 else None  # 65.535: not measured
    data["current"] = getattr(battery, "current", None)
    if fresh:
        loc = vehicle.location.global_relative_frame
        data["alt"] = loc.alt
        data["speed"] = getattr(vehicle, "groundspeed", None)
        data["sats"] = getattr(getattr(vehicle, "gps_0", None), "satellites_visible", None)
        data["heading"] = getattr(vehicle, "heading", None)
        if loc.lat is not None and loc.lon is not None:
            data["position"] = (loc.lat, loc.lon)
        velocity = getattr(vehicle, "velocity", None)
        if velocity and len(velocity) == 3 and velocity[2] is not None:
            data["climb"] = -velocity[2]  # NED: down is positive
        if velocity and len(velocity) == 3 and None not in velocity[:2]:
            data["velocity"] = (velocity[0], velocity[1])  # north, east
        home = session.manager.home_location
        observed = session.manager.home_observed
        if data["position"] and home is not None and home.lat is not None and home.lon is not None:
            data["home"] = distance_m(data["position"], (home.lat, home.lon))
        elif data["position"] and observed:  # a mission started without our own take-off
            data["home"] = distance_m(data["position"], (observed["lat"], observed["lon"]))
    return data


def battery_text(data):
    """The charge estimated from the voltage ("≈") or, without it, the autopilot's."""
    if data.get("charge") is not None:
        return f"≈{data['charge']}%"
    return "—" if data["battery"] is None else f"{data['battery']}%"


def time_left_text(data):
    left = data.get("time_left")
    return "—" if left is None else "≈" + clock(left)


def battery_percent(data):
    charge = data.get("charge")
    return data["battery"] if charge is None else charge


def clock(seconds):
    if seconds is None:
        return "—"
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes:02d}:{seconds:02d}"


def number(value, unit="", digits=1):
    return "—" if value is None else f"{value:.{digits}f}{unit}"


class ScreenMixin:
    """Layout and screen behaviour of FleetApp (see fleet_app.py for the flight logic)."""

    # Provided by FleetApp.
    add_vehicle: Any
    altitude: Any
    apply_speed: Any
    assign_path: Any
    attach_video: Any
    add_photo_card: Any
    authorize_simulator: Any
    closed: Any
    command: Any
    cameras: Any
    videos: Any
    open_cameras: Any
    clear_path: Any
    dispatch: Any
    draw: Any
    fleet: Any
    global_status: Any
    labels: Any
    live: Any
    load_selected: Any
    make_media_slot: Any
    manual_pad: Any
    profiles_panel: Any
    profile_store: Any
    clear_map_view: Any
    save_map_view: Any
    save_offline_map: Any
    toggle_follow: Any
    load_trajectory: Any
    save_trajectory: Any
    ask_altitude: Any
    keyboard: Any
    speed_slider: Any
    altitude_slider: Any
    map: Any
    media_slots: Any
    message: Any
    mission_view: Any
    observation_view: Any
    open_auth: Any
    page: Any
    pending: Any
    photo_cards: Any
    photo_labels: Any
    photo_view: Any
    render_photos: Any
    replay_view: Any
    reads_video: Any
    return_status: Any
    revoke: Any
    select_id: Any
    selected: Any
    show: Any
    speed_input: Any
    speed_status: Any
    status: Any
    stop_path: Any
    videos: Any
    cameras: Any
    waypoints: Any

    # -- construction -------------------------------------------------------------
    def build_screen(self, page):
        self.view = "map"
        self.size = (
            getattr(page, "width", None) or DEFAULT_SIZE[0],
            getattr(page, "height", None) or DEFAULT_SIZE[1],
        )
        self.slot_frames, self.tile_overlays = {}, {}
        self.tile_data, self.tile_names, self.tile_borders = {}, {}, {}
        self.card_fields, self.card_heartbeats, self.card_buttons = {}, {}, {}
        self.plan_name = None
        self.mission_plan = None
        self.drone_plans: dict[str, mplan.MissionPlan] = {}  # one plan for each drone

        self.video_layer = ft.Stack(expand=True)
        self.fleet_tiles = ft.Stack(expand=True)
        for key, session in self.fleet.vehicles.items():
            self.add_slot(key, session)

        self.map_layer = ft.Container(content=self.map, expand=True)
        self.fleet_background = ft.Container(bgcolor=BG, expand=True, visible=False)
        self.fleet_subtitle = ft.Text(color=MUTED, size=14)
        self.fleet_message = ft.Text(size=13, color=MUTED, text_align=ft.TextAlign.RIGHT)
        self.fleet_header = ft.Container(
            left=PAD,
            right=PAD,
            top=PAD,
            height=HEADER,
            content=ft.Row(
                [
                    button(t("Mapa"), lambda e: self.show_screen("map"), icon=ft.Icons.ARROW_BACK),
                    ft.Column(
                        [
                            ft.Text(t("Flota"), size=22, weight=ft.FontWeight.BOLD),
                            self.fleet_subtitle,
                        ],
                        spacing=0,
                        tight=True,
                    ),
                    ft.Container(expand=True, content=self.fleet_message),
                    button(t("VOLAR TODOS"), self.fly_all, bgcolor=OK, color="#06210f"),
                    button(t("Volver todos (RTL)"), self.return_all),
                    icon_button(ft.Icons.MENU, t("Configuración"), self.open_setup),
                ],
                spacing=14,
            ),
        )
        self.fleet_layer = ft.Stack(
            expand=True, visible=False, controls=[self.fleet_tiles, self.fleet_header]
        )

        self.setup_message = ft.Text(size=13, color=MUTED, text_align=ft.TextAlign.RIGHT)
        self.camera_tabs = ft.Row(spacing=6)
        self.drone_tabs: dict[str, ft.Container] = {}
        self.camera_chips = ft.Row(spacing=6, wrap=True)
        self.camera_label = ft.Text(size=11, weight=ft.FontWeight.BOLD)
        self.camera_frame = ft.Container(border_radius=16, border=ft.Border.all(1, LINE))
        # AR over the camera: Home and trajectory points (video/ar_overlay.py).
        self.ar_camera, _ = arp.load_camera()
        self.ar_size = (0.0, 0.0)
        self.ar_canvas = cv.Canvas(
            shapes=[], visible=False, expand=True, on_resize=self.ar_resized, resize_interval=100
        )
        self.video_diag = ft.Text(size=11, color=TEXT, selectable=True)
        # Built once: the drone tabs are rebuilt every refresh and would swallow clicks.
        self.diag_button = ft.Container(
            bgcolor="#8C000000",
            border_radius=6,
            padding=ft.Padding.symmetric(horizontal=8, vertical=3),
            on_click=self.toggle_video_diag,
            height=34,
            tooltip=t("Diagnóstico"),
            content=ft.Icon(ft.Icons.INFO_OUTLINE, size=14, color=TEXT),
        )
        self.camera_icon = ft.Icon(ft.Icons.VIDEOCAM, size=14, color=TEXT)
        self.camera_text = ft.Text(t("Abrir cámara"), size=11, weight=ft.FontWeight.BOLD)
        self.camera_button = ft.Container(
            bgcolor="#8C000000",
            border_radius=6,
            padding=ft.Padding.symmetric(horizontal=8, vertical=3),
            on_click=lambda e: self.page.run_task(self.toggle_camera),
            height=34,
            visible=False,
            content=ft.Row([self.camera_icon, self.camera_text], spacing=6, tight=True),
        )
        # In the middle while there is no picture, in a corner once there is one.
        self.camera_place = ft.Container(
            left=10,
            top=10,
            right=10,
            bottom=10,
            alignment=ft.Alignment.CENTER,
            content=self.camera_button,
        )
        self.ar_button = ft.Container(
            bgcolor="#8C000000",
            border_radius=6,
            padding=ft.Padding.symmetric(horizontal=8, vertical=3),
            on_click=self.toggle_ar,
            height=34,
            tooltip=t("Mostrar Home y puntos de misión sobre el vídeo"),
            content=ft.Text("AR", size=11, weight=ft.FontWeight.BOLD),
        )
        # What the camera does in flight, chosen before it: watch only, record the video, or
        # record it and build a mosaic from it (camera/flight_recording.py).
        self.video_modes: dict[str, str] = {}
        self.flight_recordings: dict[str, Any] = {}
        self.record_menu = ft.PopupMenuButton(
            content=ft.Container(
                bgcolor="#8C000000",
                border_radius=6,
                padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                height=34,
                content=ft.Row(
                    [
                        ft.Icon(ft.Icons.FIBER_MANUAL_RECORD, size=12, color=BAD),
                        ft.Text("", size=11, weight=ft.FontWeight.BOLD),
                    ],
                    spacing=4,
                    tight=True,
                ),
            ),
            tooltip=t("Qué hace la cámara durante el vuelo"),
            items=[
                ft.PopupMenuItem(
                    content=text, data=mode, on_click=lambda e, m=mode: self.choose_video_mode(m)
                )
                for mode, text in VIDEO_MODES
            ]
            + [
                ft.PopupMenuItem(
                    content=t("Grabar y ortomosaico bueno (fotos de la Raspberry)"),
                    disabled=True,
                    tooltip=t(
                        "Necesita preparar la Raspberry para que guarde las fotos originales"
                    ),
                ),
                ft.PopupMenuItem(),
                *(
                    ft.PopupMenuItem(
                        content=text,
                        data="lens:" + lens,
                        on_click=lambda e, k=lens: self.choose_lens(k),
                    )
                    for lens, text in LENS_CHOICES
                ),
                ft.PopupMenuItem(),
                ft.PopupMenuItem(
                    content=t("Ver vuelos grabados"),
                    on_click=lambda e: self.show_screen("recordings"),
                ),
            ],
        )
        self.video_diag_panel = ft.Container(
            left=10,
            right=10,
            top=62,
            bgcolor="#D9000000",
            border_radius=8,
            padding=8,
            visible=False,
            content=self.video_diag,
        )
        self.camera_overlay = ft.Stack(
            controls=[
                self.camera_frame,
                ft.Container(left=0, top=0, right=0, bottom=0, content=self.ar_canvas),
                ft.Container(
                    left=10,
                    top=10,
                    bgcolor="#8C000000",
                    border_radius=6,
                    padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                    content=self.camera_label,
                ),
                ft.Container(right=10, top=10, content=self.camera_tabs),
                ft.Container(left=10, bottom=10, right=50, content=self.camera_chips),
                self.camera_place,
                self.video_diag_panel,
            ],
        )

        self.flight_button = button(
            "TAKEOFF",
            self.takeoff_or_land,
            bgcolor=OK,
            color="#06210f",
            icon=ft.Icons.ARROW_UPWARD,
            width=150,
        )
        self.rtl_button = button("RTL", self.return_pressed, icon=ft.Icons.HOME)
        self.return_choice = ft.Dropdown(
            value=HOME,
            dense=True,
            width=170,
            options=[ft.DropdownOption(key=HOME, text=t("Destino: Casa"))],
            tooltip=t(
                "A dónde va el RTL. Casa: vuelve a casa si la batería llega; si no, al punto de aterrizaje más cercano que alcance, o aterriza donde está."
            ),
            visible=False,
        )
        self.mission_button = button(t("MISIÓN"), self.mission_pressed, icon=ft.Icons.PLAY_ARROW)
        self.selected_pill = ft.Row(spacing=14, tight=True)
        self.follow_button = icon_button(
            ft.Icons.MY_LOCATION,
            t("Seguir al dron seleccionado"),
            lambda e: self.page.run_task(self.toggle_follow),
        )
        self.bottom_bar = ft.Container(
            left=PAD,
            right=PAD,
            bottom=PAD,
            content=ft.Row(
                [
                    icon_button(ft.Icons.MENU, t("Configuración"), self.open_setup),
                    icon_button(ft.Icons.SHOW_CHART, t("Gráfica de altura"), self.toggle_alt_chart),
                    self.follow_button,
                    self.flight_button,
                    self.rtl_button,
                    self.return_choice,
                    self.mission_button,
                    button(
                        t("FLOTA"),
                        lambda e: self.show_screen("fleet"),
                        bgcolor=ACCENT,
                        color="#ffffff",
                        icon=ft.Icons.GRID_VIEW,
                    ),
                    glass(
                        self.selected_pill,
                        height=44,
                        border_radius=999,
                        padding=ft.Padding.symmetric(horizontal=16),
                        alignment=ft.Alignment.CENTER,
                    ),
                ],
                spacing=12,
            ),
        )
        self.banner = glass(
            ft.Column([self.message, self.global_status], spacing=2, tight=True),
            top=10,
            left=PAD,
            right=PAD,
            border_radius=14,
            padding=ft.Padding.symmetric(horizontal=14, vertical=6),
        )
        self.attribution = ft.Container(
            left=PAD,
            bottom=PAD + 60,
            content=ft.Text(
                t("Mapa: Esri World Imagery y proveedores · PNOA © IGN"), size=10, color=MUTED
            ),
        )
        self.armed_since: dict[str, float] = {}
        self.charges: dict[str, ChargeEstimate] = {}
        self.times_left: dict[str, TimeLeft] = {}
        self.ladders: dict[str, ReturnLadder] = {}
        self.last_data: dict[str, dict] = {}
        self.live_separation = ls.LiveSeparation()
        self.alt_history: dict[str, deque] = {}
        self.time_history: dict[str, deque] = {}
        self.alt_sampled_at = 0.0
        self.alt_title = ft.Text(t("Altura (m) · últimos 2 minutos"), size=12, color=MUTED)
        self.alt_chart = fch.LineChart(
            data_series=[],
            border=ft.Border.all(1, LINE),
            horizontal_grid_lines=fch.ChartGridLines(color=LINE, width=1),
            left_axis=fch.ChartAxis(label_size=34),
            bottom_axis=fch.ChartAxis(label_size=0),
            min_x=0,
            max_x=ALT_SAMPLES - 1,
            min_y=0,
            max_y=10,
            expand=True,
        )
        self.alt_panel = glass(
            ft.Column(
                [
                    self.alt_title,
                    ft.Container(height=140, content=self.alt_chart),
                ],
                spacing=6,
                tight=True,
            ),
            left=PAD,
            bottom=PAD + 84,
            width=380,
            padding=12,
            border_radius=14,
            visible=False,
        )
        self.map_controls = ft.Stack(
            expand=True,
            controls=[
                self.attribution,
                self.alt_panel,
                self.camera_overlay,
                self.bottom_bar,
                self.banner,
            ],
        )

        self.extra_title = ft.Text(size=20, weight=ft.FontWeight.BOLD)
        self.extra_layer = ft.Container(
            visible=False,
            expand=True,
            bgcolor=BG,
            padding=PAD,
            content=ft.Column(
                expand=True,
                controls=[
                    ft.Row(
                        [
                            button(
                                t("Mapa"),
                                lambda e: self.show_screen("map"),
                                icon=ft.Icons.ARROW_BACK,
                            ),
                            self.extra_title,
                        ],
                        spacing=14,
                    ),
                    self.photo_view,
                    self.mission_view,
                    self.observation_view,
                    self.replay_view.control,
                ],
            ),
        )

        self.setup_layer = self.build_setup()
        self.root = ft.Stack(
            expand=True,
            controls=[
                self.map_layer,
                self.fleet_background,
                self.extra_layer,
                self.video_layer,
                self.fleet_layer,
                self.map_controls,
                self.setup_layer,
                self.profiles_panel.container,
            ],
        )
        page.padding = 0
        page.bgcolor = BG
        page.on_resize = self.on_resize
        page.add(self.root)
        self.layout_screen()

    def build_setup(self):
        self.drone_cards = ft.Column(spacing=12)
        self.plan_label = ft.Text(
            t("Ningún .plan cargado"), font_family="Consolas", size=12, color=MUTED
        )
        self.stat_configured = ft.Text(weight=ft.FontWeight.BOLD)
        self.stat_connected = ft.Text(weight=ft.FontWeight.BOLD)
        self.stat_video = ft.Text(weight=ft.FontWeight.BOLD)
        self.connect_all_button = button(
            t("CONECTAR TODOS"), self.connect_all, bgcolor=ACCENT, color="#ffffff"
        )
        self.flight_target = ft.Text(weight=ft.FontWeight.BOLD)
        self.fleet_choice = ft.Dropdown(
            label=t("Con qué vuelo"),
            dense=True,
            value=self.fleet_choice_value(),
            options=[
                ft.DropdownOption(key=REAL, text=t("Dron real")),
                *(
                    ft.DropdownOption(
                        key=str(n),
                        text=t("1 dron simulado") if n == 1 else t("{n} drones simulados", n=n),
                    )
                    for n in range(1, MAX_VEHICLES + 1)
                ),
            ],
            on_select=self.choose_fleet,
        )
        self.start_button = button(
            t("Arrancar simulados"), self.start_simulators, bgcolor=ACCENT, color="#ffffff"
        )
        site = self.fleet.site
        self.site_choice = ft.Dropdown(
            label=t("Dónde vuelo"),
            dense=True,
            value=site.kind,
            options=[
                ft.DropdownOption(
                    key=sp.DRONELAB, text=t("DroneLab · techo {c:g} m", c=sp.DRONELAB_CEILING_M)
                ),
                ft.DropdownOption(key=sp.FIELD, text=t("Campo abierto · techo que declaras")),
            ],
            on_select=self.choose_site,
        )
        self.site_ceiling = ft.TextField(
            label=t("Techo del sitio (m, máximo {m:g})", m=sp.OPEN_CATEGORY_MAX_M),
            dense=True,
            value=f"{site.field_ceiling_m:g}",
            visible=site.kind == sp.FIELD,
            on_submit=self.choose_site,
            on_blur=self.choose_site,
        )

        def stat(label, value):
            return ft.Row(
                [ft.Text(label, color=MUTED), value], alignment=ft.MainAxisAlignment.SPACE_BETWEEN
            )

        def box(*controls):
            return ft.Container(
                bgcolor=BG,
                border=ft.Border.all(1, LINE),
                border_radius=14,
                padding=16,
                content=ft.Column(list(controls), spacing=12, tight=True),
            )

        def heading(text):
            return ft.Text(text, size=18, weight=ft.FontWeight.BOLD)

        fleet_column = ft.Column(
            scroll=ft.ScrollMode.AUTO,
            spacing=12,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            controls=[
                ft.Text(
                    t("FLOTA · TODOS A LA VEZ"), size=12, weight=ft.FontWeight.BOLD, color=MUTED
                ),
                box(
                    heading(t("Dron real o simulados")),
                    self.fleet_choice,
                    self.site_choice,
                    self.site_ceiling,
                    ft.Text(
                        t(
                            "En campo abierto, mira antes el espacio aéreo (el Planner consulta ENAIRE). Un dron real además necesita su valla por encima de la misión."
                        ),
                        size=12,
                        color=MUTED,
                    ),
                    ft.Row(
                        wrap=True,
                        controls=[
                            self.start_button,
                            ft.TextButton(t("Parar simulados"), on_click=self.stop_simulators),
                        ],
                    ),
                    ft.Text(
                        t(
                            "Cada simulado sale del sitio de su .plan, con su cámara virtual. Necesita Docker."
                        ),
                        size=12,
                        color=MUTED,
                    ),
                ),
                box(
                    heading(t("Misión de la flota")),
                    ft.Text(
                        t(
                            "Elige varios .plan y cada dron recibe el suyo, por orden de nombre. Uno solo se reparte entre todos."
                        ),
                        size=12,
                        color=MUTED,
                    ),
                    ft.Container(
                        bgcolor=PANEL,
                        border=ft.Border.all(1, LINE),
                        border_radius=9,
                        padding=10,
                        content=self.plan_label,
                    ),
                    ft.Row(
                        wrap=True,
                        controls=[
                            button(t("CARGAR .plan"), self.load_plan, icon=ft.Icons.DOWNLOAD),
                            ft.TextButton(
                                t("Importar resultado SITL…"), on_click=self.import_sitl_result
                            ),
                            ft.TextButton(
                                t("Subir al dron seleccionado"),
                                on_click=self.upload_plan,
                                tooltip=t(
                                    "Guarda el .plan en el autopiloto y lo relee. No arma ni despega. Un dron real solo acepta planes ya volados enteros en el simulador."
                                ),
                            ),
                            ft.TextButton(
                                t("Volar la misión"),
                                on_click=self.fly_mission,
                                tooltip=t(
                                    "Autoriza, sube el .plan y lo vuela en AUTO. Con el dron real pide antes las comprobaciones y tu confirmación."
                                ),
                            ),
                            button(t("VOLAR TODOS"), self.fly_all, bgcolor=OK, color="#06210f"),
                            ft.TextButton(t("Volver todos (RTL)"), on_click=self.return_all),
                            ft.TextButton(
                                t("Puntos de aterrizaje"),
                                on_click=self.toggle_landing,
                                tooltip=t(
                                    "Marca en el mapa dónde puede bajar un dron si se queda sin batería. Solo se muestran aquí: no se envían al dron."
                                ),
                            ),
                        ],
                    ),
                ),
                box(
                    heading(t("Conexión de la flota")),
                    stat(t("Drones configurados"), self.stat_configured),
                    stat(t("Conectados"), self.stat_connected),
                    stat(t("Con vídeo"), self.stat_video),
                    self.connect_all_button,
                    ft.Text(
                        t(
                            "Conecta todos los drones de la izquierda. El botón de cada tarjeta conecta solo ese dron."
                        ),
                        size=12,
                        color=MUTED,
                    ),
                ),
                box(
                    heading(t("Vuelo")),
                    self.flight_target,
                    self.altitude,
                    self.altitude_slider,
                    ft.Row(
                        [
                            ft.Container(expand=True, content=self.speed_input),
                            ft.TextButton(t("Aplicar"), on_click=self.apply_speed),
                        ]
                    ),
                    self.speed_slider,
                    self.speed_status,
                    self.return_status,
                    self.status,
                    ft.Row(
                        [
                            ft.TextButton(t("Autorizar"), on_click=self.open_auth),
                            ft.TextButton(t("Revocar"), on_click=self.revoke),
                            ft.TextButton(t("Detener trayectoria"), on_click=self.stop_path),
                        ],
                        wrap=True,
                    ),
                    self.keyboard,
                    ft.Text(
                        t("Manual: pulsos de 250 ms al vehículo seleccionado"), size=12, color=MUTED
                    ),
                    self.manual_pad,
                    self.draw,
                    self.ask_altitude,
                    self.waypoints,
                    ft.Row(
                        wrap=True,
                        controls=[
                            ft.TextButton(t("Asignar trayectoria"), on_click=self.assign_path),
                            ft.TextButton(t("Vaciar"), on_click=self.clear_path),
                            ft.TextButton(t("Guardar…"), on_click=self.save_trajectory),
                            ft.TextButton(t("Cargar…"), on_click=self.load_trajectory),
                        ],
                    ),
                ),
                box(
                    heading(t("Mapa")),
                    ft.Text(
                        t("El mapa se centra en el dron seleccionado con su primer GPS válido."),
                        size=12,
                        color=MUTED,
                    ),
                    ft.Row(
                        wrap=True,
                        controls=[
                            ft.TextButton(
                                t("Guardar esta vista como ubicación inicial"),
                                on_click=self.save_map_view,
                            ),
                            ft.TextButton(
                                t("Olvidar vista guardada"), on_click=self.clear_map_view
                            ),
                            ft.TextButton(
                                t("Guardar mapa para usarlo sin internet"),
                                on_click=self.save_offline_map,
                            ),
                        ],
                    ),
                ),
                box(
                    heading(t("Datos externos")),
                    ft.Text(t("Solo lectura: no habilitan ningún mando."), size=12, color=MUTED),
                    ft.Row(
                        wrap=True,
                        controls=[
                            ft.TextButton(
                                t("Misión del Supervisor"),
                                on_click=lambda e: self.show_screen("mission"),
                            ),
                            ft.TextButton(
                                t("Replay / observación"),
                                on_click=lambda e: self.show_screen("observation"),
                            ),
                            ft.TextButton(
                                t("Fotografías virtuales"),
                                on_click=lambda e: self.show_screen("photos"),
                            ),
                            ft.TextButton(
                                t("Vuelos grabados"),
                                on_click=lambda e: self.show_screen("recordings"),
                            ),
                        ],
                    ),
                ),
            ],
        )
        sheet = ft.Container(
            left=PAD,
            top=PAD,
            bottom=PAD,
            right=PAD,
            bgcolor=PANEL,
            border=ft.Border.all(1, LINE),
            border_radius=18,
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
            content=ft.Column(
                spacing=0,
                controls=[
                    ft.Container(
                        padding=ft.Padding.symmetric(horizontal=20, vertical=16),
                        border=ft.Border.only(bottom=ft.BorderSide(1, LINE)),
                        content=ft.Row(
                            [
                                ft.Text(
                                    t("Configuración"),
                                    size=20,
                                    weight=ft.FontWeight.BOLD,
                                ),
                                ft.Container(expand=True, content=self.setup_message),
                                icon_button(ft.Icons.CLOSE, t("Cerrar"), self.close_setup, size=44),
                            ]
                        ),
                    ),
                    ft.Row(
                        expand=True,
                        spacing=0,
                        vertical_alignment=ft.CrossAxisAlignment.STRETCH,
                        controls=[
                            ft.Container(
                                expand=17,
                                padding=ft.Padding.symmetric(horizontal=20, vertical=18),
                                content=ft.Column(
                                    scroll=ft.ScrollMode.AUTO,
                                    spacing=12,
                                    horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                                    controls=[
                                        ft.Text(
                                            t("DRONES · UNO A UNO"),
                                            size=12,
                                            weight=ft.FontWeight.BOLD,
                                            color=MUTED,
                                        ),
                                        self.drone_cards,
                                    ],
                                ),
                            ),
                            ft.Container(
                                expand=10,
                                bgcolor=PANEL2,
                                border=ft.Border.only(left=ft.BorderSide(1, LINE)),
                                padding=ft.Padding.symmetric(horizontal=20, vertical=18),
                                content=fleet_column,
                            ),
                        ],
                    ),
                ],
            ),
        )
        return ft.Stack(
            expand=True,
            visible=False,
            controls=[
                ft.Container(expand=True, bgcolor="#99050710", on_click=self.close_setup),
                sheet,
            ],
        )

    # -- per-drone slot, tile and card --------------------------------------------------
    def add_slot(self, key, session):
        index = list(self.fleet.vehicles).index(key)
        color = vehicle_color(index)
        if key not in self.slot_frames:  # a drone that comes back keeps its slot and player
            self.make_media_slot(key)
            self.slot_frames[key] = ft.Container(
                content=self.media_slots[key], clip_behavior=ft.ClipBehavior.ANTI_ALIAS
            )
            self.video_layer.controls.append(self.slot_frames[key])
        self.tile_data[key] = ft.Column(spacing=4, tight=True)
        self.tile_names[key] = ft.Text(weight=ft.FontWeight.BOLD, size=15)
        self.tile_borders[key] = ft.Container(border_radius=16, border=ft.Border.all(2, LINE))
        badge = ft.Container(
            right=10,
            top=10,
            width=44,
            height=44,
            border_radius=12,
            bgcolor=color,
            alignment=ft.Alignment.CENTER,
            content=ft.Text(str(index + 1), color="#0b0d10", size=22, weight=ft.FontWeight.W_800),
        )
        self.tile_overlays[key] = ft.Container(
            on_click=lambda e, k=key: self.select_from_screen(k),
            content=ft.Stack(
                controls=[
                    self.tile_borders[key],
                    ft.Container(
                        left=10,
                        top=10,
                        bgcolor="#C70A0C10",
                        border=ft.Border.all(1, "#1FFFFFFF"),
                        border_radius=12,
                        padding=ft.Padding.symmetric(horizontal=12, vertical=10),
                        width=210,
                        content=self.tile_data[key],
                    ),
                    badge,
                    ft.Container(
                        right=62,
                        top=17,
                        bgcolor="#C70A0C10",
                        border_radius=8,
                        padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                        content=self.tile_names[key],
                    ),
                ]
            ),
        )
        self.fleet_tiles.controls.append(self.tile_overlays[key])
        if not session.config.video_source.startswith(("rtsp://", "rtsps://")):
            self.attach_video(key, session.config.video_source)

    def build_card(self, index, key, session):
        color = vehicle_color(index)
        connected = bool(session.manager.link and session.manager.link.is_connected)
        c = session.config
        fields: dict[str, Any] = dict(
            mavlink=field(
                "MAVLink", c.link or endpoint_text(c.endpoint), expand=14, disabled=connected
            ),
            local=field(
                t("Puerto local UDP"),
                str(c.endpoint.local_port or ""),
                expand=10,
                disabled=connected or c.real,
            ),
            sysid=field("SYSID", str(c.system_id), expand=8, disabled=connected),
            video=field(t("Vídeo"), c.video_source, expand=14, disabled=connected),
            ceiling=field(
                t("Techo validado (m)"),
                "" if c.validated_ceiling_m is None else f"{c.validated_ceiling_m:g}",
                expand=10,
                disabled=connected,
            ),
        )
        kind = ft.Dropdown(
            label=t("Tipo"),
            width=300,
            value=REAL if c.real else SITL,
            dense=True,
            disabled=connected,
            options=[
                ft.DropdownOption(key=SITL, text=t("Simulador (SITL)")),
                ft.DropdownOption(key=REAL, text=t("Dron real")),
            ],
            on_select=lambda e, k=key: self.change_kind(k),
        )
        fields["kind"] = kind
        # The two ways of flying the real drone first.
        profiles = sorted(
            self.profile_store.profiles,
            key=lambda p: {"mk32-hotspot": 0, "cellular-vpn": 1}.get(p.id, 2),
        )
        fields["profile"] = ft.Dropdown(
            label=t("Perfil de conexión"),
            width=300,
            dense=True,
            disabled=connected,
            visible=c.real,
            value=next(
                (p.id for p in profiles if p.mavlink_connection_string() == c.link),
                None,
            ),
            options=[ft.DropdownOption(key=p.id, text=p.name) for p in profiles],
            on_select=lambda e, k=key: self.choose_profile(k),
        )
        fields["edit_profiles"] = ft.TextButton(
            t("Editar perfiles…"),
            visible=c.real,
            on_click=lambda e, k=key: self.profiles_panel.open(
                self.card_fields[k]["profile"].value
            ),
        )
        fields["camera"] = ft.Switch(
            label=t("Cámara virtual (ortofoto)"),
            value=c.video_source.startswith("nadir:"),
            disabled=connected or c.real,
            on_change=lambda e, k=key: self.toggle_virtual_camera(k),
        )
        self.card_fields[key] = fields
        self.card_heartbeats[key] = ft.Text(size=13, color=MUTED)
        self.card_buttons[key] = button(
            t("Desconectar") if connected else t("Conectar"),
            lambda e, k=key: self.page.run_task(self.toggle_connection, k),
            bgcolor=PANEL2 if connected else ACCENT,
            color=TEXT if connected else "#ffffff",
        )
        self.card_routes[key] = ft.TextButton(
            self.route_text(key),
            tooltip=t("Cargar otro .plan para este dron"),
            on_click=lambda e, k=key: self.page.run_task(self.load_drone_plan, k),
        )
        actions = [self.card_buttons[key], self.card_routes[key]]
        if len(self.fleet.vehicles) > 1:
            actions.append(
                ft.TextButton(t("Quitar"), on_click=lambda e, k=key: self.remove_vehicle(k))
            )
        return ft.Container(
            bgcolor=BG,
            border=ft.Border(
                left=ft.BorderSide(4, color),
                top=ft.BorderSide(1, LINE),
                right=ft.BorderSide(1, LINE),
                bottom=ft.BorderSide(1, LINE),
            ),
            border_radius=14,
            padding=14,
            content=ft.Row(
                vertical_alignment=ft.CrossAxisAlignment.START,
                spacing=12,
                controls=[
                    ft.Container(
                        width=44,
                        height=44,
                        border_radius=12,
                        bgcolor=color,
                        alignment=ft.Alignment.CENTER,
                        on_click=lambda e, k=key: self.select_from_screen(k),
                        content=ft.Text(
                            str(index + 1), color="#0b0d10", size=20, weight=ft.FontWeight.W_800
                        ),
                    ),
                    ft.Column(
                        expand=True,
                        spacing=8,
                        controls=[
                            kind,
                            ft.Row([fields["profile"], fields["edit_profiles"]], wrap=True),
                            ft.Row([fields["mavlink"], fields["local"], fields["sysid"]]),
                            ft.Row([fields["video"], fields["ceiling"]]),
                            fields["camera"],
                            self.card_heartbeats[key],
                            self.labels[key],
                        ],
                    ),
                    ft.Column(
                        actions,
                        width=140,
                        spacing=8,
                        horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                    ),
                ],
            ),
        )

    def render_cards(self):
        self.card_fields, self.card_heartbeats, self.card_buttons = {}, {}, {}
        self.card_routes = {}
        cards: list[ft.Control] = [
            self.build_card(i, k, s) for i, (k, s) in enumerate(self.fleet.vehicles.items())
        ]
        count = len(self.fleet.vehicles)
        if count < MAX_VEHICLES:
            cards.append(
                ft.Container(
                    height=84,
                    border_radius=14,
                    border=ft.Border.all(2, "#3a4554"),
                    alignment=ft.Alignment.CENTER,
                    on_click=self.add_vehicle,
                    content=ft.Row(
                        [
                            ft.Icon(ft.Icons.ADD, color=MUTED),
                            ft.Text(
                                t("Añadir dron ({count}/{max})", count=count, max=MAX_VEHICLES),
                                color=MUTED,
                                weight=ft.FontWeight.BOLD,
                            ),
                        ],
                        alignment=ft.MainAxisAlignment.CENTER,
                    ),
                )
            )
        self.drone_cards.controls = cards

    # -- geometry ------------------------------------------------------------------------
    def on_resize(self, e):
        self.size = (e.width or self.size[0], e.height or self.size[1])
        self.layout_screen()
        self.page.update()

    def grid_cells(self):
        width, height = self.size
        columns = 3 if width >= 900 else 2
        rows = math.ceil(MAX_VEHICLES / columns)
        top = PAD + HEADER + 16
        cell_w = (width - 2 * PAD - GAP * (columns - 1)) / columns
        cell_h = max(160, (height - top - PAD - GAP * (rows - 1)) / rows)
        return [
            (
                PAD + (i % columns) * (cell_w + GAP),
                top + (i // columns) * (cell_h + GAP),
                cell_w,
                cell_h,
            )
            for i in range(MAX_VEHICLES)
        ]

    def camera_rect(self):
        width, height = self.size
        return (width - CAM_RIGHT - CAM_W, height - CAM_BOTTOM - CAM_H, CAM_W, CAM_H)

    @staticmethod
    def place(control, rect):
        if rect is None:  # hidden: same player, kept alive, out of sight
            control.left, control.top, control.width, control.height = -4, -4, 2, 2
            control.visible = True
            return
        control.left, control.top, control.width, control.height = rect

    def layout_screen(self):
        keys = list(self.fleet.vehicles)
        cells = self.grid_cells()
        for key, frame in self.slot_frames.items():
            rect = None
            if key in keys and self.view == "fleet":
                rect = cells[keys.index(key)]
            elif key == self.fleet.active_id and self.view == "map":
                rect = self.camera_rect()
            self.place(frame, rect)
            frame.border_radius = 16
            overlay = self.tile_overlays.get(key)
            if overlay is not None:
                overlay.visible = key in keys
                if key in keys:
                    self.place(overlay, cells[keys.index(key)])
        empty = [
            ft.Container(
                left=x,
                top=y,
                width=w,
                height=h,
                bgcolor=PANEL,
                border_radius=16,
                border=ft.Border.all(2, "#3a4554"),
                alignment=ft.Alignment.CENTER,
                on_click=self.add_vehicle if i == len(keys) else None,
                content=ft.Column(
                    [
                        ft.Icon(ft.Icons.ADD_CIRCLE_OUTLINE, size=48, color=MUTED),
                        ft.Text(
                            t("Añadir dron {i}", i=i + 1), color=MUTED, weight=ft.FontWeight.BOLD
                        ),
                    ]
                    if i == len(keys)
                    else [ft.Text(t("Hueco libre {i}", i=i + 1), color=MUTED)],
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    alignment=ft.MainAxisAlignment.CENTER,
                    tight=True,
                ),
            )
            for i, (x, y, w, h) in enumerate(cells)
            if i >= len(keys)
        ]
        self.fleet_tiles.controls = [self.tile_overlays[k] for k in keys] + empty
        x, y, w, h = self.camera_rect()
        self.camera_overlay.left, self.camera_overlay.top = x, y
        self.camera_overlay.width, self.camera_overlay.height = w, h
        self.camera_frame.width, self.camera_frame.height = w, h

    # -- views ---------------------------------------------------------------------------
    def show_screen(self, name):
        extra = {
            "photos": t("Fotografías virtuales"),
            "mission": t("Misión del Supervisor"),
            "observation": t("Replay / observación"),
            "recordings": t("Vuelos grabados"),
        }
        self.view = name if name in ("map", "fleet") else "extra"
        self.setup_layer.visible = False
        self.fleet_background.visible = self.fleet_layer.visible = self.view == "fleet"
        self.map_controls.visible = self.view == "map"
        self.extra_layer.visible = self.view == "extra"
        self.extra_title.value = extra.get(name, "")
        self.photo_view.visible = name == "photos"
        self.mission_view.visible = name == "mission"
        self.observation_view.visible = name == "observation"
        self.replay_view.control.visible = name == "recordings"
        if name == "recordings":
            self.replay_view.refresh()
        else:
            self.replay_view.stop()
        self.layout_screen()
        self.page.update()

    def show_view(self, name):
        self.show_screen("map" if name == "operation" else name)

    def open_setup(self, e=None):
        self.render_cards()
        self.setup_layer.visible = True
        self.render_screen()
        self.page.update()

    def close_setup(self, e=None):
        self.setup_layer.visible = False
        self.page.update()

    def select_from_screen(self, key):
        if key not in self.fleet.vehicles:
            return
        self.select_id(key)
        self.layout_screen()
        self.page.update()

    # -- actions -------------------------------------------------------------------------
    def takeoff_or_land(self, e=None):
        s = self.selected()
        state = telemetry(s)
        if state["armed"] is True:
            self.dispatch("LAND")
        elif not state["fresh"]:
            self.show(t("Conecta el dron en ☰ antes de despegar"))
        elif s.config.real and (
            s.manager.guard.state != cg.AUTHORIZED
            or not all(c.ok for c in self.fleet.physical_checks(s.config.vehicle_id))
        ):
            self.open_auth(e, takeoff=True)
        elif s.manager.guard.state == cg.AUTHORIZED or self.authorize_simulator():
            self.dispatch("TAKEOFF")

    def fly_mission(self, e=None):
        """One click in the simulator: authorise and fly the drone's route, its .plan in AUTO
        or the route drawn on the map in GUIDED. A real drone only flies its .plan, and its
        checks and the pilot's confirmation are asked for every time."""
        s = self.selected()
        key = s.config.vehicle_id
        if s.config.real:
            plan, state = self.active_plan(key), telemetry(s)
            if plan is None:
                self.show(t("Un dron real solo vuela un .plan: carga antes el de la misión"))
            elif not state["fresh"]:
                self.show(t("Conecta el dron en ☰ antes de despegar"))
            elif state["armed"] is not False:
                self.show(key + t(" ya está volando o tiene una orden pendiente"))
            else:
                self.open_auth(e, mission=plan)
        elif self.active_plan(key) is None and not self.drawn_route(key):
            self.show(t("Carga antes el .plan de la misión o dibuja una ruta"))
        elif self.active_plan(key) is None:
            self.page.run_task(self.fly_drawn, key)
        elif s.manager.guard.state == cg.AUTHORIZED or self.authorize_simulator():
            self.dispatch("MISSION")

    async def fly_drawn(self, key, crossing_accepted=False):
        """Take-off to the first point's height, then the drawn route in GUIDED."""
        session = self.fleet.vehicles[key]
        points = self.drawn_route(key)
        state = telemetry(session)
        if not points:
            return False
        if state["armed"] is not False or key in self.pending:
            self.show(key + t(" ya está volando o tiene una orden pendiente"))
            return False
        if not crossing_accepted:
            near = await asyncio.to_thread(self.crossings, key, state)
            if near:
                self.warn_crossing(near, lambda: self.page.run_task(self.fly_drawn, key, True))
                return False
        until = time.monotonic() + READY_TIMEOUT_S
        while session.manager.guard.state != cg.AUTHORIZED:
            if self.closed or time.monotonic() > until:
                self.show(key + t(" no se pudo autorizar"))
                return False
            if not self.authorize_simulator(session):
                await asyncio.sleep(1)
        height = points[0][2]
        self.dispatch("TAKEOFF", key, altitude=height)
        until = time.monotonic() + READY_TIMEOUT_S + 60
        while key in self.pending:
            if self.closed or time.monotonic() > until:
                return False
            await asyncio.sleep(0.5)
        state = telemetry(session)
        if state["armed"] is not True or (state["alt"] or 0) < 0.8 * height:
            return False  # the take-off said why
        self.dispatch("PATH", key)
        return True

    def config_from_card(self, key):
        session = self.fleet.vehicles[key]
        fields = self.card_fields.get(key)
        if not fields:
            return session.config
        ceiling = fields["ceiling"].value.strip()
        real = fields["kind"].value == REAL
        mavlink = fields["mavlink"].value.strip()
        endpoint = session.config.endpoint
        if not real:
            endpoint = parse_endpoint(mavlink, endpoint)
            local = fields["local"].value.strip()
            if endpoint.transport == "udp":
                if local and not local.isdigit():
                    raise ValueError(t("Puerto local UDP: un número, o vacío para elegirlo solo"))
                endpoint = replace(endpoint, local_port=int(local or 0))
        return replace(
            session.config,
            link=mavlink if real else "",
            endpoint=endpoint,
            system_id=int(fields["sysid"].value),
            video_source=fields["video"].value.strip(),
            validated_ceiling_m=float(ceiling) if ceiling else None,
        )

    def change_kind(self, key):
        fields = self.card_fields[key]
        session = self.fleet.vehicles[key]
        real = fields["kind"].value == REAL
        if real:
            fields["mavlink"].value = session.config.link or mk32_link()
            fields["video"].value = (
                session.config.video_source if session.config.real else mk32_video()
            )
        else:
            fields["mavlink"].value = endpoint_text(session.config.endpoint)
            fields["video"].value = f"sim:{key}"
        fields["camera"].value, fields["camera"].disabled = False, real
        fields["local"].disabled = real
        fields["profile"].visible = fields["edit_profiles"].visible = real
        if real:
            fields["profile"].value = next(
                (
                    p.id
                    for p in self.profile_store.profiles
                    if p.mavlink_connection_string() == fields["mavlink"].value
                ),
                None,
            )
        self.page.update()

    def choose_profile(self, key):
        """Real drone: MAVLink and video come from the chosen connection profile."""
        fields = self.card_fields[key]
        profile = self.profile_store.get(fields["profile"].value)
        if profile is None:
            return
        fields["mavlink"].value = profile.mavlink_connection_string()
        video = profile.video
        fields["video"].value = video.rtsp_url if video.mode == "rtsp" else ""
        self.page.update()

    def toggle_virtual_camera(self, key):
        """SITL only: what a nadir camera would see from the drone, over RTSP."""
        fields = self.card_fields[key]
        fields["video"].value = f"nadir:{key}" if fields["camera"].value else f"sim:{key}"
        self.page.update()

    async def toggle_connection(self, key):
        session = self.fleet.vehicles[key]
        if session.busy:  # repeated clicks would connect and disconnect in turns
            self.show(t("Conectando ") + key + "…")
            return
        if session.manager.link and session.manager.link.is_connected:
            await asyncio.to_thread(self.fleet.disconnect, key)
            self.show(t("Desconectado ") + key)
        else:
            try:
                config = self.config_from_card(key)
                if config != session.config:
                    self.fleet.configure(config)
                    self.attach_video(key, config.video_source)
                    self.render_photos()
                    self.fleet.save()
            except Exception as exc:
                self.show(exc)
                return
            self.show(t("Conectando ") + key + "…")
            ok = await asyncio.to_thread(self.fleet.connect, key)
            self.show(
                key
                + (
                    t(" conectado · solo monitorización")
                    if ok
                    else " · "
                    + (
                        session.fault
                        or t("Sin respuesta: revisa la wifi y cierra QGroundControl en este PC")
                    )
                )
            )
        if self.setup_layer.visible:
            self.render_cards()
            self.page.update()

    async def connect_all(self, e=None):
        keys = list(self.fleet.vehicles)
        everyone = all(
            self.fleet.vehicles[k].manager.link and self.fleet.vehicles[k].manager.link.is_connected
            for k in keys
        )
        for key in keys:
            link = self.fleet.vehicles[key].manager.link
            if everyone or not (link and link.is_connected):
                await self.toggle_connection(key)

    def remove_vehicle(self, key):
        try:
            self.fleet.remove(key)
        except Exception as exc:
            self.show(exc)
            return
        self.drop_slot(key)
        self.fleet.save()
        self.select_id(self.fleet.active_id)
        self.render_cards()
        self.layout_screen()
        self.page.update()

    def drop_slot(self, key):
        """Everything the screen keeps for a drone that leaves the fleet."""
        live = self.live.get(key)
        if live is not None:
            live.set_source(None)  # the player stays in its slot, paused and hidden
        for video in (self.videos.pop(key, None), self.cameras.pop(key, None)):
            if video:
                video.close()
        self.open_cameras.discard(key)
        for kept in (
            self.tile_overlays,
            self.drone_plans,
            self.charges,
            self.times_left,
            self.armed_since,
            self.video_modes,
        ):
            kept.pop(key, None)
        recording = self.flight_recordings.pop(key, None)
        if recording is not None:
            recording.close()  # what was recorded until the drone left the fleet is kept
        self.photo_cards.controls = [
            card
            for card in self.photo_cards.controls
            if card.content.controls[0] is not self.photo_labels.get(key)
        ]

    # -- simulated fleet -----------------------------------------------------------------
    def simulated(self):
        return [k for k, s in self.fleet.vehicles.items() if not s.config.real]

    async def choose_fleet(self, e=None):
        """One choice sets the whole fleet: the real drone or 1…6 simulated ones."""
        choice = self.fleet_choice.value
        kept = user_config_dir() / "fleet_real.json"
        try:
            if choice == REAL:
                configs = (
                    [s.config for s in Fleet.load(kept).vehicles.values()]
                    if (kept.exists())
                    else [
                        VehicleConfig(
                            "drone_01",
                            t("Dron real"),
                            1,
                            video_source=mk32_video(),
                            link=mk32_link(),
                        )
                    ]
                )
                if any(s.config.real for s in self.fleet.vehicles.values()):
                    return
            else:
                configs = simulator.fleet_configs(int(choice or 1))
                if any(s.config.real for s in self.fleet.vehicles.values()):
                    self.fleet.save(kept)  # its link, ceiling and camera, for when it comes back
            await self.disconnect_fleet()
            self.use_fleet(configs)
        except Exception as exc:
            self.fleet_choice.value = self.fleet_choice_value()
            self.show(exc)
            return
        if choice == REAL:
            self.show(t("Dron real: elige el perfil en su tarjeta y pulsa Conectar"))
        else:
            self.show(t("Carga los planes y pulsa «Arrancar simulados»"))

    def choose_site(self, e=None):
        """Where the fleet flies: DroneLab (10 m) or an open field with the ceiling declared."""
        try:
            ceiling = float(str(self.site_ceiling.value).replace(",", "."))
            site = sp.SiteProfile(self.site_choice.value, ceiling)
            changed = site != self.fleet.site
            if changed:
                self.fleet.set_site(site)
                self.fleet.save()
        except (ValueError, TypeError) as exc:
            self.site_choice.value = self.fleet.site.kind
            self.site_ceiling.value = f"{self.fleet.site.field_ceiling_m:g}"
            self.show(exc)
            changed = False
        self.site_ceiling.visible = self.fleet.site.kind == sp.FIELD
        self.apply_site_limits()
        if changed:
            self.show(t("Sitio: {site}", site=self.fleet.site.label()))
        self.page.update()

    def apply_site_limits(self):
        """Altitude fields and slider follow the site ceiling."""
        ceiling = self.fleet.site.ceiling_m
        self.altitude.label = t("Altura TAKEOFF / punto del mapa (1–{c:g} m)", c=ceiling)
        self.altitude_slider.max = ceiling
        self.altitude_slider.divisions = max(1, int(ceiling) - 1)

    def fleet_choice_value(self):
        real = any(s.config.real for s in self.fleet.vehicles.values())
        return REAL if real else str(len(self.fleet.vehicles))

    async def disconnect_fleet(self):
        linked = [
            (k, s)
            for k, s in self.fleet.vehicles.items()
            if s.manager.link and s.manager.link.is_connected
        ]
        for key, session in linked:
            if session.manager.snapshot().armed is not False:
                raise ValueError(t("{key} está volando: aterrízalo antes", key=key))
        for key, _ in linked:
            await asyncio.to_thread(self.fleet.disconnect, key)

    def use_fleet(self, configs):
        before = list(self.fleet.vehicles)
        self.fleet.replace(configs)
        for key in before:
            self.drop_slot(key)
        self.mission_plan = None
        self.plan_label.value = t("Ningún .plan cargado")
        for key, session in self.fleet.vehicles.items():
            self.add_slot(key, session)
            self.add_photo_card(key, session)
        self.fleet.save()
        self.fleet_choice.value = self.fleet_choice_value()
        self.load_selected()
        self.render_cards()
        self.layout_screen()
        self.page.update()
        for key, session in self.fleet.vehicles.items():
            if session.config.video_source.startswith(("rtsp://", "rtsps://")):
                self.attach_video(key, session.config.video_source)

    async def start_simulators(self, e=None):
        """Starts one simulator per simulated drone, at its plan's home, and connects them."""
        keys = self.simulated()
        if keys != [c.vehicle_id for c in simulator.fleet_configs(len(self.fleet.vehicles))]:
            self.show(t("Elige antes cuántos drones simulados quieres"))
            return
        if self.start_button.disabled:
            return
        self.start_button.disabled = True
        try:
            await self.disconnect_fleet()
            self.show(t("Arrancando {count} drones simulados…", count=len(keys)))
            plans = [self.drone_plans.get(k) for k in keys]
            homes = simulator.spread_homes([p.home if p else None for p in plans])
            await asyncio.to_thread(simulator.start, homes)
            results = await asyncio.gather(*(self.connect_started(k) for k in keys))
            self.show(
                t("{n} de {count} simulados conectados", n=sum(results), count=len(keys))
                + ("" if all(results) else " · " + t("vuelve a pulsar «Arrancar simulados»"))
            )
        except Exception as exc:
            self.show(exc)
        finally:
            self.start_button.disabled = False
            self.render_cards()
            self.page.update()

    async def connect_started(self, key):
        for _ in range(4):  # the port opens before the simulator answers
            if await asyncio.to_thread(self.fleet.connect, key):
                return True
            await asyncio.sleep(2)
        return False

    async def stop_simulators(self, e=None):
        try:
            keys = self.simulated()
            if len(keys) != len(self.fleet.vehicles):
                raise ValueError(t("No hay drones simulados en la flota"))
            for key in keys:
                await asyncio.to_thread(self.fleet.disconnect, key)
            await asyncio.to_thread(simulator.stop, len(keys))
            self.show(t("Simulados parados"))
        except Exception as exc:
            self.show(exc)
        self.render_cards()
        self.page.update()

    def plan_for(self, key):
        """The drone's own plan or, without one, the last one loaded for the fleet; it is
        only flown while it is still the drone's route (active_plan)."""
        return self.drone_plans.get(key) or self.mission_plan

    def active_plan(self, key):
        """The .plan this drone flies: only while its route on the map is still that plan's.
        A route drawn or changed on the map replaces it, and is flown point by point."""
        plan = self.plan_for(key)
        if plan is None:
            return None
        try:
            expected = split_plan(plan, 1)[0]
        except ValueError:
            return None
        current = [(p.x, p.y, p.z) for p in self.fleet.vehicles[key].trajectory.points]
        return plan if same_points(current, expected) else None

    def drawn_route(self, key):
        """The points drawn for this drone when no .plan is in force; empty otherwise."""
        if self.active_plan(key) is not None:
            return []
        return [(p.x, p.y, p.z) for p in self.fleet.vehicles[key].trajectory.points]

    def route_text(self, key):
        """What the drone's card says it will fly."""
        plan, drawn = self.active_plan(key), self.drawn_route(key)
        if plan is not None:
            return t("Plan: {name}", name=plan.source_name)
        if drawn:
            return t("Ruta del mapa: {n} puntos", n=len(drawn))
        return t("Cargar su plan")

    def render_plan_label(self):
        """Fleet panel: what each drone with its own plan will fly now."""
        if self.drone_plans and len(self.fleet.vehicles) > 1:
            self.plan_label.value = "\n".join(
                f"{k}: {self.route_text(k)}" for k in self.fleet.vehicles if k in self.drone_plans
            )

    async def fly_all(self, e=None, crossing_accepted=False):
        """One click: every simulated drone flies its own plan at the same time."""
        keys = self.simulated()
        missing = [k for k in keys if self.active_plan(k) is None and not self.drawn_route(k)]
        states = {k: telemetry(self.fleet.vehicles[k]) for k in keys}
        if not keys:
            self.show(t("Arrancar misiones solo está permitido en el simulador"))
            return
        if missing:
            self.show(t("Falta el .plan o una ruta dibujada de: ") + ", ".join(missing))
            return
        for key, state in states.items():
            if not state["fresh"]:
                self.show(key + t(" no está conectado: pulsa «Arrancar simulados»"))
                return
            if state["armed"] is not False or key in self.pending:
                self.show(key + t(" ya está volando o tiene una orden pendiente"))
                return
        self.show(t("Preparando {count} drones…", count=len(keys)))
        if not await self.wait_for_gps(keys):
            self.show(t("Los simulados no tienen GPS: vuelve a pulsar «Arrancar simulados»"))
            return
        for key in keys:
            state = states[key] = telemetry(self.fleet.vehicles[key])
            plan = self.active_plan(key)
            home = plan.home if plan else None
            if (
                state["position"]
                and home
                and (distance_m(state["position"], home[:2]) > MAX_FROM_HOME_M)
            ):
                self.show(
                    key + t(" no está donde despega su plan: pulsa otra vez «Arrancar simulados»")
                )
                return
        if not crossing_accepted:
            routes = {k: self.route_of(k, states[k]) for k in keys}
            near = await asyncio.to_thread(separation.conflicts, routes)
            if near:
                self.warn_crossing(near, lambda: self.page.run_task(self.fly_all, None, True))
                return
        results = await asyncio.gather(
            *(
                self.fly_own_plan(k) if self.active_plan(k) else self.fly_drawn(k, True)
                for k in keys
            )
        )
        self.show(t("{n} de {count} drones en vuelo", n=sum(results), count=len(keys)))

    async def wait_for_gps(self, keys):
        """A simulator just started says it is at 0, 0 until it has a fix."""
        until = time.monotonic() + READY_TIMEOUT_S
        while not all((self.fleet.vehicles[k].manager.snapshot().gps_fix or 0) >= 3 for k in keys):
            if self.closed or time.monotonic() > until:
                return False
            await asyncio.sleep(0.5)
        return True

    def route_of(self, key, state):
        """Where this drone will fly from where it is: its .plan, or its drawn route."""
        plan = self.active_plan(key)
        if plan is None:
            start = state["position"] or (0.0, 0.0)
            return separation.path_route(start, self.drawn_route(key))
        try:
            parameters = self.fleet.vehicles[key].manager.parameter_snapshot()
            rtl = fc.converted(parameters, "RTL_ALT_M", "RTL_ALT")
        except ValueError:
            rtl = None
        start = state["position"] or (plan.home or (0.0, 0.0))[:2]
        return separation.route(plan, start, separation.RTL_ALT_M if rtl is None else rtl)

    def crossings(self, key, state):
        """Where this drone's route comes too close to the drones flying now: their routes
        if they fly one, where they are if they hover."""
        routes = {key: self.route_of(key, state)}
        for other, session in self.fleet.vehicles.items():
            data = telemetry(session)
            if other == key or data["armed"] is not True or data["position"] is None:
                continue
            route = self.route_of(other, data) if session.trajectory.points else []
            alt = data["alt"] or 0.0
            routes[other] = route or [(*data["position"], alt, alt)]
        return [c for c in separation.conflicts(routes) if key in (c.first, c.second)]

    def mission_pressed(self, e=None, crossing_accepted=False):
        """MISIÓN in flight: the drawn route, after checking it against the drones in the air."""
        session = self.selected()
        key = session.config.vehicle_id
        if not crossing_accepted:
            near = self.crossings(key, telemetry(session))
            if near:
                self.warn_crossing(near, lambda: self.mission_pressed(None, True))
                return
        self.dispatch("PATH")

    def warn_crossing(self, near, go):
        names = {k: t("Dron {i}", i=i + 1) for i, k in enumerate(self.fleet.vehicles)}
        lines = [
            t(
                "{a} y {b}: pasan a {distance:.1f} m",
                a=names[c.first],
                b=names[c.second],
                distance=c.distance_m,
            )
            for c in near
        ]

        def fly(e):
            self.page.pop_dialog()
            go()

        self.show(t("Las rutas se cruzan: ") + "; ".join(lines))
        self.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text(t("Las rutas se cruzan")),
                content=ft.Column(
                    tight=True,
                    controls=[
                        *(ft.Text(line, weight=ft.FontWeight.BOLD) for line in lines),
                        ft.Text(
                            t(
                                "Con menos de {h:g} m entre rutas y {v:g} m de altura, dos drones podrían chocar si pasan a la vez. Con drones simulados SafeFlight hace esperar a uno de los dos, pero lo más seguro es cambiar las rutas.",
                                h=separation.HORIZONTAL_M,
                                v=separation.VERTICAL_M,
                            ),
                            size=13,
                        ),
                    ],
                ),
                actions=[
                    ft.TextButton(t("Cancelar"), on_click=lambda e: self.page.pop_dialog()),
                    ft.TextButton(t("Volar igualmente"), on_click=fly),
                ],
            )
        )

    async def fly_own_plan(self, key):
        session = self.fleet.vehicles[key]
        token = session.connection_id
        self.pending[key] = "MISSION"
        session.stop_event.clear()
        try:
            until = time.monotonic() + READY_TIMEOUT_S
            while session.manager.guard.state != cg.AUTHORIZED:
                if self.closed or session.stop_event.is_set() or time.monotonic() > until:
                    return False
                if not self.authorize_simulator(session):
                    await asyncio.sleep(1)
            return await self.command("MISSION", key, token, 3.0, session.trajectory)
        finally:
            self.pending.pop(key, None)

    def return_all(self, e=None):
        """RTL for every simulated drone in the air."""
        flying = [k for k in self.simulated() if telemetry(self.fleet.vehicles[k])["armed"] is True]
        for key in flying:
            self.smart_return(key)
        if not flying:
            self.show(t("Ningún simulado en vuelo"))

    # -- plans ---------------------------------------------------------------------------
    async def pick_plans(self, multiple):
        picker = getattr(self, "file_picker", None)
        if picker is None:
            raise ValueError(t("Selector de archivos no disponible"))
        files = await picker.pick_files(
            dialog_title=t("Cargar misión QGroundControl (.plan)"),
            with_data=bool(self.page.web),
            allow_multiple=multiple,
            file_type=ft.FilePickerFileType.CUSTOM,
            allowed_extensions=["plan"],
        )
        plans = []
        for chosen in sorted(files or [], key=lambda f: f.name):
            if self.page.web:
                data = chosen.bytes or b""
            else:
                with open(chosen.path, "rb") as source:
                    data = source.read()
            plans.append(mplan.parse_plan_bytes(data, source_name=chosen.name))
        return plans

    async def load_plan(self, e=None):
        """One file is shared among the drones; several, one for each drone in name order."""
        try:
            plans = await self.pick_plans(multiple=True)
            if not plans:
                return
            if len(plans) == 1:
                self.apply_plan(plans[0])
            else:
                self.assign_plans(plans)
        except Exception as exc:
            self.show(t("No se pudo cargar el .plan: ") + str(exc))
            return
        self.render_cards()
        self.page.update()
        await self.show_plan_on_map(plans[0])
        self.ask_landing()

    async def load_drone_plan(self, key):
        try:
            plans = await self.pick_plans(multiple=False)
            if not plans:
                return
            self.give_plan({key: plans[0]})
        except Exception as exc:
            self.show(t("No se pudo cargar el .plan: ") + str(exc))
            return
        self.show(t("{name} asignado a {key}", name=plans[0].source_name, key=key))
        self.render_cards()
        self.page.update()
        await self.show_plan_on_map(plans[0])
        self.ask_landing()

    async def show_plan_on_map(self, plan):
        view = mplan.fit_view(plan)
        if view is not None:
            with contextlib.suppress(Exception):  # map not mounted yet
                await self.map.center_on(
                    point=fm.MapLatitudeLongitude(view.lat, view.lon), zoom=view.zoom
                )

    def apply_plan(self, plan):
        keys = list(self.fleet.vehicles)
        if plan.errors:
            raise ValueError(t("{len} error(es): ", len=len(plan.errors)) + str(plan.errors[0]))
        self.set_trajectories(dict(zip(keys, split_plan(plan, len(keys)), strict=True)))
        self.mission_plan = plan
        self.drone_plans = {keys[0]: plan} if len(keys) == 1 else {}
        self.plan_name = plan.source_name
        self.plan_label.value = t(
            "{name} · repartido en {count} drones", name=plan.source_name, count=len(keys)
        )
        self.load_selected()
        self.show(t("Misión cargada y repartida. Nada se ejecuta sin autorizar cada dron."))

    def set_trajectories(self, shares):
        """Every drone's points, or none if one of them is not valid."""
        previous = {
            k: [(p.x, p.y, p.z) for p in self.fleet.vehicles[k].trajectory.points] for k in shares
        }
        try:
            for key, points in shares.items():
                self.fleet.set_trajectory(key, points)
        except Exception:
            for key, points in previous.items():
                self.fleet.set_trajectory(key, points)
            raise
        self.fleet.save()

    def assign_plans(self, plans):
        keys = list(self.fleet.vehicles)
        if len(plans) != len(keys):
            raise ValueError(t("{n} planes para {count} drones", n=len(plans), count=len(keys)))
        self.give_plan(dict(zip(keys, plans, strict=True)))
        self.show(t("Un plan para cada dron: ya se pueden volar todos a la vez"))

    def give_plan(self, plans):
        for plan in plans.values():
            if plan.errors:
                raise ValueError(f"{plan.source_name}: {plan.errors[0]}")
        self.set_trajectories({k: split_plan(p, 1)[0] for k, p in plans.items()})
        self.mission_plan = None
        self.drone_plans |= plans
        self.plan_label.value = "\n".join(
            f"{k}: {self.drone_plans[k].source_name}"
            for k in self.fleet.vehicles
            if k in self.drone_plans
        )
        self.render_plan_label()
        self.load_selected()

    # -- landing points ------------------------------------------------------------------
    def landing_points(self) -> list[tuple[float, float]]:
        """Those of the loaded plans and those marked here, each once."""
        plans = [getattr(self, "mission_plan", None), *getattr(self, "drone_plans", {}).values()]
        found = [(p[0], p[1]) for plan in plans if plan for p in plan.landing_points]
        unique: list[tuple[float, float]] = []
        for point in [*found, *getattr(self, "added_landing", [])]:
            if all(distance_m(point, other) > 1.0 for other in unique):
                unique.append(point)
        return unique

    def nearest_landing_m(self, position) -> float | None:
        points = self.landing_points()
        if position is None or not points:
            return None
        return min(distance_m(position, point) for point in points)

    def ask_landing(self):
        """After loading plans without any landing point, offer to mark them on the map."""
        if self.landing_points():
            return

        def mark(e):
            self.page.pop_dialog()
            self.toggle_landing(on=True)

        self.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text(t("Este plan no tiene puntos de aterrizaje")),
                content=ft.Text(
                    t(
                        "Sirven para saber dónde puede bajar un dron si se queda sin batería o tiene que aterrizar lejos de casa. ¿Quieres marcarlos ahora en el mapa?"
                    ),
                    size=13,
                ),
                actions=[
                    ft.TextButton(t("Ahora no"), on_click=lambda e: self.page.pop_dialog()),
                    ft.TextButton(t("Marcarlos en el mapa"), on_click=mark),
                ],
            )
        )

    def toggle_landing(self, e=None, on=None):
        self.placing_landing = not getattr(self, "placing_landing", False) if on is None else on
        if self.placing_landing:
            self.show(
                t(
                    "Pulsa en el mapa donde pueda aterrizar un dron. Para terminar, vuelve a pulsar «Puntos de aterrizaje»."
                )
            )
        else:
            self.show(t("Puntos de aterrizaje: {n}", n=len(self.landing_points())))

    def landing_routes(self) -> list[list[tuple[float, float]]]:
        """Every route the drones will fly: the loaded plans and the routes on the map."""
        plans = [getattr(self, "mission_plan", None), *getattr(self, "drone_plans", {}).values()]
        routes = [mplan.plan_route(plan) for plan in plans if plan]
        routes += [[(p.x, p.y) for p in s.trajectory.points] for s in self.fleet.vehicles.values()]
        return [r for r in routes if r]

    def add_landing(self, lat, lon):
        if not valid_coordinates(lat, lon):
            return
        reason = mplan.landing_too_far((lat, lon), self.landing_routes())
        if reason:
            self.show(t("Punto de aterrizaje no añadido: {reason}.", reason=reason))
            return
        self.added_landing = [*getattr(self, "added_landing", []), (lat, lon)]
        self.show(t("Punto de aterrizaje H{n} añadido", n=len(self.landing_points())))

    def landing_options(self, session, data) -> list[tuple[str, tuple, float | None]]:
        """(name, (lat, lon, alt), seconds) for every landing point, from where the drone is now.
        It flies there at its height, or climbs first to the RTL height (at most the take-off
        ceiling), and never faster than the command guard allows."""
        position, alt = data.get("position"), data.get("alt")
        if position is None or alt is None:
            return []
        parameters = session.manager.parameter_snapshot()
        try:
            rtl = fc.converted(parameters, "RTL_ALT_M", "RTL_ALT")
        except ValueError:
            rtl = None
        top = self.fleet.site.ceiling_m
        ceiling = top if rtl is None else min(rtl, top)
        fly = max(alt, ceiling)
        return [
            (
                f"H{n}",
                (lat, lon, fly),
                return_seconds(
                    parameters,
                    distance_m(position, (lat, lon)),
                    alt,
                    fly,
                    LANDING_MAX_SPEED_MPS,
                ),
            )
            for n, (lat, lon) in enumerate(self.landing_points(), start=1)
        ]

    def render_return_choice(self, flying):
        names = [HOME] + [f"H{n}" for n in range(1, len(self.landing_points()) + 1)]
        if [o.key for o in self.return_choice.options] != names:
            self.return_choice.options = [
                ft.DropdownOption(key=HOME, text=t("Destino: Casa")),
                *(ft.DropdownOption(key=n, text=t("Destino: {name}", name=n)) for n in names[1:]),
            ]
            if self.return_choice.value not in names:
                self.return_choice.value = HOME
        self.return_choice.visible = flying and len(names) > 1

    def return_pressed(self, e=None):
        """RTL: home, or where the selector says. The selector goes back to home after each use."""
        key = self.fleet.active_id
        if key is None:
            return
        target = self.return_choice.value or HOME
        self.return_choice.value = HOME
        if target == HOME:
            self.smart_return(key)
        else:
            self.ask_return_to(key, target)

    def smart_return(self, key, data=None, name=None, home=True):
        """Home while the battery reaches it, else the quickest landing point in reach, else
        land here. With home=False home is left out (its way back is unknown)."""
        session = self.fleet.vehicles[key]
        data = data or self.last_data.get(key) or {}
        name = name or session.config.name or key
        options = self.landing_options(session, data) if data else []
        needed, time_left = data.get("needed"), data.get("time_left")
        choice = choose_return(time_left, needed, options, home=home)
        self.fleet.log(
            key,
            "RETURN",
            dict(choice=choice.kind, point=choice.name, time_left=time_left, needed=needed),
        )
        if choice.kind == HOME:
            if data.get("mode") != "RTL":
                self.dispatch("RTL", key)
            self.show(t("{name}: vuelve a casa (RTL)", name=name))
        elif choice.kind == POINT:
            self.dispatch("LANDAT", key, point=choice.point)
            self.show(
                t(
                    "{name}: la batería no llega a casa; va a {point} y aterriza allí",
                    name=name,
                    point=choice.name,
                )
            )
        else:
            self.dispatch("LAND", key)
            self.show(
                t(
                    "{name}: la batería no llega a casa ni a ningún punto de aterrizaje; aterriza donde está (LAND)",
                    name=name,
                )
            )

    def ask_return_to(self, key, target):
        """The operator chose a landing point: say how far it is and whether the battery reaches it."""
        session = self.fleet.vehicles[key]
        data = self.last_data.get(key) or {}
        option = next((o for o in self.landing_options(session, data) if o[0] == target), None)
        if option is None:
            self.show(t("No se sabe dónde está el dron: no se puede ir a {point}", point=target))
            return
        _, point, seconds = option
        far = distance_m(data["position"], point[:2])
        time_left = data.get("time_left")
        if time_left is None or seconds is None:
            battery = t("No se sabe si la batería llega.")
        elif fits(time_left, seconds):
            battery = t("La batería llega.")
        else:
            battery = t("Con la batería que queda puede no llegar.")
        when = "—" if seconds is None else f"{seconds:.0f} s"

        def go(e):
            self.page.pop_dialog()
            self.fleet.log(key, "RETURN", dict(choice=POINT, point=target, chosen=True))
            self.dispatch("LANDAT", key, point=point)
            self.show(
                t(
                    "{name}: va a {point} y aterriza allí",
                    name=session.config.name or key,
                    point=target,
                )
            )

        self.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text(t("¿Volver a {point} en vez de a casa?", point=target)),
                content=ft.Text(
                    t(
                        "{far:.0f} m, unos {when} hasta aterrizar. {battery}",
                        far=far,
                        when=when,
                        battery=battery,
                    ),
                    size=13,
                ),
                actions=[
                    ft.TextButton(t("Cancelar"), on_click=lambda e: self.page.pop_dialog()),
                    ft.TextButton(t("Ir a {point}", point=target), on_click=go),
                ],
            )
        )

    def landing_markers(self) -> list:
        return [
            fm.Marker(
                coordinates=fm.MapLatitudeLongitude(lat, lon),
                width=64,
                height=26,
                content=ft.Container(
                    bgcolor="#D90E1116",
                    border=ft.Border.all(1.5, TEXT),
                    border_radius=999,
                    padding=ft.Padding.symmetric(horizontal=7, vertical=2),
                    tooltip=t("Punto de aterrizaje"),
                    content=ft.Text(f"H{n}", size=12, weight=ft.FontWeight.BOLD, color=TEXT),
                ),
            )
            for n, (lat, lon) in enumerate(self.landing_points(), start=1)
        ]

    # -- refresh -------------------------------------------------------------------------
    def marker(self, index, key, data):
        color = vehicle_color(index)
        selected = key == self.fleet.active_id
        return fm.Marker(
            coordinates=fm.MapLatitudeLongitude(*data["position"]),
            width=70,
            height=70,
            content=ft.Container(
                on_click=lambda e, k=key: self.select_from_screen(k),
                content=ft.Column(
                    [
                        ft.Icon(
                            ft.Icons.NAVIGATION,
                            color=color,
                            size=34 if selected else 28,
                            rotate=ft.Rotate(math.radians(data["heading"] or 0)),
                        ),
                        ft.Container(
                            bgcolor=color if selected else "#D90E1116",
                            border=ft.Border.all(1, color),
                            border_radius=999,
                            padding=ft.Padding.symmetric(horizontal=8, vertical=2),
                            content=ft.Text(
                                str(index + 1),
                                size=12,
                                weight=ft.FontWeight.BOLD,
                                color="#0b0d10" if selected else TEXT,
                            ),
                        ),
                    ],
                    spacing=2,
                    tight=True,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ),
        )

    def chips(self, data) -> list[ft.Control]:
        def chip(text, warn=False):
            return ft.Container(
                bgcolor="#99000000",
                border=ft.Border.all(1, "#99EF4444" if warn else "#1FFFFFFF"),
                border_radius=7,
                padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                content=ft.Text(
                    text, size=12, weight=ft.FontWeight.W_600, color="#fecaca" if warn else TEXT
                ),
            )

        battery = battery_percent(data)
        return [
            chip(
                "BAT " + battery_text(data),
                battery is not None and battery < 30,
            ),
            chip("ALT " + number(data["alt"], " m")),
            chip(number(data["speed"], " m/s")),
            chip(data["mode"] or t("SIN ENLACE")),
        ]

    def tile_rows(self, data, session, limit=None) -> list[ft.Control]:
        def row(label, value, color=TEXT):
            return ft.Row(
                [
                    ft.Text(label, color=MUTED, size=13),
                    ft.Text(value, weight=ft.FontWeight.BOLD, size=13, color=color),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            )

        percent = battery_percent(data)
        battery_color = (
            TEXT if percent is None else BAD if percent < 30 else WARN if percent < 55 else OK
        )
        battery = battery_text(data)
        if data["voltage"] is not None:
            battery += " · " + number(data["voltage"], " V")
        link = (
            ("HB " + number(data["heartbeat"], " s"), OK)
            if data["fresh"]
            else (session.fault or t("sin enlace"), MUTED)
        )
        charge = data.get("charge")
        disagrees = (
            charge is not None
            and data["battery"] is not None
            and abs(charge - data["battery"]) > DISAGREEMENT
        )
        # In order of importance: a low tile shows only the first ones.
        waits_for = getattr(self, "live_separation", None) and self.live_separation.waiting.get(
            session.config.vehicle_id
        )
        rows: list[ft.Control] = [
            *(
                [
                    row(
                        t("Separación"),
                        t("espera a {name}", name=self.vehicle_name(waits_for)),
                        WARN,
                    )
                ]
                if waits_for
                else []
            ),
            row(t("Batería"), battery, battery_color),
            *([row(t("% según el dron"), f"{data['battery']}%", WARN)] if disagrees else []),
            row(t("Tiempo de batería"), time_left_text(data)),
            row(t("Altitud"), number(data["alt"], " m")),
            row(t("Velocidad"), number(data["speed"], " m/s")),
            row(t("Modo"), data["mode"] or "—"),
            row(t("Enlace"), *link),
            row(t("Distancia a casa"), number(data["home"], " m", 0)),
            *(
                [row(t("Aterrizaje más cercano"), number(nearest, " m", 0))]
                if (nearest := self.nearest_landing_m(data.get("position"))) is not None
                else []
            ),
            row(t("Tiempo de vuelo"), clock(data.get("flight_time"))),
            row("GPS", "—" if data["sats"] is None else f"{data['sats']} sat"),
            row(t("Vel. vertical"), "—" if data["climb"] is None else f"{data['climb']:+.1f} m/s"),
        ]
        return rows[:limit]

    def with_flight_time(self, key, data) -> dict[str, Any]:
        """Time since the drone armed, measured here (it restarts when it disarms)."""
        since = self.armed_since
        if data["armed"] is True:
            since.setdefault(key, time.monotonic())
        elif data["armed"] is False:
            since.pop(key, None)
        start = since.get(key)
        return data | {"flight_time": None if start is None else time.monotonic() - start}

    def with_charge(self, key, session, data) -> dict[str, Any]:
        """Battery percentage corrected with the voltage measured before arming."""
        if not data["fresh"]:
            return data | {"charge": None, "time_left": None, "needed": None}
        parameters = session.manager.parameter_snapshot()
        cells = cell_count(parameters.get("MOT_BAT_VOLT_MAX"))
        charge = self.charges.setdefault(key, ChargeEstimate()).update(
            data["voltage"], data["current"], data["battery"], data["armed"], cells
        )
        data = data | {"charge": charge}
        left = self.times_left.setdefault(key, TimeLeft()).update(
            time.monotonic(),
            data["armed"],
            data["current"],
            battery_percent(data),
            parameters.get("BATT_CAPACITY"),
        )
        needed = None
        if data["home"] is not None and data["alt"] is not None:
            needed = return_seconds(parameters, data["home"], data["alt"])
        return data | {"time_left": left, "needed": needed}

    def render_camera_tabs(self, keys, key):
        """Drone tabs over the camera, rebuilt only when the fleet changes: a control
        replaced on every refresh loses the click that lands between two updates."""
        if list(self.drone_tabs) != keys:
            self.drone_tabs = {
                k: ft.Container(
                    width=34,
                    height=34,
                    border_radius=10,
                    alignment=ft.Alignment.CENTER,
                    on_click=lambda e, k=k: self.select_from_screen(k),
                    content=ft.Text(str(i + 1), weight=ft.FontWeight.BOLD),
                )
                for i, k in enumerate(keys)
            }
            self.camera_tabs.controls = [
                self.diag_button,
                self.ar_button,
                self.record_menu,
                *self.drone_tabs.values(),
            ]
        for i, (k, tab) in enumerate(self.drone_tabs.items()):
            chosen = k == key
            tab.bgcolor = vehicle_color(i) if chosen else "#CC0E1116"
            tab.border = ft.Border.all(1, vehicle_color(i) if chosen else LINE)
            assert isinstance(tab.content, ft.Text)
            tab.content.color = "#0b0d10" if chosen else TEXT

    def ar_resized(self, e):
        self.ar_size = (float(e.width), float(e.height))

    def toggle_ar(self, e=None):
        self.ar_canvas.visible = not self.ar_canvas.visible
        self.ar_button.bgcolor = ACCENT if self.ar_canvas.visible else "#8C000000"
        if not self.ar_canvas.visible:
            self.ar_canvas.shapes = []
        self.page.update()

    def virtual_camera(self, key):
        from safeflight.camera.live_camera import LiveCamera

        for camera in (self.cameras.get(key), self.videos.get(key)):
            if isinstance(camera, LiveCamera):
                return camera
        return None

    def video_mode(self, key) -> str:
        return self.video_modes.get(key, RECORD)

    def choose_video_mode(self, mode):
        key = self.fleet.active_id
        reads = self.reads_video(key)
        self.video_modes[key] = mode
        if reads != self.reads_video(key) and key not in self.flight_recordings:
            self.follow_video_mode(key)
        text = dict(VIDEO_MODES)[mode]
        later = t(" (desde el próximo vuelo)") if key in self.flight_recordings else ""
        self.show(f"{self.vehicle_name(key)}: {text}{later}")
        self.render_record_menu(key)
        self.page.update()

    def render_record_menu(self, key):
        recording = key in self.flight_recordings
        mode = self.video_mode(key)
        dot, label = self.record_menu.content.content.controls
        dot.visible = recording
        label.value = (
            "REC"
            if recording
            else {OFF: t("SIN GRABAR"), RECORD: t("GRABAR")}.get(mode, t("GRABAR + ORTO"))
        )
        self.record_menu.content.bgcolor = "#CCB91C1C" if recording else "#8C000000"
        config = self.fleet.vehicles[key].config if key in self.fleet.vehicles else None
        real = bool(config and config.real)
        for item in self.record_menu.items:
            if not item.data:
                continue
            if item.data.startswith("lens:"):
                item.visible = real  # the virtual camera's lens is known
                item.checked = real and item.data == "lens:" + config.camera
            else:
                item.checked = item.data == mode

    def lenses(self, key):
        """Lenses the quick mosaic is built for: the virtual camera's, the real camera's
        chosen one, or both IMX708 lenses while it is not known."""
        from safeflight.camera.orthomosaic import REAL_LENSES, VIRTUAL_LENS

        config = self.fleet.vehicles[key].config
        if not config.real:
            return (VIRTUAL_LENS,)
        chosen = REAL_LENSES.get(config.camera)
        return (chosen,) if chosen else tuple(REAL_LENSES.values())

    def choose_lens(self, lens):
        key = self.fleet.active_id
        session = self.fleet.vehicles[key]
        session.config = replace(session.config, camera=lens)
        self.fleet.save()
        self.show(f"{self.vehicle_name(key)}: {dict(LENS_CHOICES)[lens]}")
        self.render_record_menu(key)
        self.page.update()

    def recorder(self, key):
        """What records this drone's flights: its virtual camera, or the real camera's stream
        when SafeFlight reads it (see attach_video); None while there is no picture."""
        from safeflight.fleet.fleet_video import FleetVideo

        video = self.videos.get(key)
        if isinstance(video, FleetVideo) and not video.source.startswith("sim:"):
            return video
        return self.virtual_camera(key)

    def watch_recording(self, key, session, data):
        """Records each flight of a drone while it is armed, as chosen before take-off."""
        from safeflight.camera import flight_recording as fr

        recording = self.flight_recordings.get(key)
        camera = self.recorder(key)
        if data.get("armed") is True and recording is None and self.video_mode(key) != OFF:
            if camera is None:
                return  # no picture (a real drone's camera closed): it starts once opened
            mosaic = fr.QUICK_MOSAIC if self.video_mode(key) == QUICK else fr.NO_MOSAIC
            recording = self.flight_recordings[key] = fr.FlightRecording.new(
                key, mosaic, lenses=self.lenses(key)
            )
            self.show(t("{name}: grabando el vuelo", name=self.vehicle_name(key)))
        if recording is None:
            return
        if data.get("armed") is False:
            del self.flight_recordings[key]
            if camera is not None and camera.recording is recording:
                camera.recording = None
            self.page.run_task(self.finish_recording, key, recording)
            self.follow_video_mode(key)  # the mode may have changed during the flight
        elif camera is not None and camera.recording is not recording:
            camera.recording = recording  # the camera was (re)opened during the flight

    async def finish_recording(self, key, recording):
        await asyncio.to_thread(recording.close)
        name = self.vehicle_name(key)
        if recording.frames == 0:
            self.show(t("{name}: la grabación no tiene imágenes", name=name))
            return
        message = t(
            "{name}: vuelo grabado ({s:.0f} s)", name=name, s=recording.last_at - recording.first_at
        )
        photos = recording.photos
        if photos is not None and photos.poses:
            try:
                mosaics = await asyncio.to_thread(recording.build_mosaics)
                message += t(" y ortomosaico de {n} fotos", n=len(photos.poses))
                if len(mosaics) > 1:
                    message += t(" (uno por lente: el que encaje es la de la cámara)")
            except Exception as exc:
                message += t(" · sin ortomosaico: {error}", error=exc)
        elif photos is not None:
            message += t(" · sin ortomosaico: el dron debe volar a {m:g} m o más", m=5)
        self.show(message + t(" · en «Vuelos grabados»"))

    async def toggle_camera(self):
        """Shows or stops the selected real drone's camera. It only concerns this screen:
        the camera on the drone is not switched on or off."""
        key = self.fleet.active_id
        if self.camera_button.disabled:
            return
        self.camera_button.disabled = True
        try:
            self.open_cameras ^= {key}
            video = self.videos.get(key)
            if video is not None:
                await asyncio.to_thread(video.close)  # waits for the camera being read
            self.attach_video(key, self.fleet.vehicles[key].config.video_source)
        finally:
            self.camera_button.disabled = False
        self.render_camera_button(key)
        self.page.update()

    def follow_video_mode(self, key):
        """A real camera is played smoothly when not recorded, and read by SafeFlight when it
        is: reopens it if it is shown the other way."""
        if key not in self.open_cameras:
            return
        read = self.recorder(key) is not None
        if read != self.reads_video(key):
            self.page.run_task(self.reopen_camera, key)

    async def reopen_camera(self, key):
        video = self.videos.get(key)
        if video is not None:
            await asyncio.to_thread(video.close)  # waits for the camera being read
        self.attach_video(key, self.fleet.vehicles[key].config.video_source)
        self.page.update()

    def render_camera_button(self, key):
        config = self.fleet.vehicles[key].config
        opened = key in self.open_cameras
        self.camera_button.visible = config.real and bool(config.video_source)
        self.camera_button.tooltip = t("Cerrar cámara") if opened else t("Abrir cámara")
        self.camera_icon.icon = ft.Icons.VIDEOCAM_OFF if opened else ft.Icons.VIDEOCAM
        self.camera_text.visible = not opened
        self.camera_place.alignment = ft.Alignment.BOTTOM_RIGHT if opened else ft.Alignment.CENTER

    def toggle_video_diag(self, e=None):
        self.video_diag_panel.visible = not self.video_diag_panel.visible
        self.diag_button.bgcolor = ACCENT if self.video_diag_panel.visible else "#8C000000"
        self.page.update()

    def video_diagnostics(self, key) -> list[str]:
        """What the selected drone's video is doing: source, player or generator state."""
        source = self.fleet.vehicles[key].config.video_source
        lines = [t("Fuente: {value}", value=redact_url(source) if source else "—")]
        live = self.live.get(key)
        if live is not None and live.playing_source:
            snap = live.snapshot()
            lines += [
                f"{snap.label} · {snap.summary()}",
                t("Intentos de conexión: {attempts}", attempts=snap.attempts),
                t("Último error: {value}", value=snap.last_error or "—"),
            ]
            if snap.reason:
                lines.append(t("Motivo: {reason}", reason=snap.reason))
        video = self.videos.get(key) or self.cameras.get(key)
        if video is not None:
            state = video.snapshot()
            age = state["age_s"]
            lines.append(
                f"{state['status']} · {state['frames']} frames"
                + ("" if age is None else f" · {age:.1f} s")
            )
            error = getattr(video, "error", "")
            if error:
                lines.append(t("Último error: {value}", value=error))
        if len(lines) == 1:
            lines.append(t("Sin vídeo"))
        return lines

    def toggle_alt_chart(self, e=None):
        self.alt_panel.visible = not self.alt_panel.visible
        self.page.update()

    def sample_altitudes(self, readings, times):
        """One altitude and battery time per drone and second; a gap where the link does not say."""
        now = time.monotonic()
        if now - self.alt_sampled_at < 1:
            return
        self.alt_sampled_at = now
        for history, values in ((self.alt_history, readings), (self.time_history, times)):
            for key in list(history):
                if key not in values:
                    del history[key]
            for key, value in values.items():
                history.setdefault(key, deque(maxlen=ALT_SAMPLES)).append(value)

    def watch_battery(self, key, session, data, name):
        """Warning, automatic return and landing as the battery runs out, each once."""
        stage = self.ladders.setdefault(key, ReturnLadder()).update(
            data["armed"], data.get("time_left"), data.get("needed")
        )
        if stage is None:
            return
        self.fleet.log(
            key,
            "BATTERY",
            dict(stage=stage, time_left=data.get("time_left"), needed=data.get("needed")),
        )
        if stage == WARNING:
            self.show(t("{name}: queda poca batería, hay que volver ya", name=name))
        elif stage == RETURN and session.config.real:
            # On the real drone Juan prefers landing where it is to a return flight.
            if data["mode"] != "LAND":
                self.dispatch("LAND", key)
            self.show(t("{name}: batería justa, aterriza donde está (LAND)", name=name))
        elif stage == RETURN:
            if data["mode"] not in ("RTL", "LAND"):
                self.smart_return(key, data, name)
            else:
                self.show(t("{name}: batería justa para volver, vuelve solo (RTL)", name=name))
        elif stage == LAND and session.config.real:
            if data["mode"] != "LAND":
                self.dispatch("LAND", key)
            self.show(t("{name}: batería casi agotada, aterriza donde está (LAND)", name=name))
        elif stage == LAND:
            if data["mode"] == "LAND":
                self.show(t("{name}: batería casi agotada, aterriza donde está (LAND)", name=name))
            elif session.manager.landing_target is not None:
                self.show(
                    t("{name}: batería casi agotada, sigue hacia el punto de aterrizaje", name=name)
                )
            else:
                # Home or a landing point still in reach is better than coming down anywhere;
                # without the way home only a landing point can be checked.
                self.smart_return(key, data, name, home=fc.finite(data.get("needed")))
        self.alt_panel.visible = True

    def vehicle_name(self, key):
        session = self.fleet.vehicles.get(key)
        return (session.config.name if session else None) or key

    def watch_separation(self, keys):
        """Simulated drones in the air that would come too close: the one that makes way waits
        in place until the other has gone by (see mission/live_separation.py)."""
        tracks = []
        for key in keys:
            session = self.fleet.vehicles[key]
            data = self.last_data.get(key) or {}
            if session.config.real or not data.get("fresh") or data.get("armed") is not True:
                continue
            if data.get("position") is None or data.get("alt") is None:
                continue
            north, east = data.get("velocity") or (0.0, 0.0)
            tracks.append(
                ls.Track(
                    key,
                    *data["position"],
                    data["alt"],
                    north,
                    east,
                    data.get("climb") or 0.0,
                    data.get("mode"),
                    session.manager.landing_target is not None,
                )
            )
        for action in self.live_separation.update(tracks, keys):
            name, other = self.vehicle_name(action.key), self.vehicle_name(action.other)
            self.fleet.log(
                action.key,
                "SEPARATION",
                dict(
                    action=action.kind, other=action.other, distance_m=round(action.distance_m, 1)
                ),
            )
            if action.kind == ls.HOLD:
                self.dispatch("HOLD", action.key)
                self.show(
                    t(
                        "{name} se para y espera: {other} pasa a {far:.0f} m",
                        name=name,
                        other=other,
                        far=action.distance_m,
                    )
                )
            elif action.kind == ls.RESUME:
                self.dispatch("RESUME", action.key)
                self.show(t("{name} sigue: {other} ya ha pasado", name=name, other=other))
            elif action.kind == ls.BLOCKED:
                self.show(
                    t(
                        "{name} y {other} vienen de frente y se han parado los dos: mueve uno (otra altura o a casa)",
                        name=name,
                        other=other,
                    )
                )
            elif {action.key, action.other} & set(self.live_separation.waiting):
                self.show(
                    t(
                        "{name} y {other} siguen acercándose ({far:.0f} m) aunque uno se ha parado: decide tú",
                        name=name,
                        other=other,
                        far=action.distance_m,
                    )
                )
            else:
                self.show(
                    t(
                        "{name} y {other} se acercan ({far:.0f} m) y SafeFlight no puede parar a ninguno: decide tú",
                        name=name,
                        other=other,
                        far=action.distance_m,
                    )
                )

    def battery_watch_key(self, keys):
        """The drone the battery chart follows: the selected one if it is warned, else the first."""
        warned = [k for k in keys if self.ladders.get(k, ReturnLadder()).stage != NORMAL]
        if self.fleet.active_id in warned:
            return self.fleet.active_id
        return warned[0] if warned else None

    def render_time_chart(self, key, index):
        """Battery time against the time the way home needs: when they meet, it returns."""
        history = self.time_history.get(key, ())
        offset = ALT_SAMPLES - len(history)
        left, needed = [], []
        for i, (time_left, way_home) in enumerate(history):
            if time_left is not None:
                left.append(fch.LineChartDataPoint(offset + i, time_left / 60))
            if way_home is not None:
                needed.append(fch.LineChartDataPoint(offset + i, return_point(way_home) / 60))
        series = [
            fch.LineChartData(points=points, stroke_width=2, color=color)
            for points, color in ((left, vehicle_color(index)), (needed, WARN))
            if points
        ]
        self.alt_title.value = t(
            "Dron {i} · batería (color) y vuelta a casa (naranja), en minutos", i=index + 1
        )
        self.alt_chart.data_series = series
        self.alt_chart.max_y = math.ceil(max([p.y for s in series for p in s.points] + [1]) + 0.5)

    def render_alt_chart(self, keys):
        watched = self.battery_watch_key(keys)
        if watched is not None:
            self.render_time_chart(watched, keys.index(watched))
            return
        self.alt_title.value = t("Altura (m) · últimos 2 minutos")
        series, top = [], 10.0
        for index, key in enumerate(keys):
            history = self.alt_history.get(key, ())
            offset = ALT_SAMPLES - len(history)
            points = [
                fch.LineChartDataPoint(offset + i, alt)
                for i, alt in enumerate(history)
                if alt is not None
            ]
            if points:
                top = max(top, max(p.y for p in points) + 2)
                series.append(
                    fch.LineChartData(points=points, stroke_width=2, color=vehicle_color(index))
                )
        self.alt_chart.data_series = series
        self.alt_chart.max_y = math.ceil(top)

    async def upload_plan(self, e=None):
        """Whole loaded .plan to the selected drone; a real one only takes a plan already flown."""
        s = self.selected()
        plan = self.active_plan(s.config.vehicle_id)
        if plan is None:
            self.show(
                t("La ruta de este dron está dibujada en el mapa: carga otra vez el .plan")
                if self.plan_for(s.config.vehicle_id)
                else t("Carga antes el .plan de la misión")
            )
            return
        key, token, manager = s.config.vehicle_id, s.connection_id, s.manager
        if self.pending.get(key):
            self.show(key + t(" · espera la confirmación de la orden pendiente"))
            return
        self.pending[key] = "MISSION"

        def execute():
            with s.operation_lock:
                if s.connection_id != token or s.manager is not manager:
                    return False
                return manager.upload_mission(plan)

        try:
            ok = await asyncio.to_thread(execute)
            self.show(
                key
                + (
                    t(" · misión guardada y releída igual que el .plan")
                    if ok
                    else t(" · misión no subida: ") + manager.last_error
                )
            )
        except Exception as exc:
            self.show(key + " · " + str(exc))
        finally:
            if self.pending.get(key) == "MISSION":
                self.pending.pop(key, None)

    async def import_sitl_result(self, e=None):
        """Reads a SITL result of the loaded .plan. Display only: it never enables a command."""
        plan = getattr(self, "mission_plan", None)
        if plan is None:
            self.show(t("Carga antes el .plan de la misión"))
            return
        picker = getattr(self, "file_picker", None)
        if picker is None:
            self.show(t("Selector de archivos no disponible"))
            return
        try:
            files = await picker.pick_files(
                dialog_title=t("Importar resultado SITL (result.json)"),
                with_data=bool(self.page.web),
                allow_multiple=False,
                file_type=ft.FilePickerFileType.CUSTOM,
                allowed_extensions=["json"],
            )
            if not files:
                return
            chosen = files[0]
            # Read on every import (rotations apply without restarting); never logged or stored.
            key, key_note = sitl_trust.load_key()
            verifier = sitl_trust.make_verifier(key)
            if self.page.web:
                # No file system: evidence cannot be checked, the result stays unverified.
                result = sitl.assess(chosen.bytes or b"", plan, None, chosen.name, verifier)
            else:
                result = sitl.load_result(chosen.path, plan, verifier)
            del key
        except Exception as exc:
            self.show(t("No se pudo leer el resultado: {ex}", ex=exc))
            return
        self.show_sitl_result(result, sitl.mission_status(plan, result), key_note)

    def show_sitl_result(self, result, status, key_note=""):
        from safeflight.app import SafeFlightApp

        lines = [
            t("Misión: ") + mplan.STATUS_LABELS[status],
            *SafeFlightApp._sitl_result_lines(result),
        ]
        if key_note:
            lines.append(key_note)
        self.show(sitl.OUTCOME_LABELS[result.outcome] + ".")
        self.page.show_dialog(
            ft.AlertDialog(
                title=ft.Text(t("Resultado SITL · ") + sitl.OUTCOME_LABELS[result.outcome]),
                content=ft.Container(
                    width=560,
                    height=380,
                    content=ft.Column(
                        [ft.Text(line, size=12, selectable=True) for line in lines],
                        scroll=ft.ScrollMode.AUTO,
                        spacing=4,
                    ),
                ),
                actions=[ft.TextButton(t("Cerrar"), on_click=lambda e: self.page.pop_dialog())],
            )
        )

    def render_screen(self):
        keys = list(self.fleet.vehicles)
        # Margins and padding of the panel, then one row every TILE_ROW_H.
        rows = int((self.grid_cells()[0][3] - 44) // TILE_ROW_H)
        connected, with_video = 0, 0
        altitudes, times = {}, {}
        for index, key in enumerate(keys):
            session = self.fleet.vehicles[key]
            data = self.with_flight_time(key, self.with_charge(key, session, telemetry(session)))
            altitudes[key] = data["alt"] if data["fresh"] else None
            times[key] = (data["time_left"], data["needed"])
            self.last_data[key] = data
            self.watch_recording(key, session, data)
            self.watch_battery(key, session, data, t("Dron {i}", i=index + 1))
            connected += bool(data["fresh"])
            video = session.config.video_source
            shown = not session.config.real or key in self.open_cameras
            with_video += bool(data["fresh"] and video and shown)
            if self.view == "fleet":
                self.tile_data[key].controls = self.tile_rows(data, session, rows)
                self.tile_names[key].value = t("Dron {i}", i=index + 1) + (
                    t(" · REAL") if session.config.real else ""
                )
                self.tile_borders[key].border = ft.Border.all(
                    2, vehicle_color(index) if data["fresh"] else LINE
                )
            route = getattr(self, "card_routes", {}).get(key)
            if route is not None and self.setup_layer.visible:
                route.content = self.route_text(key)  # a route drawn replaces the .plan
                self.render_plan_label()
            heartbeat = self.card_heartbeats.get(key)
            if heartbeat is not None and self.setup_layer.visible:
                heartbeat.value = (
                    t(
                        "Heartbeat hace {age} · {sats} sat · {mode}",
                        age=number(data["heartbeat"], " s"),
                        sats="—" if data["sats"] is None else data["sats"],
                        mode=data["mode"] or "—",
                    )
                    if data["fresh"]
                    else session.fault or t("Sin heartbeat")
                )
                heartbeat.color = TEXT if data["fresh"] else MUTED
        count = len(keys)
        self.fleet_subtitle.value = t(
            "{count} de {max} drones · {connected} conectados",
            count=count,
            max=MAX_VEHICLES,
            connected=connected,
        )
        self.stat_configured.value = f"{count} / {MAX_VEHICLES}"
        self.stat_connected.value = str(connected)
        self.stat_video.value = str(with_video)
        self.sample_altitudes(altitudes, times)
        self.watch_separation(keys)
        if self.alt_panel.visible:
            self.render_alt_chart(keys)
        everyone = connected == count
        self.connect_all_button.content = (
            t("DESCONECTAR TODOS") if everyone else t("CONECTAR TODOS")
        )

        key = self.fleet.active_id
        index = keys.index(key)
        session = self.selected()
        data = self.with_flight_time(key, self.with_charge(key, session, telemetry(session)))
        color = vehicle_color(index)
        self.flight_target.value = t("Dron {i} seleccionado", i=index + 1)
        self.camera_frame.border = ft.Border.all(1, color)
        self.camera_label.value = (
            t("DRON {i}", i=index + 1)
            + " · "
            + (
                t("DRON REAL")
                if session.config.real
                else t("SIMULADO")
                if session.config.video_source.startswith("sim:")
                else t("CÁMARA VIRTUAL")
                if session.config.video_source.startswith("nadir:")
                else t("VÍDEO")
            )
        )
        self.camera_chips.controls = self.chips(data)
        self.diag_button.bgcolor = ACCENT if self.video_diag_panel.visible else "#8C000000"
        self.ar_button.bgcolor = ACCENT if self.ar_canvas.visible else "#8C000000"
        self.render_record_menu(key)
        if self.ar_canvas.visible and session.config.video_source.startswith("nadir:"):
            # The AR camera model looks ahead; the virtual camera looks straight down.
            self.ar_canvas.shapes = ar_overlay.notice(
                t("AR NO DISPONIBLE CON LA CÁMARA CENITAL"), "#ffc800", self.ar_size[0], 0.3, 44
            )
        elif self.ar_canvas.visible:
            vehicle = session.manager.link.vehicle if session.manager.link else None
            self.ar_canvas.shapes = ar_overlay.shapes(
                vehicle,
                session.manager.home_location,
                session.trajectory.points,
                self.ar_camera,
                self.ar_size,
                session.manager.gps_position_age_s(),
                top=44,  # below the drone tabs
            )
        if self.video_diag_panel.visible:
            self.video_diag.value = "\n".join(self.video_diagnostics(key))
        self.render_camera_tabs(keys, key)
        self.render_camera_button(key)
        guard = session.manager.guard
        state = t("AUTORIZADO") if guard.state == cg.AUTHORIZED else t("SIN AUTORIZAR")
        self.selected_pill.controls = [
            ft.Container(width=9, height=9, border_radius=5, bgcolor=color),
            ft.Text(t("Dron {i}", i=index + 1), weight=ft.FontWeight.BOLD),
            ft.Text(data["mode"] or t("SIN ENLACE"), color=MUTED),
            ft.Text("ALT " + number(data["alt"], " m"), color=MUTED),
            ft.Text("VEL " + number(data["speed"], " m/s"), color=MUTED),
            ft.Text(
                "BAT "
                + battery_text(data)
                + ("" if data["voltage"] is None else " · " + number(data["voltage"], " V")),
                color=MUTED,
            ),
            ft.Text(
                t("QUEDAN ") + time_left_text(data),
                color={WARNING: WARN, RETURN: BAD, LAND: BAD}.get(
                    self.ladders.get(key, ReturnLadder()).stage, MUTED
                ),
            ),
            ft.Text("SAT " + ("—" if data["sats"] is None else str(data["sats"])), color=MUTED),
            ft.Text("T " + clock(data.get("flight_time")), color=MUTED),
            ft.Text(
                state, color=OK if guard.state == cg.AUTHORIZED else WARN, weight=ft.FontWeight.BOLD
            ),
        ]
        flying = data["armed"] is True
        self.flight_button.content = "LAND" if flying else "TAKEOFF"
        self.flight_button.icon = ft.Icons.ARROW_DOWNWARD if flying else ft.Icons.ARROW_UPWARD
        style = self.flight_button.style
        if style is not None:
            style.bgcolor = WARN if flying else OK
            style.color = "#2a1700" if flying else "#06210f"
        self.flight_button.disabled = key in self.pending and not flying
        self.rtl_button.visible = flying
        self.render_return_choice(flying)
        self.mission_button.visible = flying and bool(session.trajectory.points)
