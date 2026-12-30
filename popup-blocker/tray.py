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
    from PIL import Image, ImageDraw  # type: ignore[import-not-found]
    HAS_PILLOW = True
except ImportError:
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    HAS_PILLOW = False

WM_TRAYICON = (win32con.WM_USER + 20) if win32con is not None else (0x0400 + 20)
ID_SHOW = 1001
ID_TOGGLE = 1002
ID_PICK = 1003
ID_EXIT = 1004


def _material_shield_polygon(
    cx: float,
    top: float,
    bottom: float,
    half_width: float,
    steps: int = 24,
) -> list[tuple[float, float]]:
    """Build a smooth Google Material Design shield silhouette polygon."""
    height = bottom - top
    shoulder_y = top + height * 0.14
    mid_y = top + height * 0.50

    def _cubic(p0, p1, p2, p3, n):
        pts = []
        for i in range(n + 1):
            t = i / n
            u = 1.0 - t
            x = (u**3) * p0[0] + 3 * (u**2) * t * p1[0] + 3 * u * (t**2) * p2[0] + (t**3) * p3[0]
            y = (u**3) * p0[1] + 3 * (u**2) * t * p1[1] + 3 * u * (t**2) * p2[1] + (t**3) * p3[1]
            pts.append((x, y))
        return pts

    poly: list[tuple[float, float]] = []
    # Top peak -> right shoulder (gentle arch)
    poly.extend(
        _cubic(
            (cx, top),
            (cx + half_width * 0.34, top + height * 0.045),
            (cx + half_width * 0.72, top + height * 0.105),
            (cx + half_width, shoulder_y),
            steps,
        )
    )
    # Right side straight/subtle curve down to mid_y
    poly.append((cx + half_width, mid_y))
    # Right lower curve -> rounded bottom apex
    poly.extend(
        _cubic(
            (cx + half_width, mid_y),
            (cx + half_width, bottom - height * 0.22),
            (cx + half_width * 0.48, bottom - height * 0.065),
            (cx + half_width * 0.06, bottom - height * 0.008),
            steps,
        )[1:]
    )
    # Tiny rounded bottom tip
    poly.extend(
        _cubic(
            (cx + half_width * 0.06, bottom - height * 0.008),
            (cx + half_width * 0.02, bottom),
            (cx - half_width * 0.02, bottom),
            (cx - half_width * 0.06, bottom - height * 0.008),
            6,
        )[1:]
    )
    # Bottom apex -> left lower curve
    poly.extend(
        _cubic(
            (cx - half_width * 0.06, bottom - height * 0.008),
            (cx - half_width * 0.48, bottom - height * 0.065),
            (cx - half_width, bottom - height * 0.22),
            (cx - half_width, mid_y),
            steps,
        )[1:]
    )
    # Left side up to shoulder
    poly.append((cx - half_width, shoulder_y))
    # Left shoulder -> top peak
    poly.extend(
        _cubic(
            (cx - half_width, shoulder_y),
            (cx - half_width * 0.72, top + height * 0.105),
            (cx - half_width * 0.34, top + height * 0.045),
            (cx, top),
            steps,
        )[1:-1]
    )
    return poly


def _point_in_shield(x: float, y: float) -> bool:
    """Normalized 32x32 Google Material shield silhouette test for pure-Python fallback."""
    if y < 2.0 or y > 30.0:
        return False
    if y <= 6.5:
        half_w = 2.0 + (y - 2.0) * (10.5 / 4.5)
    elif y <= 16.5:
        half_w = 12.5
    else:
        t = (y - 16.5) / 13.5
        half_w = max(0.0, 12.5 * (1.0 - t * t * 0.94))
        if y > 29.0:
            half_w = min(half_w, max(0.0, (30.0 - y) * 3.0))
    return abs(x - 15.5) <= half_w


def _point_in_inner_shield(x: float, y: float) -> bool:
    """Inset white Material surface shield test for 32x32 pure-Python fallback."""
    if y < 5.5 or y > 26.2:
        return False
    if y <= 8.8:
        half_w = 1.6 + (y - 5.5) * (7.2 / 3.3)
    elif y <= 16.2:
        half_w = 8.8
    else:
        t = (y - 16.2) / 10.0
        half_w = max(0.0, 8.8 * (1.0 - t * t * 0.94))
        if y > 25.4:
            half_w = min(half_w, max(0.0, (26.2 - y) * 2.4))
    return abs(x - 15.5) <= half_w


def _generate_shield_icon_fallback(path: Path, active: bool) -> Path:
    """Generate a valid 32x32 32-bit BGRA Google Material shield BMP-in-ICO without external deps."""
    w, h = 32, 32
    # Colors in BGRA byte order
    g_red = (53, 67, 234, 255)      # #EA4335
    g_blue = (244, 133, 66, 255)    # #4285F4
    g_yellow = (5, 188, 251, 255)   # #FBBC05
    g_green = (83, 168, 52, 255)    # #34A853
    g_blue_dk = (232, 115, 26, 255) # #1A73E8
    grey_l = (104, 99, 95, 255)     # #5F6368
    grey_r = (82, 78, 74, 255)      # #4A4E52
    surf_l = (255, 255, 255, 255)   # #FFFFFF
    surf_r = (244, 243, 241, 255)   # #F1F3F4
    p_surf_l = (250, 249, 248, 255) # #F8F9FA
    p_surf_r = (237, 234, 232, 255) # #E8EAED

    pixels: list[tuple[int, int, int, int]] = [(0, 0, 0, 0)] * (w * h)
    for y in range(h):
        for x in range(w):
            if not _point_in_shield(x, y):
                continue
            if _point_in_inner_shield(x, y):
                if active:
                    pixels[y * w + x] = surf_l if x < 16 else surf_r
                else:
                    pixels[y * w + x] = p_surf_l if x < 16 else p_surf_r
            elif active:
                if y < 16:
                    pixels[y * w + x] = g_red if x < 16 else g_blue
                else:
                    pixels[y * w + x] = g_yellow if x < 16 else g_green
            else:
                pixels[y * w + x] = grey_l if x < 16 else grey_r

    if active:
        segs = [((11.2, 15.8), (14.4, 19.2)), ((14.4, 19.2), (20.4, 12.2))]
        for y in range(h):
            for x in range(w):
                if not _point_in_inner_shield(x, y):
                    continue
                for (x1, y1), (x2, y2) in segs:
                    dx, dy = x2 - x1, y2 - y1
                    denom = dx * dx + dy * dy
                    t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / denom))
                    px, py = x1 + t * dx, y1 + t * dy
                    if (x - px) ** 2 + (y - py) ** 2 <= 1.95:
                        pixels[y * w + x] = g_blue_dk
    else:
        for y in range(11, 21):
            for x in range(12, 14):
                pixels[y * w + x] = grey_l
            for x in range(18, 20):
                pixels[y * w + x] = grey_l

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


def _draw_round_polyline(
    draw, points: list[tuple[float, float]], color: tuple[int, int, int, int], width: int
) -> None:
    radius = width / 2.0
    for i in range(len(points) - 1):
        draw.line([points[i], points[i + 1]], fill=color, width=width)
    for px, py in points:
        draw.ellipse([px - radius, py - radius, px + radius, py + radius], fill=color)


def _render_material_shield_image(active: bool, size: int = 256):
    """Render a crisp Google Material Design shield icon at the requested square size."""
    canvas_size = 512
    cx = canvas_size / 2.0
    mid = canvas_size // 2
    outer_poly = _material_shield_polygon(
        cx=cx, top=22.0, bottom=490.0, half_width=206.0, steps=28
    )
    inner_poly = _material_shield_polygon(
        cx=cx, top=86.0, bottom=426.0, half_width=146.0, steps=28
    )

    outer_mask = Image.new("L", (canvas_size, canvas_size), 0)
    ImageDraw.Draw(outer_mask).polygon(outer_poly, fill=255)

    outer_fill = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    od = ImageDraw.Draw(outer_fill)
    if active:
        od.rectangle([0, 0, mid, mid], fill=(234, 67, 53, 255))       # Google Red #EA4335
        od.rectangle([mid, 0, canvas_size, mid], fill=(66, 133, 244, 255))  # Google Blue #4285F4
        od.rectangle([0, mid, mid, canvas_size], fill=(251, 188, 5, 255))   # Google Yellow #FBBC05
        od.rectangle([mid, mid, canvas_size, canvas_size], fill=(52, 168, 83, 255))  # Google Green #34A853
    else:
        od.rectangle([0, 0, mid, canvas_size], fill=(95, 99, 104, 255))         # Material Grey #5F6368
        od.rectangle([mid, 0, canvas_size, canvas_size], fill=(74, 78, 82, 255)) # Deeper Grey #4A4E52

    img = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    img.paste(outer_fill, (0, 0), outer_mask)

    # Subtle Material elevation shadow under inner layered shield surface
    shadow_layer = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    shadow_poly = [(px, py + 7.0) for px, py in inner_poly]
    ImageDraw.Draw(shadow_layer).polygon(shadow_poly, fill=(0, 0, 0, 42))
    img = Image.alpha_composite(img, shadow_layer)

    # Two-tone Material paper surface inside shield
    inner_mask = Image.new("L", (canvas_size, canvas_size), 0)
    ImageDraw.Draw(inner_mask).polygon(inner_poly, fill=255)
    inner_fill = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    idraw = ImageDraw.Draw(inner_fill)
    if active:
        idraw.rectangle([0, 0, mid, canvas_size], fill=(255, 255, 255, 255))       # #FFFFFF
        idraw.rectangle([mid, 0, canvas_size, canvas_size], fill=(241, 243, 244, 255))  # #F1F3F4
    else:
        idraw.rectangle([0, 0, mid, canvas_size], fill=(248, 249, 250, 255))       # #F8F9FA
        idraw.rectangle([mid, 0, canvas_size, canvas_size], fill=(232, 234, 237, 255))  # #E8EAED
    img.paste(inner_fill, (0, 0), inner_mask)

    glyph = ImageDraw.Draw(img)
    if active:
        # Bold Google Blue Material checkmark with rounded caps & joint
        _draw_round_polyline(
            glyph,
            [(182.0, 254.0), (234.0, 308.0), (336.0, 196.0)],
            color=(26, 115, 232, 255),  # Google Blue 600 #1A73E8
            width=42,
        )
    else:
        # Clean rounded Material pause bars
        bar_color = (95, 99, 104, 255)
        glyph.rounded_rectangle([194, 184, 234, 326], radius=16, fill=bar_color)
        glyph.rounded_rectangle([278, 184, 318, 326], radius=16, fill=bar_color)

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
