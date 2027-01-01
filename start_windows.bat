@echo off
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 未检测到 python，请先从 https://www.python.org/downloads/ 安装 Python 3.10+ 并勾选 "Add python.exe to PATH"！
    pause
    exit /b 1
)

if not exist ".venv" (
    echo 📦 首次运行：正在创建 Python 虚拟环境并安装依赖...
    python -m venv .venv
    call .venv\Scripts\activate.bat
    python -m pip install --upgrade pip
    pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
    echo 💡 提示：本机 Chrome/Edge 通过 CDP 9222 直接复用，无需强制下载内置浏览器。
) else (
    call .venv\Scripts\activate.bat
)

echo 🎬 启动本机抖音短视频可视化工作室...
python local_studio.py
pause
