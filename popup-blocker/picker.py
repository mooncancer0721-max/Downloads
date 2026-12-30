# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
from __future__ import annotations

import os
import tkinter as tk
from typing import Callable, Optional

try:
    import win32con  # type: ignore[import-not-found]
    import win32gui  # type: ignore[import-not-found]
    HAS_PYWIN32 = True
except ImportError:
    win32con = None  # type: ignore[assignment]
    win32gui = None  # type: ignore[assignment]
    HAS_PYWIN32 = False

from rules import SYSTEM_PROTECTED_PROCESSES
from win_api import Win32Backend, WindowInfo, get_virtual_screen_rect

_CHROMA_COLOR = "#ff00ff"
_BORDER_COLOR = "#ff4d6d"


class WindowPicker:
    """Fullscreen crosshair overlay to capture any popup window safely without clicking through."""

    def __init__(
        self,
        parent: tk.Misc,
        backend: Win32Backend,
        on_picked: Callable[[WindowInfo], None],
        on_cancel: Optional[Callable[[], None]] = None,
    ) -> None:
        self._parent = parent
        self._backend = backend
        self._on_picked = on_picked
        self._on_cancel = on_cancel
        self._own_pid = os.getpid()
        self._closed = False
        self._current_target: Optional[WindowInfo] = None
        self._poll_job: Optional[str] = None

        vx, vy, vw, vh = get_virtual_screen_rect()

        # 1. Nearly transparent click-catcher overlay covering all monitors
        self._overlay = tk.Toplevel(parent)
        self._overlay.overrideredirect(True)
        self._overlay.geometry(f"{vw}x{vh}+{vx}+{vy}")
        self._overlay.configure(bg="#000000", cursor="crosshair")
        try:
            self._overlay.attributes("-alpha", 0.01)
        except tk.TclError:
            pass
        self._overlay.attributes("-topmost", True)

        # 2. Click-through highlight frame using transparency color key (with X11 fallback)
        self._highlight = tk.Toplevel(parent)
        self._highlight.overrideredirect(True)
        self._highlight.geometry("1x1+-10000+-10000")
        highlight_bg = _CHROMA_COLOR
        try:
            self._highlight.attributes("-transparentcolor", _CHROMA_COLOR)
        except tk.TclError:
            highlight_bg = "#2a1828"
            try:
                self._highlight.attributes("-alpha", 0.35)
            except tk.TclError:
                pass
        self._highlight.configure(bg=highlight_bg)
        self._highlight.attributes("-topmost", True)
        self._highlight_canvas = tk.Canvas(
            self._highlight,
            bg=highlight_bg,
            highlightthickness=0,
            bd=0,
        )
        self._highlight_canvas.pack(fill=tk.BOTH, expand=True)
        self._highlight.update_idletasks()
        self._make_click_through(self._highlight)

        # 3. Top-center floating HUD banner
        self._hud = tk.Toplevel(parent)
        self._hud.overrideredirect(True)
        self._hud.configure(bg="#141824")
        self._hud.attributes("-topmost", True)
        self._hud_border = tk.Frame(
            self._hud, bg="#141824", highlightbackground="#7c6af7", highlightthickness=2
        )
        self._hud_border.pack(fill=tk.BOTH, expand=True)
        self._hud_title = tk.Label(
            self._hud_border,
            text="🎯 移动鼠标到弹窗上，左键抓取 · 右键 / Esc 取消",
            bg="#141824",
            fg="#e5e7eb",
            font=("Microsoft YaHei UI", 10, "bold"),
            padx=16,
            pady=6,
        )
        self._hud_title.pack(anchor="w")
        self._hud_detail = tk.Label(
            self._hud_border,
            text="正在等待目标窗口...",
            bg="#141824",
            fg="#93c5fd",
            font=("Consolas", 9),
            padx=16,
            pady=4,
            anchor="w",
        )
        self._hud_detail.pack(fill=tk.X)
        self._hud.update_idletasks()
        self._make_click_through(self._hud)

        self._hud.update_idletasks()
        primary_w = parent.winfo_screenwidth()
        hud_w = max(560, self._hud.winfo_reqwidth())
        hud_h = max(68, self._hud.winfo_reqheight() + 6)
        hud_x = max(20, (primary_w - hud_w) // 2)
        self._hud.geometry(f"{hud_w}x{hud_h}+{hud_x}+24")

        self._overlay.lift()
        self._highlight.lift()
        self._hud.lift()
        self._overlay.focus_force()

        self._overlay.bind("<Button-1>", self._handle_pick)
        self._overlay.bind("<Button-3>", self._handle_cancel)
        self._overlay.bind("<Escape>", self._handle_cancel)
        self._overlay.bind("<KeyPress-Escape>", self._handle_cancel)
        try:
            self._overlay.grab_set()
        except tk.TclError:
            pass

        self._poll_cursor()

    @staticmethod
    def _make_click_through(win: tk.Toplevel) -> None:
        if not HAS_PYWIN32 or win32gui is None or win32con is None:
            return
        try:
            hwnd = int(win.wm_frame(), 16)
        except Exception:
            hwnd = win.winfo_id()
        try:
            ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
            ex_style |= win32con.WS_EX_LAYERED | win32con.WS_EX_TRANSPARENT | win32con.WS_EX_TOOLWINDOW
            win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, ex_style)
        except Exception:
            pass

    def _poll_cursor(self) -> None:
        if self._closed:
            return
        try:
            x, y = self._backend.get_cursor_pos()
            target = self._backend.find_window_at_point(x, y, exclude_pid=self._own_pid)
            self._current_target = target
            if target is not None:
                l, t, r, b = target.rect
                w = max(4, r - l)
                h = max(4, b - t)
                self._highlight.geometry(f"{w}x{h}+{l}+{t}")
                self._highlight_canvas.delete("all")
                proc = target.process_name or "<未知进程>"
                is_protected = proc.strip().lower() in SYSTEM_PROTECTED_PROCESSES
                border_color = "#fbbf24" if is_protected else _BORDER_COLOR
                self._highlight_canvas.create_rectangle(
                    1, 1, w - 2, h - 2, outline=border_color, width=3
                )
                self._highlight.lift()
                self._hud.lift()
                cls = target.class_name or "<无类名>"
                title = (target.title or "(无标题)").replace("\n", " ")
                if len(title) > 42:
                    title = title[:42] + "..."
                if is_protected:
                    self._hud_detail.configure(
                        text=f"[系统保护进程，不可拦截]  {proc}  |  {cls}  |  {title}",
                        fg="#fbbf24",
                    )
                else:
                    self._hud_detail.configure(
                        text=f"{proc}  |  {cls}  |  {title}  |  {target.width}×{target.height}",
                        fg="#93c5fd",
                    )
            else:
                self._highlight.geometry("1x1+-10000+-10000")
                self._hud_detail.configure(
                    text="未检测到可抓取的普通窗口（桌面/任务栏已忽略）",
                    fg="#93c5fd",
                )
        except Exception:
            pass

        if not self._closed:
            self._poll_job = self._parent.after(35, self._poll_cursor)

    def _handle_pick(self, _event: tk.Event) -> str:
        target = self._current_target
        if target is None:
            x, y = self._backend.get_cursor_pos()
            target = self._backend.find_window_at_point(x, y, exclude_pid=self._own_pid)
        self.close()
        if target is not None:
            self._on_picked(target)
        elif self._on_cancel is not None:
            self._on_cancel()
        return "break"

    def _handle_cancel(self, _event: Optional[tk.Event] = None) -> str:
        self.close()
        if self._on_cancel is not None:
            self._on_cancel()
        return "break"

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._poll_job is not None:
            try:
                self._parent.after_cancel(self._poll_job)
            except Exception:
                pass
            self._poll_job = None
        for w in (self._overlay, self._highlight, self._hud):
            try:
                w.grab_release()
            except Exception:
                pass
            try:
                w.destroy()
            except Exception:
                pass
