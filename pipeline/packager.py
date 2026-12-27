from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from .schema import EpisodeSpec
from .tts_engine import SceneAudioResult


def _fmt_srt_time(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    hh = ms // 3600000
    ms %= 3600000
    mm = ms // 60000
    ms %= 60000
    ss = ms // 1000
    ms %= 1000
    return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"


def write_srt(audio_results: List[SceneAudioResult], out_srt: Path) -> Path:
    lines: List[str] = []
    idx = 1
    offset = 0.0
    for aud in audio_results:
        for cap in aud.captions:
            lines.append(str(idx))
            lines.append(f"{_fmt_srt_time(offset + cap.start)} --> {_fmt_srt_time(offset + cap.end)}")
            lines.append(cap.text)
            lines.append("")
            idx += 1
        offset += aud.duration
    out_srt.write_text("\n".join(lines), encoding="utf-8")
    return out_srt


def concat_voiceovers(audio_results: List[SceneAudioResult], out_wav: Path) -> Path:
    concat_list = out_wav.parent / "voice_concat.txt"
    concat_list.write_text(
        "\n".join(f"file '{a.audio_path.resolve()}'" for a in audio_results) + "\n",
        encoding="utf-8",
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-c",
            "copy",
            str(out_wav),
        ],
        check=True,
    )
    return out_wav


def mux_final_video(
    video_only_mp4: Path,
    voice_wav: Path,
    bgm_wav: Path,
    final_mp4: Path,
    episode: EpisodeSpec,
) -> Path:
    """Mux H.264 9:16 video + voiceover + ducked procedural BGM, embedding AIGC metadata."""
    aigc_meta = json.dumps(
        {
            "AIGC": {
                "Label": "1" if episode.aigc_declared else "0",
                "ContentProducer": "douyin-video-pipeline",
                "ProduceID": f"{episode.slug}-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}",
            }
        },
        ensure_ascii=False,
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-i",
        str(video_only_mp4),
        "-i",
        str(voice_wav),
        "-i",
        str(bgm_wav),
        "-filter_complex",
        "[1:a]volume=1.05[vo];[2:a]volume=0.16[bg];[vo][bg]amix=inputs=2:duration=first:dropout_transition=2,dynaudnorm=f=150:g=15[aout]",
        "-map",
        "0:v:0",
        "-map",
        "[aout]",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        "-metadata",
        f"title={episode.title}",
        "-metadata",
        f"comment={aigc_meta}",
        "-metadata",
        f"description={episode.douyin_caption}",
        str(final_mp4),
    ]
    subprocess.run(cmd, check=True)
    return final_mp4


def write_publish_bundle(
    out_dir: Path,
    episode: EpisodeSpec,
    final_mp4: Path,
    cover_jpg: Path,
    srt_path: Path,
    duration: float,
    tts_engines: List[str],
) -> Path:
    """Write meta.json (consumed by douyin_uploader.py) and a human checklist."""
    meta = {
        "slug": episode.slug,
        "title": episode.title,
        "caption": episode.douyin_caption,
        "hashtags": episode.hashtags,
        "video_file": final_mp4.name,
        "cover_file": cover_jpg.name,
        "srt_file": srt_path.name,
        "resolution": "1080x1920",
        "aspect_ratio": "9:16",
        "duration_seconds": round(duration, 2),
        "aigc_declared": episode.aigc_declared,
        "tts_engines_used": sorted(set(tts_engines)),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    meta_path = out_dir / "meta.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    tags_str = " ".join(f"#{t.lstrip('#')}" for t in episode.hashtags)
    checklist = f"""=== 抖音发布包检查清单 ===
视频文件: {final_mp4.name} ({round(duration, 1)}s, 1080x1920 9:16)
封面图片: {cover_jpg.name}
字幕文件: {srt_path.name} (已硬烧录至视频安全区)

【建议标题/正文】
{episode.douyin_caption} {tags_str}

【2026 合规检查】
1. 作品声明：请确认在抖音发布页勾选「内容由AI生成」（AIGC 元数据已自动写入 MP4 容器）。
2. 审片建议：先用本地播放器快进看一遍成片节奏和字幕是否无错字。
3. 发布命令（本机运行）：
   - 仅上传并存草稿箱（最稳推荐）：
     python uploader/douyin_uploader.py --upload "{out_dir}" --draft
   - 上传并设定定时发布：
     python uploader/douyin_uploader.py --upload "{out_dir}" --schedule "2026-12-28 19:00"
"""
    (out_dir / "publish_checklist.txt").write_text(checklist, encoding="utf-8")
    return meta_path
