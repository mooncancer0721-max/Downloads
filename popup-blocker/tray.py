# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
from __future__ import annotations

import struct
import threading
from pathlib import Path
from typing import Callable, Optional

from win_api import WM_WAKE_INSTANCE

try:
    import win32api  # type: ignore[import-not-found]
    import win32con  # type: ignore[import-not-found]
    import win32gui  # type: ignore[import-not-found]
    HAS_PYWIN32 = True
except ImportError:
    win32api = None  # type: ignore[assignment]
    win32con = None  # type: ignore[assignment]
    win32gui = None  # type: ignore[assignment]
    HAS_PYWIN32 = False

try:
    from PIL import Image, ImageChops, ImageDraw  # type: ignore[import-not-found]
    HAS_PILLOW = True
except ImportError:
    Image = None  # type: ignore[assignment]
    ImageChops = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    HAS_PILLOW = False

WM_TRAYICON = (win32con.WM_USER + 20) if win32con is not None else (0x0400 + 20)
ID_SHOW = 1001
ID_TOGGLE = 1002
ID_PICK = 1003
ID_EXIT = 1004


def _cubic_bezier(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    steps: int = 32,
) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for i in range(steps + 1):
        t = i / steps
        u = 1.0 - t
        x = (u**3) * p0[0] + 3 * (u**2) * t * p1[0] + 3 * u * (t**2) * p2[0] + (t**3) * p3[0]
        y = (u**3) * p0[1] + 3 * (u**2) * t * p1[1] + 3 * u * (t**2) * p2[1] + (t**3) * p3[1]
        pts.append((x, y))
    return pts


def _scale_pts(pts: list[tuple[float, float]], scale: float) -> list[tuple[float, float]]:
    return [(x * scale, y * scale) for x, y in pts]


def _dist_to_segment(
    x: float, y: float, p1: tuple[float, float], p2: tuple[float, float]
) -> float:
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    denom = dx * dx + dy * dy
    if denom <= 0:
        return ((x - p1[0]) ** 2 + (y - p1[1]) ** 2) ** 0.5
    t = max(0.0, min(1.0, ((x - p1[0]) * dx + (y - p1[1]) * dy) / denom))
    px, py = p1[0] + t * dx, p1[1] + t * dy
    return ((x - px) ** 2 + (y - py) ** 2) ** 0.5


def _dist_to_polyline(x: float, y: float, pts: list[tuple[float, float]]) -> float:
    return min(_dist_to_segment(x, y, pts[i], pts[i + 1]) for i in range(len(pts) - 1))


def _shield_centerline_dp() -> list[tuple[float, float]]:
    """Silky-smooth closed 192x192 dp Material shield centerline with horizontal peak/apex tangents."""
    pts: list[tuple[float, float]] = []
    # Top peak (horizontal tangent) -> upper-right shoulder
    pts.extend(_cubic_bezier((96.0, 22.0), (118.0, 22.0), (140.0, 32.0), (158.0, 42.0), 32))
    # Upper-right rounded corner -> straight right side
    pts.extend(_cubic_bezier((158.0, 42.0), (160.0, 50.0), (160.0, 58.0), (160.0, 82.0), 16)[1:])
    # Right side -> lower-right curve -> bottom apex (horizontal tangent)
    pts.extend(_cubic_bezier((160.0, 82.0), (160.0, 126.0), (132.0, 162.0), (96.0, 172.0), 40)[1:])
    # Bottom apex -> lower-left curve -> left side
    pts.extend(_cubic_bezier((96.0, 172.0), (60.0, 162.0), (32.0, 126.0), (32.0, 82.0), 40)[1:])
    # Left side -> upper-left rounded corner
    pts.extend(_cubic_bezier((32.0, 82.0), (32.0, 58.0), (32.0, 50.0), (34.0, 42.0), 16)[1:])
    # Upper-left shoulder -> top peak (horizontal tangent)
    pts.extend(_cubic_bezier((34.0, 42.0), (52.0, 32.0), (74.0, 22.0), (96.0, 22.0), 32)[1:-1])
    return pts


def _shield_open_centerline_dp() -> list[tuple[float, float]]:
    """Open Material shield centerline with clean upper-right gap for Google Tasks-style checkmark."""
    # Start just right of the top peak (before the checkmark crosses), go counter-clockwise
    # through top-left -> left -> bottom -> right, stopping cleanly below the checkmark shaft.
    pts: list[tuple[float, float]] = []
    # Top-right start -> top peak (horizontal tangent) with generous breathing gap for checkmark
    pts.extend(_cubic_bezier((116.0, 24.0), (108.0, 22.5), (102.0, 22.0), (96.0, 22.0), 16))
    # Top peak -> upper-left shoulder
    pts.extend(_cubic_bezier((96.0, 22.0), (74.0, 22.0), (52.0, 32.0), (34.0, 42.0), 32)[1:])
    # Upper-left corner -> left side
    pts.extend(_cubic_bezier((34.0, 42.0), (32.0, 50.0), (32.0, 58.0), (32.0, 82.0), 16)[1:])
    # Left side -> lower-left curve -> bottom apex (horizontal tangent)
    pts.extend(_cubic_bezier((32.0, 82.0), (32.0, 126.0), (60.0, 162.0), (96.0, 172.0), 40)[1:])
    # Bottom apex -> lower-right curve -> right side (stops cleanly below checkmark)
    pts.extend(_cubic_bezier((96.0, 172.0), (132.0, 162.0), (160.0, 126.0), (160.0, 82.0), 40)[1:])
    pts.append((160.0, 78.0))
    return pts


def _shield_ribbon_segments_dp() -> dict[str, list[tuple[float, float]]]:
    """Compatibility helper exposing continuous open/closed centerlines."""
    return {
        "open": _shield_open_centerline_dp(),
        "closed": _shield_centerline_dp(),
    }


def _color_for_dp_point(x: float, y: float, active: bool) -> tuple[int, int, int, int]:
    """Crisp mitered Google 4-color sector mapping matching Chrome / Google G / Workspace."""
    if not active:
        # Clean two-tone Material neutral grey with crisp diagonal separation
        return (154, 160, 166, 255) if (y - 94.0) < -(x - 96.0) * 0.55 else (108, 113, 118, 255)
    # Google Red (top arch), Yellow (left flank), Green (bottom curve), Blue (right flank)
    # Miter lines radiating smoothly from optical center (96, 94) for balanced 4-color weight.
    dx = x - 96.0
    dy = y - 94.0
    if dy < -0.58 * abs(dx) and y < 74.0:
        return (234, 67, 53, 255)    # Google Red    #EA4335
    if dx < 0.0 and dy <= 0.72 * (-dx) + 2.0:
        return (251, 188, 5, 255)    # Google Yellow #FBBC05
    if dx >= 0.0 and dy <= 0.72 * dx + 2.0:
        return (66, 133, 244, 255)   # Google Blue   #4285F4
    return (52, 168, 83, 255)        # Google Green  #34A853


def _generate_shield_icon_fallback(path: Path, active: bool) -> Path:
    """Generate a valid 32x32 32-bit BGRA open-center Google Material ribbon BMP-in-ICO."""
    w, h = 32, 32
    dp_to_px = 32.0 / 192.0
    centerline = _scale_pts(
        _shield_open_centerline_dp() if active else _shield_centerline_dp(), dp_to_px
    )
    half_stroke = 11.5 * dp_to_px
    check_pts = _scale_pts([(64.0, 98.0), (90.0, 124.0), (160.0, 44.0)], dp_to_px)
    check_half = 11.0 * dp_to_px

    pixels: list[tuple[int, int, int, int]] = [(0, 0, 0, 0)] * (w * h)
    for y in range(h):
        for x in range(w):
            px, py = x + 0.5, y + 0.5
            dx_dp, dy_dp = px / dp_to_px, py / dp_to_px
            if _dist_to_polyline(px, py, centerline) <= half_stroke:
                r, g, b, a = _color_for_dp_point(dx_dp, dy_dp, active=active)
                pixels[y * w + x] = (b, g, r, a)
            if active:
                if _dist_to_polyline(px, py, check_pts) <= check_half:
                    # Google Blue #4285F4 in BGRA
                    pixels[y * w + x] = (244, 133, 66, 255)
            else:
                in_p1 = _dist_to_segment(px, py, (12.8, 12.6), (12.8, 19.6)) <= 1.85
                in_p2 = _dist_to_segment(px, py, (19.2, 12.6), (19.2, 19.6)) <= 1.85
                if in_p1 or in_p2:
                    pixels[y * w + x] = (118, 113, 108, 255)  # #6C7176 in BGRA

    xor_buf = bytearray()
    and_buf = bytearray()
    for y in range(h - 1, -1, -1):
        mask_row = 0
        for x in range(w):
            b, g, r, a = pixels[y * w + x]
            xor_buf.extend((b, g, r, a))
            bit = 1 if a == 0 else 0
            mask_row = (mask_row << 1) | bit
        and_buf.extend(struct.pack(">I", mask_row))

    dib_header = struct.pack(
        "<IIIHHIIIIII",
        40,
        w,
        h * 2,
        1,
        32,
        0,
        len(xor_buf) + len(and_buf),
        0,
        0,
        0,
        0,
    )
    image_data = dib_header + bytes(xor_buf) + bytes(and_buf)
    icon_dir = struct.pack("<HHH", 0, 1, 1)
    icon_entry = struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(image_data), 22)
    path.write_bytes(icon_dir + icon_entry + image_data)
    return path


def _draw_round_stroke_mask(
    canvas_size: int,
    points: list[tuple[float, float]],
    width: int,
    closed: bool = False,
):
    mask = Image.new("L", (canvas_size, canvas_size), 0)
    draw = ImageDraw.Draw(mask)
    radius = width / 2.0
    count = len(points)
    for i in range(count - 1):
        draw.line([points[i], points[i + 1]], fill=255, width=width)
    if closed and count > 2:
        draw.line([points[-1], points[0]], fill=255, width=width)
    for px, py in points:
        draw.ellipse([px - radius, py - radius, px + radius, py + radius], fill=255)
    return mask


def _paint_masked(base, mask, color: tuple[int, int, int, int]):
    layer = Image.new("RGBA", base.size, color)
    empty = Image.new("RGBA", base.size, (0, 0, 0, 0))
    masked = Image.composite(layer, empty, mask)
    return Image.alpha_composite(base, masked)


def _render_material_shield_image(active: bool, size: int = 256):
    """Render a clean Google Material Design 4-color open-center shield (Chrome/Tasks inspired)."""
    grid = 192.0
    scale = 4.0  # 768x768 supersampled canvas from canonical 192x192 dp keyline grid
    canvas_size = int(grid * scale)
    stroke_px = int(round(23.0 * scale))
    check_stroke_px = int(round(22.0 * scale))

    ring_pts = _scale_pts(
        _shield_open_centerline_dp() if active else _shield_centerline_dp(), scale
    )
    ring_mask = _draw_round_stroke_mask(
        canvas_size, ring_pts, stroke_px, closed=(not active)
    )

    color_field = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    cd = ImageDraw.Draw(color_field)
    cx, cy = 96.0 * scale, 94.0 * scale

    if active:
        # Clean Google 4-color mitered sectors meeting smoothly with zero polka-dot overlaps
        # Base fill: Green (bottom)
        cd.rectangle([0, 0, canvas_size, canvas_size], fill=(52, 168, 83, 255))  # #34A853
        # Left flank: Yellow #FBBC05
        cd.polygon(
            [(0, 0), (cx, cy), (0, cy + 0.72 * cx)],
            fill=(251, 188, 5, 255),
        )
        # Right flank: Blue #4285F4
        cd.polygon(
            [(canvas_size, 0), (cx, cy), (canvas_size, cy + 0.72 * (canvas_size - cx))],
            fill=(66, 133, 244, 255),
        )
        # Top arch: Red #EA4335 (clean diagonal miter seams radiating to shoulders)
        cd.polygon(
            [
                (0, 0),
                (canvas_size, 0),
                (canvas_size, 42.0 * scale),
                (cx + 62.0 * scale, 58.0 * scale),
                (cx, cy),
                (cx - 62.0 * scale, 58.0 * scale),
                (0, 42.0 * scale),
            ],
            fill=(234, 67, 53, 255),
        )
        # Pure Google G / Chrome mitered seams — zero stray shadows or artifacts
        pass
    else:
        # Clean two-tone Material Neutral Grey with crisp diagonal seam (readable on dark & light!)
        cd.rectangle([0, 0, canvas_size, canvas_size], fill=(108, 113, 118, 255))  # #6C7176
        cd.polygon(
            [(0, 0), (canvas_size, 0), (0, canvas_size * 0.78)],
            fill=(154, 160, 166, 255),  # #9AA0A6
        )

    img = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    img.paste(color_field, (0, 0), ring_mask)

    if active:
        # Pure Google Tasks-style bold rounded Blue checkmark in clean negative space
        check_mask = _draw_round_stroke_mask(
            canvas_size,
            _scale_pts([(64.0, 98.0), (90.0, 124.0), (160.0, 44.0)], scale),
            check_stroke_px,
        )
        img = _paint_masked(img, check_mask, (66, 133, 244, 255))  # Google Blue #4285F4
    else:
        # Centered rounded Material pause pills in the open center
        pill_mask = Image.new("L", (canvas_size, canvas_size), 0)
        pdraw = ImageDraw.Draw(pill_mask)
        pdraw.rounded_rectangle(
            [int(67 * scale), int(68 * scale), int(87 * scale), int(124 * scale)],
            radius=int(10 * scale),
            fill=255,
        )
        pdraw.rounded_rectangle(
            [int(105 * scale), int(68 * scale), int(125 * scale), int(124 * scale)],
            radius=int(10 * scale),
            fill=255,
        )
        img = _paint_masked(img, pill_mask, (128, 134, 139, 255))  # #80868B

    if size != canvas_size:
        return img.resize((size, size), Image.Resampling.LANCZOS)
    return img


def generate_shield_icon(path: Path, active: bool) -> Path:
    """Create a multi-resolution Google Material Design shield ICO using Pillow (with fallback)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not HAS_PILLOW or Image is None or ImageDraw is None:
        return _generate_shield_icon_fallback(path, active=active)

    base = _render_material_shield_image(active=active, size=256)
    base.save(
        path,
        format="ICO",
        sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (48, 48), (64, 64), (256, 256)],
    )
    return path


class SystemTrayIcon:
    """Native Windows notification area icon with context menu and TaskbarCreated recovery."""

    def __init__(
        self,
        cache_dir: Path,
        on_action: Callable[[str], None],
        tooltip: str = "弹窗广告拦截器",
        class_name: Optional[str] = None,
    ) -> None:
        self._cache_dir = Path(cache_dir)
        self._on_action = on_action
        self._tooltip = tooltip
        self._enabled = True

        self._active_icon_path = self._cache_dir / "tray_active.ico"
        self._paused_icon_path = self._cache_dir / "tray_paused.ico"
        self._hicon_active: Optional[int] = None
        self._hicon_paused: Optional[int] = None
        self._owned_hicons: list[int] = []
        self._msg_taskbar_created: int = 0

        self._hwnd: Optional[int] = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._init_ok = False
        self._running = False
        self._class_name = class_name or f"PopupBlockerTrayWindow_{id(self)}"

    def start(self) -> bool:
        if not HAS_PYWIN32:
            return False
        if self._running:
            return self._init_ok
        try:
            generate_shield_icon(self._active_icon_path, active=True)
            generate_shield_icon(self._paused_icon_path, active=False)
        except Exception:
            return False

        self._ready.clear()
        self._init_ok = False
        self._running = True
        self._thread = threading.Thread(
            target=self._run, name="SystemTrayIcon", daemon=True
        )
        self._thread.start()
        self._ready.wait(timeout=2.0)
        if not self._init_ok:
            self._running = False
            return False
        return True

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self._update_icon()

    def stop(self) -> None:
        self._running = False
        hwnd = self._hwnd
        if hwnd and HAS_PYWIN32:
            try:
                win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _load_icons(self) -> None:
        self._owned_hicons.clear()
        try:
            cx = int(win32api.GetSystemMetrics(win32con.SM_CXSMICON))
            cy = int(win32api.GetSystemMetrics(win32con.SM_CYSMICON))
            if cx <= 0 or cy <= 0:
                raise ValueError("invalid small icon metric")
            flags = win32con.LR_LOADFROMFILE
        except Exception:
            cx, cy = 0, 0
            flags = win32con.LR_LOADFROMFILE | win32con.LR_DEFAULTSIZE
        try:
            h_active = win32gui.LoadImage(
                0, str(self._active_icon_path), win32con.IMAGE_ICON, cx, cy, flags
            )
            h_paused = win32gui.LoadImage(
                0, str(self._paused_icon_path), win32con.IMAGE_ICON, cx, cy, flags
            )
            self._hicon_active = h_active
            self._hicon_paused = h_paused
            if h_active:
                self._owned_hicons.append(h_active)
            if h_paused and h_paused != h_active:
                self._owned_hicons.append(h_paused)
        except Exception:
            fallback = win32gui.LoadIcon(0, win32con.IDI_APPLICATION)
            self._hicon_active = fallback
            self._hicon_paused = fallback

    def _destroy_icons(self) -> None:
        destroy_fn = getattr(win32gui, "DestroyIcon", None) if win32gui is not None else None
        if callable(destroy_fn):
            for hicon in self._owned_hicons:
                try:
                    destroy_fn(hicon)
                except Exception:
                    pass
        self._owned_hicons.clear()
        self._hicon_active = None
        self._hicon_paused = None

    def _current_hicon(self) -> int:
        icon = self._hicon_active if self._enabled else self._hicon_paused
        if icon:
            return icon
        return win32gui.LoadIcon(0, win32con.IDI_APPLICATION)

    def _current_tooltip(self) -> str:
        state = "运行中" if self._enabled else "已暂停"
        return f"{self._tooltip} - {state}"

    def _add_tray_icon(self) -> None:
        if not self._hwnd or not HAS_PYWIN32:
            return
        nid = (
            self._hwnd,
            0,
            win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP,
            WM_TRAYICON,
            self._current_hicon(),
            self._current_tooltip(),
        )
        win32gui.Shell_NotifyIcon(win32gui.NIM_ADD, nid)

    def _update_icon(self) -> None:
        if not self._hwnd or not HAS_PYWIN32:
            return
        try:
            nid = (
                self._hwnd,
                0,
                win32gui.NIF_ICON | win32gui.NIF_TIP,
                WM_TRAYICON,
                self._current_hicon(),
                self._current_tooltip(),
            )
            win32gui.Shell_NotifyIcon(win32gui.NIM_MODIFY, nid)
        except Exception:
            pass

    def _run(self) -> None:
        hinst = win32api.GetModuleHandle(None)
        wc = win32gui.WNDCLASS()
        wc.hInstance = hinst
        wc.lpszClassName = self._class_name
        wc.lpfnWndProc = self._wnd_proc
        try:
            win32gui.RegisterClass(wc)
        except win32gui.error:
            pass

        try:
            register_msg = getattr(win32gui, "RegisterWindowMessage", None)
            if callable(register_msg):
                self._msg_taskbar_created = int(register_msg("TaskbarCreated"))
        except Exception:
            self._msg_taskbar_created = 0

        try:
            self._hwnd = win32gui.CreateWindow(
                self._class_name,
                self._tooltip,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                hinst,
                None,
            )
            self._load_icons()
            self._add_tray_icon()
        except Exception:
            self._destroy_icons()
            self._hwnd = None
            self._init_ok = False
            self._ready.set()
            return

        self._init_ok = True
        self._ready.set()
        try:
            win32gui.PumpMessages()
        finally:
            self._init_ok = False
            if self._hwnd:
                try:
                    win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (self._hwnd, 0))
                except Exception:
                    pass
                self._hwnd = None
            self._destroy_icons()
            try:
                win32gui.UnregisterClass(self._class_name, hinst)
            except Exception:
                pass

    def _show_menu(self) -> None:
        if not self._hwnd or not HAS_PYWIN32:
            return
        menu = win32gui.CreatePopupMenu()
        if not menu:
            return
        try:
            win32gui.AppendMenu(menu, win32con.MF_STRING, ID_SHOW, "打开主界面")
            toggle_label = "暂停拦截" if self._enabled else "恢复拦截"
            win32gui.AppendMenu(menu, win32con.MF_STRING, ID_TOGGLE, toggle_label)
            win32gui.AppendMenu(menu, win32con.MF_STRING, ID_PICK, "抓取弹窗")
            win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
            win32gui.AppendMenu(menu, win32con.MF_STRING, ID_EXIT, "退出程序")

            pos = win32gui.GetCursorPos()
            try:
                win32gui.SetForegroundWindow(self._hwnd)
            except Exception:
                pass
            win32gui.TrackPopupMenu(
                menu,
                win32con.TPM_LEFTALIGN | win32con.TPM_BOTTOMALIGN | win32con.TPM_RIGHTBUTTON,
                pos[0],
                pos[1],
                0,
                self._hwnd,
                None,
            )
            win32gui.PostMessage(self._hwnd, win32con.WM_NULL, 0, 0)
        finally:
            try:
                win32gui.DestroyMenu(menu)
            except Exception:
                pass

    def _wnd_proc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if self._msg_taskbar_created and msg == self._msg_taskbar_created:
            try:
                self._add_tray_icon()
            except Exception:
                pass
            return 0
        if msg == WM_WAKE_INSTANCE:
            self._on_action("show")
            return 0
        if msg == WM_TRAYICON:
            if lparam == win32con.WM_LBUTTONDBLCLK:
                self._on_action("show")
            elif lparam == win32con.WM_RBUTTONUP:
                self._show_menu()
            return 0
        if msg == win32con.WM_COMMAND:
            cmd = win32api.LOWORD(wparam)
            if cmd == ID_SHOW:
                self._on_action("show")
            elif cmd == ID_TOGGLE:
                self._on_action("toggle")
            elif cmd == ID_PICK:
                self._on_action("pick")
            elif cmd == ID_EXIT:
                self._on_action("exit")
            return 0
        if msg == win32con.WM_CLOSE:
            win32gui.DestroyWindow(hwnd)
            return 0
        if msg == win32con.WM_DESTROY:
            win32gui.PostQuitMessage(0)
            return 0
        return win32gui.DefWindowProc(hwnd, msg, wparam, lparam)
