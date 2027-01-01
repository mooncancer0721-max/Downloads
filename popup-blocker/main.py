# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
from __future__ import annotations

import argparse
import os
import platform
import signal
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

from engine import InterceptionRecord, PopupBlockerEngine
from rules import ConfigStore
from win_api import (
    HAS_PILLOW,
    HAS_PSUTIL,
    HAS_PYWIN32,
    IS_WINDOWS,
    SingleInstanceGuard,
    check_runtime_dependencies,
    enable_dpi_awareness,
    wake_existing_instance,
    winreg,
)


def _append_log(log_path: Path, message: str) -> None:
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(f"[{ts}] {message}\n")
    except Exception:
        pass


def _show_error(title: str, message: str, cli_mode: bool, log_path: Path) -> None:
    _append_log(log_path, f"{title}: {message}")
    if cli_mode or sys.stderr is not None:
        try:
            print(f"{title}\n{message}", file=sys.stderr, flush=True)
        except Exception:
            pass
    if not cli_mode:
        try:
            import tkinter as tk
            from tkinter import messagebox

            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(title, f"{message}\n\n详情已写入：{log_path}")
            root.destroy()
        except Exception:
            pass


def _check_env() -> int:
    try:
        import tkinter  # noqa: F401
        has_tk = True
    except Exception:
        has_tk = False

    print(f"Python: {sys.version.split()[0]} ({platform.platform()})")
    print(f"OS Windows: {'OK' if IS_WINDOWS else 'NO (仅支持在 Windows 实机拦截)'}")
    print(f"tkinter: {'OK' if has_tk else 'MISSING'}")
    print(f"pywin32: {'OK' if HAS_PYWIN32 else 'MISSING (pip install -r requirements.txt)'}")
    print(f"psutil: {'OK' if HAS_PSUTIL else 'MISSING (pip install -r requirements.txt)'}")
    print(f"winreg: {'OK' if winreg is not None else 'MISSING (Windows 标准库)'}")
    print(
        f"Pillow: {'OK' if HAS_PILLOW else 'MISSING (可选，缺失时自动使用内置纯 Python ICO 图标)'}"
    )

    missing = check_runtime_dependencies()
    if missing:
        print("\n环境检查未通过：")
        for item in missing:
            print(f"  - {item}")
        return 1
    if not has_tk:
        print("\n警告：未检测到 tkinter，仅支持 --cli 终端模式运行。")
    print("\n环境检查通过。")
    return 0


def _run_cli(config_path: Path, dry_run: bool) -> int:
    _configure_std_streams()
    store = ConfigStore(config_path)
    config = store.load()

    def _printer(rec: InterceptionRecord) -> None:
        print(
            f"[{rec.timestamp}] [{rec.action}] {rec.process_name} | "
            f"{rec.title} | {rec.reason}",
            flush=True,
        )

    engine = PopupBlockerEngine(config=config, on_event=_printer, dry_run=dry_run)
    engine.start()
    mode_label = "仅观察(dry-run)" if dry_run else config.heuristic.mode
    print(f"弹窗广告拦截器已启动 (CLI 模式, {mode_label})，按 Ctrl+C 退出。", flush=True)

    stop = False

    def _handle_sig(_signum, _frame) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _handle_sig)
    signal.signal(signal.SIGTERM, _handle_sig)
    try:
        while not stop:
            time.sleep(0.3)
    finally:
        engine.stop()
        stats = engine.get_stats()
        if not dry_run:
            config.today_date = engine.get_today_date()
            config.today_blocked = stats.get("today_blocked", 0)
            config.total_blocked_all_time = max(
                config.total_blocked_all_time, stats.get("total_blocked", 0)
            )
            store.save(config)
        print(f"已退出。本次/今日拦截 {stats['today_blocked']} 次。", flush=True)
    return 0


def resolve_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        probe = exe_dir / f".pb_write_probe_{os.getpid()}"
        try:
            probe.write_text("", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return exe_dir
        except OSError:
            fallback = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "PopupBlocker"
            fallback.mkdir(parents=True, exist_ok=True)
            return fallback
    return Path(__file__).resolve().parent


def _configure_std_streams() -> None:
    """Avoid UnicodeEncodeError when output is redirected on non-UTF-8 Windows code pages."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue  # None under pythonw.exe, or a non-TextIOWrapper replacement
        try:
            is_tty = stream.isatty()
        except Exception:
            is_tty = False
        try:
            if is_tty:
                reconfigure(errors="replace")
            else:
                reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main() -> int:
    _configure_std_streams()
    base_dir = resolve_base_dir()
    entry_path = (
        Path(sys.executable).resolve()
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve()
    )

    parser = argparse.ArgumentParser(description="Windows 弹窗广告拦截器")
    parser.add_argument("--minimized", action="store_true", help="启动时最小化到系统托盘")
    parser.add_argument("--dry-run", action="store_true", help="仅观察记录，不实际关闭弹窗（不修改配置文件）")
    parser.add_argument("--cli", action="store_true", help="无界面命令行模式运行")
    parser.add_argument(
        "--allow-multiple",
        action="store_true",
        help="允许使用同一配置文件同时启动多个实例",
    )
    parser.add_argument(
        "--check-env",
        action="store_true",
        help="检查当前 Python 运行环境与依赖状态并退出",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=base_dir / "config.json",
        help="配置文件路径（默认同目录 config.json）",
    )
    args = parser.parse_args()

    if args.check_env:
        return _check_env()

    log_path = args.config.resolve().parent / "popup-blocker.log"
    missing = check_runtime_dependencies()
    if missing:
        _show_error(
            "弹窗广告拦截器 - 缺少运行依赖",
            "\n".join(missing),
            cli_mode=args.cli,
            log_path=log_path,
        )
        return 1

    guard = SingleInstanceGuard(args.config)
    if not args.allow_multiple and not guard.acquire():
        if not args.cli and wake_existing_instance(args.config):
            return 0
        _show_error(
            "弹窗广告拦截器 - 已在运行",
            "检测到使用相同配置文件的实例已在运行。如需强制多开请附加 --allow-multiple。",
            cli_mode=args.cli,
            log_path=log_path,
        )
        return 1

    try:
        enable_dpi_awareness()
        if args.cli:
            return _run_cli(args.config, dry_run=args.dry_run)

        from app import PopupBlockerApp

        app = PopupBlockerApp(
            config_path=args.config,
            script_path=entry_path,
            minimized=args.minimized,
            dry_run=args.dry_run,
        )
        app.run()
        return 0
    except Exception:
        tb = traceback.format_exc()
        _show_error(
            "弹窗广告拦截器 - 运行异常",
            tb,
            cli_mode=args.cli,
            log_path=log_path,
        )
        return 1
    finally:
        guard.release()


if __name__ == "__main__":
    raise SystemExit(main())
