#!/usr/bin/env python3
"""Main CLI entry point for the 9:16 Data/Code Short Video Automation Pipeline.

Supports both standalone generation AND one-command end-to-end generation + local Douyin upload:
  python run_pipeline.py --episode sorting_battle --upload-douyin --draft --chrome-channel chrome
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

from pipeline.bgm_synth import synthesize_tech_bgm
from pipeline.packager import concat_voiceovers, mux_final_video, write_publish_bundle, write_srt
from pipeline.renderer import FontManager, VideoRenderer
from pipeline.script_generator import (
    generate_episode_with_llm,
    list_builtin_episodes,
    load_episode_from_file,
)
from pipeline.tts_engine import synthesize_scene_audio


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="零成本/低成本 9:16 数据与代码趣味动画短视频自动生成 & 本机抖音上传流水线"
    )
    src = parser.add_mutually_exclusive_group()
    src.add_argument(
        "--episode",
        default="sorting_battle",
        help=f"内置剧本名或 JSON 文件路径（内置: {', '.join(list_builtin_episodes())}）",
    )
    src.add_argument(
        "--topic",
        help="使用 OpenAI 兼容 LLM API 根据主题自动生成新分镜（需配置 LLM_API_KEY）",
    )
    parser.add_argument(
        "--out-dir",
        default="output",
        help="输出根目录（默认: output/<slug>/）",
    )
    parser.add_argument(
        "--voice",
        default=None,
        help="覆盖默认 Edge-TTS 音色（如 zh-CN-YunxiNeural / zh-CN-XiaoxiaoNeural）",
    )
    parser.add_argument(
        "--offline-tts",
        action="store_true",
        help="跳过在线 Edge-TTS，直接使用离线节拍占位音轨（无网环境调试用）",
    )
    parser.add_argument(
        "--keep-temp",
        action="store_true",
        help="保留中间分镜音频与无声视频文件以便调试",
    )

    # End-to-end local Douyin upload flags
    up = parser.add_argument_group("本机一键上传到抖音（生成完成后自动衔接）")
    up.add_argument(
        "--upload-douyin",
        action="store_true",
        help="生成完成后自动调用本机浏览器上传到抖音创作者后台",
    )
    up.add_argument("--account", default="default", help="本机抖音账号别名（默认: default）")
    up.add_argument("--chrome-channel", default="chrome", help="本机浏览器通道（默认: chrome）")
    up.add_argument("--cdp-url", default="", help="可选：连接已开启远程调试的真实 Chrome（如 http://127.0.0.1:9222）")
    up.add_argument("--draft", action="store_true", help="上传后存草稿 / 安全停留等待确认（推荐）")
    up.add_argument("--schedule", default="", help='定时发布时间，如 "2026-12-28 19:00"')
    up.add_argument("--auto-confirm", action="store_true", help="自动点击最终发布/存草稿按钮")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    t0 = time.perf_counter()

    # 1. Load or generate storyboard script
    if args.topic:
        print(f"[1/5] 正在调用 LLM 生成主题分镜: {args.topic}")
        episode = generate_episode_with_llm(args.topic)
    else:
        print(f"[1/5] 加载内置/本地剧本: {args.episode}")
        episode = load_episode_from_file(args.episode)

    if args.voice:
        episode.voice = args.voice

    bundle_dir = Path(args.out_dir) / episode.slug
    temp_dir = bundle_dir / "_tmp"
    preview_dir = bundle_dir / "preview_frames"
    bundle_dir.mkdir(parents=True, exist_ok=True)
    temp_dir.mkdir(parents=True, exist_ok=True)

    (bundle_dir / "storyboard.json").write_text(
        json.dumps(episode.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 2. Synthesize per-scene TTS voiceovers & subtitle timings
    print(f"[2/5] 正在合成配音（音色: {episode.voice}, 共 {len(episode.scenes)} 个场景）...")
    audio_results = []
    boundaries = []
    cursor = 0.0
    for scene in episode.scenes:
        boundaries.append(cursor)
        res = synthesize_scene_audio(
            scene_id=scene.id,
            narration=scene.narration,
            out_dir=temp_dir / "tts",
            voice=episode.voice,
            rate=episode.voice_rate,
            min_duration=scene.duration_hint,
            prefer_offline=args.offline_tts,
        )
        audio_results.append(res)
        cursor += res.duration
        print(f"      - {scene.id} ({scene.type}): {res.duration:.2f}s [{res.engine}]")

    total_duration = cursor
    print(f"      总时长预计: {total_duration:.2f}s")

    # 3. Synthesize royalty-free procedural tech BGM + scene transition chimes
    print("[3/5] 正在生成无版权程序化科技感 BGM 与转场音效...")
    bgm_wav = synthesize_tech_bgm(
        total_duration=total_duration,
        scene_boundaries=boundaries,
        out_wav=temp_dir / "bgm.wav",
    )
    voice_wav = concat_voiceovers(audio_results, temp_dir / "voice_all.wav")

    # 4. Render 1080x1920 (9:16) 30fps procedural animation & cover image
    print("[4/5] 正在渲染 1080x1920 (9:16) 30fps 动画视频与高点击率封面...")
    fonts = FontManager()
    renderer = VideoRenderer(episode, fonts)
    video_only_mp4 = temp_dir / "video_only.mp4"
    renderer.render_video_stream(
        audio_results=audio_results,
        out_video_mp4=video_only_mp4,
        preview_frames_dir=preview_dir,
    )
    cover_jpg = renderer.render_cover(bundle_dir / "cover.jpg")

    # 5. Mux final MP4 + embed AIGC metadata + write Douyin publishing kit
    print("[5/5] 正在混音封装最终成品并写入 AIGC 合规元数据...")
    final_mp4 = bundle_dir / "video.mp4"
    mux_final_video(
        video_only_mp4=video_only_mp4,
        voice_wav=voice_wav,
        bgm_wav=bgm_wav,
        final_mp4=final_mp4,
        episode=episode,
    )
    srt_path = write_srt(audio_results, bundle_dir / "subtitles.srt")
    meta_path = write_publish_bundle(
        out_dir=bundle_dir,
        episode=episode,
        final_mp4=final_mp4,
        cover_jpg=cover_jpg,
        srt_path=srt_path,
        duration=total_duration,
        tts_engines=[a.engine for a in audio_results],
    )

    if not args.keep_temp and temp_dir.exists():
        shutil.rmtree(temp_dir)

    elapsed = time.perf_counter() - t0
    size_mb = final_mp4.stat().st_size / (1024 * 1024)
    print("\n" + "=" * 60)
    print(f"✅ 成品生成完成！耗时 {elapsed:.1f}s")
    print(f"   视频成品: {final_mp4.resolve()} ({size_mb:.2f} MB, {total_duration:.1f}s)")
    print(f"   封面图片: {cover_jpg.resolve()}")
    print(f"   发布配置: {meta_path.resolve()}")
    print("=" * 60)

    # Optional Step 6: Immediately chain into local Douyin upload
    if args.upload_douyin:
        print("\n[6/6] 正在自动衔接本机抖音创作者后台上传流程...")
        from uploader.douyin_uploader import upload_bundle

        return upload_bundle(
            bundle_dir=bundle_dir,
            account=args.account,
            channel=args.chrome_channel,
            cdp_url=args.cdp_url,
            draft_mode=args.draft or (not args.auto_confirm and not args.schedule),
            schedule_str=args.schedule,
            auto_confirm=args.auto_confirm,
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
