# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
from __future__ import annotations

import copy
import fnmatch
import json
import os
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from win_api import WindowInfo

VALID_ACTIONS = ("close", "hide", "kill", "log_only")
VALID_MODES = ("standard", "strict", "observe")

SYSTEM_PROTECTED_PROCESSES: frozenset[str] = frozenset(
    {
        "explorer.exe",
        "dwm.exe",
        "csrss.exe",
        "winlogon.exe",
        "lsass.exe",
        "svchost.exe",
        "shellexperiencehost.exe",
        "startmenuexperiencehost.exe",
        "searchhost.exe",
        "searchapp.exe",
        "textinputhost.exe",
        "applicationframehost.exe",
        "taskmgr.exe",
        "systemsettings.exe",
        "lockapp.exe",
        "sihost.exe",
        "ctfmon.exe",
        "conhost.exe",
        "windowsterminal.exe",
        "smartscreen.exe",
        "securityhealthsystray.exe",
        "msiexec.exe",
    }
)

DEFAULT_USER_WHITELIST: list[str] = [
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "code.exe",
    "devenv.exe",
    "weixin.exe",
    "wechat.exe",
    "wxwork.exe",
    "qq.exe",
    "tim.exe",
    "dingtalk.exe",
    "feishu.exe",
    "lark.exe",
    "teams.exe",
    "ms-teams.exe",
    "zoom.exe",
    "line.exe",
    "slack.exe",
    "discord.exe",
    "telegram.exe",
    "onedrive.exe",
    "dropbox.exe",
    "steam.exe",
    "steamwebhelper.exe",
    "outlook.exe",
    "olk.exe",
    "winword.exe",
    "excel.exe",
    "powerpnt.exe",
    "obs64.exe",
    "snipaste.exe",
    "everything.exe",
    "notepad.exe",
    "notepad++.exe",
    "powershell.exe",
    "cmd.exe",
]

DEFAULT_KEYWORDS: list[str] = [
    "广告",
    "热点",
    "资讯",
    "迷你页",
    "今日推荐",
    "精彩推荐",
    "弹窗",
    "每日推送",
    "新闻",
    "热搜",
    "推广",
    "mini",
    "news",
    "pop",
    "promo",
    "adpop",
    "tips",
    "notify",
]

_BUILTIN_AD_PROCESSES: list[tuple[str, str]] = [
    ("wpsnotify.exe", "WPS 热点通知弹窗"),
    ("sogounews.exe", "搜狗资讯弹窗"),
    ("sgnews.exe", "搜狗新闻弹窗"),
    ("2345minipage.exe", "2345 迷你页弹窗"),
    ("2345pctip.exe", "2345 系统提示弹窗"),
    ("2345news.exe", "2345 新闻弹窗"),
    ("360news.exe", "360 新闻弹窗"),
    ("360tnews.exe", "360 热点弹窗"),
    ("ldnews.exe", "鲁大师/雷电新闻弹窗"),
    ("ludashinews.exe", "鲁大师资讯弹窗"),
    ("mininews.exe", "迷你新闻弹窗"),
    ("minipage.exe", "迷你首页弹窗"),
    ("txnews.exe", "腾讯新闻弹窗"),
    ("qqnews.exe", "QQ 资讯弹窗"),
    ("kugouad.exe", "酷狗广告弹窗"),
    ("youdaomini.exe", "有道迷你弹窗"),
    ("dictmini.exe", "词典迷你弹窗"),
    ("newspop.exe", "通用新闻弹窗"),
    ("adpop.exe", "通用广告弹窗"),
    ("ffnew.exe", "Flash 热点弹窗"),
    ("flashhelperservice.exe", "Flash 助手广告弹窗"),
]

_CAMEL_BOUNDARY_RE = re.compile(r"([a-z0-9])([A-Z])")
_NON_ALNUM_SPLIT_RE = re.compile(r"[^a-zA-Z0-9]+")

_CONCAT_SAFE_SUFFIXES = frozenset({"news", "adpop", "notify", "tips", "promo", "popup"})
_CONCAT_GUARDED_SUFFIXES: dict[str, tuple[str, ...]] = {
    "pop": ("lollipop", "hiphop", "synthpop", "kpop", "jpop"),
    "mini": ("gemini", "domini", "homini", "termini", "lumini"),
}


def _safe_int(
    value: object,
    default: int,
    min_val: Optional[int] = None,
    max_val: Optional[int] = None,
) -> int:
    if value is None or isinstance(value, bool):
        result = default
    else:
        try:
            result = int(value)
        except (TypeError, ValueError):
            result = default
    if min_val is not None and result < min_val:
        result = min_val
    if max_val is not None and result > max_val:
        result = max_val
    return result


def _opt_int(value: object) -> Optional[int]:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        val = int(value)
    except (TypeError, ValueError):
        return None
    return max(0, val)


def _split_process_tokens(process_name: str) -> tuple[str, set[str]]:
    stem = (process_name or "").strip()
    if stem.lower().endswith(".exe"):
        stem = stem[:-4]
    spaced = _CAMEL_BOUNDARY_RE.sub(r"\1 \2", stem)
    tokens = {tok.lower() for tok in _NON_ALNUM_SPLIT_RE.split(spaced) if tok}
    return (stem.lower(), tokens)


def _is_bare_wildcard(pattern: str) -> bool:
    stripped = pattern.strip()
    return bool(stripped) and all(ch in "*?" for ch in stripped)


@dataclass
class BlockRule:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    name: str = ""
    enabled: bool = True
    process_name: str = ""
    class_name: str = ""
    title_pattern: str = ""
    min_width: Optional[int] = None
    max_width: Optional[int] = None
    min_height: Optional[int] = None
    max_height: Optional[int] = None
    corner_only: bool = False
    action: str = "close"
    builtin: bool = False

    def normalized(self) -> "BlockRule":
        action = self.action if self.action in VALID_ACTIONS else "close"
        min_w = max(0, self.min_width) if self.min_width is not None else None
        max_w = max(0, self.max_width) if self.max_width is not None else None
        min_h = max(0, self.min_height) if self.min_height is not None else None
        max_h = max(0, self.max_height) if self.max_height is not None else None
        if min_w is not None and max_w is not None and min_w > max_w:
            min_w, max_w = max_w, min_w
        if min_h is not None and max_h is not None and min_h > max_h:
            min_h, max_h = max_h, min_h
        return BlockRule(
            id=self.id or uuid.uuid4().hex[:10],
            name=self.name.strip() or self.process_name.strip() or "自定义规则",
            enabled=bool(self.enabled),
            process_name=self.process_name.strip(),
            class_name=self.class_name.strip(),
            title_pattern=self.title_pattern.strip(),
            min_width=min_w,
            max_width=max_w,
            min_height=min_h,
            max_height=max_h,
            corner_only=bool(self.corner_only),
            action=action,
            builtin=bool(self.builtin),
        )


def validate_rule(rule: BlockRule) -> Optional[str]:
    """Validate user-supplied rule fields; returns an error message or None if valid."""
    proc = rule.process_name.strip()
    cls = rule.class_name.strip()
    title_pat = rule.title_pattern.strip()

    if not (proc or cls or title_pat):
        return "请至少填写「进程名」「窗口类名」或「标题正则」中的一项。"

    proc_lower = proc.lower()
    if proc_lower in SYSTEM_PROTECTED_PROCESSES:
        return f"「{proc}」属于系统关键保护进程，不能添加拦截规则。"

    if (
        (not proc or _is_bare_wildcard(proc))
        and (not cls or _is_bare_wildcard(cls))
        and not title_pat
    ):
        return "不能创建仅包含裸通配符（*）的无限制规则，请补充更具体的进程名、类名或标题条件。"

    if title_pat:
        try:
            re.compile(title_pat, re.IGNORECASE)
        except re.error as exc:
            return f"标题正则表达式无效：{exc}"

    for label, val in (
        ("最小宽度", rule.min_width),
        ("最大宽度", rule.max_width),
        ("最小高度", rule.min_height),
        ("最大高度", rule.max_height),
    ):
        if val is not None and val < 0:
            return f"{label}不能为负数。"

    if (
        rule.min_width is not None
        and rule.max_width is not None
        and rule.min_width > rule.max_width
    ):
        return "最小宽度不能大于最大宽度。"

    if (
        rule.min_height is not None
        and rule.max_height is not None
        and rule.min_height > rule.max_height
    ):
        return "最小高度不能大于最大高度。"

    return None


def build_default_builtin_rules() -> list[BlockRule]:
    rules: list[BlockRule] = []
    for proc, label in _BUILTIN_AD_PROCESSES:
        slug = proc.replace(".", "_")
        rules.append(
            BlockRule(
                id=f"builtin_{slug}",
                name=label,
                enabled=True,
                process_name=proc,
                action="close",
                builtin=True,
            )
        )
    return rules


@dataclass
class HeuristicConfig:
    enabled: bool = True
    mode: str = "standard"  # "standard" | "strict" | "observe"
    corner_margin_px: int = 80
    min_width: int = 180
    max_width: int = 620
    min_height: int = 120
    max_height: int = 520
    threshold_standard: int = 75
    threshold_strict: int = 55
    keywords: list[str] = field(default_factory=lambda: list(DEFAULT_KEYWORDS))


@dataclass
class AppConfig:
    enabled: bool = True
    scan_interval_ms: int = 350
    minimize_to_tray: bool = True
    whitelist: list[str] = field(default_factory=lambda: list(DEFAULT_USER_WHITELIST))
    rules: list[BlockRule] = field(default_factory=build_default_builtin_rules)
    heuristic: HeuristicConfig = field(default_factory=HeuristicConfig)
    total_blocked_all_time: int = 0
    today_date: str = ""
    today_blocked: int = 0

    def clone(self) -> "AppConfig":
        return copy.deepcopy(self)

    def to_dict(self) -> dict:
        return {
            "enabled": bool(self.enabled),
            "scan_interval_ms": int(self.scan_interval_ms),
            "minimize_to_tray": bool(self.minimize_to_tray),
            "whitelist": list(self.whitelist),
            "rules": [asdict(r.normalized()) for r in self.rules],
            "heuristic": asdict(self.heuristic),
            "total_blocked_all_time": int(self.total_blocked_all_time),
            "today_date": str(self.today_date),
            "today_blocked": int(self.today_blocked),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "AppConfig":
        cfg = cls()
        if not isinstance(data, dict):
            return cfg
        if "enabled" in data:
            cfg.enabled = bool(data["enabled"])
        if "scan_interval_ms" in data:
            cfg.scan_interval_ms = _safe_int(
                data["scan_interval_ms"], cfg.scan_interval_ms, min_val=100, max_val=5000
            )
        if "minimize_to_tray" in data:
            cfg.minimize_to_tray = bool(data["minimize_to_tray"])
        if "total_blocked_all_time" in data:
            cfg.total_blocked_all_time = _safe_int(
                data["total_blocked_all_time"], 0, min_val=0
            )
        if "today_date" in data and isinstance(data["today_date"], str):
            cfg.today_date = data["today_date"].strip()
        if "today_blocked" in data:
            cfg.today_blocked = _safe_int(data["today_blocked"], 0, min_val=0)

        if isinstance(data.get("whitelist"), list):
            seen: set[str] = set()
            wl: list[str] = []
            for item in data["whitelist"]:
                if isinstance(item, str):
                    norm = item.strip().lower()
                    if norm and norm not in seen:
                        seen.add(norm)
                        wl.append(norm)
            cfg.whitelist = wl

        if isinstance(data.get("rules"), list):
            parsed_rules: list[BlockRule] = []
            seen_ids: set[str] = set()
            for item in data["rules"]:
                if not isinstance(item, dict):
                    continue
                try:
                    raw_id = str(item.get("id") or "").strip() or uuid.uuid4().hex[:10]
                    while raw_id in seen_ids:
                        raw_id = uuid.uuid4().hex[:10]
                    seen_ids.add(raw_id)
                    rule = BlockRule(
                        id=raw_id,
                        name=str(item.get("name") or ""),
                        enabled=bool(item.get("enabled", True)),
                        process_name=str(item.get("process_name") or ""),
                        class_name=str(item.get("class_name") or ""),
                        title_pattern=str(item.get("title_pattern") or ""),
                        min_width=_opt_int(item.get("min_width")),
                        max_width=_opt_int(item.get("max_width")),
                        min_height=_opt_int(item.get("min_height")),
                        max_height=_opt_int(item.get("max_height")),
                        corner_only=bool(item.get("corner_only", False)),
                        action=str(item.get("action") or "close"),
                        builtin=bool(item.get("builtin", False)),
                    ).normalized()
                    parsed_rules.append(rule)
                except Exception:
                    continue
            cfg.rules = parsed_rules

        if isinstance(data.get("heuristic"), dict):
            hd = data["heuristic"]
            mode = str(hd.get("mode", "standard"))
            if mode not in VALID_MODES:
                mode = "standard"
            keywords = (
                [k.strip() for k in hd["keywords"] if isinstance(k, str) and k.strip()]
                if isinstance(hd.get("keywords"), list)
                else list(DEFAULT_KEYWORDS)
            )
            min_w = _safe_int(hd.get("min_width", 180), 180, min_val=20)
            max_w = _safe_int(hd.get("max_width", 620), 620, min_val=100)
            if max_w < min_w:
                max_w = min_w
            min_h = _safe_int(hd.get("min_height", 120), 120, min_val=20)
            max_h = _safe_int(hd.get("max_height", 520), 520, min_val=100)
            if max_h < min_h:
                max_h = min_h

            cfg.heuristic = HeuristicConfig(
                enabled=bool(hd.get("enabled", True)),
                mode=mode,
                corner_margin_px=_safe_int(hd.get("corner_margin_px", 80), 80, min_val=0),
                min_width=min_w,
                max_width=max_w,
                min_height=min_h,
                max_height=max_h,
                threshold_standard=_safe_int(
                    hd.get("threshold_standard", 75), 75, min_val=1
                ),
                threshold_strict=_safe_int(hd.get("threshold_strict", 55), 55, min_val=1),
                keywords=keywords,
            )
        return cfg


class ConfigStore:
    """Atomic JSON config reader/writer with corruption backup and transient retry."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def _backup_corrupt_file(self) -> Optional[Path]:
        if not self.path.exists():
            return None
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        candidate = self.path.with_name(f"{self.path.stem}.corrupt.{ts}{self.path.suffix}")
        idx = 1
        while candidate.exists():
            candidate = self.path.with_name(
                f"{self.path.stem}.corrupt.{ts}_{idx}{self.path.suffix}"
            )
            idx += 1
        try:
            self.path.replace(candidate)
            return candidate
        except OSError:
            return None

    def load(self) -> AppConfig:
        if not self.path.exists():
            return AppConfig()
        try:
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except Exception:
            self._backup_corrupt_file()
            return AppConfig()
        if not isinstance(data, dict):
            self._backup_corrupt_file()
            return AppConfig()
        return AppConfig.from_dict(data)

    def save(self, config: AppConfig) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        payload = json.dumps(config.to_dict(), ensure_ascii=False, indent=2)
        last_err: Optional[OSError] = None
        try:
            with tmp_path.open("w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                try:
                    os.fsync(fh.fileno())
                except OSError:
                    pass
            for attempt in range(3):
                try:
                    os.replace(tmp_path, self.path)
                    return
                except PermissionError as exc:
                    # Windows: target may be briefly locked by AV/indexer.
                    last_err = exc
                    time.sleep(0.03 * (attempt + 1))
                except OSError as exc:
                    last_err = exc
                    break
        except OSError as exc:
            last_err = exc
        finally:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
        if last_err is not None:
            raise last_err


@dataclass
class MatchResult:
    rule_id: str
    rule_name: str
    reason: str
    action: str
    score: int = 0
    is_heuristic: bool = False


def is_in_bottom_right_corner(win: WindowInfo, margin_px: int) -> bool:
    _, _, right, bottom = win.rect
    wl, wt, work_r, work_b = win.monitor_work_area
    work_w = max(1, work_r - wl)
    work_h = max(1, work_b - wt)
    if win.width > work_w * 0.65 or win.height > work_h * 0.65:
        return False
    return abs(right - work_r) <= margin_px and abs(bottom - work_b) <= margin_px


def is_fullscreen_or_maximized(win: WindowInfo) -> bool:
    wl, wt, wr, wb = win.monitor_work_area
    work_w = max(1, wr - wl)
    work_h = max(1, wb - wt)
    return win.width >= work_w * 0.92 and win.height >= work_h * 0.92


@dataclass(frozen=True)
class _CompiledRule:
    rule: BlockRule
    proc_pattern: str
    class_pattern: str
    title_regex: Optional[re.Pattern[str]]
    title_fallback_lower: str


@dataclass(frozen=True)
class _CompiledKeyword:
    raw: str
    lower: str
    is_ascii: bool
    title_regex: Optional[re.Pattern[str]]


class RuleEvaluator:
    """Evaluates a WindowInfo against safety boundaries, rules, and heuristics."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._whitelist = frozenset(p.strip().lower() for p in config.whitelist if p.strip())
        self._compiled_rules: list[_CompiledRule] = []
        for rule in config.rules:
            if not rule.enabled:
                continue
            title_pat = rule.title_pattern.strip()
            title_regex: Optional[re.Pattern[str]] = None
            title_fallback = ""
            if title_pat:
                try:
                    title_regex = re.compile(title_pat, re.IGNORECASE)
                except re.error:
                    title_fallback = title_pat.lower()
            self._compiled_rules.append(
                _CompiledRule(
                    rule=rule,
                    proc_pattern=rule.process_name.strip().lower(),
                    class_pattern=rule.class_name.strip().lower(),
                    title_regex=title_regex,
                    title_fallback_lower=title_fallback,
                )
            )

        self._compiled_keywords: list[_CompiledKeyword] = []
        for kw in config.heuristic.keywords:
            kw_clean = kw.strip()
            if not kw_clean:
                continue
            kw_lower = kw_clean.lower()
            is_ascii = kw_lower.isascii()
            title_re = (
                re.compile(rf"(?<![a-z0-9]){re.escape(kw_lower)}(?![a-z0-9])", re.IGNORECASE)
                if is_ascii
                else None
            )
            self._compiled_keywords.append(
                _CompiledKeyword(
                    raw=kw_clean,
                    lower=kw_lower,
                    is_ascii=is_ascii,
                    title_regex=title_re,
                )
            )

    def is_system_protected(self, process_name: str) -> bool:
        return (process_name or "").strip().lower() in SYSTEM_PROTECTED_PROCESSES

    def is_whitelisted(self, process_name: str) -> bool:
        return (process_name or "").strip().lower() in self._whitelist

    def evaluate(self, win: WindowInfo, own_pid: int) -> Optional[MatchResult]:
        if win.pid == own_pid:
            return None

        proc_lower = (win.process_name or "").strip().lower()
        if proc_lower in SYSTEM_PROTECTED_PROCESSES:
            return None

        in_whitelist = proc_lower in self._whitelist
        mode = self.config.heuristic.mode if self.config.heuristic.mode in VALID_MODES else "standard"

        # 1. Explicit rule evaluation
        for compiled in self._compiled_rules:
            rule = compiled.rule
            if in_whitelist:
                # Whitelisted processes skip built-in rules and only match explicit user rules
                # that narrow by window class or title pattern.
                if rule.builtin:
                    continue
                if not compiled.class_pattern and not (
                    compiled.title_regex is not None or compiled.title_fallback_lower
                ):
                    continue
            if self._rule_matches(compiled, win):
                action = rule.action if rule.action in VALID_ACTIONS else "close"
                if in_whitelist and action == "kill":
                    action = "close"
                if mode == "observe":
                    action = "log_only"
                return MatchResult(
                    rule_id=rule.id,
                    rule_name=rule.name or rule.process_name or "匹配规则",
                    reason=self._describe_rule_match(rule),
                    action=action,
                    score=100,
                    is_heuristic=False,
                )

        # 2. Whitelisted processes never hit heuristic detection
        if in_whitelist:
            return None

        # 3. Heuristic scoring
        return self._evaluate_heuristic(win, mode)

    def _rule_matches(self, compiled: _CompiledRule, win: WindowInfo) -> bool:
        rule = compiled.rule
        has_any_condition = False
        proc_lower = (win.process_name or "").strip().lower()
        class_lower = (win.class_name or "").strip().lower()
        title = win.title or ""

        if compiled.proc_pattern:
            has_any_condition = True
            if not fnmatch.fnmatchcase(proc_lower, compiled.proc_pattern):
                return False

        if compiled.class_pattern:
            has_any_condition = True
            if not fnmatch.fnmatchcase(class_lower, compiled.class_pattern):
                return False

        if compiled.title_regex is not None:
            has_any_condition = True
            if not compiled.title_regex.search(title):
                return False
        elif compiled.title_fallback_lower:
            has_any_condition = True
            if compiled.title_fallback_lower not in title.lower():
                return False

        if not has_any_condition:
            return False

        if rule.min_width is not None and win.width < rule.min_width:
            return False
        if rule.max_width is not None and win.width > rule.max_width:
            return False
        if rule.min_height is not None and win.height < rule.min_height:
            return False
        if rule.max_height is not None and win.height > rule.max_height:
            return False
        if rule.corner_only and not is_in_bottom_right_corner(
            win, self.config.heuristic.corner_margin_px
        ):
            return False

        return True

    def _describe_rule_match(self, rule: BlockRule) -> str:
        parts: list[str] = []
        if rule.process_name:
            parts.append(f"进程:{rule.process_name}")
        if rule.class_name:
            parts.append(f"类名:{rule.class_name}")
        if rule.title_pattern:
            parts.append(f"标题:{rule.title_pattern}")
        if rule.corner_only:
            parts.append("右下角限定")
        prefix = "内置规则" if rule.builtin else "用户规则"
        return f"{prefix} ({', '.join(parts)})"

    def _match_keyword(self, title: str, title_lower: str, process_name: str) -> Optional[str]:
        proc_raw = process_name or ""
        proc_lower = proc_raw.lower()
        stem_lower, proc_tokens = _split_process_tokens(proc_raw)
        for kw in self._compiled_keywords:
            if kw.is_ascii:
                if kw.title_regex is not None and kw.title_regex.search(title):
                    return kw.raw
                if kw.lower == stem_lower or kw.lower in proc_tokens:
                    return kw.raw
                if len(stem_lower) > len(kw.lower):
                    if kw.lower in _CONCAT_SAFE_SUFFIXES and stem_lower.endswith(kw.lower):
                        return kw.raw
                    guarded = _CONCAT_GUARDED_SUFFIXES.get(kw.lower)
                    if (
                        guarded is not None
                        and stem_lower.endswith(kw.lower)
                        and not stem_lower.endswith(guarded)
                    ):
                        return kw.raw
            else:
                if kw.lower in title_lower or kw.lower in proc_lower:
                    return kw.raw
        return None

    def _evaluate_heuristic(self, win: WindowInfo, mode: str) -> Optional[MatchResult]:
        hc = self.config.heuristic
        if not hc.enabled:
            return None
        if is_fullscreen_or_maximized(win):
            return None
        # Ignore tiny tray/tooltip strips and giant normal app windows
        if win.width < 120 or win.height < 80:
            return None
        if win.width > max(hc.max_width + 260, 900) or win.height > max(
            hc.max_height + 260, 800
        ):
            return None

        score = 0
        reasons: list[str] = []

        if is_in_bottom_right_corner(win, hc.corner_margin_px):
            score += 25
            reasons.append("右下角")

        if (
            hc.min_width <= win.width <= hc.max_width
            and hc.min_height <= win.height <= hc.max_height
        ):
            score += 15
            reasons.append(f"尺寸{win.width}x{win.height}")

        if win.is_topmost:
            score += 15
            reasons.append("置顶")

        if win.is_borderless or (win.is_popup_style and win.is_toolwindow):
            score += 10
            reasons.append("无边框/工具弹窗")

        title = win.title or ""
        matched_kw = self._match_keyword(title, title.lower(), win.process_name or "")
        if matched_kw:
            score += 35
            reasons.append(f"关键词:{matched_kw}")

        threshold = hc.threshold_strict if mode == "strict" else hc.threshold_standard
        if score >= threshold:
            action = "log_only" if mode == "observe" else "close"
            return MatchResult(
                rule_id="heuristic",
                rule_name=f"启发式识别 ({score}分)",
                reason=" + ".join(reasons),
                action=action,
                score=score,
                is_heuristic=True,
            )
        return None
