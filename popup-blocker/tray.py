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


def _point_in_shield(x: float, y: float) -> bool:
    """Normalized 32x32 shield silhouette test for pure-Python ICO fallback."""
    if y < 3 or y > 29:
        return False
    if y <= 7:
        half_w = 5.0 + (y - 3) * 1.5
    elif y <= 17:
        half_w = 11.0 - (y - 7) * 0.1
    else:
        half_w = max(0.0, 10.0 * (29.0 - y) / 12.0)
    return abs(x - 15.5) <= half_w


def _generate_shield_icon_fallback(path: Path, active: bool) -> Path:
    """Generate a valid 32x32 32-bit BGRA BMP-in-ICO file without external dependencies."""
    w, h = 32, 32
    fill = (247, 106, 124, 255) if active else (128, 114, 107, 255)      # BGRA
    outline = (191, 212, 45, 255) if active else (175, 163, 156, 255)   # BGRA
    accent = (255, 255, 255, 255) if active else (235, 231, 229, 255)   # BGRA

    pixels: list[tuple[int, int, int, int]] = [(0, 0, 0, 0)] * (w * h)
    for y in range(h):
        for x in range(w):
            if not _point_in_shield(x, y):
                continue
            on_edge = (
                not _point_in_shield(x - 1.5, y)
                or not _point_in_shield(x + 1.5, y)
                or not _point_in_shield(x, y - 1.5)
                or not _point_in_shield(x, y + 1.5)
            )
            pixels[y * w + x] = outline if on_edge else fill

    if active:
        # Crisp check mark segments
        segs = [((11.0, 16.0), (14.5, 20.0)), ((14.5, 20.0), (21.5, 11.5))]
        for y in range(h):
            for x in range(w):
                for (x1, y1), (x2, y2) in segs:
                    dx, dy = x2 - x1, y2 - y1
                    denom = dx * dx + dy * dy
                    t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / denom))
                    px, py = x1 + t * dx, y1 + t * dy
                    if (x - px) ** 2 + (y - py) ** 2 <= 2.2:
                        pixels[y * w + x] = accent
    else:
        for y in range(11, 21):
            for x in range(11, 14):
                pixels[y * w + x] = accent
            for x in range(18, 21):
                pixels[y * w + x] = accent

    xor_buf = bytearray()
    and_buf = bytearray()
    # ICO bitmap rows are stored bottom-up.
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


def generate_shield_icon(path: Path, active: bool) -> Path:
    """Create a crisp 32x32 shield icon file using Pillow, with pure-Python ICO fallback."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not HAS_PILLOW or Image is None or ImageDraw is None:
        return _generate_shield_icon_fallback(path, active=active)

    size = 64  # Render at 2x then downsample for smooth edges
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    shield_fill = (124, 106, 247, 255) if active else (107, 114, 128, 255)
    shield_outline = (45, 212, 191, 255) if active else (156, 163, 175, 255)
    points = [
        (32, 6),
        (54, 14),
        (52, 34),
        (44, 48),
        (32, 58),
        (20, 48),
        (12, 34),
        (10, 14),
    ]
    draw.polygon(points, fill=shield_fill, outline=shield_outline)
    draw.line(points + [points[0]], fill=shield_outline, width=4)

    if active:
        draw.line([(22, 32), (29, 40), (43, 23)], fill=(255, 255, 255, 255), width=5)
    else:
        draw.rectangle([23, 22, 29, 42], fill=(229, 231, 235, 255))
        draw.rectangle([35, 22, 41, 42], fill=(229, 231, 235, 255))

    small = img.resize((32, 32), Image.Resampling.LANCZOS)
    small.save(path, format="ICO", sizes=[(32, 32), (16, 16)])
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
        flags = win32con.LR_LOADFROMFILE | win32con.LR_DEFAULTSIZE
        try:
            h_active = win32gui.LoadImage(
                0, str(self._active_icon_path), win32con.IMAGE_ICON, 0, 0, flags
            )
            h_paused = win32gui.LoadImage(
                0, str(self._paused_icon_path), win32con.IMAGE_ICON, 0, 0, flags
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
