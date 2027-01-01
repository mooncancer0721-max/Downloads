# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
from __future__ import annotations

import ctypes
import hashlib
import ntpath
import os
import queue
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

IS_WINDOWS = sys.platform == "win32"

try:
    import winreg  # type: ignore[import-not-found]
except ImportError:
    winreg = None  # type: ignore[assignment]

try:
    import psutil  # type: ignore[import-not-found]
    HAS_PSUTIL = True
except ImportError:
    psutil = None  # type: ignore[assignment]
    HAS_PSUTIL = False

try:
    import win32api  # type: ignore[import-not-found]
    import win32con  # type: ignore[import-not-found]
    import win32gui  # type: ignore[import-not-found]
    import win32process  # type: ignore[import-not-found]
    HAS_PYWIN32 = True
except ImportError:
    win32api = None  # type: ignore[assignment]
    win32con = None  # type: ignore[assignment]
    win32gui = None  # type: ignore[assignment]
    win32process = None  # type: ignore[assignment]
    HAS_PYWIN32 = False

try:
    from PIL import Image as _PIL_Image  # noqa: F401
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False

try:
    import fcntl
except ImportError:
    fcntl = None  # type: ignore[assignment]

DWMWA_CLOAKED = 14
EVENT_OBJECT_CREATE = 0x8000
EVENT_OBJECT_SHOW = 0x8002
EVENT_SYSTEM_FOREGROUND = 0x0003
WINEVENT_OUTOFCONTEXT = 0x0000
OBJID_WINDOW = 0
CHILDID_SELF = 0

GWL_STYLE = -16
WS_CHILD = 0x40000000
GA_ROOT = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
ERROR_ALREADY_EXISTS = 183
WM_QUIT = 0x0012
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)

SHELL_EXCLUDED_CLASSES = frozenset(
    {
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "Progman",
        "WorkerW",
        "DV2ControlHost",
        "Windows.UI.Core.CoreWindow",
    }
)

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
DEFAULT_APP_NAME = "PopupBlockerGuard"
WM_WAKE_INSTANCE = (win32con.WM_USER + 21) if win32con is not None else (0x0400 + 21)

HAS_WIN32_CTYPES = hasattr(ctypes, "windll") and hasattr(ctypes, "WINFUNCTYPE")

_user32: Any = None
_dwmapi: Any = None
_kernel32: Any = None
_kernel32_err: Any = None
_shcore: Any = None
WINEVENTPROC: Any = None


def _init_ctypes_apis() -> None:
    global _user32, _dwmapi, _kernel32, _kernel32_err, _shcore, WINEVENTPROC
    if not HAS_WIN32_CTYPES:
        return

    _user32 = ctypes.windll.user32
    _dwmapi = ctypes.windll.dwmapi
    _kernel32 = ctypes.windll.kernel32
    if hasattr(ctypes, "WinDLL"):
        _kernel32_err = ctypes.WinDLL("kernel32", use_last_error=True)
    else:
        _kernel32_err = _kernel32
    try:
        _shcore = ctypes.windll.shcore
        _shcore.SetProcessDpiAwareness.restype = ctypes.c_long
        _shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
    except Exception:
        _shcore = None

    WINEVENTPROC = ctypes.WINFUNCTYPE(
        None,
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.HWND,
        wintypes.LONG,
        wintypes.LONG,
        wintypes.DWORD,
        wintypes.DWORD,
    )

    _user32.SetWinEventHook.restype = wintypes.HANDLE
    _user32.SetWinEventHook.argtypes = [
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HMODULE,
        WINEVENTPROC,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    _user32.UnhookWinEvent.restype = wintypes.BOOL
    _user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
    _user32.GetMessageW.restype = wintypes.BOOL
    _user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
    ]
    _user32.TranslateMessage.restype = wintypes.BOOL
    _user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _user32.DispatchMessageW.restype = ctypes.c_ssize_t
    _user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _user32.PostThreadMessageW.restype = wintypes.BOOL
    _user32.PostThreadMessageW.argtypes = [
        wintypes.DWORD,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    _user32.PeekMessageW.restype = wintypes.BOOL
    _user32.PeekMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
        wintypes.UINT,
    ]
    _user32.GetWindowLongW.restype = wintypes.LONG
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetAncestor.restype = wintypes.HWND
    _user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
    _user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    _user32.SetProcessDPIAware.restype = wintypes.BOOL
    _user32.SetProcessDPIAware.argtypes = []

    _dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
    _dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]

    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    _kernel32.GetCurrentThreadId.argtypes = []
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    _kernel32_err.CreateMutexW.restype = wintypes.HANDLE
    _kernel32_err.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]


_init_ctypes_apis()


def check_runtime_dependencies() -> list[str]:
    """Return human-readable descriptions of missing required runtime dependencies."""
    missing: list[str] = []
    if not IS_WINDOWS and not (HAS_PYWIN32 and HAS_WIN32_CTYPES):
        missing.append("当前非 Windows 系统，实时窗口监听与拦截功能仅支持在 Windows 上运行。")
    if not HAS_PYWIN32:
        missing.append("缺少 pywin32（win32api/win32con/win32gui/win32process），请执行: pip install -r requirements.txt")
    if not HAS_PSUTIL:
        missing.append("缺少 psutil，请执行: pip install -r requirements.txt")
    if winreg is None:
        missing.append("当前 Python 环境缺少 Windows 标准库 winreg。")
    return missing


def _require_pywin32() -> None:
    if not HAS_PYWIN32:
        raise RuntimeError(
            "缺少 pywin32 依赖，请在 Windows 上执行: pip install -r requirements.txt"
        )


def _require_ctypes_win32() -> None:
    if not HAS_WIN32_CTYPES or _user32 is None:
        raise RuntimeError("当前环境不支持 Win32 ctypes 接口（仅支持 Windows）。")


def enable_dpi_awareness() -> None:
    """Enable per-monitor DPI awareness (v2 -> v1 -> system) so coordinates match real pixels."""
    if not HAS_WIN32_CTYPES or _user32 is None:
        return
    try:
        if _user32.SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2):
            return
    except Exception:
        pass
    if _shcore is not None:
        try:
            if _shcore.SetProcessDpiAwareness(2) == 0:
                return
        except Exception:
            pass
        try:
            if _shcore.SetProcessDpiAwareness(1) == 0:
                return
        except Exception:
            pass
    try:
        _user32.SetProcessDPIAware()
    except Exception:
        pass


def is_window_cloaked(hwnd: int) -> bool:
    """Return True if DWM marks the window as cloaked (hidden UWP/other desktop)."""
    if not HAS_WIN32_CTYPES or _dwmapi is None:
        return False
    try:
        cloaked = ctypes.c_int(0)
        hr = _dwmapi.DwmGetWindowAttribute(
            hwnd,
            DWMWA_CLOAKED,
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked),
        )
        return hr == 0 and cloaked.value != 0
    except Exception:
        return False


def _is_top_level_hwnd(hwnd: int) -> bool:
    """Fast check rejecting WS_CHILD controls and non-root descendant windows."""
    if not hwnd:
        return False
    if HAS_WIN32_CTYPES and _user32 is not None:
        try:
            style = int(_user32.GetWindowLongW(hwnd, GWL_STYLE))
            if style & WS_CHILD:
                return False
            root_hwnd = _user32.GetAncestor(hwnd, GA_ROOT)
            if root_hwnd and int(root_hwnd) != int(hwnd):
                return False
        except Exception:
            return True
    return True


def _query_process_image_via_win32(pid: int) -> tuple[str, str]:
    """Fallback for AccessDenied processes using PROCESS_QUERY_LIMITED_INFORMATION."""
    if not HAS_WIN32_CTYPES or _kernel32 is None or pid <= 0:
        return ("", "")
    handle = 0
    try:
        handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ("", "")
        buf_len = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(buf_len.value)
        if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len)):
            exe = buf.value or ""
            return (ntpath.basename(exe), exe)
    except Exception:
        pass
    finally:
        if handle:
            try:
                _kernel32.CloseHandle(handle)
            except Exception:
                pass
    return ("", "")


def get_virtual_screen_rect() -> tuple[int, int, int, int]:
    """Return (x, y, width, height) covering all monitors."""
    _require_pywin32()
    x = win32api.GetSystemMetrics(win32con.SM_XVIRTUALSCREEN)
    y = win32api.GetSystemMetrics(win32con.SM_YVIRTUALSCREEN)
    w = win32api.GetSystemMetrics(win32con.SM_CXVIRTUALSCREEN)
    h = win32api.GetSystemMetrics(win32con.SM_CYVIRTUALSCREEN)
    return (x, y, w, h)


@dataclass
class WindowInfo:
    hwnd: int
    pid: int
    process_name: str
    exe_path: str
    title: str
    class_name: str
    rect: tuple[int, int, int, int]
    width: int
    height: int
    style: int
    ex_style: int
    is_topmost: bool
    is_toolwindow: bool
    is_popup_style: bool
    is_borderless: bool
    monitor_work_area: tuple[int, int, int, int]


class Win32Backend:
    """Real Win32 backend used by the engine and picker."""

    def __init__(self, pid_cache_ttl: float = 2.0) -> None:
        self._pid_cache_ttl = pid_cache_ttl
        self._pid_cache: dict[int, tuple[float, str, str]] = {}
        self._cache_lock = threading.Lock()

    def _get_process_info(self, pid: int) -> tuple[str, str]:
        if pid <= 0:
            return ("", "")
        now = time.monotonic()
        with self._cache_lock:
            cached = self._pid_cache.get(pid)
            if cached is not None and (now - cached[0]) < self._pid_cache_ttl:
                return (cached[1], cached[2])
        name = ""
        exe = ""
        if psutil is not None:
            try:
                proc = psutil.Process(pid)
                name = proc.name() or ""
                try:
                    exe = proc.exe() or ""
                except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                    fb_name, fb_exe = _query_process_image_via_win32(pid)
                    exe = fb_exe
                    if not name:
                        name = fb_name
            except psutil.AccessDenied:
                name, exe = _query_process_image_via_win32(pid)
            except (psutil.NoSuchProcess, OSError):
                name = ""
                exe = ""
        else:
            name, exe = _query_process_image_via_win32(pid)

        if name:
            with self._cache_lock:
                if len(self._pid_cache) > 512:
                    cutoff = now - self._pid_cache_ttl
                    self._pid_cache = {
                        k: v for k, v in self._pid_cache.items() if v[0] >= cutoff
                    }
                self._pid_cache[pid] = (now, name, exe)
        return (name, exe)

    def is_window(self, hwnd: int) -> bool:
        if not HAS_PYWIN32 or not hwnd:
            return False
        try:
            return bool(win32gui.IsWindow(hwnd))
        except Exception:
            return False

    def is_window_visible(self, hwnd: int) -> bool:
        if not HAS_PYWIN32 or not hwnd:
            return False
        try:
            return bool(win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd))
        except Exception:
            return False

    def inspect_window(self, hwnd: int) -> Optional[WindowInfo]:
        if not HAS_PYWIN32:
            return None
        try:
            if not hwnd or not win32gui.IsWindow(hwnd):
                return None
            if not win32gui.IsWindowVisible(hwnd):
                return None
            if win32gui.IsIconic(hwnd):
                return None
            if is_window_cloaked(hwnd):
                return None

            style = int(win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE))
            ws_child_flag = getattr(win32con, "WS_CHILD", WS_CHILD)
            if style & ws_child_flag:
                return None

            if HAS_WIN32_CTYPES and _user32 is not None:
                try:
                    root_hwnd = _user32.GetAncestor(hwnd, GA_ROOT)
                    if root_hwnd and int(root_hwnd) != int(hwnd):
                        return None
                except Exception:
                    pass

            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            width = right - left
            height = bottom - top
            if width <= 0 or height <= 0:
                return None

            title = win32gui.GetWindowText(hwnd) or ""
            class_name = win32gui.GetClassName(hwnd) or ""
            ex_style = int(win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE))

            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            process_name, exe_path = self._get_process_info(pid)

            work_area = (0, 0, 1920, 1080)
            try:
                monitor = win32api.MonitorFromWindow(
                    hwnd, win32con.MONITOR_DEFAULTTONEAREST
                )
                info = win32api.GetMonitorInfo(monitor)
                if info and "Work" in info:
                    work_area = tuple(info["Work"])  # type: ignore[assignment]
            except Exception:
                pass

            is_topmost = bool(ex_style & win32con.WS_EX_TOPMOST)
            is_toolwindow = bool(ex_style & win32con.WS_EX_TOOLWINDOW)
            is_popup_style = bool(style & win32con.WS_POPUP)
            has_caption = bool(style & win32con.WS_CAPTION)
            has_thickframe = bool(style & win32con.WS_THICKFRAME)
            is_borderless = not has_caption and not has_thickframe

            return WindowInfo(
                hwnd=int(hwnd),
                pid=int(pid),
                process_name=process_name,
                exe_path=exe_path,
                title=title,
                class_name=class_name,
                rect=(left, top, right, bottom),
                width=width,
                height=height,
                style=style,
                ex_style=ex_style,
                is_topmost=is_topmost,
                is_toolwindow=is_toolwindow,
                is_popup_style=is_popup_style,
                is_borderless=is_borderless,
                monitor_work_area=work_area,
            )
        except Exception:
            return None

    def enum_visible_windows(self) -> list[WindowInfo]:
        if not HAS_PYWIN32:
            return []
        hwnds: list[int] = []

        def _enum_cb(hwnd: int, _extra: object) -> bool:
            if win32gui.IsWindowVisible(hwnd):
                hwnds.append(hwnd)
            return True

        try:
            win32gui.EnumWindows(_enum_cb, None)
        except Exception:
            return []

        windows: list[WindowInfo] = []
        for hwnd in hwnds:
            info = self.inspect_window(hwnd)
            if info is not None:
                windows.append(info)
        return windows

    def get_cursor_pos(self) -> tuple[int, int]:
        if not HAS_PYWIN32:
            return (0, 0)
        try:
            x, y = win32gui.GetCursorPos()
            return (int(x), int(y))
        except Exception:
            return (0, 0)

    def find_window_at_point(
        self, x: int, y: int, exclude_pid: int
    ) -> Optional[WindowInfo]:
        if not HAS_PYWIN32:
            return None
        hwnds: list[int] = []

        def _enum_cb(hwnd: int, _extra: object) -> bool:
            hwnds.append(hwnd)
            return True

        try:
            win32gui.EnumWindows(_enum_cb, None)
        except Exception:
            return None

        for hwnd in hwnds:
            try:
                if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
                    continue
                if is_window_cloaked(hwnd):
                    continue
                left, top, right, bottom = win32gui.GetWindowRect(hwnd)
                if not (left <= x < right and top <= y < bottom):
                    continue
                ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
                if ex_style & win32con.WS_EX_TRANSPARENT:
                    continue
                class_name = win32gui.GetClassName(hwnd) or ""
                if class_name in SHELL_EXCLUDED_CLASSES:
                    continue
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if pid == exclude_pid:
                    continue
                info = self.inspect_window(hwnd)
                if info is not None:
                    return info
            except Exception:
                continue
        return None

    def close_window(self, hwnd: int) -> bool:
        if not HAS_PYWIN32:
            return False
        try:
            if not win32gui.IsWindow(hwnd):
                return False
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            return True
        except Exception:
            return False

    def hide_window(self, hwnd: int) -> bool:
        if not HAS_PYWIN32:
            return False
        try:
            if not win32gui.IsWindow(hwnd):
                return False
            win32gui.ShowWindow(hwnd, win32con.SW_HIDE)
            return True
        except Exception:
            return False

    def show_window(self, hwnd: int) -> bool:
        if not HAS_PYWIN32:
            return False
        try:
            if not win32gui.IsWindow(hwnd):
                return False
            win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
            return True
        except Exception:
            return False

    def terminate_process(self, pid: int) -> bool:
        if psutil is None:
            return False
        try:
            if pid <= 0 or pid == os.getpid():
                return False
            proc = psutil.Process(pid)
            proc.terminate()
            with self._cache_lock:
                self._pid_cache.pop(pid, None)
            return True
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            return False


class WinEventWatcher:
    """Watches window show/create/foreground events on a dedicated message-pump thread."""

    def __init__(self, out_queue: "queue.Queue[int]") -> None:
        self._out_queue = out_queue
        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._ready = threading.Event()
        self._stop_event = threading.Event()
        self._callback = WINEVENTPROC(self._on_win_event) if WINEVENTPROC is not None else None
        self._hooks: list[int] = []
        self.started_ok = False

    def _on_win_event(
        self,
        _h_hook: int,
        _event: int,
        hwnd: int,
        id_object: int,
        id_child: int,
        _event_thread: int,
        _event_time: int,
    ) -> None:
        if hwnd and id_object == OBJID_WINDOW and id_child == CHILDID_SELF:
            if not _is_top_level_hwnd(int(hwnd)):
                return
            try:
                self._out_queue.put_nowait(int(hwnd))
            except queue.Full:
                pass

    def start(self) -> bool:
        if not HAS_WIN32_CTYPES or _user32 is None or _kernel32 is None or self._callback is None:
            self.started_ok = False
            return False
        if self._thread is not None and self._thread.is_alive():
            return self.started_ok
        self._stop_event.clear()
        self._ready.clear()
        self._thread = threading.Thread(
            target=self._run, name="WinEventWatcher", daemon=True
        )
        self._thread.start()
        self._ready.wait(timeout=2.0)
        return self.started_ok

    def _run(self) -> None:
        self._thread_id = _kernel32.GetCurrentThreadId()
        # Ensure the thread has a message queue before hooks/PostThreadMessage.
        msg = wintypes.MSG()
        _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

        hooks: list[int] = []
        for event_id in (EVENT_OBJECT_CREATE, EVENT_OBJECT_SHOW, EVENT_SYSTEM_FOREGROUND):
            hook = _user32.SetWinEventHook(
                event_id,
                event_id,
                None,
                self._callback,
                0,
                0,
                WINEVENT_OUTOFCONTEXT,
            )
            if hook:
                hooks.append(hook)
        self._hooks = hooks
        self.started_ok = len(hooks) > 0
        self._ready.set()

        if not self.started_ok:
            return

        try:
            while not self._stop_event.is_set():
                ret = _user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret == 0 or ret == -1:
                    break
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            for hook in self._hooks:
                try:
                    _user32.UnhookWinEvent(hook)
                except Exception:
                    pass
            self._hooks = []

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread_id and HAS_WIN32_CTYPES and _user32 is not None:
            try:
                wm_quit = win32con.WM_QUIT if win32con is not None else WM_QUIT
                _user32.PostThreadMessageW(self._thread_id, wm_quit, 0, 0)
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self._thread_id = None
        self.started_ok = False


def _config_digest(config_path: str | Path) -> str:
    resolved = str(Path(config_path).resolve()).lower()
    return hashlib.sha1(resolved.encode("utf-8")).hexdigest()[:12]


def get_tray_class_name(config_path: str | Path) -> str:
    return f"PopupBlockerTray_{_config_digest(config_path)}"


def wake_existing_instance(config_path: str | Path) -> bool:
    if not HAS_PYWIN32 or win32gui is None:
        return False
    try:
        hwnd = win32gui.FindWindow(get_tray_class_name(config_path), None)
        if not hwnd:
            return False
        win32gui.PostMessage(hwnd, WM_WAKE_INSTANCE, 0, 0)
        return True
    except Exception:
        return False


class SingleInstanceGuard:
    """Per-config-path single-instance lock using a named Win32 mutex or flock on POSIX."""

    def __init__(self, config_path: str | Path) -> None:
        digest = _config_digest(config_path)
        self.name = f"Local\\{DEFAULT_APP_NAME}_{digest}"
        self._mutex_handle: Any = None
        self._lock_file: Any = None
        self._acquired = False
        self._lock_path = Path(tempfile.gettempdir()) / f"{DEFAULT_APP_NAME}_{digest}.lock"

    def acquire(self) -> bool:
        if self._acquired:
            return True
        if IS_WINDOWS and HAS_WIN32_CTYPES and _kernel32_err is not None:
            handle = _kernel32_err.CreateMutexW(None, False, self.name)
            last_err = ctypes.get_last_error()
            if not handle:
                return False
            if last_err == ERROR_ALREADY_EXISTS:
                try:
                    _kernel32.CloseHandle(handle)
                except Exception:
                    pass
                return False
            self._mutex_handle = handle
            self._acquired = True
            return True

        if fcntl is not None:
            fh = None
            try:
                fh = open(self._lock_path, "a+", encoding="utf-8")
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fh.seek(0)
                fh.truncate()
                fh.write(str(os.getpid()))
                fh.flush()
                self._lock_file = fh
                self._acquired = True
                return True
            except BlockingIOError:
                if fh is not None:
                    fh.close()
                return False
            except OSError:
                if fh is not None:
                    fh.close()
                return False

        self._acquired = True
        return True

    def release(self) -> None:
        if not self._acquired:
            return
        self._acquired = False
        if self._mutex_handle and HAS_WIN32_CTYPES and _kernel32 is not None:
            try:
                _kernel32.CloseHandle(self._mutex_handle)
            except Exception:
                pass
            self._mutex_handle = None
        if self._lock_file is not None:
            try:
                if fcntl is not None:
                    fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_UN)
                self._lock_file.close()
            except Exception:
                pass
            self._lock_file = None

    def __enter__(self) -> "SingleInstanceGuard":
        self.acquire()
        return self

    def __exit__(self, *_args: object) -> None:
        self.release()


def _get_pythonw_path() -> str:
    exe_dir = os.path.dirname(sys.executable)
    candidate = os.path.join(exe_dir, "pythonw.exe")
    if os.path.exists(candidate):
        return candidate
    return sys.executable


def is_autostart_enabled(app_name: str = DEFAULT_APP_NAME) -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ
        ) as key:
            val, _ = winreg.QueryValueEx(key, app_name)
            return bool(val)
    except OSError:
        return False


def build_autostart_command(
    script_path: str,
    config_path: Optional[str | Path] = None,
    frozen: Optional[bool] = None,
    executable: Optional[str] = None,
) -> str:
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)
    if is_frozen:
        exe_resolved = Path(executable or sys.executable).resolve()
        cmd = f'"{exe_resolved}" --minimized'
        default_cfg = (exe_resolved.parent / "config.json").resolve()
    else:
        pythonw = _get_pythonw_path()
        script_resolved = Path(script_path).resolve()
        cmd = f'"{pythonw}" "{script_resolved}" --minimized'
        default_cfg = (script_resolved.parent / "config.json").resolve()
    if config_path is not None:
        target_cfg = Path(config_path).resolve()
        if target_cfg != default_cfg:
            cmd += f' --config "{target_cfg}"'
    return cmd


def set_autostart(
    enabled: bool,
    script_path: str,
    app_name: str = DEFAULT_APP_NAME,
    config_path: Optional[str | Path] = None,
) -> None:
    if winreg is None:
        raise RuntimeError("当前环境不支持 Windows 注册表操作。")
    if not enabled and not is_autostart_enabled(app_name):
        return
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE
    ) as key:
        if enabled:
            cmd = build_autostart_command(script_path, config_path=config_path)
            winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(key, app_name)
            except FileNotFoundError:
                pass
