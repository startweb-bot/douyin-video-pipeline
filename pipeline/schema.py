from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class SceneSpec:
    """Single storyboard scene in a 9:16 vertical short video."""

    id: str
    type: str  # hook_card | code_race | sort_battle | bar_chart | monte_carlo | outro_cta
    narration: str
    headline: str = ""
    subheadline: str = ""
    accent_color: str = "#00F5D4"
    duration_hint: float = 0.0  # 0 = auto from TTS audio duration
    payload: Dict[str, Any] = field(default_factory=dict)


@dataclass
class EpisodeSpec:
    """Complete episode definition used by TTS, renderer, and Douyin packager."""

    slug: str
    series_tag: str
    title: str
    douyin_caption: str
    hashtags: List[str]
    cover_title: str
    cover_subtitle: str
    cover_badge: str = "代码可视化"
    voice: str = "zh-CN-YunxiNeural"
    voice_rate: str = "+12%"
    aigc_declared: bool = True
    scenes: List[SceneSpec] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "EpisodeSpec":
        scenes = [
            SceneSpec(
                id=s.get("id", f"scene_{i+1}"),
                type=s["type"],
                narration=s["narration"],
                headline=s.get("headline", ""),
                subheadline=s.get("subheadline", ""),
                accent_color=s.get("accent_color", "#00F5D4"),
                duration_hint=float(s.get("duration_hint", 0.0)),
                payload=s.get("payload", {}),
            )
            for i, s in enumerate(data.get("scenes", []))
        ]
        return cls(
            slug=data["slug"],
            series_tag=data.get("series_tag", "代码实验室"),
            title=data["title"],
            douyin_caption=data.get("douyin_caption", data["title"]),
            hashtags=list(data.get("hashtags", ["编程", "算法可视化", "程序员"])),
            cover_title=data.get("cover_title", data["title"]),
            cover_subtitle=data.get("cover_subtitle", ""),
            cover_badge=data.get("cover_badge", "代码可视化"),
            voice=data.get("voice", "zh-CN-YunxiNeural"),
            voice_rate=data.get("voice_rate", "+12%"),
            aigc_declared=bool(data.get("aigc_declared", True)),
            scenes=scenes,
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "slug": self.slug,
            "series_tag": self.series_tag,
            "title": self.title,
            "douyin_caption": self.douyin_caption,
            "hashtags": self.hashtags,
            "cover_title": self.cover_title,
            "cover_subtitle": self.cover_subtitle,
            "cover_badge": self.cover_badge,
            "voice": self.voice,
            "voice_rate": self.voice_rate,
            "aigc_declared": self.aigc_declared,
            "scenes": [
                {
                    "id": s.id,
                    "type": s.type,
                    "narration": s.narration,
                    "headline": s.headline,
                    "subheadline": s.subheadline,
                    "accent_color": s.accent_color,
                    "duration_hint": s.duration_hint,
                    "payload": s.payload,
                }
                for s in self.scenes
            ],
        }
