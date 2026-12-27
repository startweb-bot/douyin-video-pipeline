from __future__ import annotations

import json
import os
import re
import urllib.request
from pathlib import Path
from typing import List, Optional

from .schema import EpisodeSpec

EPISODES_DIR = Path(__file__).resolve().parent.parent / "episodes"

LLM_SYSTEM_PROMPT = """你是一位爆款抖音「数据/代码趣味动画」短视频编导。
请根据用户给的主题，输出一个严格的 JSON 对象（不要输出任何 markdown 代码块包裹之外的文字），用于驱动 9:16 竖屏程序化动画流水线。

支持的 scene.type 及 payload 规范：
1. "hook_card": 开头 3 秒钩子卡片
   payload: {"badge": "简短标签", "big_metric": "如 416× 或 99.9%", "metric_label": "指标说明", "vs_left": "对比左", "vs_right": "对比右"}
2. "code_race": Python 代码高亮展示
   payload: {"filename": "demo.py", "code_lines": ["每行代码不超过42字符", ...], "highlight_groups": [[行号数组1], [行号数组2]]}
3. "sort_battle": 冒泡 vs 快排实时排序动画对决（适合算法类主题）
   payload: {"array_size": 36, "seed": 42}
4. "bar_chart": 数据柱状图对比
   payload: {"unit": "ms", "bars": [{"label": "名称", "value": 100, "display": "100 ms", "color": "#00F5D4"}], "log_scale": false, "callout": "一句话洞察"}
5. "monte_carlo": 概率收敛曲线动画（适合概率/统计类主题）
   payload: {"trials": 400, "target": 0.5, "seed": 7, "y_label": "纵轴说明"}
6. "outro_cta": 结尾金句总结 + 互动引导
   payload: {"bullets": ["要点1", "要点2", "要点3"], "cta": "评论区互动提问"}

要求：
- 总计 4~5 个 scene，总口播字数控制在 160~240 字（约 35~55 秒），节奏紧凑、口语化、有反差感。
- 必须包含字段：slug, series_tag, title, douyin_caption, hashtags(数组), cover_title(可含\\n换行), cover_subtitle, cover_badge, voice("zh-CN-YunxiNeural"), voice_rate("+12%"), aigc_declared(true), scenes(数组)。
- 每个 scene 包含：id, type, headline, subheadline, accent_color(亮色十六进制), narration, payload。
"""


def list_builtin_episodes() -> List[str]:
    if not EPISODES_DIR.exists():
        return []
    return sorted(p.stem for p in EPISODES_DIR.glob("*.json"))


def load_episode_from_file(path: str | Path) -> EpisodeSpec:
    p = Path(path)
    if not p.exists():
        candidate = EPISODES_DIR / f"{path}.json"
        if candidate.exists():
            p = candidate
        else:
            available = ", ".join(list_builtin_episodes())
            raise FileNotFoundError(
                f"Episode file not found: {path}. Built-in episodes: {available}"
            )
    data = json.loads(p.read_text(encoding="utf-8"))
    return EpisodeSpec.from_dict(data)


def generate_episode_with_llm(
    topic: str,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
    model: Optional[str] = None,
) -> EpisodeSpec:
    """Generate a new EpisodeSpec JSON using any OpenAI-compatible chat API
    (DeepSeek, Qwen/DashScope, OpenAI, Gemini OpenAI endpoint, Ollama, etc.)."""
    key = api_key or os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    url = (
        base_url
        or os.getenv("LLM_BASE_URL")
        or os.getenv("OPENAI_BASE_URL")
        or "https://api.deepseek.com/v1"
    ).rstrip("/")
    mdl = model or os.getenv("LLM_MODEL") or "deepseek-chat"

    if not key:
        raise RuntimeError(
            "未检测到 LLM_API_KEY（或 OPENAI_API_KEY）。"
            "零成本模式下请使用内置剧本：--episode sorting_battle 或 --episode coin_flip_illusion"
        )

    endpoint = f"{url}/chat/completions"
    body = {
        "model": mdl,
        "temperature": 0.7,
        "messages": [
            {"role": "system", "content": LLM_SYSTEM_PROMPT},
            {"role": "user", "content": f"请为以下抖音短视频主题生成分镜 JSON：{topic}"},
        ],
    }

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = json.loads(resp.read().decode("utf-8"))

    content = raw["choices"][0]["message"]["content"].strip()
    # Strip optional markdown code fences
    match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", content, re.DOTALL)
    json_str = match.group(1) if match else content
    data = json.loads(json_str)
    return EpisodeSpec.from_dict(data)
