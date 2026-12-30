@echo off
chcp 65001 >nul
cd /d "%~dp0"
python main.py %*
if errorlevel 1 (
    echo.
    echo [错误] 程序启动失败。请先运行以下命令安装依赖并检查环境：
    echo   python -m pip install -r requirements.txt
    echo   python main.py --check-env
    pause
)
