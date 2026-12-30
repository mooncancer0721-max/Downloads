# Windows 弹窗广告拦截器（Popup Blocker）

[![License: MITNC-1.1](https://img.shields.io/badge/License-MITNC--1.1-red.svg)](https://github.com/the-shop/mitnc/blob/v1.1/LICENSE)
![Platform: Windows 10 / 11](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-0078D6.svg)
![Python: 3.10+ (3.12 recommended)](https://img.shields.io/badge/Python-3.10%2B%20(3.12)-3776AB.svg)

基于 Python 3.12、Win32 API（`SetWinEventHook` + 定时兜底扫描）与 Tkinter 打造的轻量级 Windows 桌面弹窗广告拦截工具。支持实时拦截右下角新闻/资讯/推广弹窗、准星抓取一键建规、启发式智能评分、系统托盘后台驻留以及严格的误杀防护机制。

---

## 仓库结构

```text
.
├── LICENSE                          # MITNC-1.1 完整协议文本（LicenseRef-MITNC-1.1）
├── README.md                        # 本文件（仓库总览与详细说明）
├── popup-blocker-fixed.zip          # 可直接解压使用的干净发行压缩包（13 个文件）
└── popup-blocker/                   # 源码目录
    ├── LICENSE                      # 与根目录一致的 MITNC-1.1 协议副本
    ├── README.md                    # 源码目录使用说明
    ├── requirements.txt             # 第三方依赖声明
    ├── main.py                      # GUI / CLI 入口、参数解析、环境检查与单实例锁
    ├── app.py                       # Tkinter 深色主题主界面与规则/日志/设置管理
    ├── engine.py                    # 拦截引擎（事件监听 + 定时扫描 + 冷却/豁免/退避）
    ├── rules.py                     # 系统保护名单、白名单、规则匹配、启发式评分与配置存储
    ├── win_api.py                   # Win32 API 封装、WinEventHook、DPI 感知与注册表自启
    ├── picker.py                    # 全屏防误触准星抓窗工具与高 DPI 浮层 HUD
    ├── tray.py                      # 原生 Windows 系统托盘图标、菜单与 TaskbarCreated 恢复
    ├── start_silent.vbs             # 无黑框静默托盘启动脚本（默认 --minimized，推荐）
    ├── start_blocker.bat            # 命令行启动脚本（便于查看错误输出）
    └── tests/
        └── test_popup_blocker.py    # 单元测试 + Windows 真机弹窗 E2E 测试（22 项）
```

---

## 核心特性

### 1. 双引擎实时监测
- **事件驱动（`SetWinEventHook`）**：监听顶层窗口的创建（`EVENT_OBJECT_CREATE`）、显示（`EVENT_OBJECT_SHOW`）与置前（`EVENT_SYSTEM_FOREGROUND`），前置过滤 `WS_CHILD` 子控件与非根窗口，降低无效检查开销。
- **定时兜底扫描**：默认每 `350ms` 扫描一次可见窗口，防止漏掉异常显示或复用句柄的窗口。
- **单例 `HWND` 复用防护**：当软件收到 `WM_CLOSE` 后仅隐藏而不销毁句柄时，引擎会在窗口变为不可见（`is_window_visible == False`）或超过 `60s` TTL 后自动重置状态，确保第 4、5 次再次弹出依然正常拦截与计数。

### 2. 内置规则 + 自定义规则
- 预置 21 条常见国产软件热点/新闻/迷你页弹窗进程规则（如 `wpsnotify.exe`、`sogounews.exe`、`2345minipage.exe`、`360news.exe`、`txnews.exe`、`kugouad.exe`、`flashhelperservice.exe` 等）。
- 自定义规则支持：
  - 进程名通配符（如 `*news*.exe`）
  - 窗口类名通配符（如 `*Popup*`）
  - 标题正则表达式（保存时自动校验正则合法性）
  - 可选宽高范围限制与「仅右下角区域触发」限定
  - 命中动作：`关闭窗口（WM_CLOSE）` / `隐藏窗口（SW_HIDE）` / `结束进程（terminate）` / `仅记录（log_only）`
- **规则校验**：禁止创建空条件规则、仅含裸 `*`/`?` 的无限制规则以及针对系统关键进程的拦截规则。

### 3. 启发式智能评分与模式切换
综合以下维度对非白名单窗口打分（排除全屏/最大化窗口与超宽底栏/侧边栏）：

| 特征 | 分值 |
| --- | --- |
| 位于当前显示器工作区右下角（且宽高 ≤ 工作区 65%） | `+25` |
| 窗口尺寸位于预设弹窗范围（默认 `180~620` × `120~520`） | `+15` |
| 窗口置顶（`WS_EX_TOPMOST`） | `+15` |
| 无边框或 `WS_POPUP + WS_EX_TOOLWINDOW` 样式 | `+10` |
| 命中广告关键词（英文按词边界/驼峰/安全后缀匹配，防 `gemini`/`lollipop` 误撞） | `+35` |

支持三种运行模式：

| 模式 | 阈值 | 行为 |
| --- | --- | --- |
| **标准拦截（`standard`，默认）** | `75` | 仅凭位置/置顶/无边框最高 `65` 分不误杀；命中关键词或叠加特征才关闭 |
| **严格启发式（`strict`）** | `55` | 对无标题纯图右下角弹窗更积极拦截，建议配合观察日志使用 |
| **仅观察记录（`observe`）** | `75` | 仅写入日志，不执行关闭/隐藏/结束进程 |

### 4. 全屏防误触准星抓窗（Window Picker）
- 点击右上角「**🎯 抓取弹窗添加规则**」后，覆盖层拦截所有鼠标点击，避免抓窗时误点进广告链接。
- 悬停实时高亮目标窗口并在顶部 HUD 展示进程名、窗口类名、标题与尺寸；悬停在系统保护进程上时以琥珀色提示不可拦截。
- HUD 高度按实际渲染需求动态计算（`max(68, winfo_reqheight() + 6)`），兼容 `150%`/`200%` 高 DPI 缩放不裁字。
- 左键确认抓取并弹出规则编辑框，右键或 `Esc` 取消。勾选「保存后立即按此动作处理当前弹窗」时，统一经引擎安全校验与冷却去重执行。

### 5. 多重安全与防误杀机制
- **系统保护进程（硬编码不可绕过）**：始终忽略本程序自身 PID 以及 `explorer.exe`、`dwm.exe`、`csrss.exe`、`winlogon.exe`、`lsass.exe`、`svchost.exe`、`taskmgr.exe`、`systemsettings.exe`、`windowsterminal.exe` 等系统关键进程。
- **默认用户白名单**：默认保护浏览器（Chrome/Edge/Firefox）、IDE（VS Code/VS）、聊天与协作（微信/企业微信/QQ/TIM/钉钉/飞书/Teams/Zoom/LINE/Slack/Discord/Telegram）、办公与常用工具（OneDrive/Dropbox/Steam/Office/OBS/Snipaste/Everything/Notepad/终端等）。白名单进程跳过内置规则和启发式评分，且即使用户编写了精确类名/标题规则，动作也会强制上限为 `close`（永不 `kill`）。
- **隐藏窗口还原防竞态**：点击「还原隐藏窗口」时，引擎会在调用 `ShowWindow(SW_SHOW)` **之前**预注册豁免状态（`show_window` 失败则回滚），避免 `EVENT_OBJECT_SHOW` 抢先把刚还原的窗口重新藏回。
- **顽固弹窗退避重试**：对忽略 `WM_CLOSE` 的窗口执行退避重试（上限 3 次），不再重复计数或刷屏日志。
- **权限兜底**：`psutil.Process.exe()` 遇到 `AccessDenied` 时自动回退 Win32 `QueryFullProcessImageNameW`。

### 6. 系统托盘、单实例唤醒与配置容错
- **原生托盘驻留**：使用 Pillow 生成抗锯齿盾牌图标（未安装 Pillow 时自动切换内置纯 Python BMP-in-ICO 图标生成器）；支持 `explorer.exe` 重启后监听 `TaskbarCreated` 自动恢复图标，退出时释放 `HICON` 并 `UnregisterClass`。
- **单实例互斥锁与自动唤醒**：按配置文件路径哈希隔离；重复双击启动同一配置时，自动通过 `WM_WAKE_INSTANCE` 唤醒已最小化到托盘的主窗口。
- **开机自启**：在设置页勾选即可写入 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`（使用 `pythonw.exe --minimized`，若使用非默认 `--config` 会自动携带参数）。
- **严格 `--dry-run`**：无论是 GUI（包括在窗口中切换灵敏度模式）还是 CLI，`--dry-run` 全程不会向 `config.json` 写入任何字节，也不关闭任何窗口。
- **配置损坏容错**：单字段类型错误仅回退该字段默认值并保留用户规则与白名单；JSON 语法彻底损坏时自动备份为 `config.corrupt.<时间戳>.json`。异常信息同时写入配置同目录的 `popup-blocker.log`。

---

## 环境要求与快速开始

### 下载开箱即用版本（推荐，免装 Python）
直接前往 **[GitHub Releases](https://github.com/mooncancer0721-max/Downloads/releases)** 下载独立单文件版 `PopupBlocker.exe`（内嵌 Google Material Design 四色盾牌图标），双击即可运行；配置文件 `config.json` 默认保存在同目录（若目录只读则自动回退到 `%LOCALAPPDATA%\PopupBlocker`）。

### 源码运行环境要求
- **操作系统**：Windows 10 / 11（实时监听与窗口拦截依赖 Win32 API；Linux / macOS 仅可运行规则单测与 `--check-env`）。
- **Python 版本**：Python 3.10+（推荐 **3.12**，需包含 `tkinter`）。
- **依赖**（见 `popup-blocker/requirements.txt`）：
  - `pywin32>=306`（必需）
  - `psutil>=5.9.0`（必需）
  - `Pillow>=10.0.0`（可选，缺失时自动回退内置 ICO 生成器）

### 安装依赖与环境自检

```powershell
cd popup-blocker
python -m pip install -r requirements.txt
python main.py --check-env
```

### 启动方式
- **静默启动（推荐，无黑框且默认最小化到托盘）**：双击 `popup-blocker/start_silent.vbs`（无参数时自动附加 `--minimized`）
- **命令行启动**：双击 `popup-blocker/start_blocker.bat`，或执行：
  ```powershell
  python main.py
  ```

### 常用命令行参数

| 参数 | 说明 |
| --- | --- |
| `--minimized` | 启动时直接隐藏到系统托盘（若托盘不可用则降级为最小化任务栏） |
| `--dry-run` | 仅观察记录，不关闭或隐藏任何窗口，且绝不修改 `config.json` |
| `--cli` | 无界面终端模式运行（`Ctrl+C` 退出） |
| `--config <path>` | 指定自定义配置文件路径（默认 `popup-blocker/config.json`） |
| `--allow-multiple` | 允许使用同一配置文件同时启动多个实例 |
| `--check-env` | 检查 Python 环境与依赖状态并退出 |

---

## 运行测试

在 `popup-blocker/` 目录下运行：

```powershell
python -m unittest discover -s tests -v
```

测试套件共 **22 项**，涵盖：
- 系统保护进程/自身 PID 免疫、白名单降级、通配符/正则/尺寸/右下角规则匹配
- `standard` / `strict` / `observe` 启发式评分、词边界与全小写连写广告后缀匹配
- 规则校验、`ConfigStore` 往返持久化、单字段容错与损坏 JSON 备份
- `close`/`hide`/`kill`/`log_only` 动作、顽固弹窗退避重试、单例 `HWND` 复用重置
- `restore_window` 并发竞态防护、`act_on_window` 观察模式与去重
- GUI/CLI `--dry-run` 严格不写盘验证、单实例锁隔离、托盘同进程停止与重建、纯 Python ICO 二进制结构校验
- **Windows 真机端到端（E2E）测试**：拉起真实右下角无边框置顶弹窗子进程并验证在 3 秒内被拦截关闭

---

## 许可协议（`MITNC-1.1`）

本仓库采用 **[MIT + No Capture License (`MITNC-1.1`)](LICENSE)** 许可协议（SPDX 标识：`LicenseRef-MITNC-1.1`，上游协议文本来源：[the-shop/mitnc](https://github.com/the-shop/mitnc/blob/v1.1/LICENSE)）。

> **重要说明：`NC` 代表的是 `No Capture`（反圈占），而不是知识共享协议里的 `NonCommercial`（非商用）。**

- **对于普通个人、开发者、科研人员、中小团队及正常商业公司**：你可以免费使用、复制、修改、合并、发布、分发、再许可并**用于商业用途**（含闭源商用与转售），只需保留版权声明、SPDX 标识及完整 `LICENSE` 文本即可。
- **排除对象（Excluded Parties）**：仅排除符合协议第 2(a) 条定义的“Controlled Group”——即利用公开第三方作品训练通用 AI 模型，同时对其模型实施**不对称研究限制**或**不对称 VIP 封闭门控**的 AI 实验室及其受控关联方（以及相关抓取、训练与托管链路）。
- **关于用户自用 AI 工具**：非排除用户仍可出于自身目的将本仓库代码粘贴至任何 AI 服务中辅助阅读或开发，但该服务仅获准进行临时会话推理，不享有保留、训练、评估、基准测试或蒸馏的权利。
- **开源属性声明**：由于 `MITNC-1.1` 依据特定行为排除了部分主体，它属于 **Source-Available（源码可用）** 协议，**并非 OSI 认证的官方开源协议**（GitHub 会将其识别为 `Other`）。
- 完整条款以仓库根目录 [LICENSE](LICENSE) 为准；本说明不构成法律意见。
