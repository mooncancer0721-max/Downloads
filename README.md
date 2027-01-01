<div align="center">

<img src="assets/icon-active.png" alt="Windows 弹窗广告拦截器" width="112" height="112" />

# Windows 弹窗广告拦截器（Popup Blocker）

**纯本地 · 零捆绑 · 静默驻留 · Win32 双引擎实时拦截桌面弹窗广告**

[![Release v1.0.0](https://img.shields.io/badge/Release-v1.0.0-1A73E8.svg?logo=github)](https://github.com/mooncancer0721-max/popup-ad-blocker/releases/tag/v1.0.0)
[![License: MITNC-1.1](https://img.shields.io/badge/License-MITNC--1.1-EA4335.svg)](LICENSE)
![Platform: Windows 10 / 11](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-0078D6.svg?logo=windows)
![Python: 3.10+ (3.12)](https://img.shields.io/badge/Python-3.10%2B%20(3.12)-3776AB.svg?logo=python&logoColor=white)
![Tests: 24 Passed](https://img.shields.io/badge/Tests-24%20Passed-34A853.svg)

[快速下载](#-下载开箱即用版本推荐) · [工作原理](#-架构与拦截流程) · [核心功能](#-核心功能详解) · [启发式评分](#-启发式智能评分与算例) · [配置示例](#-高级配置configjson-示例) · [自行打包](#-运行测试与自行打包-exe) · [常见问题](#-常见问题faq) · [许可协议](#-许可协议mitnc-11)

</div>

---

## 简介

**Windows 弹窗广告拦截器** 是一款基于 Python 3.12、Win32 API（`SetWinEventHook` + 定时兜底扫描）与 Tkinter 打造的轻量级桌面弹窗治理工具。它专门解决国产软件常见的新闻/热点/迷你页/推广弹窗反复骚扰问题，既可以开箱即用（独立单文件 `PopupBlocker.exe`），也可以源码运行或二次开发。

### 为什么选择它？

| 对比维度 | 传统安全软件自带拦截 | 本工具（Popup Blocker） |
| --- | --- | --- |
| **联网与隐私** | 常伴随云端上报、会员推广或全家桶组件 | **100% 纯本地运行**，零联网、零遥测、零捆绑 |
| **拦截响应方式** | 多为定时轮询，易闪现 | **`SetWinEventHook` 事件驱动** + 低频兜底扫描 |
| **遇到新弹窗怎么办** | 依赖厂商规则库更新，滞后明显 | 内置 **全屏防误触准星抓窗**，左键一下立即建规封口 |
| **隐藏不销毁的流氓弹窗** | 容易漏拦或反复刷日志 | 支持 **单例 `HWND` 复用重置** 与 **退避重试防刷屏** |
| **防误杀保障** | 黑盒策略，误杀难排查 | **硬编码系统关键进程保护** + **默认白名单** + **严格 `--dry-run`** |
| **自身存在感** | 常常自己也弹通知/升级提示 | 默认 **`--minimized` 静默进托盘**，不打扰日常使用 |
| **开源与透明度** | 闭源黑盒 | 源码完全公开，采用 [`MITNC-1.1`](LICENSE) 协议，附 24 项自动化测试 |

---

## 架构与拦截流程

```mermaid
flowchart LR
    A["WinEventHook<br/>(CREATE / SHOW / FOREGROUND)"] --> C["窗口信息采集<br/>(过滤 WS_CHILD / 最小化 / Cloaked)"]
    B["定时兜底扫描<br/>(默认 350ms)"] --> C
    C --> D{"安全边界检查"}
    D -->|"自身 PID / 系统关键进程"| Z["直接放行"]
    D -->|"用户白名单"| E["跳过内置规则与启发式<br/>(仅允许精确类名/标题规则且禁 kill)"]
    D -->|"普通进程"| F["规则引擎 + 启发式打分"]
    E --> F
    F -->|"未命中"| Z
    F -->|"命中"| G{"模式 / 豁免 / 冷却校验"}
    G -->|"observe / --dry-run"| H["仅记录日志<br/>(不写盘、不关窗)"]
    G -->|"已还原豁免 / 冷却中"| Z
    G -->|"允许执行"| I["执行动作<br/>WM_CLOSE / SW_HIDE / terminate"]
    I --> J["更新计数 · 写日志 · 系统托盘"]
    H --> J
```

---

## Google Material Design 图标状态

图标基于 Google 官方 **Material Design Product Icons** 的 `192 × 192 dp` Keyline 网格与 `4×` 超采样绘制（参考 Google Tasks / Chrome / Google G 的开放式丝带与平直斜切四色设计语言），内嵌 `16 / 20 / 24 / 32 / 48 / 64 / 256` 全尺寸 `.ico`，兼容 Windows 11 深色与浅色任务栏及高 DPI 缩放：

| 状态 | 图标预览 | 配色与含义 |
| :---: | :---: | --- |
| **守护运行中（Active）** | <img src="assets/icon-active.png" alt="运行中" width="72" /> | 红 `#EA4335` / 黄 `#FBBC05` / 绿 `#34A853` / 蓝 `#4285F4` 开放式圆角丝带 + 破框蓝色勾号，表示拦截引擎正在后台守护 |
| **已暂停（Paused）** | <img src="assets/icon-paused.png" alt="已暂停" width="72" /> | 中性灰 `#9AA0A6` / `#6C7176` 闭合丝带 + 圆角暂停双竖条，表示暂时放行所有弹窗（可随时右键托盘恢复） |

---

## 下载与快速上手

### 方式一：下载开箱即用版本（推荐）

无需安装 Python 或任何依赖：

1. 前往 **[GitHub Releases（v1.0.0）](https://github.com/mooncancer0721-max/popup-ad-blocker/releases/tag/v1.0.0)** 下载 **`PopupBlocker.exe`**（约 30 MB）。
2. 将 `PopupBlocker.exe` 放到任意固定文件夹（如 `D:\Tools\PopupBlocker\`），双击运行。
3. 关闭主窗口后程序自动缩进右下角系统托盘静默守护；想打开界面时，**双击右下角 Google 四色盾牌图标**即可。
4. 配置文件 `config.json` 默认保存在 `PopupBlocker.exe` 同目录（便携模式）；若放在 `Program Files` 等只读目录，会自动回退到 `%LOCALAPPDATA%\PopupBlocker\config.json`。

> 若希望开机静默自启，在主界面「**白名单与设置**」分页勾选「开机自动启动」即可（EXE 模式下会自动写入 `"...\PopupBlocker.exe" --minimized`，不会错误调用 `pythonw.exe`）。

### 方式二：从源码运行

#### 环境要求
- **操作系统**：Windows 10 / 11（实时监听与窗口拦截依赖 Win32 API；Linux / macOS 仅支持运行规则单测与 `--check-env`）。
- **Python 版本**：Python 3.10+（推荐 **3.12**，需自带 `tkinter`）。
- **依赖**（见 [`popup-blocker/requirements.txt`](popup-blocker/requirements.txt)）：
  - `pywin32>=306`（必需：Win32 窗口检测、消息发送、托盘）
  - `psutil>=5.9.0`（必需：获取进程名与路径，遇 `AccessDenied` 时自动回退 `QueryFullProcessImageNameW`）
  - `Pillow>=10.0.0`（可选：抗锯齿多尺寸图标渲染，缺失时自动切换纯 Python BMP-in-ICO 生成器）

#### 安装与启动

```powershell
# 1. 克隆仓库并进入源码目录
git clone https://github.com/mooncancer0721-max/popup-ad-blocker.git
cd popup-ad-blocker\popup-blocker

# 2. 安装依赖并执行环境自检
python -m pip install -r requirements.txt
python main.py --check-env

# 3. 启动（推荐双击 start_silent.vbs，无黑框且默认 --minimized 静默进托盘）
python main.py
```

#### 启动脚本对比
- **`popup-blocker/start_silent.vbs`**（推荐）：无黑框后台启动，无参数时默认自动附加 `--minimized` 静默驻留系统托盘。
- **`popup-blocker/start_blocker.bat`**：保留控制台窗口启动，方便查看启动错误与 CLI 输出。

#### 命令行参数一览

| 参数 | 说明 |
| --- | --- |
| `--minimized` | 启动时直接隐藏到系统托盘（若托盘不可用则降级为最小化任务栏） |
| `--dry-run` | **严格只读观察模式**：仅记录日志，不关闭/隐藏任何窗口，且绝不向 `config.json` 写入任何字节 |
| `--cli` | 无界面终端模式运行（按 `Ctrl+C` 退出） |
| `--config <path>` | 指定自定义配置文件路径（按路径哈希隔离单实例互斥锁与托盘类名） |
| `--allow-multiple` | 允许使用同一配置文件同时启动多个实例 |
| `--check-env` | 检查 Python 环境、平台与依赖状态并退出 |

---

## 核心功能详解

### 1. 界面功能分区
- **顶部状态栏**：实时显示运行状态徽章（`运行中` / `仅观察记录` / `仅观察 (Dry-Run · <模式>)` / `已暂停`）、模式切换下拉框、暂停/恢复按钮、以及「**🎯 抓取弹窗添加规则**」入口。
- **统计卡片**：实时统计「今日拦截」「累计拦截」「启用规则」「白名单数」（跨天自动清零今日计数，退出时持久化）。
- **拦截日志页**：倒序展示每次命中事件的时间、进程名、窗口标题、拦截依据与动作；支持一键：
  - **加入白名单**：把误拦进程立刻放行；
  - **存为永久规则**：基于日志一键创建精确规则；
  - **还原隐藏窗口**：恢复被 `SW_HIDE` 隐藏的窗口，并**预先注册豁免状态**避免刚还原就被 `EVENT_OBJECT_SHOW` 再次藏回；
  - **清空日志**：清理当前视图记录。
- **规则管理页**：统一管理内置规则与用户自定义规则，支持新增、编辑、启用/禁用、删除以及「恢复默认规则」（仅重置内置规则，保留用户自定义规则）。
- **白名单与设置页**：维护进程白名单、启发式开关/尺寸范围/右下角容差/广告关键词、关闭窗口最小化到托盘以及开机自动启动。

### 2. 全屏防误触准星抓窗（Window Picker）
1. 点击右上角「**🎯 抓取弹窗添加规则**」，主窗口自动隐藏并进入覆盖全虚拟屏幕（多显示器友好）的透明防误触层。
2. 移动鼠标到广告弹窗上，目标窗口会被红框实时高亮，顶部浮层 HUD 显示 `进程名 | 窗口类名 | 标题 | 尺寸`（若悬停在系统保护进程上，边框与提示变为琥珀色并警告不可拦截）。
3. **左键**抓取（绝不会穿透点击进广告链接），**右键或 `Esc`** 取消。
4. 在弹窗确认对话框中可补充正则/尺寸/右下角限定，勾选「保存后立即按此动作处理当前弹窗」时统一经引擎安全校验与冷却去重执行。

### 3. 内置规则（21 条常见广告弹窗进程）
预置覆盖：`wpsnotify.exe`、`sogounews.exe`、`sgnews.exe`、`2345minipage.exe`、`2345pctip.exe`、`2345news.exe`、`360news.exe`、`360tnews.exe`、`ldnews.exe`、`ludashinews.exe`、`mininews.exe`、`minipage.exe`、`txnews.exe`、`qqnews.exe`、`kugouad.exe`、`youdaomini.exe`、`dictmini.exe`、`newspop.exe`、`adpop.exe`、`ffnew.exe`、`flashhelperservice.exe`。所有内置规则均可在「规则管理」中单独禁用。

### 4. 安全边界与稳定性机制
- **硬编码系统保护进程**（无法通过规则绕过）：自身 PID，以及 `explorer.exe`、`dwm.exe`、`csrss.exe`、`winlogon.exe`、`lsass.exe`、`svchost.exe`、`shellexperiencehost.exe`、`startmenuexperiencehost.exe`、`searchhost.exe`、`searchapp.exe`、`textinputhost.exe`、`applicationframehost.exe`、`taskmgr.exe`、`systemsettings.exe`、`lockapp.exe`、`sihost.exe`、`ctfmon.exe`、`conhost.exe`、`windowsterminal.exe`、`smartscreen.exe`、`securityhealthsystray.exe`、`msiexec.exe`。
- **默认白名单**（35+ 常用办公/沟通/开发软件）：Chrome、Edge、Firefox、VS Code、Visual Studio、微信、企业微信、QQ、TIM、钉钉、飞书、Lark、Teams、Zoom、LINE、Slack、Discord、Telegram、OneDrive、Dropbox、Steam、Outlook、Word/Excel/PowerPoint、OBS、Snipaste、Everything、Notepad/Notepad++、PowerShell、CMD 等。白名单进程跳过内置规则和启发式评分，且即使用户编写了精确规则，命中动作也会被**强制上限为 `close`（永不 `kill`）**。
- **单例 `HWND` 复用防护**：部分软件收到 `WM_CLOSE` 只隐藏不销毁句柄；引擎在窗口变为不可见（`is_window_visible == False`）或超过 `60s` TTL 后自动重置状态，防止第 4 次再弹出时漏拦。
- **顽固弹窗退避重试**：忽略 `WM_CLOSE` 的窗口最多退避重试 3 次，且不重复计入统计或刷屏日志。
- **托盘与单实例唤醒**：支持 `explorer.exe` 重启后监听 `TaskbarCreated` 自动重建托盘图标；退出时释放 `HICON` 并 `UnregisterClass`；重复启动相同配置文件时通过 `WM_WAKE_INSTANCE` 直接唤醒已有主窗口。
- **规则校验与配置容错**：保存规则时自动校验正则语法、禁止空条件/裸 `*` 规则及系统进程；`config.json` 单字段损坏仅回退该字段默认值，JSON 彻底损坏时自动备份为 `config.corrupt.<时间戳>.json`；启动异常写入同目录 `popup-blocker.log` 并弹窗提示。

---

## 启发式智能评分与算例

对非白名单、非全屏/最大化、非超宽底栏（宽高 ≤ 工作区 65%）的候选窗口按以下维度计分：

| 维度 | 分值 | 判定条件 |
| --- | :---: | --- |
| **右下角位置** | `+25` | 右下边缘距当前显示器工作区右下角误差 ≤ `corner_margin_px`（默认 `80px`） |
| **弹窗尺寸** | `+15` | 宽在 `[180, 620]` 且高在 `[120, 520]` 内 |
| **置顶属性** | `+15` | 带有 `WS_EX_TOPMOST` 扩展样式 |
| **无边框/工具窗** | `+10` | 无标题栏且无缩放边框，或同时具备 `WS_POPUP` 与 `WS_EX_TOOLWINDOW` |
| **广告关键词** | `+35` | 标题或进程名命中中英文关键词（支持驼峰拆词、词边界与安全连写后缀匹配） |

> **防误撞设计**：英文关键词采用词边界与排除词表（`_CONCAT_GUARDED_SUFFIXES`），因此 `gemini.exe`、`lollipop.exe`、`Minimalist Timer` 不会误撞 `mini`/`pop`；同时支持识别全小写的 `baidupop.exe`、`kugounews.exe`、`wpsmini.exe`、`sogoutips.exe`、`pcnotify.exe` 等广告进程。

### 三种运行模式

| 模式 | 阈值 | 行为说明 |
| --- | :---: | --- |
| **`standard`（标准拦截，默认）** | `75` | 平衡拦截率与零误杀 |
| **`strict`（严格启发式）** | `55` | 对无标题纯图右下角置顶弹窗更积极拦截 |
| **`observe`（仅观察记录）** | `75` | 仅记录日志，不执行任何关闭/隐藏/结束动作 |

### 典型算例
- **未知聊天的右下角新消息提醒**（右下角 `25` + 尺寸 `15` + 置顶 `15` + 无边框 `10`，无广告词）= **`65` 分** → 标准模式 `65 < 75` **不误杀**；严格模式 `65 >= 55` 拦截。
- **右下角无边框置顶弹窗「今日热点资讯」**（`25 + 15 + 15 + 10 + 35`）= **`100` 分** → 标准模式**立即关闭**。
- **屏幕中央置顶无边框弹窗「今日热点」**（`15 + 15 + 10 + 35`）= **`75` 分** → 标准模式**立即关闭**。

---

## 高级配置（`config.json` 示例）

程序在 GUI 修改设置后会自动原子写入 `config.json`（临时文件 + `os.replace`），也可以手动编辑：

```json
{
  "enabled": true,
  "scan_interval_ms": 350,
  "minimize_to_tray": true,
  "whitelist": ["chrome.exe", "msedge.exe", "code.exe", "weixin.exe"],
  "rules": [
    {
      "id": "custom_demo_1",
      "name": "拦截某软件右下角资讯弹窗",
      "enabled": true,
      "process_name": "*news*.exe",
      "class_name": "",
      "title_pattern": "热点|资讯|推广",
      "min_width": 200,
      "max_width": 600,
      "min_height": 150,
      "max_height": 480,
      "corner_only": true,
      "action": "close",
      "builtin": false
    }
  ],
  "heuristic": {
    "enabled": true,
    "mode": "standard",
    "corner_margin_px": 80,
    "min_width": 180,
    "max_width": 620,
    "min_height": 120,
    "max_height": 520,
    "threshold_standard": 75,
    "threshold_strict": 55,
    "keywords": ["广告", "热点", "资讯", "迷你页", "今日推荐", "news", "promo", "adpop"]
  }
}
```

---

## 仓库结构

```text
.
├── .github/workflows/ci.yml         # GitHub Actions：Windows 上自动语法检查 + 运行测试
├── .gitignore                       # 忽略缓存、打包产物与运行时配置/日志
├── assets/
│   ├── icon-active.png              # 运行中 Google Material Design 图标预览
│   └── icon-paused.png              # 已暂停 Google Material Design 图标预览
├── LICENSE                          # MITNC-1.1 完整协议文本（LicenseRef-MITNC-1.1）
├── README.md                        # 仓库主自述文件
└── popup-blocker/                   # 源码目录（源码压缩包请到 GitHub Releases 下载）
    ├── LICENSE                      # MITNC-1.1 协议副本
    ├── README.md                    # 源码目录快速说明
    ├── requirements.txt             # 第三方依赖声明
    ├── main.py                      # GUI / CLI 入口、参数解析、冻结模式路径与单实例锁
    ├── app.py                       # Tkinter 深色主界面与规则/日志/白名单/设置管理
    ├── engine.py                    # 拦截引擎（事件 + 扫描 + 冷却/豁免/退避）
    ├── rules.py                     # 保护名单、白名单、规则评估、启发式与配置存储
    ├── win_api.py                   # Win32 API、WinEventHook、DPI 感知与注册表自启
    ├── picker.py                    # 全屏防误触准星抓窗与高 DPI 浮层 HUD
    ├── tray.py                      # Google Material Design 图标渲染与原生系统托盘
    ├── start_silent.vbs             # 无黑框静默启动脚本（默认 --minimized）
    ├── start_blocker.bat            # 控制台启动脚本
    └── tests/
        └── test_popup_blocker.py    # 24 项单元测试与 Windows 真机弹窗 E2E 测试
```

---

## 运行测试与自行打包 EXE

### 运行全部 24 项自动化测试

```powershell
cd popup-blocker
python -m py_compile win_api.py rules.py engine.py picker.py tray.py app.py main.py
python -m unittest discover -s tests -v
```

测试覆盖：系统保护/自身 PID 免疫、白名单降级、通配符/正则/尺寸/右下角匹配、启发式模式与词边界/连写后缀匹配、规则校验与配置容错备份、顽固弹窗退避重试、单例 `HWND` 复用重置、`restore_window` 并发竞态防护、GUI/CLI `--dry-run` 不写盘、托盘同进程停止重建、Google Material 图标颜色与多尺寸校验、冻结/脚本双模式自启命令，以及 **Windows 真机右下角无边框置顶弹窗 3 秒内自动拦截 E2E 测试**。

### 使用 PyInstaller 自行打包单文件 `PopupBlocker.exe`

```powershell
cd popup-blocker
python -m pip install -r requirements.txt pyinstaller

# 生成 Google Material Design 图标
python -c "from pathlib import Path; import tray; tray.generate_shield_icon(Path('app.ico'), active=True)"

# 打包为无黑框独立单文件 EXE
pyinstaller --noconfirm --clean --onefile --windowed --name PopupBlocker --icon app.ico `
  --hidden-import win32gui --hidden-import win32api --hidden-import win32con `
  --hidden-import win32process --hidden-import pywintypes --hidden-import psutil `
  --hidden-import PIL.Image --hidden-import PIL.ImageDraw --hidden-import PIL.ImageChops `
  main.py
```

产物位于 `dist\PopupBlocker.exe`。

---

## 常见问题（FAQ）

<details>
<summary><b>1. 双击 PopupBlocker.exe 时 Windows Defender / SmartScreen 提示未知发布者怎么办？</b></summary>

本工具未购买商业代码签名证书，新下载的独立 `.exe` 首次运行可能触发 SmartScreen 提示。点击「更多信息」→「仍要运行」即可；如不放心，也可直接审阅本仓库全部源码或用上方 PyInstaller 命令在本地自行编译。
</details>

<details>
<summary><b>2. 为什么个别弹窗关不掉？</b></summary>

受 Windows **UIPI（用户界面特权隔离）** 限制，普通权限进程无法向**以管理员权限运行**的弹窗发送 `WM_CLOSE` 或读取其完整进程信息。遇到此类顽固弹窗，可尝试右键本程序以管理员身份运行，或使用准星抓取后将该规则动作设为 `隐藏窗口`。
</details>

<details>
<summary><b>3. 误关了正常软件的提示框怎么办？</b></summary>

打开主界面 → 「**拦截日志**」 → 选中对应记录 → 点击「**加入白名单**」（如果当时动作是隐藏窗口，还可以点击「**还原隐藏窗口**」立即恢复显示）。如不确定规则敏感度，可先运行 `--dry-run` 观察几天日志。
</details>

<details>
<summary><b>4. 如何彻底卸载？</b></summary>

1. 如勾选了「开机自动启动」，先在设置页取消勾选（或运行安装目录中的 `uninstall.bat` 清除 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\PopupBlockerGuard` 与开始菜单快捷方式）。
2. 右键右下角系统托盘盾牌图标 → 「退出程序」。
3. 删除程序所在文件夹即可，零残留服务或驱动。
</details>

<details>
<summary><b>5. 为什么 GitHub 右侧栏把许可协议显示为 Other？</b></summary>

因为本仓库采用的 `MITNC-1.1` 属于 **Source-Available（源码可用）** 自定义许可协议，并非 OSI 认证的官方开源协议，所以 GitHub 统一显示为 `Other`。但对普通个人与正常商业企业，它的使用和商用权限与标准 MIT 基本一致。
</details>

---

## 更新日志（Changelog）

- **`v1.0.0`**（2026-12-30）
  - 发布首个正式 GitHub Release：提供独立单文件 `PopupBlocker.exe` 与干净源码包 `popup-blocker.zip`。
  - 新增 PyInstaller 冻结模式适配（EXE 自启命令修正、只读目录配置路径自动回退 `%LOCALAPPDATA%\PopupBlocker`）。
  - 全新设计 **Google Material Design 四色开放式丝带盾牌图标**（运行中 / 暂停态双版本，支持深浅双色任务栏与高 DPI 多尺寸 `.ico`）。
  - `start_silent.vbs` 默认无参数附加 `--minimized`，实现真正静默驻留后台。
  - 修复单例 `HWND` 复用第 4 次漏拦、`restore_window` 并发竞态、`--dry-run` 误写 `config.json`、`act_on_window` 观察模式与去重、全小写连写广告进程后缀匹配、高 DPI HUD 裁字与托盘类名清理等问题。
  - 正式接入 **`MITNC-1.1`** 协议并补齐 8 个 Python 文件的 SPDX 声明与 24 项自动化测试。

---

## 许可协议（`MITNC-1.1`）

本仓库采用 **[MIT + No Capture License (`MITNC-1.1`)](LICENSE)**（SPDX 标识：`LicenseRef-MITNC-1.1`，上游协议文本来源：[the-shop/mitnc](https://github.com/the-shop/mitnc/blob/v1.1/LICENSE)）。

> **重要说明：`NC` 代表的是 `No Capture`（反圈占），而不是知识共享协议里的 `NonCommercial`（非商用）。**

- **对于普通个人、开发者、科研人员、中小团队及正常商业公司**：你可以免费使用、复制、修改、合并、发布、分发、再许可并**用于商业用途**（含闭源商用与转售），只需保留版权声明、SPDX 标识与完整 `LICENSE` 文本即可。
- **排除对象（Excluded Parties）**：仅排除符合协议第 2(a) 条定义的“Controlled Group”——即利用公开第三方作品训练通用 AI 模型，同时对其模型实施**不对称研究限制**或**不对称 VIP 封闭门控**的 AI 实验室及其受控关联方（以及相关抓取、训练与托管链路）。
- **关于用户自用 AI 工具**：非排除用户仍可出于自身目的将本仓库代码粘贴至任何 AI 服务中辅助阅读或开发，但该服务仅获准进行临时会话推理，不享有保留、训练、评估、基准测试或蒸馏的权利。
- **开源属性声明**：`MITNC-1.1` 为 **Source-Available（源码可用）** 协议，非 OSI 认证的官方开源协议；完整条款以根目录 [LICENSE](LICENSE) 为准，本说明不构成法律意见。
