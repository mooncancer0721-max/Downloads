# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
from __future__ import annotations

import os
import queue
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional

from rules import AppConfig, BlockRule, RuleEvaluator, VALID_ACTIONS
from win_api import Win32Backend, WinEventWatcher, WindowInfo


@dataclass
class InterceptionRecord:
    timestamp: str
    hwnd: int
    pid: int
    process_name: str
    title: str
    class_name: str
    width: int
    height: int
    rule_name: str
    reason: str
    action: str
    restored: bool = False


class PopupBlockerEngine:
    """Monitors visible windows via WinEventHook + periodic sweep and blocks matches."""

    BLOCK_COOLDOWN_SEC = 2.0
    RETRY_BACKOFF_SECS = (2.0, 6.0)
    MAX_CLOSE_KILL_ATTEMPTS = 3
    ACTION_STATE_TTL_SEC = 60.0
    EXEMPT_TTL_SEC = 3600.0
    LOG_COOLDOWN_SEC = 30.0

    def __init__(
        self,
        config: AppConfig,
        backend: Optional[Win32Backend] = None,
        on_event: Optional[Callable[[InterceptionRecord], None]] = None,
        use_win_event_hook: bool = True,
        own_pid: Optional[int] = None,
        max_records: int = 500,
        dry_run: bool = False,
    ) -> None:
        self._config_lock = threading.Lock()
        self._config = config.clone()
        self._evaluator = RuleEvaluator(self._config)
        self._backend = backend if backend is not None else Win32Backend()
        self._on_event = on_event
        self._use_win_event_hook = use_win_event_hook
        self._own_pid = os.getpid() if own_pid is None else own_pid
        self._dry_run = bool(dry_run)

        self._event_queue: "queue.Queue[int]" = queue.Queue(maxsize=2048)
        self._watcher: Optional[WinEventWatcher] = None
        self._worker: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._running = False

        self._state_lock = threading.Lock()
        self._records: deque[InterceptionRecord] = deque(maxlen=max_records)
        # hwnd -> (pid, action, last_ts, attempts)
        self._action_state: dict[int, tuple[int, str, float, int]] = {}
        self._log_cooldown: dict[tuple[int, int, str], float] = {}
        # hwnd -> pid
        self._hidden_hwnds: dict[int, int] = {}
        # hwnd -> (pid, timestamp)
        self._restored_exempt: dict[int, tuple[int, float]] = {}

        today = datetime.now().strftime("%Y-%m-%d")
        self._today_date = today
        if self._config.today_date == today:
            self._today_blocked = max(0, int(self._config.today_blocked))
        else:
            self._today_blocked = 0
        self._total_blocked_all_time = max(
            int(self._config.total_blocked_all_time), self._today_blocked
        )

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def hook_active(self) -> bool:
        return self._watcher is not None and self._watcher.started_ok

    def is_dry_run(self) -> bool:
        with self._config_lock:
            return self._dry_run

    def set_dry_run(self, dry_run: bool) -> None:
        with self._config_lock:
            self._dry_run = bool(dry_run)

    def get_config(self) -> AppConfig:
        with self._config_lock:
            return self._config.clone()

    def update_config(self, config: AppConfig) -> None:
        with self._config_lock:
            self._config = config.clone()
            self._evaluator = RuleEvaluator(self._config)
        with self._state_lock:
            if config.total_blocked_all_time > self._total_blocked_all_time:
                self._total_blocked_all_time = int(config.total_blocked_all_time)

    def set_enabled(self, enabled: bool) -> None:
        with self._config_lock:
            self._config.enabled = bool(enabled)

    def is_enabled(self) -> bool:
        with self._config_lock:
            return bool(self._config.enabled)

    def get_today_date(self) -> str:
        today = datetime.now().strftime("%Y-%m-%d")
        with self._state_lock:
            if today != self._today_date:
                self._today_date = today
                self._today_blocked = 0
            return self._today_date

    def start(self) -> None:
        if self._running:
            return
        self._stop_event.clear()
        self._running = True
        if self._use_win_event_hook:
            self._watcher = WinEventWatcher(self._event_queue)
            self._watcher.start()
        self._worker = threading.Thread(
            target=self._loop, name="PopupBlockerEngine", daemon=True
        )
        self._worker.start()

    def stop(self) -> None:
        self._running = False
        self._stop_event.set()
        if self._watcher is not None:
            self._watcher.stop()
            self._watcher = None
        if self._worker is not None:
            self._worker.join(timeout=2.5)
            self._worker = None

    def scan_once(self) -> list[InterceptionRecord]:
        """Run one synchronous sweep across all visible windows."""
        with self._config_lock:
            enabled = self._config.enabled
        if not enabled:
            return []
        emitted: list[InterceptionRecord] = []
        for win in self._backend.enum_visible_windows():
            rec = self._evaluate_and_act(win)
            if rec is not None:
                emitted.append(rec)
        return emitted

    def process_hwnd(self, hwnd: int) -> Optional[InterceptionRecord]:
        with self._config_lock:
            enabled = self._config.enabled
        if not enabled:
            return None
        win = self._backend.inspect_window(hwnd)
        if win is None:
            return None
        return self._evaluate_and_act(win)

    def act_on_window(
        self, win: WindowInfo, rule: BlockRule
    ) -> Optional[InterceptionRecord]:
        """Execute an explicit rule action immediately on a captured window with full safety & tracking."""
        with self._config_lock:
            evaluator = self._evaluator
            dry_run = self._dry_run
            observe_mode = self._config.heuristic.mode == "observe"

        if win.pid == self._own_pid or evaluator.is_system_protected(win.process_name):
            return None

        action = rule.action if rule.action in VALID_ACTIONS else "close"
        if action == "kill" and evaluator.is_whitelisted(win.process_name):
            action = "close"
        if dry_run or observe_mode:
            action = "log_only"

        now = time.monotonic()
        if action != "log_only":
            with self._state_lock:
                state = self._action_state.get(win.hwnd)
                if state is not None:
                    s_pid, _s_action, s_ts, _s_attempts = state
                    if s_pid == win.pid and (now - s_ts) < self.BLOCK_COOLDOWN_SEC:
                        return None
                self._action_state[win.hwnd] = (win.pid, action, now, 1)

        executed_ok = self._execute_action(action, win)
        if action != "log_only" and not executed_ok:
            with self._state_lock:
                cur = self._action_state.get(win.hwnd)
                if cur is not None and cur[0] == win.pid and cur[2] == now:
                    self._action_state.pop(win.hwnd, None)
            return None

        if action == "hide":
            with self._state_lock:
                self._restored_exempt.pop(win.hwnd, None)
                self._hidden_hwnds[win.hwnd] = win.pid

        return self._record_and_emit(
            win=win,
            rule_name=rule.name or rule.process_name or "手动规则",
            reason="抓窗确认立即执行",
            action=action,
        )

    def restore_window(self, hwnd: int) -> bool:
        now = time.monotonic()
        with self._state_lock:
            pid = self._hidden_hwnds.get(hwnd, 0)
            if pid == 0:
                for rec in self._records:
                    if rec.hwnd == hwnd and rec.action == "hide":
                        pid = rec.pid
                        break
            prev_exempt = self._restored_exempt.get(hwnd)
            # Pre-register exemption before SW_SHOW so EVENT_OBJECT_SHOW cannot race and re-hide it.
            self._restored_exempt[hwnd] = (pid, now)
            self._action_state.pop(hwnd, None)

        ok = self._backend.show_window(hwnd)
        with self._state_lock:
            if ok:
                self._hidden_hwnds.pop(hwnd, None)
                for rec in self._records:
                    if rec.hwnd == hwnd and rec.action == "hide":
                        rec.restored = True
            else:
                if prev_exempt is not None:
                    self._restored_exempt[hwnd] = prev_exempt
                else:
                    self._restored_exempt.pop(hwnd, None)
        return ok

    def clear_records(self) -> None:
        with self._state_lock:
            self._records.clear()

    def get_records(self) -> list[InterceptionRecord]:
        with self._state_lock:
            return list(self._records)

    def get_stats(self) -> dict[str, int]:
        today = datetime.now().strftime("%Y-%m-%d")
        with self._config_lock:
            active_rules = sum(1 for r in self._config.rules if r.enabled)
            whitelist_count = len(self._config.whitelist)
        with self._state_lock:
            if today != self._today_date:
                self._today_date = today
                self._today_blocked = 0
            return {
                "today_blocked": self._today_blocked,
                "total_blocked": self._total_blocked_all_time,
                "active_rules": active_rules,
                "whitelist_count": whitelist_count,
                "hidden_count": len(self._hidden_hwnds),
            }

    def _loop(self) -> None:
        next_sweep = 0.0
        while not self._stop_event.is_set():
            now = time.monotonic()
            with self._config_lock:
                interval_sec = max(0.1, self._config.scan_interval_ms / 1000.0)
                enabled = self._config.enabled

            # Drain WinEvent notifications quickly without busy-spinning
            seen_hwnds: set[int] = set()
            while True:
                try:
                    hwnd = self._event_queue.get_nowait()
                    seen_hwnds.add(hwnd)
                except queue.Empty:
                    break

            if enabled:
                for hwnd in seen_hwnds:
                    win = self._backend.inspect_window(hwnd)
                    if win is not None:
                        self._evaluate_and_act(win)

                if now >= next_sweep:
                    next_sweep = now + interval_sec
                    for win in self._backend.enum_visible_windows():
                        self._evaluate_and_act(win)
                    self._prune_cooldowns(now)

            self._stop_event.wait(timeout=0.08)

    def _backend_is_window(self, hwnd: int) -> Optional[bool]:
        checker = getattr(self._backend, "is_window", None)
        if callable(checker):
            try:
                return bool(checker(hwnd))
            except Exception:
                return None
        return None

    def _backend_is_window_visible(self, hwnd: int) -> Optional[bool]:
        checker = getattr(self._backend, "is_window_visible", None)
        if callable(checker):
            try:
                return bool(checker(hwnd))
            except Exception:
                return None
        return None

    def _prune_cooldowns(self, now: float) -> None:
        with self._state_lock:
            exempt_items = list(self._restored_exempt.items())
            action_items = list(self._action_state.items())
            hidden_items = list(self._hidden_hwnds.items())
            log_cutoff = now - (self.LOG_COOLDOWN_SEC * 2)
            self._log_cooldown = {
                k: v for k, v in self._log_cooldown.items() if v >= log_cutoff
            }

        dead_exempt: list[int] = []
        for hwnd, (_pid, ts) in exempt_items:
            alive = self._backend_is_window(hwnd)
            if alive is False or (now - ts) > self.EXEMPT_TTL_SEC:
                dead_exempt.append(hwnd)

        dead_actions: list[int] = []
        for hwnd, (_pid, act, ts, _attempts) in action_items:
            alive = self._backend_is_window(hwnd)
            if alive is False or (now - ts) > self.ACTION_STATE_TTL_SEC:
                dead_actions.append(hwnd)
                continue
            if act == "close" and self._backend_is_window_visible(hwnd) is False:
                # Reused singleton popup hid itself on WM_CLOSE; reset so next show is treated fresh.
                dead_actions.append(hwnd)

        dead_hidden: list[int] = []
        for hwnd, _pid in hidden_items:
            alive = self._backend_is_window(hwnd)
            if alive is False:
                dead_hidden.append(hwnd)

        if dead_exempt or dead_actions or dead_hidden:
            with self._state_lock:
                for hwnd in dead_exempt:
                    self._restored_exempt.pop(hwnd, None)
                for hwnd in dead_actions:
                    self._action_state.pop(hwnd, None)
                for hwnd in dead_hidden:
                    self._hidden_hwnds.pop(hwnd, None)

    def _execute_action(self, action: str, win: WindowInfo) -> bool:
        if action == "close":
            return bool(self._backend.close_window(win.hwnd))
        if action == "hide":
            return bool(self._backend.hide_window(win.hwnd))
        if action == "kill":
            return bool(self._backend.terminate_process(win.pid))
        if action == "log_only":
            return True
        return False

    def _record_and_emit(
        self,
        win: WindowInfo,
        rule_name: str,
        reason: str,
        action: str,
    ) -> InterceptionRecord:
        today = datetime.now().strftime("%Y-%m-%d")
        record = InterceptionRecord(
            timestamp=datetime.now().strftime("%H:%M:%S"),
            hwnd=win.hwnd,
            pid=win.pid,
            process_name=win.process_name or "<unknown>",
            title=win.title or "(无标题)",
            class_name=win.class_name or "",
            width=win.width,
            height=win.height,
            rule_name=rule_name,
            reason=reason,
            action=action,
        )

        with self._state_lock:
            self._records.appendleft(record)
            if action != "log_only":
                if today != self._today_date:
                    self._today_date = today
                    self._today_blocked = 0
                self._today_blocked += 1
                self._total_blocked_all_time += 1

        if self._on_event is not None:
            try:
                self._on_event(record)
            except Exception:
                pass
        return record

    def _evaluate_and_act(self, win: WindowInfo) -> Optional[InterceptionRecord]:
        with self._state_lock:
            exempt = self._restored_exempt.get(win.hwnd)
            if exempt is not None:
                exempt_pid, _exempt_ts = exempt
                if exempt_pid == 0 or exempt_pid == win.pid:
                    return None
                # Handle was recycled for a different process.
                self._restored_exempt.pop(win.hwnd, None)

        with self._config_lock:
            evaluator = self._evaluator
            dry_run = self._dry_run

        match = evaluator.evaluate(win, own_pid=self._own_pid)
        if match is None:
            return None

        action = match.action
        if dry_run:
            action = "log_only"

        # Hard safety check right before taking destructive actions
        if action == "kill":
            if (
                win.pid == self._own_pid
                or evaluator.is_system_protected(win.process_name)
                or evaluator.is_whitelisted(win.process_name)
            ):
                action = "close"

        now = time.monotonic()
        is_retry = False
        prev_attempts = 0
        with self._state_lock:
            if action == "log_only":
                key = (win.hwnd, win.pid, win.title or "")
                last = self._log_cooldown.get(key)
                if last is not None and (now - last) < self.LOG_COOLDOWN_SEC:
                    return None
                self._log_cooldown[key] = now
            else:
                state = self._action_state.get(win.hwnd)
                if state is not None:
                    s_pid, s_action, s_ts, s_attempts = state
                    if (now - s_ts) > self.ACTION_STATE_TTL_SEC:
                        state = None
                if state is not None:
                    s_pid, s_action, s_ts, s_attempts = state
                    if s_pid == win.pid and s_action == action:
                        if action in ("close", "kill"):
                            if s_attempts >= self.MAX_CLOSE_KILL_ATTEMPTS:
                                return None
                            wait_idx = min(
                                max(0, s_attempts - 1), len(self.RETRY_BACKOFF_SECS) - 1
                            )
                            required_wait = self.RETRY_BACKOFF_SECS[wait_idx]
                            if (now - s_ts) < required_wait:
                                return None
                            is_retry = True
                            prev_attempts = s_attempts
                        else:
                            # action == "hide": re-hide if externally shown after cooldown
                            if (now - s_ts) < self.BLOCK_COOLDOWN_SEC:
                                return None
                    elif (now - s_ts) < self.BLOCK_COOLDOWN_SEC and s_pid == win.pid:
                        return None
                # Reserve timestamp so concurrent threads don't fire twice
                self._action_state[win.hwnd] = (win.pid, action, now, prev_attempts + 1)

        executed_ok = self._execute_action(action, win)
        if action != "log_only" and not executed_ok:
            if not is_retry:
                with self._state_lock:
                    cur = self._action_state.get(win.hwnd)
                    if cur is not None and cur[0] == win.pid and cur[2] == now:
                        self._action_state.pop(win.hwnd, None)
            return None

        if action == "hide":
            with self._state_lock:
                self._hidden_hwnds[win.hwnd] = win.pid

        if is_retry:
            return None

        return self._record_and_emit(
            win=win,
            rule_name=match.rule_name,
            reason=match.reason,
            action=action,
        )
