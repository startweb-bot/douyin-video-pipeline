#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "📦 首次运行：正在创建 Python 虚拟环境并安装依赖..."
  python3 -m venv .venv
  source .venv/bin/activate
  pip install --upgrade pip -q
  pip install -r requirements.txt
  playwright install chromium
else
  source .venv/bin/activate
fi

echo "🎬 启动本机抖音短视频可视化工作室..."
python local_studio.py
