# Windows 弹窗广告拦截器

[![License: MITNC-1.1](https://img.shields.io/badge/License-MITNC--1.1-red.svg)](https://github.com/the-shop/mitnc/blob/v1.1/LICENSE)

基于 Python 3.12、Win32 API（`SetWinEventHook` + 定时兜底扫描）与 Tkinter 打造的轻量桌面弹窗拦截工具。

## 环境要求与安装

- **操作系统**：Windows 10 / 11（实时监听与窗口拦截依赖 Win32 API；Linux/macOS 仅可运行规则单测与 `--check-env`）。
- **Python 版本**：Python 3.10+（推荐 3.12，需带 `tkinter`）。
- **第三方依赖**（见 [requirements.txt](requirements.txt)）：
  - `pywin32`（必需：`win32api`、`win32con`、`win32gui`、`win32process`）
  - `psutil`（必需：获取窗口所属进程名与路径，遇 `AccessDenied` 时自动回退 `QueryFullProcessImageNameW`）
  - `Pillow`（可选：用于生成抗锯齿托盘盾牌图标；未安装时自动使用内置纯 Python ICO 图标回退）

安装依赖并检查环境：

```powershell
python -m pip install -r requirements.txt
python main.py --check-env
```

## 主要功能

- **实时监听与兜底扫描**：通过 `SetWinEventHook`（前置过滤 `WS_CHILD` 子控件与非顶层窗口）监听顶层窗口创建、显示、置前事件，并辅以低频率兜底扫描。
- **内置规则 + 自定义规则**：预置常见国产软件新闻/热点弹窗进程规则，支持进程通配符、窗口类名通配符、标题正则、尺寸范围、右下角限定与动作选择（关闭 / 隐藏 / 结束进程 / 仅记录）；保存规则时自动校验正则合法性、禁止裸 `*` 无限制规则及系统关键进程。
- **启发式智能识别**：综合右下角位置（含尺寸占比限制，排除全宽底栏/侧边栏）、弹窗尺寸、置顶属性、无边框/工具窗样式及词边界匹配的中英文广告关键词打分；标准模式默认阈值 `75`（无关键词的普通右下角通知最高 `65` 分不会被误杀），支持「标准拦截」「严格启发式」「仅观察记录」三种模式。
- **准星抓取弹窗**：点击主界面「🎯 抓取弹窗添加规则」后，屏幕进入防误触透明覆盖层并高亮鼠标下的窗口；若悬停在系统保护进程上会在顶部 HUD 以琥珀色提示不可拦截。左键抓取规则，右键或 `Esc` 取消；勾选「立即处理」时统一经引擎安全校验、日志入队与隐藏句柄追踪。
- **安全保护机制**：
  - 始终忽略自身进程和 `explorer.exe`、`dwm.exe`、`taskmgr.exe` 等系统关键进程；
  - 默认保护浏览器、IDE、微信/企业微信/Teams/QQ/Steam/OneDrive/Office/终端等常用程序白名单，白名单进程跳过内置规则和启发式，且永不执行 `kill`；
  - 还原隐藏窗口后对该窗口句柄启用放行豁免，避免立刻再次隐藏；对忽略 `WM_CLOSE` 的顽固弹窗启用退避重试并停止重复计数与日志刷屏；
  - 内置单实例互斥锁（按配置文件路径隔离），避免重复运行多开冲突。
- **系统托盘与开机自启**：关闭主窗口默认最小化到右下角系统托盘（若托盘初始化失败会自动安全退出避免隐藏驻留），支持 `explorer.exe` 重启后 `TaskbarCreated` 自动重建图标与 `DestroyIcon` 资源释放，并在设置页提供 `HKCU\...\Run` 开机自启开关。
- **配置容错与排障日志**：单字段类型损坏仅回退该字段默认值，保留用户自定义规则与白名单；JSON 彻底损坏时自动备份为 `*.corrupt.<时间戳>.json`。异常与启动错误同时写入配置同目录的 `popup-blocker.log`，GUI 启动失败时弹窗提示，不再静默消失。

## 快速开始

- **静默启动（推荐，无黑框且默认最小化到托盘）**：双击 [start_silent.vbs](start_silent.vbs)（无参数时自动附加 `--minimized`）
- **命令行启动**：双击 [start_blocker.bat](start_blocker.bat) 或执行：
  ```powershell
  python main.py
  ```

## 常用命令行参数

| 参数 | 说明 |
| --- | --- |
| `--minimized` | 启动时直接隐藏到系统托盘（若托盘不可用则降级为最小化任务栏） |
| `--dry-run` | 仅观察记录，不实际关闭或隐藏任何窗口（不会修改 `config.json`） |
| `--cli` | 无界面终端模式运行（`Ctrl+C` 退出） |
| `--config <path>` | 指定自定义配置文件路径（默认同目录 `config.json`） |
| `--allow-multiple` | 允许使用同一配置文件同时启动多个实例 |
| `--check-env` | 输出 Python 环境与依赖状态并退出 |

## 运行测试

```powershell
python -m unittest discover -s tests -v
```

## 许可协议

本项目采用 **[MIT + No Capture License (`MITNC-1.1`)](LICENSE)**（`LicenseRef-MITNC-1.1`，源码可用协议，非 OSI 开源协议）。`NC` 代表 **No Capture** 而非 NonCommercial，普通个人与企业可自由使用、修改与商用，完整条款请参阅 [LICENSE](LICENSE)。
