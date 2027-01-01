# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
from __future__ import annotations

import json
import struct
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import tray  # noqa: E402
import win_api  # noqa: E402
from engine import PopupBlockerEngine  # noqa: E402
from rules import (  # noqa: E402
    AppConfig,
    BlockRule,
    ConfigStore,
    RuleEvaluator,
    is_in_bottom_right_corner,
    validate_rule,
)
from win_api import (  # noqa: E402
    HAS_PYWIN32,
    IS_WINDOWS,
    SingleInstanceGuard,
    Win32Backend,
    WindowInfo,
)


def make_win(
    hwnd: int = 1001,
    pid: int = 5000,
    process_name: str = "unknownad.exe",
    title: str = "",
    class_name: str = "PopupClass",
    rect: tuple[int, int, int, int] = (1520, 740, 1910, 1030),
    is_topmost: bool = True,
    is_toolwindow: bool = True,
    is_popup_style: bool = True,
    is_borderless: bool = True,
    work_area: tuple[int, int, int, int] = (0, 0, 1920, 1040),
) -> WindowInfo:
    return WindowInfo(
        hwnd=hwnd,
        pid=pid,
        process_name=process_name,
        exe_path=f"C:\\fake\\{process_name}",
        title=title,
        class_name=class_name,
        rect=rect,
        width=rect[2] - rect[0],
        height=rect[3] - rect[1],
        style=0,
        ex_style=0,
        is_topmost=is_topmost,
        is_toolwindow=is_toolwindow,
        is_popup_style=is_popup_style,
        is_borderless=is_borderless,
        monitor_work_area=work_area,
    )


class FakeBackend:
    def __init__(
        self, windows: list[WindowInfo] | None = None, ignore_close: bool = False
    ) -> None:
        self.windows: dict[int, WindowInfo] = {w.hwnd: w for w in (windows or [])}
        self.visible: set[int] = {w.hwnd for w in (windows or [])}
        self.ignore_close = ignore_close
        self.closed: list[int] = []
        self.hidden: list[int] = []
        self.shown: list[int] = []
        self.killed: list[int] = []

    def is_window(self, hwnd: int) -> bool:
        return hwnd in self.windows

    def is_window_visible(self, hwnd: int) -> bool:
        return hwnd in self.visible

    def enum_visible_windows(self) -> list[WindowInfo]:
        return [w for h, w in self.windows.items() if h in self.visible]

    def inspect_window(self, hwnd: int) -> WindowInfo | None:
        if hwnd in self.visible:
            return self.windows.get(hwnd)
        return None

    def close_window(self, hwnd: int) -> bool:
        self.closed.append(hwnd)
        if not self.ignore_close:
            self.visible.discard(hwnd)
        return True

    def hide_window(self, hwnd: int) -> bool:
        self.hidden.append(hwnd)
        self.visible.discard(hwnd)
        return True

    def show_window(self, hwnd: int) -> bool:
        if hwnd not in self.windows:
            return False
        self.shown.append(hwnd)
        self.visible.add(hwnd)
        return True

    def terminate_process(self, pid: int) -> bool:
        self.killed.append(pid)
        for h, w in self.windows.items():
            if w.pid == pid:
                self.visible.discard(h)
        return True


class RulesTests(unittest.TestCase):
    def test_system_protected_process_is_always_ignored(self) -> None:
        cfg = AppConfig()
        cfg.rules.insert(
            0,
            BlockRule(
                name="bad rule",
                process_name="explorer.exe",
                action="kill",
                builtin=False,
            ),
        )
        ev = RuleEvaluator(cfg)
        win = make_win(process_name="explorer.exe", title="今日热点资讯广告")
        self.assertIsNone(ev.evaluate(win, own_pid=9999))

    def test_own_pid_is_always_ignored(self) -> None:
        cfg = AppConfig()
        cfg.rules.insert(
            0, BlockRule(name="self", process_name="python.exe", action="kill")
        )
        ev = RuleEvaluator(cfg)
        win = make_win(pid=1234, process_name="python.exe", title="广告弹窗")
        self.assertIsNone(ev.evaluate(win, own_pid=1234))

    def test_whitelist_skips_heuristics_and_caps_user_rule_kill_to_close(self) -> None:
        cfg = AppConfig()
        ev = RuleEvaluator(cfg)
        chrome_popup = make_win(process_name="chrome.exe", title="今日热点资讯广告")
        self.assertIsNone(ev.evaluate(chrome_popup, own_pid=9999))

        cfg.rules.insert(
            0,
            BlockRule(
                name="broad chrome",
                process_name="chrome.exe",
                action="kill",
                builtin=False,
            ),
        )
        ev = RuleEvaluator(cfg)
        self.assertIsNone(ev.evaluate(chrome_popup, own_pid=9999))

        cfg.rules.insert(
            0,
            BlockRule(
                name="narrow chrome ad",
                process_name="chrome.exe",
                title_pattern="热点资讯",
                action="kill",
                builtin=False,
            ),
        )
        ev = RuleEvaluator(cfg)
        res = ev.evaluate(chrome_popup, own_pid=9999)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res.action, "close")

    def test_rule_matching_glob_regex_size_and_corner(self) -> None:
        cfg = AppConfig()
        cfg.heuristic.enabled = False
        cfg.rules = [
            BlockRule(
                name="news rule",
                process_name="*news*.exe",
                class_name="Ad*",
                title_pattern="热点|promo",
                min_width=200,
                max_width=500,
                min_height=150,
                max_height=400,
                corner_only=True,
                action="hide",
            )
        ]
        ev = RuleEvaluator(cfg)
        good = make_win(
            process_name="sgnews.exe",
            class_name="AdPopupWnd",
            title="今日热点",
            rect=(1520, 740, 1910, 1030),
        )
        res = ev.evaluate(good, own_pid=9999)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res.action, "hide")

        centered = make_win(
            process_name="sgnews.exe",
            class_name="AdPopupWnd",
            title="今日热点",
            rect=(700, 300, 1090, 590),
        )
        self.assertIsNone(ev.evaluate(centered, own_pid=9999))

        too_wide = make_win(
            process_name="sgnews.exe",
            class_name="AdPopupWnd",
            title="今日热点",
            rect=(1300, 740, 1910, 1030),
        )
        self.assertIsNone(ev.evaluate(too_wide, own_pid=9999))

    def test_heuristic_modes_standard_strict_observe(self) -> None:
        # Bottom-right (25) + size (15) + topmost (15) = 55 pts (no keyword, has border)
        mild_popup = make_win(
            process_name="helper.exe",
            title="提醒",
            is_topmost=True,
            is_borderless=False,
            is_toolwindow=False,
            is_popup_style=False,
        )
        cfg = AppConfig()
        cfg.heuristic.mode = "standard"
        self.assertIsNone(RuleEvaluator(cfg).evaluate(mild_popup, own_pid=9999))

        cfg.heuristic.mode = "strict"
        strict_res = RuleEvaluator(cfg).evaluate(mild_popup, own_pid=9999)
        self.assertIsNotNone(strict_res)
        assert strict_res is not None
        self.assertEqual(strict_res.action, "close")
        self.assertEqual(strict_res.score, 55)

        loud_popup = make_win(process_name="helper.exe", title="今日热点广告")
        cfg.heuristic.mode = "observe"
        obs_res = RuleEvaluator(cfg).evaluate(loud_popup, own_pid=9999)
        self.assertIsNotNone(obs_res)
        assert obs_res is not None
        self.assertEqual(obs_res.action, "log_only")

    def test_heuristic_false_positives_and_word_boundaries(self) -> None:
        cfg = AppConfig()
        cfg.heuristic.mode = "standard"
        ev = RuleEvaluator(cfg)

        # Unknown normal borderless topmost toast without ad keyword -> 65 < 75 -> allowed
        normal_toast = make_win(process_name="customchat.exe", title="新消息")
        self.assertIsNone(ev.evaluate(normal_toast, own_pid=9999))

        # Common legit apps are in default whitelist
        for proc in ("wxwork.exe", "teams.exe", "steam.exe", "onedrive.exe"):
            w = make_win(process_name=proc, title="通知")
            self.assertIsNone(ev.evaluate(w, own_pid=9999))

        # ASCII keyword substring collisions must NOT match
        for proc, title in (
            ("gemini.exe", "Chat"),
            ("lollipop.exe", "Player"),
            ("timer.exe", "Minimalist Timer"),
        ):
            w = make_win(
                process_name=proc,
                title=title,
                rect=(1550, 800, 1910, 1030),
                is_topmost=False,
                is_borderless=False,
                is_toolwindow=False,
                is_popup_style=False,
            )
            self.assertIsNone(ev.evaluate(w, own_pid=9999), f"false hit on {proc}/{title}")

        # Genuine ASCII token/CamelCase/word-boundary/concatenated suffix ad hits MUST match
        for proc, title in (
            ("MyMiniPop.exe", "Deal"),
            ("helper.exe", "Pop-up Offer"),
            ("foo_news.exe", "Update"),
            ("adpop.exe", ""),
            ("baidupop.exe", ""),
            ("kugounews.exe", ""),
            ("wpsmini.exe", ""),
            ("sogoutips.exe", ""),
            ("pcnotify.exe", ""),
        ):
            w = make_win(
                process_name=proc,
                title=title,
                rect=(1550, 800, 1910, 1030),
                is_topmost=False,
                is_borderless=False,
                is_toolwindow=False,
                is_popup_style=False,
            )
            self.assertIsNotNone(ev.evaluate(w, own_pid=9999), f"missed {proc}/{title}")

        # Full-width bottom strip is NOT a bottom-right popup
        wide_bar = make_win(
            process_name="bar.exe", title="广告", rect=(0, 840, 1920, 1040)
        )
        self.assertFalse(is_in_bottom_right_corner(wide_bar, 80))

        # Centered topmost borderless ad with keyword -> 15+15+10+35 = 75 -> blocked
        centered_ad = make_win(
            process_name="unknown.exe",
            title="今日热点",
            rect=(700, 300, 1090, 590),
        )
        self.assertIsNotNone(ev.evaluate(centered_ad, own_pid=9999))

    def test_validate_rule(self) -> None:
        self.assertIsNotNone(validate_rule(BlockRule()))
        self.assertIsNotNone(validate_rule(BlockRule(process_name="explorer.exe")))
        self.assertIsNotNone(validate_rule(BlockRule(process_name="*")))
        self.assertIsNotNone(validate_rule(BlockRule(process_name="a.exe", title_pattern="[unclosed")))
        self.assertIsNotNone(validate_rule(BlockRule(process_name="a.exe", min_width=-1)))
        self.assertIsNotNone(
            validate_rule(BlockRule(process_name="a.exe", min_width=500, max_width=200))
        )
        self.assertIsNotNone(
            validate_rule(BlockRule(process_name="a.exe", min_height=400, max_height=100))
        )
        self.assertIsNone(
            validate_rule(
                BlockRule(
                    process_name="*news*.exe",
                    title_pattern="热点|promo",
                    min_width=0,
                    max_width=600,
                )
            )
        )

    def test_block_rule_normalized_swaps_and_clamps(self) -> None:
        r = BlockRule(
            process_name="a.exe",
            min_width=500,
            max_width=200,
            min_height=-10,
            max_height=100,
        ).normalized()
        self.assertEqual((r.min_width, r.max_width), (200, 500))
        self.assertEqual((r.min_height, r.max_height), (0, 100))

    def test_config_store_round_trip_and_fault_tolerance(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            store = ConfigStore(path)
            cfg = AppConfig(
                enabled=False,
                scan_interval_ms=500,
                total_blocked_all_time=42,
                today_date="2026-12-30",
                today_blocked=5,
            )
            cfg.whitelist.append("customapp.exe")
            cfg.rules.insert(
                0,
                BlockRule(
                    id="u1",
                    name="测试规则",
                    process_name="poptest.exe",
                    title_pattern="广告",
                    action="hide",
                    corner_only=True,
                    builtin=False,
                ),
            )
            store.save(cfg)
            loaded = store.load()
            self.assertFalse(loaded.enabled)
            self.assertEqual(loaded.scan_interval_ms, 500)
            self.assertEqual(loaded.total_blocked_all_time, 42)
            self.assertEqual(loaded.today_date, "2026-12-30")
            self.assertEqual(loaded.today_blocked, 5)
            self.assertIn("customapp.exe", loaded.whitelist)
            self.assertEqual(loaded.rules[0].id, "u1")

            # Single corrupt heuristic field must preserve rules and whitelist
            bad_field = {
                "enabled": True,
                "whitelist": ["keepme.exe"],
                "rules": [
                    {"id": "dup", "name": "R1", "process_name": "a.exe"},
                    {"id": "dup", "name": "R2", "process_name": "b.exe"},
                ],
                "heuristic": {
                    "corner_margin_px": None,
                    "min_width": "bad",
                    "max_width": 50,
                    "threshold_standard": True,
                    "keywords": ["广告", None, 123, "  "],
                },
            }
            path.write_text(json.dumps(bad_field), encoding="utf-8")
            recov = store.load()
            self.assertEqual(recov.whitelist, ["keepme.exe"])
            self.assertEqual(len(recov.rules), 2)
            self.assertNotEqual(recov.rules[0].id, recov.rules[1].id)
            self.assertEqual(recov.heuristic.corner_margin_px, 80)
            self.assertEqual(recov.heuristic.min_width, 180)
            self.assertEqual(recov.heuristic.max_width, 180)
            self.assertEqual(recov.heuristic.threshold_standard, 75)
            self.assertEqual(recov.heuristic.keywords, ["广告"])

            # Corrupt JSON syntax gets backed up
            path.write_text("{not-json", encoding="utf-8")
            fallback = store.load()
            self.assertEqual(len(fallback.rules), 21)
            backups = list(Path(tmp).glob("config.corrupt.*.json"))
            self.assertEqual(len(backups), 1)


class EngineTests(unittest.TestCase):
    def test_engine_actions_and_cooldown(self) -> None:
        w_close = make_win(hwnd=1, pid=2001, process_name="wpsnotify.exe", title="热点")
        w_hide = make_win(hwnd=2, pid=2002, process_name="hidead.exe", title="新闻")
        w_kill = make_win(hwnd=3, pid=2003, process_name="killad.exe", title="广告")
        w_log = make_win(hwnd=4, pid=2004, process_name="logad.exe", title="推广")
        backend = FakeBackend([w_close, w_hide, w_kill, w_log])

        cfg = AppConfig()
        cfg.heuristic.enabled = False
        cfg.rules = [
            BlockRule(name="c", process_name="wpsnotify.exe", action="close"),
            BlockRule(name="h", process_name="hidead.exe", action="hide"),
            BlockRule(name="k", process_name="killad.exe", action="kill"),
            BlockRule(name="l", process_name="logad.exe", action="log_only"),
        ]
        engine = PopupBlockerEngine(
            config=cfg, backend=backend, use_win_event_hook=False, own_pid=9999
        )

        first = engine.scan_once()
        self.assertEqual(len(first), 4)
        self.assertEqual(backend.closed, [1])
        self.assertEqual(backend.hidden, [2])
        self.assertEqual(backend.killed, [2003])

        # Second immediate scan suppressed
        self.assertEqual(len(engine.scan_once()), 0)

        # Restore hidden window -> must stay exempt on subsequent process_hwnd / scan_once
        self.assertTrue(engine.restore_window(2))
        self.assertEqual(backend.shown, [2])
        self.assertIsNone(engine.process_hwnd(2))
        self.assertEqual(len(engine.scan_once()), 0)
        self.assertEqual(backend.hidden, [2])

        stats = engine.get_stats()
        self.assertEqual(stats["today_blocked"], 3)
        self.assertEqual(stats["total_blocked"], 3)
        self.assertEqual(stats["hidden_count"], 0)

    def test_dry_run_does_not_mutate_config_or_close(self) -> None:
        win = make_win(hwnd=10, pid=2010, process_name="wpsnotify.exe", title="热点")
        backend = FakeBackend([win])
        cfg = AppConfig()
        engine = PopupBlockerEngine(
            config=cfg, backend=backend, use_win_event_hook=False, own_pid=9999, dry_run=True
        )
        recs = engine.scan_once()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0].action, "log_only")
        self.assertEqual(backend.closed, [])
        self.assertEqual(engine.get_config().heuristic.mode, "standard")
        self.assertEqual(engine.get_stats()["today_blocked"], 0)

    def test_stubborn_wm_close_backoff_no_double_count(self) -> None:
        win = make_win(hwnd=20, pid=2020, process_name="stubborn.exe", title="广告")
        backend = FakeBackend([win], ignore_close=True)
        cfg = AppConfig()
        cfg.heuristic.enabled = False
        cfg.rules = [BlockRule(name="s", process_name="stubborn.exe", action="close")]
        engine = PopupBlockerEngine(
            config=cfg, backend=backend, use_win_event_hook=False, own_pid=9999
        )
        engine.RETRY_BACKOFF_SECS = (0.05, 0.05)

        r1 = engine.scan_once()
        self.assertEqual(len(r1), 1)
        time.sleep(0.08)
        r2 = engine.scan_once()
        time.sleep(0.08)
        r3 = engine.scan_once()
        time.sleep(0.08)
        r4 = engine.scan_once()

        self.assertEqual((len(r2), len(r3), len(r4)), (0, 0, 0))
        self.assertEqual(len(backend.closed), 3)
        self.assertEqual(engine.get_stats()["today_blocked"], 1)
        self.assertEqual(len(engine.get_records()), 1)

    def test_act_on_window_respects_safety_and_tracks_hide(self) -> None:
        w_sys = make_win(hwnd=30, pid=3001, process_name="explorer.exe", title="Shell")
        w_wl = make_win(hwnd=31, pid=3002, process_name="chrome.exe", title="Popup")
        w_ad = make_win(hwnd=32, pid=3003, process_name="myad.exe", title="Ad")
        backend = FakeBackend([w_sys, w_wl, w_ad])
        cfg = AppConfig()
        engine = PopupBlockerEngine(
            config=cfg, backend=backend, use_win_event_hook=False, own_pid=9999
        )

        # System protected process blocked
        self.assertIsNone(engine.act_on_window(w_sys, BlockRule(name="x", action="close")))
        self.assertIsNone(engine.act_on_window(w_sys, BlockRule(name="x", action="kill")))
        self.assertEqual(backend.closed, [])
        self.assertEqual(backend.killed, [])

        # Whitelisted kill capped to close
        rec_wl = engine.act_on_window(w_wl, BlockRule(name="wl", action="kill"))
        self.assertIsNotNone(rec_wl)
        assert rec_wl is not None
        self.assertEqual(rec_wl.action, "close")
        self.assertEqual(backend.closed, [31])
        self.assertEqual(backend.killed, [])

        # Manual hide tracked in hidden_count and records, and restorable
        rec_ad = engine.act_on_window(w_ad, BlockRule(name="ad", action="hide"))
        self.assertIsNotNone(rec_ad)
        self.assertEqual(engine.get_stats()["hidden_count"], 1)
        self.assertTrue(engine.restore_window(32))
        self.assertEqual(engine.get_stats()["hidden_count"], 0)

    def test_reused_singleton_hwnd_is_blocked_on_fourth_and_fifth_show(self) -> None:
        win = make_win(hwnd=40, pid=4001, process_name="singletonad.exe", title="广告")
        backend = FakeBackend([win])
        cfg = AppConfig()
        cfg.heuristic.enabled = False
        cfg.rules = [BlockRule(name="s", process_name="singletonad.exe", action="close")]
        engine = PopupBlockerEngine(
            config=cfg, backend=backend, use_win_event_hook=False, own_pid=9999
        )

        # Simulate WM_CLOSE hiding the same HWND (IsWindow=True, IsWindowVisible=False)
        for expected_count in range(1, 6):
            backend.visible.add(40)
            recs = engine.scan_once()
            self.assertEqual(len(recs), 1, f"missed show #{expected_count}")
            # Window is now hidden by FakeBackend.close_window; prune should reset state
            engine._prune_cooldowns(time.monotonic())

        self.assertEqual(len(backend.closed), 5)
        self.assertEqual(engine.get_stats()["today_blocked"], 5)

    def test_restore_window_pre_registers_exempt_before_show_event(self) -> None:
        win = make_win(hwnd=50, pid=5001, process_name="hidead.exe", title="新闻")
        engine_holder: list[PopupBlockerEngine] = []
        race_rehide_result: list[object] = []

        class RacingBackend(FakeBackend):
            def show_window(self, hwnd: int) -> bool:
                ok = super().show_window(hwnd)
                # Simulate synchronous EVENT_OBJECT_SHOW firing before show_window returns
                race_rehide_result.append(engine_holder[0].process_hwnd(hwnd))
                return ok

        backend = RacingBackend([win])
        cfg = AppConfig()
        cfg.heuristic.enabled = False
        cfg.rules = [BlockRule(name="h", process_name="hidead.exe", action="hide")]
        engine = PopupBlockerEngine(
            config=cfg, backend=backend, use_win_event_hook=False, own_pid=9999
        )
        engine_holder.append(engine)

        self.assertEqual(len(engine.scan_once()), 1)
        self.assertEqual(backend.hidden, [50])
        self.assertTrue(engine.restore_window(50))
        self.assertEqual(race_rehide_result, [None])
        self.assertEqual(backend.hidden, [50])
        self.assertIn(50, backend.visible)

    def test_act_on_window_respects_observe_mode_and_dedups_recent_action(self) -> None:
        win = make_win(hwnd=60, pid=6001, process_name="myad.exe", title="广告")
        backend = FakeBackend([win])
        cfg = AppConfig()
        cfg.heuristic.mode = "observe"
        engine = PopupBlockerEngine(
            config=cfg, backend=backend, use_win_event_hook=False, own_pid=9999
        )
        rec = engine.act_on_window(win, BlockRule(name="obs", process_name="myad.exe", action="close"))
        self.assertIsNotNone(rec)
        assert rec is not None
        self.assertEqual(rec.action, "log_only")
        self.assertEqual(backend.closed, [])
        self.assertEqual(engine.get_stats()["today_blocked"], 0)

        # Standard mode: act_on_window right after engine already closed same hwnd/pid skips duplicate
        cfg2 = AppConfig()
        cfg2.heuristic.enabled = False
        cfg2.rules = [BlockRule(name="r", process_name="myad.exe", action="close")]
        backend2 = FakeBackend([win])
        engine2 = PopupBlockerEngine(
            config=cfg2, backend=backend2, use_win_event_hook=False, own_pid=9999
        )
        self.assertEqual(len(engine2.scan_once()), 1)
        self.assertIsNone(engine2.act_on_window(win, cfg2.rules[0]))
        self.assertEqual(backend2.closed, [60])
        self.assertEqual(engine2.get_stats()["today_blocked"], 1)

    def test_dry_run_gui_and_cli_never_mutate_config_or_drop_dry_run(self) -> None:
        import app as app_mod
        import main as main_mod

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            stale = AppConfig(
                today_date="2020-01-01",
                today_blocked=9,
                total_blocked_all_time=9,
            )
            ConfigStore(cfg_path).save(stale)
            before = cfg_path.read_text(encoding="utf-8")

            gui = app_mod.PopupBlockerApp(
                cfg_path,
                Path(main_mod.__file__).resolve(),
                minimized=True,
                dry_run=True,
                enable_tray=False,
                use_win_event_hook=False,
            )
            try:
                gui.root.update()
                # Switching mode dropdown must NOT disable dry-run or write config.json
                gui._mode_var.set(app_mod.MODE_LABELS["strict"])
                gui._on_mode_change(None)  # type: ignore[arg-type]
                self.assertTrue(gui._dry_run)
                self.assertTrue(gui.engine.is_dry_run())
                self.assertEqual(gui.config.heuristic.mode, "strict")
                self.assertIn("Dry-Run", gui._status_pill.cget("text"))
            finally:
                gui.shutdown()
            self.assertEqual(cfg_path.read_text(encoding="utf-8"), before)

            # CLI dry-run must also leave config.json untouched on exit
            with (
                mock.patch.object(main_mod.time, "sleep", side_effect=KeyboardInterrupt),
                mock.patch.object(main_mod, "PopupBlockerEngine") as mock_eng_cls,
            ):
                eng = mock_eng_cls.return_value
                eng.get_stats.return_value = {"today_blocked": 3, "total_blocked": 12}
                eng.get_today_date.return_value = "2026-12-30"
                with self.assertRaises(KeyboardInterrupt):
                    main_mod._run_cli(cfg_path, dry_run=True)
            self.assertEqual(cfg_path.read_text(encoding="utf-8"), before)


class PlatformUtilityTests(unittest.TestCase):
    def test_ws_child_filtered_in_win32_backend(self) -> None:
        fake_win32gui = mock.MagicMock()
        fake_win32gui.IsWindow.return_value = True
        fake_win32gui.IsWindowVisible.return_value = True
        fake_win32gui.IsIconic.return_value = False
        fake_win32gui.GetWindowLong.return_value = 0x50000000  # WS_CHILD | WS_VISIBLE

        fake_win32con = types.SimpleNamespace(GWL_STYLE=-16, WS_CHILD=0x40000000)

        with (
            mock.patch.object(win_api, "HAS_PYWIN32", True),
            mock.patch.object(win_api, "win32gui", fake_win32gui),
            mock.patch.object(win_api, "win32con", fake_win32con),
        ):
            self.assertIsNone(Win32Backend().inspect_window(555))

    def test_single_instance_guard_isolates_by_config_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_a = Path(tmp) / "a.json"
            cfg_b = Path(tmp) / "b.json"
            g1 = SingleInstanceGuard(cfg_a)
            g2 = SingleInstanceGuard(cfg_a)
            g3 = SingleInstanceGuard(cfg_b)
            try:
                self.assertTrue(g1.acquire())
                self.assertFalse(g2.acquire())
                self.assertTrue(g3.acquire())
            finally:
                g1.release()
                g2.release()
                g3.release()

            g4 = SingleInstanceGuard(cfg_a)
            try:
                self.assertTrue(g4.acquire())
            finally:
                g4.release()

    def test_fallback_ico_generator_binary_structure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p_active = Path(tmp) / "a.ico"
            p_paused = Path(tmp) / "p.ico"
            tray._generate_shield_icon_fallback(p_active, active=True)
            tray._generate_shield_icon_fallback(p_paused, active=False)
            data_a = p_active.read_bytes()
            data_p = p_paused.read_bytes()
            # ICONDIR header (0, 1, 1) + 32x32 32bpp DIB (40 + 4096 + 128 = 4264)
            self.assertEqual(struct.unpack("<HHH", data_a[:6]), (0, 1, 1))
            self.assertEqual(len(data_a), 22 + 4264)
            self.assertNotEqual(data_a, data_p)
            if tray.HAS_PILLOW and tray.Image is not None:
                with tray.Image.open(p_active) as im:
                    self.assertEqual(im.format, "ICO")
                    self.assertEqual(im.size, (32, 32))

    def test_material_design_icon_generation_and_colors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p_active = Path(tmp) / "active.ico"
            p_paused = Path(tmp) / "paused.ico"
            tray.generate_shield_icon(p_active, active=True)
            tray.generate_shield_icon(p_paused, active=False)
            self.assertGreater(p_active.stat().st_size, 0)
            self.assertGreater(p_paused.stat().st_size, 0)
            self.assertNotEqual(p_active.read_bytes(), p_paused.read_bytes())
            if tray.HAS_PILLOW and tray.Image is not None:
                img_a = tray._render_material_shield_image(active=True, size=256)
                img_p = tray._render_material_shield_image(active=False, size=256)
                def _pixels(img):
                    # Pillow >= 12.1 deprecates getdata() in favour of get_flattened_data().
                    getter = getattr(img, "get_flattened_data", None) or img.getdata
                    return getter()

                pixels_a = set(
                    p[:3]
                    for p in _pixels(img_a)
                    if p[3] == 255
                )
                # Verify all 4 authentic Google Material brand colors are present
                self.assertIn((234, 67, 53), pixels_a)   # Google Red    #EA4335
                self.assertIn((251, 188, 5), pixels_a)   # Google Yellow #FBBC05
                self.assertIn((52, 168, 83), pixels_a)   # Google Green  #34A853
                self.assertIn((66, 133, 244), pixels_a)  # Google Blue   #4285F4
                # Verify open-center negative space is transparent & checkmark is Google Blue
                self.assertEqual(img_a.getpixel((128, 100))[3], 0)
                self.assertEqual(img_a.getpixel((120, 165))[:3], (66, 133, 244))
                # Verify paused icon uses two-tone Material Neutral Greys
                pixels_p = set(
                    p[:3]
                    for p in _pixels(img_p)
                    if p[3] == 255
                )
                self.assertIn((154, 160, 166), pixels_p)  # #9AA0A6
                self.assertIn((108, 113, 118), pixels_p)  # #6C7176
                with tray.Image.open(p_active) as ico:
                    self.assertEqual(ico.format, "ICO")
                    ico_sizes = set(ico.info.get("sizes", ()))
                    self.assertIn((32, 32), ico_sizes)
                    self.assertIn((256, 256), ico_sizes)

    @unittest.skipUnless(IS_WINDOWS and HAS_PYWIN32, "Requires Windows desktop environment")
    def test_tray_stop_and_recreate_in_same_process(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            t1 = tray.SystemTrayIcon(
                cache_dir=cache_dir,
                on_action=lambda _a: None,
                class_name=win_api.get_tray_class_name(Path(tmp) / "cfg.json"),
            )
            self.assertTrue(t1.start())
            t1.stop()

            t2 = tray.SystemTrayIcon(
                cache_dir=cache_dir,
                on_action=lambda _a: None,
                class_name=win_api.get_tray_class_name(Path(tmp) / "cfg.json"),
            )
            try:
                self.assertTrue(t2.start())
            finally:
                t2.stop()

    def test_build_autostart_command_frozen_and_script_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            exe_path = tmp_path / "PopupBlocker.exe"
            default_cfg = tmp_path / "config.json"
            custom_cfg = tmp_path / "custom" / "my.json"

            cmd_frozen_default = win_api.build_autostart_command(
                str(exe_path),
                config_path=default_cfg,
                frozen=True,
                executable=str(exe_path),
            )
            self.assertEqual(
                cmd_frozen_default.lower(),
                f'"{exe_path.resolve()}" --minimized'.lower(),
            )
            self.assertNotIn("pythonw", cmd_frozen_default.lower())

            cmd_frozen_custom = win_api.build_autostart_command(
                str(exe_path),
                config_path=custom_cfg,
                frozen=True,
                executable=str(exe_path),
            )
            self.assertIn(
                f'--config "{custom_cfg.resolve()}"'.lower(),
                cmd_frozen_custom.lower(),
            )

            script_path = tmp_path / "main.py"
            cmd_script = win_api.build_autostart_command(
                str(script_path),
                config_path=default_cfg,
                frozen=False,
            )
            self.assertIn(str(script_path.resolve()).lower(), cmd_script.lower())
            self.assertTrue(cmd_script.endswith("--minimized"))


@unittest.skipUnless(IS_WINDOWS and HAS_PYWIN32, "Requires Windows desktop environment")
class LiveEndToEndTests(unittest.TestCase):
    def test_real_windows_popup_is_intercepted_and_closed(self) -> None:
        popup_script = textwrap.dedent(
            """
            import ctypes, tkinter as tk
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except Exception:
                pass
            import win32api, win32con
            mon = win32api.MonitorFromPoint((10, 10), win32con.MONITOR_DEFAULTTOPRIMARY)
            wl, wt, wr, wb = win32api.GetMonitorInfo(mon)["Work"]
            w, h = 360, 240
            x, y = wr - w - 8, wb - h - 8
            root = tk.Tk()
            root.title("今日热点资讯-广告弹窗")
            root.overrideredirect(True)
            root.attributes("-topmost", True)
            root.geometry(f"{w}x{h}+{x}+{y}")
            tk.Label(root, text="今日热点资讯-广告弹窗", font=("Microsoft YaHei UI", 14)).pack(expand=True)
            root.after(10000, root.destroy)
            root.mainloop()
            """
        )

        events = []
        event_hit = threading.Event()

        def on_event(rec) -> None:
            if "今日热点资讯-广告弹窗" in (rec.title or ""):
                events.append(rec)
                event_hit.set()

        cfg = AppConfig(scan_interval_ms=200)
        cfg.heuristic.mode = "standard"
        cfg.whitelist = [p for p in cfg.whitelist if "python" not in p.lower()]

        engine = PopupBlockerEngine(
            config=cfg,
            backend=Win32Backend(),
            on_event=on_event,
            use_win_event_hook=True,
        )
        engine.start()
        proc = subprocess.Popen(
            [sys.executable, "-c", popup_script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            self.assertTrue(
                event_hit.wait(timeout=3.0),
                "PopupBlockerEngine did not intercept the real popup within 3 seconds",
            )
            self.assertEqual(events[0].action, "close")
            self.assertIn("启发式", events[0].rule_name)
            proc.wait(timeout=3.0)
        finally:
            engine.stop()
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()


if __name__ == "__main__":
    unittest.main()
