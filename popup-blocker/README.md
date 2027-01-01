# Windows 弹窗广告拦截器

[![Release v1.0.0](https://img.shields.io/badge/Release-v1.0.0-1A73E8.svg?logo=github)](https://github.com/mooncancer0721-max/popup-ad-blocker/releases/tag/v1.0.0)
[![License: MITNC-1.1](https://img.shields.io/badge/License-MITNC--1.1-EA4335.svg)](LICENSE)
![Platform: Windows 10 / 11](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-0078D6.svg)

基于 Python 3.12、Win32 API（`SetWinEventHook` + 定时兜底扫描）与 Tkinter 打造的轻量级 Windows 桌面弹窗拦截工具，配备 Google Material Design 风格四色中空丝带盾牌图标与 24 项自动化测试。

> 完整图文介绍、Mermaid 架构图、启发式评分算例、`config.json` 示例、PyInstaller 打包命令与 FAQ 请参阅仓库根目录 **[README.md](https://github.com/mooncancer0721-max/popup-ad-blocker#readme)**。

## 环境要求与安装

- **操作系统**：Windows 10 / 11（实时拦截依赖 Win32 API；Linux / macOS 仅支持规则单测与 `--check-env`）。
- **Python 版本**：Python 3.10+（推荐 **3.12**，需自带 `tkinter`）。
- **第三方依赖**（见 [requirements.txt](requirements.txt)）：`pywin32`（必需）、`psutil`（必需）、`Pillow`（可选，缺失时自动回退内置纯 Python ICO 生成器）。

```powershell
python -m pip install -r requirements.txt
python main.py --check-env
```

## 快速启动

- **静默启动（推荐，无黑框且默认最小化到托盘）**：双击 [start_silent.vbs](start_silent.vbs)（无参数时自动附加 `--minimized`）
- **控制台启动**：双击 [start_blocker.bat](start_blocker.bat) 或执行 `python main.py`
- **免装 Python 独立版**：前往 [GitHub Releases](https://github.com/mooncancer0721-max/popup-ad-blocker/releases/tag/v1.0.0) 下载 `PopupBlocker.exe`

## 常用命令行参数

| 参数 | 说明 |
| --- | --- |
| `--minimized` | 启动时直接隐藏到系统托盘 |
| `--dry-run` | 仅观察记录，不关闭或隐藏任何窗口，且绝不修改 `config.json` |
| `--cli` | 无界面终端模式运行（`Ctrl+C` 退出） |
| `--config <path>` | 指定自定义配置文件路径（默认同目录 `config.json`） |
| `--allow-multiple` | 允许使用同一配置文件同时启动多个实例 |
| `--check-env` | 检查 Python 运行环境与依赖状态并退出 |

## 运行测试

```powershell
python -m unittest discover -s tests -v
```

## 许可协议

本项目采用 **[MIT + No Capture License (`MITNC-1.1`)](LICENSE)**（`LicenseRef-MITNC-1.1`，源码可用协议，非 OSI 开源协议）。`NC` 代表 **No Capture** 而非 NonCommercial，普通个人与企业可自由使用、修改与商用，完整条款请参阅 [LICENSE](LICENSE)。
