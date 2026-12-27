@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv" (
    echo 📦 首次运行：正在创建 Python 虚拟环境并安装依赖...
    python -m venv .venv
    call .venv\Scripts\activate.bat
    python -m pip install --upgrade pip
    pip install -r requirements.txt
    set PLAYWRIGHT_DOWNLOAD_HOST=https://npmmirror.com/mirrors/playwright
    playwright install chromium
) else (
    call .venv\Scripts\activate.bat
)

echo 🎬 启动本机抖音短视频可视化工作室...
python local_studio.py
pause
