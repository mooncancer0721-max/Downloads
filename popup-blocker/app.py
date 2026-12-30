# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
from __future__ import annotations

import ntpath
import os
import queue
import tkinter as tk
import uuid
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Optional

from engine import InterceptionRecord, PopupBlockerEngine
from picker import WindowPicker
from rules import (
    AppConfig,
    BlockRule,
    ConfigStore,
    SYSTEM_PROTECTED_PROCESSES,
    build_default_builtin_rules,
    validate_rule,
)
from tray import SystemTrayIcon, generate_shield_icon
from win_api import (
    Win32Backend,
    WindowInfo,
    get_tray_class_name,
    is_autostart_enabled,
    set_autostart,
)

# Dark-slate palette
BG_ROOT = "#12141c"
BG_SURFACE = "#1b1f2b"
BG_ELEVATED = "#242938"
BORDER_COLOR = "#2e3548"
ACCENT = "#7c6af7"
ACCENT_HOVER = "#9080fa"
TEAL = "#2dd4bf"
DANGER = "#fb7185"
AMBER = "#fbbf24"
TEXT_PRIMARY = "#e5e7eb"
TEXT_MUTED = "#9ca3af"

ACTION_LABELS = {
    "close": "关闭窗口",
    "hide": "隐藏窗口",
    "kill": "结束进程",
    "log_only": "仅记录",
}
LABEL_TO_ACTION = {v: k for k, v in ACTION_LABELS.items()}

MODE_LABELS = {
    "standard": "标准拦截",
    "strict": "严格启发式",
    "observe": "仅观察记录",
}
LABEL_TO_MODE = {v: k for k, v in MODE_LABELS.items()}


class RuleEditorDialog(tk.Toplevel):
    """Modal dialog for creating/editing a BlockRule or confirming a captured popup."""

    def __init__(
        self,
        parent: tk.Misc,
        title: str,
        initial: Optional[BlockRule] = None,
        show_close_now: bool = False,
        target_info: Optional[WindowInfo] = None,
    ) -> None:
        super().__init__(parent)
        self.title(title)
        self.configure(bg=BG_ROOT)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.result_rule: Optional[BlockRule] = None
        self.close_now = False
        self._base_rule = initial or BlockRule()

        container = tk.Frame(self, bg=BG_ROOT, padx=20, pady=16)
        container.pack(fill=tk.BOTH, expand=True)

        if target_info is not None:
            info_text = (
                f"已捕获窗口: {target_info.process_name or '<未知>'}  |  "
                f"{target_info.width}×{target_info.height}  |  HWND: {target_info.hwnd}"
            )
            tk.Label(
                container,
                text=info_text,
                bg=BG_ELEVATED,
                fg=TEAL,
                font=("Consolas", 9),
                padx=10,
                pady=6,
                anchor="w",
            ).grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 12))

        row_idx = 1 if target_info is not None else 0

        self._name_var = tk.StringVar(value=self._base_rule.name)
        self._proc_var = tk.StringVar(value=self._base_rule.process_name)
        self._class_var = tk.StringVar(value=self._base_rule.class_name)
        self._title_var = tk.StringVar(value=self._base_rule.title_pattern)
        self._min_w_var = tk.StringVar(
            value="" if self._base_rule.min_width is None else str(self._base_rule.min_width)
        )
        self._max_w_var = tk.StringVar(
            value="" if self._base_rule.max_width is None else str(self._base_rule.max_width)
        )
        self._min_h_var = tk.StringVar(
            value="" if self._base_rule.min_height is None else str(self._base_rule.min_height)
        )
        self._max_h_var = tk.StringVar(
            value="" if self._base_rule.max_height is None else str(self._base_rule.max_height)
        )
        self._corner_var = tk.BooleanVar(value=self._base_rule.corner_only)
        self._action_var = tk.StringVar(
            value=ACTION_LABELS.get(self._base_rule.action, "关闭窗口")
        )
        self._close_now_var = tk.BooleanVar(value=True)

        fields = [
            ("规则名称", self._name_var, "例如：某某资讯弹窗"),
            ("进程名 (支持通配符)", self._proc_var, "例如：adpop.exe 或 *news*.exe"),
            ("窗口类名 (支持通配符)", self._class_var, "可选，例如：*Popup*"),
            ("标题正则", self._title_var, "可选，例如：热点|资讯|推广"),
        ]
        for label_text, var, hint in fields:
            tk.Label(
                container,
                text=label_text,
                bg=BG_ROOT,
                fg=TEXT_PRIMARY,
                font=("Microsoft YaHei UI", 9),
                anchor="w",
            ).grid(row=row_idx, column=0, sticky="w", pady=4, padx=(0, 12))
            entry = tk.Entry(
                container,
                textvariable=var,
                bg=BG_SURFACE,
                fg=TEXT_PRIMARY,
                insertbackground=TEXT_PRIMARY,
                relief=tk.FLAT,
                highlightthickness=1,
                highlightbackground=BORDER_COLOR,
                highlightcolor=ACCENT,
                width=38,
                font=("Microsoft YaHei UI", 9),
            )
            entry.grid(row=row_idx, column=1, sticky="ew", pady=4, ipady=4)
            row_idx += 1
            tk.Label(
                container,
                text=hint,
                bg=BG_ROOT,
                fg=TEXT_MUTED,
                font=("Microsoft YaHei UI", 8),
                anchor="w",
            ).grid(row=row_idx, column=1, sticky="w", pady=(0, 4))
            row_idx += 1

        # Size bounds row
        tk.Label(
            container,
            text="尺寸范围 (可选 px)",
            bg=BG_ROOT,
            fg=TEXT_PRIMARY,
            font=("Microsoft YaHei UI", 9),
            anchor="w",
        ).grid(row=row_idx, column=0, sticky="w", pady=6, padx=(0, 12))
        size_frame = tk.Frame(container, bg=BG_ROOT)
        size_frame.grid(row=row_idx, column=1, sticky="w", pady=6)
        for text, var in [
            ("宽", self._min_w_var),
            ("~", self._max_w_var),
            ("  高", self._min_h_var),
            ("~", self._max_h_var),
        ]:
            tk.Label(
                size_frame, text=text, bg=BG_ROOT, fg=TEXT_MUTED, font=("Microsoft YaHei UI", 9)
            ).pack(side=tk.LEFT, padx=(0, 4))
            tk.Entry(
                size_frame,
                textvariable=var,
                width=6,
                bg=BG_SURFACE,
                fg=TEXT_PRIMARY,
                insertbackground=TEXT_PRIMARY,
                relief=tk.FLAT,
                highlightthickness=1,
                highlightbackground=BORDER_COLOR,
                highlightcolor=ACCENT,
                font=("Consolas", 9),
            ).pack(side=tk.LEFT, padx=(0, 4), ipady=3)
        row_idx += 1

        # Action row
        tk.Label(
            container,
            text="命中动作",
            bg=BG_ROOT,
            fg=TEXT_PRIMARY,
            font=("Microsoft YaHei UI", 9),
            anchor="w",
        ).grid(row=row_idx, column=0, sticky="w", pady=6, padx=(0, 12))
        action_combo = ttk.Combobox(
            container,
            textvariable=self._action_var,
            values=list(ACTION_LABELS.values()),
            state="readonly",
            width=18,
        )
        action_combo.grid(row=row_idx, column=1, sticky="w", pady=6)
        row_idx += 1

        # Checkboxes
        cb_corner = tk.Checkbutton(
            container,
            text="仅在屏幕右下角区域触发",
            variable=self._corner_var,
            bg=BG_ROOT,
            fg=TEXT_PRIMARY,
            activebackground=BG_ROOT,
            activeforeground=TEXT_PRIMARY,
            selectcolor=BG_SURFACE,
            font=("Microsoft YaHei UI", 9),
        )
        cb_corner.grid(row=row_idx, column=1, sticky="w", pady=3)
        row_idx += 1

        self._close_now_cb: Optional[tk.Checkbutton] = None
        if show_close_now:
            self._close_now_cb = tk.Checkbutton(
                container,
                text="保存后立即按此动作处理当前弹窗",
                variable=self._close_now_var,
                bg=BG_ROOT,
                fg=TEAL,
                activebackground=BG_ROOT,
                activeforeground=TEAL,
                selectcolor=BG_SURFACE,
                font=("Microsoft YaHei UI", 9, "bold"),
            )
            self._close_now_cb.grid(row=row_idx, column=1, sticky="w", pady=3)
            action_combo.bind("<<ComboboxSelected>>", self._sync_close_now_hint)
            self._sync_close_now_hint()
            row_idx += 1

        btn_frame = tk.Frame(container, bg=BG_ROOT)
        btn_frame.grid(row=row_idx, column=0, columnspan=2, sticky="e", pady=(16, 0))
        tk.Button(
            btn_frame,
            text="取消",
            command=self.destroy,
            bg=BG_ELEVATED,
            fg=TEXT_PRIMARY,
            activebackground=BORDER_COLOR,
            activeforeground=TEXT_PRIMARY,
            relief=tk.FLAT,
            padx=16,
            pady=6,
            font=("Microsoft YaHei UI", 9),
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(0, 8))
        tk.Button(
            btn_frame,
            text="保存规则",
            command=self._on_save,
            bg=ACCENT,
            fg="#ffffff",
            activebackground=ACCENT_HOVER,
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=18,
            pady=6,
            font=("Microsoft YaHei UI", 9, "bold"),
            cursor="hand2",
        ).pack(side=tk.LEFT)

        self.bind("<Escape>", lambda _e: self.destroy())
        self.update_idletasks()
        px = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        py = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(40, px)}+{max(40, py)}")

    def _sync_close_now_hint(self, _event: Optional[tk.Event] = None) -> None:
        if self._close_now_cb is None:
            return
        action = LABEL_TO_ACTION.get(self._action_var.get(), "close")
        if action == "log_only":
            self._close_now_cb.configure(text="保存后仅记录当前弹窗（不关闭）", fg=AMBER)
        else:
            self._close_now_cb.configure(text="保存后立即按此动作处理当前弹窗", fg=TEAL)

    @staticmethod
    def _parse_int(value: str) -> Optional[int]:
        txt = value.strip()
        if not txt:
            return None
        return int(txt)

    def _on_save(self) -> None:
        proc = self._proc_var.get().strip()
        cls = self._class_var.get().strip()
        title_pat = self._title_var.get().strip()
        try:
            min_w = self._parse_int(self._min_w_var.get())
            max_w = self._parse_int(self._max_w_var.get())
            min_h = self._parse_int(self._min_h_var.get())
            max_h = self._parse_int(self._max_h_var.get())
        except ValueError:
            messagebox.showwarning("数值无效", "尺寸范围必须是整数。", parent=self)
            return

        action = LABEL_TO_ACTION.get(self._action_var.get(), "close")
        candidate = BlockRule(
            id=self._base_rule.id or uuid.uuid4().hex[:10],
            name=self._name_var.get().strip() or proc or cls or "自定义规则",
            enabled=self._base_rule.enabled,
            process_name=proc,
            class_name=cls,
            title_pattern=title_pat,
            min_width=min_w,
            max_width=max_w,
            min_height=min_h,
            max_height=max_h,
            corner_only=self._corner_var.get(),
            action=action,
            builtin=self._base_rule.builtin,
        )
        err = validate_rule(candidate)
        if err is not None:
            messagebox.showwarning("规则无效", err, parent=self)
            return

        self.result_rule = candidate.normalized()
        self.close_now = bool(self._close_now_var.get())
        self.destroy()


class PopupBlockerApp:
    """Modern dark-slate Tkinter GUI wrapping PopupBlockerEngine, Picker, and Tray."""

    def __init__(
        self,
        config_path: Path,
        script_path: Path,
        minimized: bool = False,
        dry_run: bool = False,
        enable_tray: bool = True,
        use_win_event_hook: bool = True,
    ) -> None:
        self.config_path = Path(config_path)
        self.script_path = Path(script_path)
        self.store = ConfigStore(self.config_path)
        self.config: AppConfig = self.store.load()
        self._dry_run = bool(dry_run)

        self.backend = Win32Backend()
        self._ui_queue: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self._closing = False
        self._picker: Optional[WindowPicker] = None
        self._picker_pending = False
        self._picker_job: Optional[str] = None
        self._record_map: dict[str, InterceptionRecord] = {}
        self._last_saved_total = int(self.config.total_blocked_all_time)
        self._last_saved_today = (
            self.config.today_date,
            int(self.config.today_blocked),
        )

        self.engine = PopupBlockerEngine(
            config=self.config,
            backend=self.backend,
            on_event=self._enqueue_engine_event,
            use_win_event_hook=use_win_event_hook,
            dry_run=self._dry_run,
        )

        cache_dir = self.config_path.parent / ".cache"
        self._active_icon_path = cache_dir / "tray_active.ico"
        self._paused_icon_path = cache_dir / "tray_paused.ico"
        try:
            generate_shield_icon(self._active_icon_path, active=True)
            generate_shield_icon(self._paused_icon_path, active=False)
        except Exception:
            pass

        self.tray: Optional[SystemTrayIcon] = None
        self._tray_active = False
        if enable_tray:
            self.tray = SystemTrayIcon(
                cache_dir=cache_dir,
                on_action=self._enqueue_tray_action,
                class_name=get_tray_class_name(self.config_path),
            )

        self.root = tk.Tk()
        self.root.title("弹窗广告拦截器")
        self.root.geometry("980x680")
        self.root.minsize(860, 580)
        self.root.configure(bg=BG_ROOT)
        self.root.protocol("WM_DELETE_WINDOW", self._on_window_close)
        self._apply_window_icon()

        self._configure_styles()
        self._build_ui()
        self._refresh_all_views()

        self.engine.start()
        if self.tray is not None:
            self._tray_active = bool(self.tray.start())
            if self._tray_active:
                self.tray.set_enabled(self.config.enabled)
            else:
                self.tray = None

        if minimized:
            if self._tray_active:
                self.root.withdraw()
            else:
                self.root.iconify()

        self._drain_job: Optional[str] = self.root.after(100, self._drain_ui_queue)
        self._stats_job: Optional[str] = self.root.after(1000, self._tick_stats)

    def _enqueue_engine_event(self, record: InterceptionRecord) -> None:
        try:
            self._ui_queue.put_nowait(("record", record))
        except queue.Full:
            pass

    def _enqueue_tray_action(self, action: str) -> None:
        try:
            self._ui_queue.put_nowait(("tray", action))
        except queue.Full:
            pass

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure("TNotebook", background=BG_ROOT, borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background=BG_SURFACE,
            foreground=TEXT_MUTED,
            padding=(16, 8),
            font=("Microsoft YaHei UI", 9, "bold"),
            borderwidth=0,
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", BG_ELEVATED), ("active", BG_ELEVATED)],
            foreground=[("selected", TEXT_PRIMARY), ("active", TEXT_PRIMARY)],
        )
        style.configure(
            "Dark.Treeview",
            background=BG_SURFACE,
            fieldbackground=BG_SURFACE,
            foreground=TEXT_PRIMARY,
            borderwidth=0,
            rowheight=28,
            font=("Microsoft YaHei UI", 9),
        )
        style.configure(
            "Dark.Treeview.Heading",
            background=BG_ELEVATED,
            foreground=TEXT_PRIMARY,
            borderwidth=0,
            font=("Microsoft YaHei UI", 9, "bold"),
            padding=(6, 6),
        )
        style.map(
            "Dark.Treeview",
            background=[("selected", ACCENT)],
            foreground=[("selected", "#ffffff")],
        )
        style.configure(
            "TCombobox",
            fieldbackground=BG_ELEVATED,
            background=BG_ELEVATED,
            foreground=TEXT_PRIMARY,
            arrowcolor=TEXT_PRIMARY,
            bordercolor=BORDER_COLOR,
        )

    def _build_ui(self) -> None:
        # Header bar
        header = tk.Frame(self.root, bg=BG_SURFACE, padx=20, pady=14)
        header.pack(fill=tk.X)

        left = tk.Frame(header, bg=BG_SURFACE)
        left.pack(side=tk.LEFT)
        tk.Label(
            left,
            text="🛡 弹窗广告拦截器",
            bg=BG_SURFACE,
            fg=TEXT_PRIMARY,
            font=("Microsoft YaHei UI", 14, "bold"),
        ).pack(side=tk.LEFT)
        self._status_pill = tk.Label(
            left,
            text="● 运行中",
            bg="#153533",
            fg=TEAL,
            font=("Microsoft YaHei UI", 9, "bold"),
            padx=10,
            pady=3,
        )
        self._status_pill.pack(side=tk.LEFT, padx=(12, 0))

        right = tk.Frame(header, bg=BG_SURFACE)
        right.pack(side=tk.RIGHT)
        tk.Label(
            right,
            text="模式:",
            bg=BG_SURFACE,
            fg=TEXT_MUTED,
            font=("Microsoft YaHei UI", 9),
        ).pack(side=tk.LEFT, padx=(0, 6))
        initial_mode_label = MODE_LABELS.get(self.config.heuristic.mode, "标准拦截")
        self._mode_var = tk.StringVar(value=initial_mode_label)
        self._mode_combo = ttk.Combobox(
            right,
            textvariable=self._mode_var,
            values=list(MODE_LABELS.values()),
            state="readonly",
            width=11,
        )
        self._mode_combo.pack(side=tk.LEFT, padx=(0, 10))
        self._mode_combo.bind("<<ComboboxSelected>>", self._on_mode_change)

        self._toggle_btn = tk.Button(
            right,
            text="暂停拦截",
            command=self._toggle_enabled,
            bg=BG_ELEVATED,
            fg=TEXT_PRIMARY,
            activebackground=BORDER_COLOR,
            activeforeground=TEXT_PRIMARY,
            relief=tk.FLAT,
            padx=14,
            pady=6,
            font=("Microsoft YaHei UI", 9, "bold"),
            cursor="hand2",
        )
        self._toggle_btn.pack(side=tk.LEFT, padx=(0, 8))

        tk.Button(
            right,
            text="🎯 抓取弹窗添加规则",
            command=self._start_picker,
            bg=ACCENT,
            fg="#ffffff",
            activebackground=ACCENT_HOVER,
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=14,
            pady=6,
            font=("Microsoft YaHei UI", 9, "bold"),
            cursor="hand2",
        ).pack(side=tk.LEFT)

        # Stats cards row
        stats_row = tk.Frame(self.root, bg=BG_ROOT, padx=18, pady=12)
        stats_row.pack(fill=tk.X)
        self._stat_vars: dict[str, tk.StringVar] = {}
        card_specs = [
            ("today_blocked", "今日拦截", TEAL),
            ("total_blocked", "累计拦截", ACCENT),
            ("active_rules", "启用规则", AMBER),
            ("whitelist_count", "白名单数", TEXT_PRIMARY),
        ]
        for idx, (key, label, color) in enumerate(card_specs):
            card = tk.Frame(
                stats_row,
                bg=BG_SURFACE,
                highlightbackground=BORDER_COLOR,
                highlightthickness=1,
                padx=16,
                pady=10,
            )
            card.grid(row=0, column=idx, sticky="ew", padx=(0 if idx == 0 else 8, 0))
            stats_row.columnconfigure(idx, weight=1)
            tk.Label(
                card,
                text=label,
                bg=BG_SURFACE,
                fg=TEXT_MUTED,
                font=("Microsoft YaHei UI", 9),
                anchor="w",
            ).pack(anchor="w")
            var = tk.StringVar(value="0")
            self._stat_vars[key] = var
            tk.Label(
                card,
                textvariable=var,
                bg=BG_SURFACE,
                fg=color,
                font=("Segoe UI", 20, "bold"),
                anchor="w",
            ).pack(anchor="w", pady=(2, 0))

        # Main notebook tabs
        self._notebook = ttk.Notebook(self.root)
        self._notebook.pack(fill=tk.BOTH, expand=True, padx=18, pady=(0, 14))

        self._tab_logs = tk.Frame(self._notebook, bg=BG_ROOT)
        self._tab_rules = tk.Frame(self._notebook, bg=BG_ROOT)
        self._tab_settings = tk.Frame(self._notebook, bg=BG_ROOT)
        self._notebook.add(self._tab_logs, text="  拦截日志  ")
        self._notebook.add(self._tab_rules, text="  规则管理  ")
        self._notebook.add(self._tab_settings, text="  白名单与设置  ")

        self._build_logs_tab()
        self._build_rules_tab()
        self._build_settings_tab()

    def _build_btn(
        self,
        parent: tk.Misc,
        text: str,
        command,
        bg: str = BG_ELEVATED,
        fg: str = TEXT_PRIMARY,
    ) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=BORDER_COLOR,
            activeforeground=TEXT_PRIMARY,
            relief=tk.FLAT,
            padx=12,
            pady=5,
            font=("Microsoft YaHei UI", 9),
            cursor="hand2",
        )

    def _build_logs_tab(self) -> None:
        toolbar = tk.Frame(self._tab_logs, bg=BG_ROOT, pady=10)
        toolbar.pack(fill=tk.X)
        self._build_btn(toolbar, "加入白名单", self._log_add_whitelist).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self._build_btn(toolbar, "存为永久规则", self._log_save_as_rule, bg=ACCENT, fg="#fff").pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self._build_btn(toolbar, "还原隐藏窗口", self._log_restore_hidden).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self._build_btn(toolbar, "清空日志", self._log_clear, fg=DANGER).pack(side=tk.RIGHT)

        tree_frame = tk.Frame(self._tab_logs, bg=BG_SURFACE)
        tree_frame.pack(fill=tk.BOTH, expand=True)
        cols = ("time", "process", "title", "reason", "action")
        self._log_tree = ttk.Treeview(
            tree_frame, columns=cols, show="headings", style="Dark.Treeview"
        )
        headings = [
            ("time", "时间", 76),
            ("process", "进程名", 145),
            ("title", "窗口标题", 220),
            ("reason", "拦截依据", 260),
            ("action", "动作", 95),
        ]
        for col, label, width in headings:
            self._log_tree.heading(col, text=label)
            self._log_tree.column(col, width=width, anchor="w")

        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self._log_tree.yview)
        self._log_tree.configure(yscrollcommand=vsb.set)
        self._log_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)

    def _build_rules_tab(self) -> None:
        toolbar = tk.Frame(self._tab_rules, bg=BG_ROOT, pady=10)
        toolbar.pack(fill=tk.X)
        self._build_btn(toolbar, "新增规则", self._rule_add, bg=ACCENT, fg="#fff").pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self._build_btn(toolbar, "编辑规则", self._rule_edit).pack(side=tk.LEFT, padx=(0, 6))
        self._build_btn(toolbar, "启用/禁用", self._rule_toggle).pack(side=tk.LEFT, padx=(0, 6))
        self._build_btn(toolbar, "删除规则", self._rule_delete, fg=DANGER).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self._build_btn(toolbar, "恢复默认规则", self._rule_restore_defaults).pack(side=tk.RIGHT)

        tree_frame = tk.Frame(self._tab_rules, bg=BG_SURFACE)
        tree_frame.pack(fill=tk.BOTH, expand=True)
        cols = ("enabled", "source", "name", "process", "pattern", "action")
        self._rule_tree = ttk.Treeview(
            tree_frame, columns=cols, show="headings", style="Dark.Treeview"
        )
        headings = [
            ("enabled", "状态", 62),
            ("source", "来源", 62),
            ("name", "规则名称", 165),
            ("process", "进程匹配", 150),
            ("pattern", "类名 / 标题 / 尺寸", 220),
            ("action", "动作", 88),
        ]
        for col, label, width in headings:
            self._rule_tree.heading(col, text=label)
            self._rule_tree.column(col, width=width, anchor="w")

        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self._rule_tree.yview)
        self._rule_tree.configure(yscrollcommand=vsb.set)
        self._rule_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)

    def _build_settings_tab(self) -> None:
        wrapper = tk.Frame(self._tab_settings, bg=BG_ROOT, pady=10)
        wrapper.pack(fill=tk.BOTH, expand=True)

        # Left panel: Whitelist
        left = tk.Frame(
            wrapper,
            bg=BG_SURFACE,
            highlightbackground=BORDER_COLOR,
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 10))
        tk.Label(
            left,
            text="进程白名单（不受内置规则与启发式影响）",
            bg=BG_SURFACE,
            fg=TEXT_PRIMARY,
            font=("Microsoft YaHei UI", 10, "bold"),
        ).pack(anchor="w")
        tk.Label(
            left,
            text="系统关键进程（explorer.exe、dwm.exe 等）始终受硬编码保护。",
            bg=BG_SURFACE,
            fg=TEXT_MUTED,
            font=("Microsoft YaHei UI", 8),
        ).pack(anchor="w", pady=(2, 8))

        add_row = tk.Frame(left, bg=BG_SURFACE)
        add_row.pack(fill=tk.X, pady=(0, 8))
        self._wl_entry_var = tk.StringVar()
        tk.Entry(
            add_row,
            textvariable=self._wl_entry_var,
            bg=BG_ROOT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=BORDER_COLOR,
            highlightcolor=ACCENT,
            font=("Consolas", 9),
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4, padx=(0, 6))
        self._build_btn(add_row, "添加", self._wl_add, bg=ACCENT, fg="#fff").pack(side=tk.LEFT)

        self._wl_listbox = tk.Listbox(
            left,
            bg=BG_ROOT,
            fg=TEXT_PRIMARY,
            selectbackground=ACCENT,
            selectforeground="#ffffff",
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=BORDER_COLOR,
            font=("Consolas", 9),
        )
        self._wl_listbox.pack(fill=tk.BOTH, expand=True, pady=(0, 8))
        self._build_btn(left, "移除选中进程", self._wl_remove, fg=DANGER).pack(anchor="e")

        # Right panel: Heuristic & App settings
        right = tk.Frame(
            wrapper,
            bg=BG_SURFACE,
            highlightbackground=BORDER_COLOR,
            highlightthickness=1,
            padx=16,
            pady=12,
        )
        right.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)
        tk.Label(
            right,
            text="启发式与程序设置",
            bg=BG_SURFACE,
            fg=TEXT_PRIMARY,
            font=("Microsoft YaHei UI", 10, "bold"),
        ).pack(anchor="w", pady=(0, 8))

        self._heur_enabled_var = tk.BooleanVar(value=self.config.heuristic.enabled)
        tk.Checkbutton(
            right,
            text="启用启发式智能识别（右下角 + 无边框/置顶 + 关键词）",
            variable=self._heur_enabled_var,
            bg=BG_SURFACE,
            fg=TEXT_PRIMARY,
            activebackground=BG_SURFACE,
            activeforeground=TEXT_PRIMARY,
            selectcolor=BG_ROOT,
            font=("Microsoft YaHei UI", 9),
        ).pack(anchor="w", pady=2)

        self._min_to_tray_var = tk.BooleanVar(value=self.config.minimize_to_tray)
        tk.Checkbutton(
            right,
            text="关闭主窗口时最小化到系统托盘后台保护",
            variable=self._min_to_tray_var,
            bg=BG_SURFACE,
            fg=TEXT_PRIMARY,
            activebackground=BG_SURFACE,
            activeforeground=TEXT_PRIMARY,
            selectcolor=BG_ROOT,
            font=("Microsoft YaHei UI", 9),
        ).pack(anchor="w", pady=2)

        self._autostart_var = tk.BooleanVar(value=is_autostart_enabled())
        tk.Checkbutton(
            right,
            text="开机自动启动（写入 HKCU\\...\\Run，静默到托盘）",
            variable=self._autostart_var,
            bg=BG_SURFACE,
            fg=TEXT_PRIMARY,
            activebackground=BG_SURFACE,
            activeforeground=TEXT_PRIMARY,
            selectcolor=BG_ROOT,
            font=("Microsoft YaHei UI", 9),
        ).pack(anchor="w", pady=2)

        # Heuristic bounds
        grid = tk.Frame(right, bg=BG_SURFACE, pady=10)
        grid.pack(fill=tk.X)
        self._corner_margin_var = tk.StringVar(value=str(self.config.heuristic.corner_margin_px))
        self._h_min_w_var = tk.StringVar(value=str(self.config.heuristic.min_width))
        self._h_max_w_var = tk.StringVar(value=str(self.config.heuristic.max_width))
        self._h_min_h_var = tk.StringVar(value=str(self.config.heuristic.min_height))
        self._h_max_h_var = tk.StringVar(value=str(self.config.heuristic.max_height))
        self._scan_ms_var = tk.StringVar(value=str(self.config.scan_interval_ms))

        param_rows = [
            ("右下角容差 (px)", self._corner_margin_var),
            ("最小/最大宽度 (px)", (self._h_min_w_var, self._h_max_w_var)),
            ("最小/最大高度 (px)", (self._h_min_h_var, self._h_max_h_var)),
            ("兜底扫描间隔 (ms)", self._scan_ms_var),
        ]
        for r, (label, var_spec) in enumerate(param_rows):
            tk.Label(
                grid, text=label, bg=BG_SURFACE, fg=TEXT_MUTED, font=("Microsoft YaHei UI", 9)
            ).grid(row=r, column=0, sticky="w", pady=4, padx=(0, 10))
            if isinstance(var_spec, tuple):
                box = tk.Frame(grid, bg=BG_SURFACE)
                box.grid(row=r, column=1, sticky="w", pady=4)
                for idx, v in enumerate(var_spec):
                    if idx == 1:
                        tk.Label(box, text="~", bg=BG_SURFACE, fg=TEXT_MUTED).pack(
                            side=tk.LEFT, padx=4
                        )
                    tk.Entry(
                        box,
                        textvariable=v,
                        width=7,
                        bg=BG_ROOT,
                        fg=TEXT_PRIMARY,
                        insertbackground=TEXT_PRIMARY,
                        relief=tk.FLAT,
                        highlightthickness=1,
                        highlightbackground=BORDER_COLOR,
                        font=("Consolas", 9),
                    ).pack(side=tk.LEFT, ipady=3)
            else:
                tk.Entry(
                    grid,
                    textvariable=var_spec,
                    width=10,
                    bg=BG_ROOT,
                    fg=TEXT_PRIMARY,
                    insertbackground=TEXT_PRIMARY,
                    relief=tk.FLAT,
                    highlightthickness=1,
                    highlightbackground=BORDER_COLOR,
                    font=("Consolas", 9),
                ).grid(row=r, column=1, sticky="w", pady=4, ipady=3)

        tk.Label(
            right,
            text="广告关键词（逗号分隔）",
            bg=BG_SURFACE,
            fg=TEXT_MUTED,
            font=("Microsoft YaHei UI", 9),
        ).pack(anchor="w", pady=(6, 4))
        self._kw_text = tk.Text(
            right,
            height=4,
            bg=BG_ROOT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=BORDER_COLOR,
            font=("Microsoft YaHei UI", 9),
        )
        self._kw_text.pack(fill=tk.X, pady=(0, 10))
        self._kw_text.insert("1.0", ", ".join(self.config.heuristic.keywords))

        self._build_btn(
            right, "保存设置", self._save_settings, bg=ACCENT, fg="#fff"
        ).pack(anchor="e")

    def _refresh_all_views(self) -> None:
        self._refresh_header()
        self._refresh_rules_tree()
        self._refresh_whitelist_box()
        self._refresh_stats()

    def _apply_window_icon(self) -> None:
        ico_path = (
            self._active_icon_path if self.config.enabled else self._paused_icon_path
        )
        if ico_path.exists():
            try:
                self.root.iconbitmap(str(ico_path))
            except Exception:
                pass

    def _refresh_header(self) -> None:
        if self.config.enabled:
            if self._dry_run:
                mode_label = MODE_LABELS.get(self.config.heuristic.mode, "标准拦截")
                self._status_pill.configure(
                    text=f"● 仅观察 (Dry-Run · {mode_label})", bg="#3a3014", fg=AMBER
                )
            elif self.config.heuristic.mode == "observe":
                self._status_pill.configure(text="● 仅观察记录", bg="#3a3014", fg=AMBER)
            else:
                self._status_pill.configure(text="● 运行中", bg="#153533", fg=TEAL)
            self._toggle_btn.configure(text="暂停拦截")
        else:
            self._status_pill.configure(text="● 已暂停", bg="#3a1c24", fg=DANGER)
            self._toggle_btn.configure(text="恢复拦截")
        self._apply_window_icon()
        if self.tray is not None and self._tray_active:
            self.tray.set_enabled(self.config.enabled)

    def _sync_counters_to_config(self) -> tuple[bool, dict[str, int]]:
        stats = self.engine.get_stats()
        today_date = self.engine.get_today_date()
        total = stats.get("total_blocked", 0)
        today_blocked = stats.get("today_blocked", 0)
        changed = False
        if total != self._last_saved_total:
            self.config.total_blocked_all_time = total
            self._last_saved_total = total
            changed = True
        if (today_date, today_blocked) != self._last_saved_today:
            self.config.today_date = today_date
            self.config.today_blocked = today_blocked
            self._last_saved_today = (today_date, today_blocked)
            changed = True
        return changed, stats

    def _refresh_stats(self) -> None:
        changed, stats = self._sync_counters_to_config()
        for key, var in self._stat_vars.items():
            var.set(str(stats.get(key, 0)))
        if changed and not self._dry_run:
            try:
                self.store.save(self.config)
            except OSError:
                pass

    def _refresh_rules_tree(self) -> None:
        prev_sel = self._rule_tree.selection()
        self._rule_tree.delete(*self._rule_tree.get_children())
        seen_ids: set[str] = set()
        for rule in self.config.rules:
            if rule.id in seen_ids:
                continue
            seen_ids.add(rule.id)
            details: list[str] = []
            if rule.class_name:
                details.append(f"类名:{rule.class_name}")
            if rule.title_pattern:
                details.append(f"标题:{rule.title_pattern}")
            if any(
                v is not None
                for v in (rule.min_width, rule.max_width, rule.min_height, rule.max_height)
            ):
                min_w_txt = "*" if rule.min_width is None else str(rule.min_width)
                max_w_txt = "*" if rule.max_width is None else str(rule.max_width)
                min_h_txt = "*" if rule.min_height is None else str(rule.min_height)
                max_h_txt = "*" if rule.max_height is None else str(rule.max_height)
                details.append(f"{min_w_txt}~{max_w_txt}×{min_h_txt}~{max_h_txt}")
            if rule.corner_only:
                details.append("右下角")
            self._rule_tree.insert(
                "",
                tk.END,
                iid=rule.id,
                values=(
                    "启用" if rule.enabled else "禁用",
                    "内置" if rule.builtin else "用户",
                    rule.name,
                    rule.process_name or "*",
                    " | ".join(details) if details else "(不限)",
                    ACTION_LABELS.get(rule.action, rule.action),
                ),
            )
        restore_ids = [iid for iid in prev_sel if iid in seen_ids]
        if restore_ids:
            self._rule_tree.selection_set(restore_ids)

    def _refresh_whitelist_box(self) -> None:
        self._wl_listbox.delete(0, tk.END)
        for proc in self.config.whitelist:
            self._wl_listbox.insert(tk.END, proc)

    def _persist_and_apply(self) -> None:
        self._sync_counters_to_config()
        if not self._dry_run:
            self.store.save(self.config)
        self.engine.update_config(self.config)
        self._refresh_header()
        self._refresh_stats()

    def _toggle_enabled(self) -> None:
        self.config.enabled = not self.config.enabled
        self.engine.set_enabled(self.config.enabled)
        self._persist_and_apply()

    def _on_mode_change(self, _event: tk.Event) -> None:
        mode = LABEL_TO_MODE.get(self._mode_var.get(), "standard")
        self.config.heuristic.mode = mode
        self._persist_and_apply()

    def _start_picker(self) -> None:
        if self._picker is not None or self._picker_pending:
            return
        self._picker_pending = True
        was_visible = self.root.state() != "withdrawn"
        if was_visible:
            self.root.withdraw()

        def _on_picked(info: WindowInfo) -> None:
            self._picker = None
            self._show_main_window()
            self._open_capture_dialog(info)

        def _on_cancel() -> None:
            self._picker = None
            if was_visible:
                self._show_main_window()

        def _launch_picker() -> None:
            self._picker_job = None
            self._picker_pending = False
            if self._closing:
                return
            try:
                self._picker = WindowPicker(
                    self.root, self.backend, _on_picked, _on_cancel
                )
            except Exception as exc:
                self._picker = None
                if was_visible:
                    self._show_main_window()
                messagebox.showerror(
                    "启动抓窗失败", f"无法打开准星抓取覆盖层：{exc}", parent=self.root
                )

        self._picker_job = self.root.after(120, _launch_picker)

    def _open_capture_dialog(self, info: WindowInfo) -> None:
        proc_lower = (info.process_name or "").strip().lower()
        if info.pid == os.getpid() or proc_lower in SYSTEM_PROTECTED_PROCESSES:
            messagebox.showwarning(
                "系统保护进程",
                f"「{info.process_name or '当前窗口'}」属于系统关键保护进程或本程序自身，不能添加拦截规则或直接关闭。",
                parent=self.root,
            )
            return

        initial = BlockRule(
            name=f"拦截 {info.process_name or info.title or '弹窗'}",
            enabled=True,
            process_name=info.process_name,
            class_name=info.class_name,
            title_pattern="",
            action="close",
            builtin=False,
        )
        dlg = RuleEditorDialog(
            self.root,
            title="确认添加拦截规则",
            initial=initial,
            show_close_now=True,
            target_info=info,
        )
        self.root.wait_window(dlg)
        if dlg.result_rule is None:
            return
        self.config.rules.insert(0, dlg.result_rule)
        if dlg.close_now:
            self.engine.act_on_window(info, dlg.result_rule)
        self._persist_and_apply()
        self._refresh_rules_tree()

    def _get_selected_record(self) -> Optional[InterceptionRecord]:
        sel = self._log_tree.selection()
        if not sel:
            return None
        return self._record_map.get(sel[0])

    def _log_add_whitelist(self) -> None:
        rec = self._get_selected_record()
        if rec is None:
            return
        proc = rec.process_name.strip().lower()
        if not proc or proc == "<unknown>":
            return
        if proc not in self.config.whitelist:
            self.config.whitelist.append(proc)
            self._persist_and_apply()
            self._refresh_whitelist_box()
        messagebox.showinfo("白名单已更新", f"已将 {proc} 加入白名单。", parent=self.root)

    def _log_save_as_rule(self) -> None:
        rec = self._get_selected_record()
        if rec is None:
            return
        initial = BlockRule(
            name=f"拦截 {rec.process_name}",
            enabled=True,
            process_name="" if rec.process_name == "<unknown>" else rec.process_name,
            class_name=rec.class_name,
            title_pattern="",
            action="close",
            builtin=False,
        )
        dlg = RuleEditorDialog(self.root, title="从日志创建规则", initial=initial)
        self.root.wait_window(dlg)
        if dlg.result_rule is not None:
            self.config.rules.insert(0, dlg.result_rule)
            self._persist_and_apply()
            self._refresh_rules_tree()

    def _log_restore_hidden(self) -> None:
        rec = self._get_selected_record()
        if rec is None:
            return
        if rec.action != "hide":
            messagebox.showinfo("提示", "仅「隐藏窗口」动作的记录需要还原。", parent=self.root)
            return
        ok = self.engine.restore_window(rec.hwnd)
        if ok:
            messagebox.showinfo("已还原", f"已尝试恢复显示窗口：{rec.title}", parent=self.root)
        else:
            messagebox.showwarning("无法还原", "该窗口可能已关闭。", parent=self.root)

    def _log_clear(self) -> None:
        self.engine.clear_records()
        self._record_map.clear()
        self._log_tree.delete(*self._log_tree.get_children())

    def _find_selected_rule(self) -> Optional[BlockRule]:
        sel = self._rule_tree.selection()
        if not sel:
            return None
        rid = sel[0]
        for rule in self.config.rules:
            if rule.id == rid:
                return rule
        return None

    def _rule_add(self) -> None:
        dlg = RuleEditorDialog(self.root, title="新增拦截规则")
        self.root.wait_window(dlg)
        if dlg.result_rule is not None:
            self.config.rules.insert(0, dlg.result_rule)
            self._persist_and_apply()
            self._refresh_rules_tree()

    def _rule_edit(self) -> None:
        rule = self._find_selected_rule()
        if rule is None:
            return
        dlg = RuleEditorDialog(self.root, title="编辑拦截规则", initial=rule)
        self.root.wait_window(dlg)
        if dlg.result_rule is not None:
            for idx, existing in enumerate(self.config.rules):
                if existing.id == rule.id:
                    self.config.rules[idx] = dlg.result_rule
                    break
            self._persist_and_apply()
            self._refresh_rules_tree()

    def _rule_toggle(self) -> None:
        rule = self._find_selected_rule()
        if rule is None:
            return
        rule.enabled = not rule.enabled
        self._persist_and_apply()
        self._refresh_rules_tree()

    def _rule_delete(self) -> None:
        rule = self._find_selected_rule()
        if rule is None:
            return
        if not messagebox.askyesno("确认删除", f"确定删除规则「{rule.name}」吗？", parent=self.root):
            return
        self.config.rules = [r for r in self.config.rules if r.id != rule.id]
        self._persist_and_apply()
        self._refresh_rules_tree()

    def _rule_restore_defaults(self) -> None:
        if not messagebox.askyesno(
            "恢复默认规则",
            "将重置所有内置规则为默认状态（保留你的自定义规则），是否继续？",
            parent=self.root,
        ):
            return
        user_rules = [r for r in self.config.rules if not r.builtin]
        self.config.rules = user_rules + build_default_builtin_rules()
        self._persist_and_apply()
        self._refresh_rules_tree()

    def _wl_add(self) -> None:
        raw = self._wl_entry_var.get().strip().strip('"')
        if "\\" in raw or "/" in raw:
            raw = ntpath.basename(raw.replace("/", "\\"))
        proc = raw.strip().lower()
        if not proc:
            return
        if proc not in self.config.whitelist:
            self.config.whitelist.append(proc)
            self._persist_and_apply()
            self._refresh_whitelist_box()
        self._wl_entry_var.set("")

    def _wl_remove(self) -> None:
        sel = self._wl_listbox.curselection()
        if not sel:
            return
        proc = self._wl_listbox.get(sel[0])
        self.config.whitelist = [p for p in self.config.whitelist if p != proc]
        self._persist_and_apply()
        self._refresh_whitelist_box()

    def _save_settings(self) -> None:
        try:
            corner = max(0, int(self._corner_margin_var.get().strip()))
            min_w = max(20, int(self._h_min_w_var.get().strip()))
            max_w = max(min_w, int(self._h_max_w_var.get().strip()))
            min_h = max(20, int(self._h_min_h_var.get().strip()))
            max_h = max(min_h, int(self._h_max_h_var.get().strip()))
            scan_ms = max(100, min(5000, int(self._scan_ms_var.get().strip())))
        except ValueError:
            messagebox.showwarning("参数无效", "请检查尺寸与扫描间隔是否为有效整数。", parent=self.root)
            return

        # Reflect clamped values back into the UI entries.
        self._corner_margin_var.set(str(corner))
        self._h_min_w_var.set(str(min_w))
        self._h_max_w_var.set(str(max_w))
        self._h_min_h_var.set(str(min_h))
        self._h_max_h_var.set(str(max_h))
        self._scan_ms_var.set(str(scan_ms))

        raw_kws = self._kw_text.get("1.0", tk.END).replace("，", ",")
        keywords = [k.strip() for k in raw_kws.split(",") if k.strip()]

        self.config.heuristic.enabled = bool(self._heur_enabled_var.get())
        self.config.heuristic.corner_margin_px = corner
        self.config.heuristic.min_width = min_w
        self.config.heuristic.max_width = max_w
        self.config.heuristic.min_height = min_h
        self.config.heuristic.max_height = max_h
        self.config.heuristic.keywords = keywords
        self.config.scan_interval_ms = scan_ms
        self.config.minimize_to_tray = bool(self._min_to_tray_var.get())

        desired_autostart = bool(self._autostart_var.get())
        try:
            current_autostart = is_autostart_enabled()
            if desired_autostart != current_autostart:
                set_autostart(
                    desired_autostart,
                    str(self.script_path),
                    config_path=self.config_path,
                )
        except Exception as exc:
            messagebox.showwarning("开机自启设置失败", f"无法修改注册表：{exc}", parent=self.root)

        self._persist_and_apply()
        messagebox.showinfo("已保存", "设置已生效并保存。", parent=self.root)

    def _drain_ui_queue(self) -> None:
        if self._closing:
            return
        try:
            while True:
                try:
                    kind, payload = self._ui_queue.get_nowait()
                except queue.Empty:
                    break
                if kind == "record" and isinstance(payload, InterceptionRecord):
                    self._append_log_record(payload)
                elif kind == "tray" and isinstance(payload, str):
                    self._handle_tray_action(payload)
        except Exception:
            pass
        finally:
            if not self._closing:
                self._drain_job = self.root.after(100, self._drain_ui_queue)

    def _append_log_record(self, rec: InterceptionRecord) -> None:
        iid = uuid.uuid4().hex[:12]
        self._record_map[iid] = rec
        action_text = ACTION_LABELS.get(rec.action, rec.action)
        self._log_tree.insert(
            "",
            0,
            iid=iid,
            values=(rec.timestamp, rec.process_name, rec.title, rec.reason, action_text),
        )
        children = self._log_tree.get_children()
        if len(children) > 500:
            for old_iid in children[500:]:
                self._log_tree.delete(old_iid)
                self._record_map.pop(old_iid, None)

    def _handle_tray_action(self, action: str) -> None:
        if action == "show":
            self._show_main_window()
        elif action == "toggle":
            self._toggle_enabled()
        elif action == "pick":
            self._start_picker()
        elif action == "exit":
            self.shutdown()

    def _show_main_window(self) -> None:
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        self.root.focus_force()

    def _tick_stats(self) -> None:
        if self._closing:
            return
        try:
            self._refresh_stats()
        except Exception:
            pass
        finally:
            if not self._closing:
                self._stats_job = self.root.after(1000, self._tick_stats)

    def _on_window_close(self) -> None:
        if self.config.minimize_to_tray and self._tray_active:
            self.root.withdraw()
        else:
            self.shutdown()

    def shutdown(self) -> None:
        if self._closing:
            return
        self._closing = True
        for job in (
            getattr(self, "_drain_job", None),
            getattr(self, "_stats_job", None),
            getattr(self, "_picker_job", None),
        ):
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass
        self._picker_pending = False
        self._picker_job = None
        if self._picker is not None:
            self._picker.close()
            self._picker = None
        self.engine.stop()
        if not self._dry_run:
            try:
                self._sync_counters_to_config()
                self.store.save(self.config)
            except Exception:
                pass
        if self.tray is not None:
            self.tray.stop()
            self.tray = None
        self._tray_active = False
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> None:
        self.root.mainloop()
