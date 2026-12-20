"""Recorded flights watched again: the video next to the map, moving together.

The frames are the JPEG files of the recording (camera/flight_recording.py), shown as
pictures at the recorded rate; the map draws the whole flight and the drone where it was
at the frame on screen. Nothing here talks to a drone.
"""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path

import flet as ft
import flet_map as fm

from safeflight.camera import flight_recording as fr
from safeflight.config import offline_map
from safeflight.i18n import t

SPEEDS = (1, 2, 4)
TEXT, MUTED, ACCENT, LINE = "#e6edf3", "#8b949e", "#2563eb", "#2a323d"


def clock(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60:d}:{seconds % 60:02d}"


def describe(recording: fr.Recording, name: str) -> str:
    when = recording.started.replace("T", " ")[:16]
    extra = t(" · con ortomosaico") if recording.mosaic_image else ""
    return f"{name} · {when} UTC · {clock(recording.duration_s)}{extra}"


class ReplayView:
    def __init__(self, page_task, names=lambda key: key, root: Path | None = None):
        self.page_task, self.names, self.root = page_task, names, root
        self.recording: fr.Recording | None = None
        self.index = 0
        self.playing = False
        self.speed = 1
        self.list = ft.Column(spacing=0, scroll=ft.ScrollMode.AUTO, height=110)
        self.image = ft.Image(src=b"", fit=ft.BoxFit.CONTAIN, expand=True, gapless_playback=True)
        self.path = fm.PolylineLayer(polylines=[])
        self.marker = fm.MarkerLayer(markers=[])
        self.map = fm.Map(
            initial_center=fm.MapLatitudeLongitude(41.2757, 1.9871),
            initial_zoom=18,
            expand=True,
            layers=[
                fm.TileLayer(url_template=offline_map.url_template()),
                fm.TileLayer(
                    url_template="https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                    user_agent_package_name="org.safeflight.desktop",
                ),
                self.path,
                self.marker,
            ],
        )
        self.slider = ft.Slider(min=0, max=1, value=0, expand=True, on_change=self.seek)
        self.play_button = ft.IconButton(ft.Icons.PLAY_ARROW, on_click=self.toggle_play)
        self.speed_button = ft.TextButton("×1", on_click=self.next_speed)
        self.time_text = ft.Text("0:00 / 0:00", color=MUTED)
        self.pose_text = ft.Text("", color=MUTED)
        self.folder_text = ft.Text("", size=12, color=MUTED, selectable=True)
        self.mosaics = ft.Row(wrap=True, spacing=16)
        self.mosaic_box = ft.Column(
            [ft.Text(t("Ortomosaico del vuelo"), color=TEXT), self.mosaics], visible=False
        )
        self.player = ft.Column(
            visible=False,
            controls=[
                ft.Row(
                    height=420,
                    controls=[
                        ft.Container(content=self.image, expand=3, bgcolor="black"),
                        ft.Container(content=self.map, expand=2),
                    ],
                ),
                ft.Row([self.play_button, self.speed_button, self.slider, self.time_text]),
                self.pose_text,
                self.folder_text,
                self.mosaic_box,
            ],
        )
        self.empty = ft.Text(t("Todavía no hay vuelos grabados."), color=MUTED)
        self.control = ft.Column(
            expand=True,
            visible=False,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                ft.Text(
                    t(
                        "Cada vuelo se graba mientras el dron está armado, si así se eligió antes del vuelo."
                    ),
                    color=MUTED,
                ),
                self.empty,
                self.list,
                self.player,
            ],
        )

    # -- list -----------------------------------------------------------------------------
    def refresh(self):
        rows = []
        for folder in fr.recordings(self.root):
            try:
                recording = fr.read_recording(folder)
            except OSError, ValueError, KeyError:
                continue  # not a recording, or one damaged beyond reading
            rows.append(
                ft.TextButton(
                    describe(recording, self.names(recording.vehicle_id)),
                    on_click=lambda e, f=folder: self.open(f),
                )
            )
        self.list.controls = rows
        self.empty.visible = not rows

    # -- player ---------------------------------------------------------------------------
    def open(self, folder: Path):
        self.playing = False
        self.recording = recording = fr.read_recording(folder)
        self.index = 0
        self.slider.max = max(1, recording.frames - 1)
        path = recording.path()
        self.path.polylines = (
            [
                fm.PolylineMarker(
                    coordinates=[fm.MapLatitudeLongitude(lat, lon) for lat, lon in path],
                    color="#38bdf8",
                    stroke_width=3,
                )
            ]
            if path
            else []
        )
        images = recording.mosaic_images
        self.mosaic_box.visible = bool(images)
        self.mosaics.controls = [
            ft.Column(
                [
                    ft.Text(lens, color=MUTED, visible=bool(lens)),
                    ft.Image(src=image.read_bytes(), fit=ft.BoxFit.CONTAIN, height=320),
                ]
            )
            for lens, image in images
        ]
        self.folder_text.value = t("Carpeta: {folder}", folder=folder)
        self.player.visible = True
        self.show_frame(0)
        if path:
            lat = (min(p[0] for p in path) + max(p[0] for p in path)) / 2
            lon = (min(p[1] for p in path) + max(p[1] for p in path)) / 2
            self.page_task(self.center, lat, lon)
        self.control.update()

    async def center(self, lat, lon):
        await self.map.move_to(destination=fm.MapLatitudeLongitude(lat, lon), zoom=18)

    def show_frame(self, index: int):
        recording = self.recording
        if recording is None or recording.frames == 0:
            return
        self.index = index = max(0, min(index, recording.frames - 1))
        # A frame lost in a recording cut short: the last one stays on screen.
        with contextlib.suppress(OSError):
            self.image.src = recording.frame(index).read_bytes()
        line = recording.track[index]
        self.slider.value = index
        self.time_text.value = f"{clock(line['t'])} / {clock(recording.duration_s)}"
        pose = recording.pose_at(index)
        if pose is None:
            self.marker.markers = []
            self.pose_text.value = t("Sin posición en este momento")
        else:
            self.marker.markers = [
                fm.Marker(
                    coordinates=fm.MapLatitudeLongitude(pose["lat"], pose["lon"]),
                    width=18,
                    height=18,
                    content=ft.Container(
                        bgcolor=ACCENT, border_radius=9, border=ft.Border.all(2, "white")
                    ),
                )
            ]
            self.pose_text.value = t(
                "Altura {alt:.1f} m · rumbo {yaw:03.0f}° · {lat:.6f}, {lon:.6f}",
                alt=pose["alt_m"],
                yaw=pose["yaw_deg"],
                lat=pose["lat"],
                lon=pose["lon"],
            )

    def seek(self, e):
        self.show_frame(round(float(e.control.value)))
        self.control.update()

    def next_speed(self, e=None):
        self.speed = SPEEDS[(SPEEDS.index(self.speed) + 1) % len(SPEEDS)]
        self.speed_button.content = f"×{self.speed}"
        self.control.update()

    def toggle_play(self, e=None):
        if self.recording is None:
            return
        self.playing = not self.playing
        self.play_button.icon = ft.Icons.PAUSE if self.playing else ft.Icons.PLAY_ARROW
        if self.playing:
            if self.index >= self.recording.frames - 1:
                self.show_frame(0)
            self.page_task(self.play)
        self.control.update()

    def stop(self):
        self.playing = False
        self.play_button.icon = ft.Icons.PLAY_ARROW

    async def play(self):
        """Frames at the recorded intervals, shortened by the speed; stops at the last frame."""
        recording = self.recording
        while self.playing and recording is not None and recording is self.recording:
            if self.index >= recording.frames - 1:
                self.stop()
                break
            gap = recording.track[self.index + 1]["t"] - recording.track[self.index]["t"]
            await asyncio.sleep(max(0.0, gap) / self.speed)
            if not self.playing or recording is not self.recording:
                break
            self.show_frame(self.index + 1)
            self.control.update()
        self.control.update()
