"""AR layer over the drone's video: Home and trajectory points (video/ar_projection.py).

Shared by the classic single-drone view and the main screen. Projection happens in a
virtual 1280x720 frame mapped onto the canvas like the player's BoxFit.COVER (16:9
stream assumed). Nothing is drawn without a recent 3D fix of the drone.
"""

import math

import flet as ft
import flet.canvas as cv

from safeflight.config.map_view import vehicle_position
from safeflight.i18n import t
from safeflight.video import ar_projection as arp

FRAME = (1280, 720)


def pose(vehicle, position_age_s):
    """(lat, lon, alt_rel, heading) only with a recent 3D fix; otherwise None."""
    loc = vehicle.location.global_relative_frame
    if loc is None or vehicle.heading is None:
        return None
    fix = vehicle.gps_0.fix_type if vehicle.gps_0 else None
    if vehicle_position(loc.lat, loc.lon, fix, position_age_s) is None:
        return None
    return loc.lat, loc.lon, loc.alt or 0.0, float(vehicle.heading)


def attitude(vehicle):
    """(pitch_deg, roll_deg) of the vehicle, or None when not received."""
    att = getattr(vehicle, "attitude", None)
    if att is None or att.pitch is None or att.roll is None:
        return None
    return math.degrees(att.pitch), math.degrees(att.roll)


def banner(camera, has_pose, att, width, scale, top=0.0) -> list[cv.Shape]:
    """Top-right AR status label."""
    reason = arp.accuracy(camera, att)
    if not has_pose:
        label, color = t("AR: SIN POSICION GPS VALIDA"), "#ff0000"
    elif reason == t("cámara sin calibrar"):
        label, color = t("AR APROXIMADA: CAMARA SIN CALIBRAR"), "#ffc800"
    elif reason:
        label, color = t("AR APROXIMADA: ORIENTACION DE CAMARA NO FIABLE"), "#ffc800"
    else:
        label, color = "AR", "#00ff00"
    return notice(label, color, width, scale, top)


def notice(label, color, width, scale, top=0.0) -> list[cv.Shape]:
    """One top-right label over the video."""
    size = max(10.0, 14 * min(1.0, scale))
    return [
        cv.Text(
            width - 16 * min(1.0, scale),
            top + 10 * min(1.0, scale),
            f" {label} ",
            style=ft.TextStyle(size=size, color=color, bgcolor="#000000"),
            alignment=ft.Alignment.TOP_RIGHT,
        )
    ]


def shapes(vehicle, home, points, camera, canvas_size, position_age_s, frame=FRAME, top=0.0):
    """Shapes for a canvas of canvas_size over the video of this vehicle."""
    cw, ch = canvas_size
    if vehicle is None or cw <= 0 or ch <= 0:
        return []
    fw, fh = frame
    scale = max(cw / fw, ch / fh)
    ox, oy = (cw - fw * scale) / 2, (ch - fh * scale) / 2

    def oval(x, y, rx, ry, color, fill=False, stroke=1.0):
        return cv.Oval(
            ox + (x - rx) * scale,
            oy + (y - ry) * scale,
            2 * rx * scale,
            2 * ry * scale,
            paint=ft.Paint(
                color=color,
                style=ft.PaintingStyle.FILL if fill else ft.PaintingStyle.STROKE,
                stroke_width=stroke * scale,
                anti_alias=True,
            ),
        )

    def text(x, y, value, color, size, outline=False):
        drawn = []
        if outline:  # dark copy underneath keeps the label readable on any picture
            drawn.append(
                cv.Text(
                    ox + x * scale + 1,
                    oy + y * scale + 1,
                    value,
                    style=ft.TextStyle(
                        color="#000000", size=size * scale, weight=ft.FontWeight.BOLD
                    ),
                    alignment=ft.Alignment.BOTTOM_LEFT,
                )
            )
        drawn.append(
            cv.Text(
                ox + x * scale,
                oy + y * scale,
                value,
                style=ft.TextStyle(
                    color=color,
                    size=size * scale,
                    weight=ft.FontWeight.BOLD if outline else None,
                ),
                alignment=ft.Alignment.BOTTOM_LEFT,
            )
        )
        return drawn

    ar_pose = pose(vehicle, position_age_s)
    ar_att = attitude(vehicle)
    drawn: list[cv.Shape] = banner(camera, ar_pose is not None, ar_att, cw, scale, top)
    if ar_pose is None:
        return drawn

    # HOME (pinhole projection). Relative frame: HOME is altitude 0.
    home_data = (
        arp.project(*ar_pose, home.lat, home.lon, 0.0, fw, fh, camera, ar_att) if home else None
    )
    if home_data:
        x, y = home_data.x, home_data.y
        rx, ry = arp.marker_radii(home_data, 700, 15, 200, 3)
        drawn.append(oval(x, y, rx, ry, "#dcdcdc", fill=True))
        drawn.append(oval(x, y, rx, ry, "#000000"))
        drawn += text(x - 7, y - ry - 12, "H", "#000000", 14)
        drawn += text(x - 10, y + 30, arp.distance_label(home_data), "#ffffff", 14)

    for idx, wp in enumerate(points or [], start=1):
        pixdata = arp.project(*ar_pose, wp.x, wp.y, wp.z, fw, fh, camera, ar_att)
        if pixdata is None:
            continue
        x, y = pixdata.x, pixdata.y
        rx, ry = arp.marker_radii(pixdata, 900, 20, 250, 5)
        drawn.append(oval(x, y, rx, ry, "#00c800", fill=True))
        drawn.append(oval(x, y, rx, ry, "#00ff00", stroke=3))
        drawn.append(oval(x, y, rx + 2, ry + 2, "#00ffff", stroke=2))
        drawn += text(
            x - 20,
            y - ry - 15,
            getattr(wp, "name", None) or f"P{idx}",
            "#ffffff",
            17,
            outline=True,
        )
        drawn += text(x - 15, y + ry + 15, arp.distance_label(pixdata), "#c8ffc8", 14)
    return drawn
