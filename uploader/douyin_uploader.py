#!/usr/bin/env python3
"""
抖音创作者服务平台（creator.douyin.com）本机半自动上传脚本（Playwright）。

设计原则（安全与合规优先）：
1. 必须在用户本机常用网络环境下、以【有头浏览器模式 (headless=False)】运行，降低风控风险。
2. 绝不尝试绕过登录、短信验证或滑块人机校验；如遇风控弹窗，脚本会暂停并提示你在浏览器中手动完成。
3. 默认采用 --draft（存草稿 / 停留等待人工确认）模式，避免 AI 成片未审片直接发出。
4. 自动尝试勾选「内容由AI生成」合规声明（如前端改版未定位到开关，会明确提醒你手动勾选）。

使用方式：
  第一步（首次登录，保存本机浏览器会话）：
    python uploader/douyin_uploader.py --login

  第二步（上传生成的成品包，默认停留让你预览并手动点击发布/存草稿）：
    python uploader/douyin_uploader.py --upload output/sorting_battle --draft

  可选：自动点击存草稿 / 设定定时发布：
    python uploader/douyin_uploader.py --upload output/sorting_battle --schedule "2026-12-28 19:00"
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, sync_playwright

CREATOR_HOME_URL = "https://creator.douyin.com/"
CREATOR_UPLOAD_URL = "https://creator.douyin.com/creator-micro/content/upload"
DEFAULT_PROFILE_DIR = Path(__file__).resolve().parent / ".browser_profile"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="抖音创作者服务平台本机上传助手（Playwright 有头模式，合规安全优先）"
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--login",
        action="store_true",
        help="打开可见浏览器前往抖音创作者中心扫码/短信登录，并持久化本机登录态",
    )
    mode.add_argument(
        "--upload",
        type=str,
        help="指定流水线生成的成品目录（包含 video.mp4, cover.jpg, meta.json）",
    )
    parser.add_argument(
        "--profile-dir",
        type=str,
        default=str(DEFAULT_PROFILE_DIR),
        help="本机 Chromium 持久化用户目录（保留固定指纹与登录态）",
    )
    parser.add_argument(
        "--chrome-channel",
        type=str,
        default="",
        help="可选：使用本机已安装的浏览器（如 chrome 或 msedge），留空使用 Playwright 内置 Chromium",
    )
    parser.add_argument(
        "--draft",
        action="store_true",
        help="上传并填写完成后尝试保存为草稿，或停留在页面等你确认（最稳妥）",
    )
    parser.add_argument(
        "--schedule",
        type=str,
        default="",
        help='设置定时发布时间，格式如 "2026-12-28 19:00"（需在未来 2 小时至 14 天内）',
    )
    parser.add_argument(
        "--auto-confirm",
        action="store_true",
        help="自动点击最终「发布」按钮（未传此参数时，脚本会在最后一步暂停由你肉眼核验后手动点发布）",
    )
    return parser.parse_args()


def launch_persistent_browser(playwright, profile_dir: Path, channel: str = ""):
    profile_dir.mkdir(parents=True, exist_ok=True)
    kwargs = dict(
        user_data_dir=str(profile_dir),
        headless=False,  # 强烈建议始终保持有头模式，降低平台风控概率
        viewport={"width": 1360, "height": 900},
        locale="zh-CN",
        timezone_id="Asia/Shanghai",
        args=["--disable-blink-features=AutomationControlled"],
    )
    if channel:
        kwargs["channel"] = channel
    context = playwright.chromium.launch_persistent_context(**kwargs)
    page = context.pages[0] if context.pages else context.new_page()
    return context, page


def is_logged_in(page: Page) -> bool:
    url = page.url
    if "creator-micro" in url and "login" not in url:
        return True
    # 尝试检测创作者后台典型侧边栏/发布入口元素
    for selector in [
        "text=发布作品",
        "text=作品管理",
        "text=数据中心",
        "text=高清发布",
    ]:
        try:
            if page.locator(selector).first.is_visible(timeout=1500):
                return True
        except Exception:
            continue
    return False


def wait_for_manual_login(page: Page, timeout_sec: int = 300) -> None:
    print("\n🔐 请在弹出的浏览器窗口中完成抖音创作者中心登录（扫码或手机号验证）。")
    print("   登录成功后进入创作者首页，脚本会自动检测到并继续...\n")
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        if is_logged_in(page):
            print("✅ 已检测到登录成功！登录态已自动持久化到本机浏览器目录。")
            return
        time.sleep(2)
    raise TimeoutError("等待登录超时，请重新运行 --login。")


def do_login(profile_dir: Path, channel: str) -> int:
    with sync_playwright() as p:
        context, page = launch_persistent_browser(p, profile_dir, channel)
        try:
            page.goto(CREATOR_HOME_URL, wait_until="domcontentloaded", timeout=60000)
            time.sleep(2)
            if is_logged_in(page):
                print("✅ 当前本机目录已处于登录状态，无需重复登录。")
            else:
                wait_for_manual_login(page)
            time.sleep(2)
        finally:
            context.close()
    return 0


def fill_caption_and_hashtags(page: Page, title: str, caption: str, hashtags: List[str]) -> None:
    """Fill Douyin title + description + hashtags with resilient selector fallbacks."""
    # 1. 尝试填写作品标题输入框（部分版本有独立标题框，限制 30 字）
    title_selectors = [
        'input[placeholder*="填写作品标题"]',
        'input[placeholder*="好的作品标题"]',
        'input[placeholder*="标题"]',
    ]
    short_title = title.strip()[:30]
    for sel in title_selectors:
        loc = page.locator(sel).first
        try:
            if loc.is_visible(timeout=2000):
                loc.click()
                loc.fill(short_title)
                print(f"📝 已填入作品标题: {short_title}")
                break
        except Exception:
            continue

    # 2. 填写正文与话题标签（Draft.js / ProseMirror / contenteditable 区域）
    editor_selectors = [
        '.zone-container[contenteditable="true"]',
        'div[data-placeholder*="作品简介"]',
        'div[data-placeholder*="添加作品简介"]',
        'div[contenteditable="true"]',
    ]
    editor = None
    for sel in editor_selectors:
        loc = page.locator(sel).first
        try:
            if loc.is_visible(timeout=2500):
                editor = loc
                break
        except Exception:
            continue

    if editor is None:
        print("⚠️ 未自动定位到简介输入框（可能是抖音后台改版），请在浏览器中手动粘贴文案。")
        return

    editor.click()
    time.sleep(0.4)
    page.keyboard.insert_text(caption.strip() + " ")
    time.sleep(0.4)

    for tag in hashtags[:5]:  # 抖音建议精选 3~5 个垂直话题
        clean_tag = tag.lstrip("#").strip()
        if not clean_tag:
            continue
        page.keyboard.type(f"#{clean_tag}", delay=45)
        time.sleep(0.8)
        # 按空格/回车确认话题气泡
        page.keyboard.press("Space")
        time.sleep(0.4)
    print(f"🏷️ 已填入简介与 {min(5, len(hashtags))} 个话题标签。")


def try_declare_aigc(page: Page) -> bool:
    """Attempt to toggle Douyin's mandatory '内容由AI生成' disclosure switch."""
    print("🤖 正在查找「作品声明 / 内容由AI生成」合规选项...")
    # 先滚动页面以便下方声明区进入视图
    page.mouse.wheel(0, 900)
    time.sleep(0.8)

    # 第一步：有些版本需先点击“添加声明”或“自主声明”
    for trigger in ["text=自主声明", "text=添加声明", "text=作品声明"]:
        try:
            loc = page.locator(trigger).first
            if loc.is_visible(timeout=1500):
                loc.click()
                time.sleep(0.6)
                break
        except Exception:
            continue

    # 第二步：勾选“内容由AI生成” / “疑似AI生成” / “AI生成”
    for label in ["text=内容由AI生成", "text=AI生成", "text=由AI生成"]:
        try:
            loc = page.locator(label).first
            if loc.is_visible(timeout=2000):
                loc.click()
                time.sleep(0.5)
                print("✅ 已尝试勾选「内容由AI生成」合规声明（发布前请再次肉眼确认）。")
                return True
        except Exception:
            continue

    print("⚠️ 未能自动匹配到「内容由AI生成」按钮（后台 UI 可能已更新），请务必在发布前手动勾选！")
    return False


def try_set_schedule(page: Page, schedule_str: str) -> bool:
    """Select Douyin's built-in scheduled publishing (定时发布)."""
    try:
        dt = datetime.strptime(schedule_str.strip(), "%Y-%m-%d %H:%M")
    except ValueError:
        print(f"⚠️ 定时格式错误（应为 YYYY-MM-DD HH:MM）: {schedule_str}")
        return False

    formatted = dt.strftime("%Y-%m-%d %H:%M")
    try:
        sched_radio = page.locator("text=定时发布").first
        sched_radio.click(timeout=3000)
        time.sleep(0.6)
        dt_input = page.locator('input[placeholder*="日期和时间"], input[placeholder*="发布时间"]').first
        dt_input.click(timeout=3000)
        page.keyboard.press("Control+A")
        page.keyboard.press("Meta+A")
        dt_input.fill(formatted)
        page.keyboard.press("Enter")
        print(f"⏰ 已填入定时发布时间: {formatted}")
        return True
    except Exception as exc:
        print(f"⚠️ 自动填写定时发布失败（{exc}），请在浏览器中手动选择时间: {formatted}")
        return False


def do_upload(
    bundle_dir: Path,
    profile_dir: Path,
    channel: str,
    draft_mode: bool,
    schedule_str: str,
    auto_confirm: bool,
) -> int:
    meta_path = bundle_dir / "meta.json"
    if not meta_path.exists():
        print(f"❌ 找不到 {meta_path}，请先运行 run_pipeline.py 生成成品包。")
        return 1

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    video_path = (bundle_dir / meta["video_file"]).resolve()
    cover_path = (bundle_dir / meta["cover_file"]).resolve()
    if not video_path.exists():
        print(f"❌ 找不到视频文件: {video_path}")
        return 1

    print("=" * 60)
    print(f"🎬 准备上传抖音成品包: {bundle_dir}")
    print(f"   视频: {video_path.name} ({meta.get('duration_seconds')}s, {meta.get('resolution')})")
    print(f"   封面: {cover_path.name}")
    print(f"   AI声明: {'是（必填）' if meta.get('aigc_declared', True) else '否'}")
    print("=" * 60)

    with sync_playwright() as p:
        context, page = launch_persistent_browser(p, profile_dir, channel)
        try:
            page.goto(CREATOR_UPLOAD_URL, wait_until="domcontentloaded", timeout=60000)
            time.sleep(2.5)

            if not is_logged_in(page):
                print("⚠️ 登录态已失效或尚未登录。")
                wait_for_manual_login(page)
                page.goto(CREATOR_UPLOAD_URL, wait_until="domcontentloaded", timeout=60000)
                time.sleep(2)

            # 1. 上传视频文件
            print("⬆️ 正在选择并上传视频文件...")
            file_input = page.locator('input[type="file"][accept*="video"], input[type="file"]').first
            file_input.set_input_files(str(video_path))

            # 2. 等待跳转到发布信息编辑页（最多等待 120s；若触发验证码则由用户手动处理）
            print("⏳ 等待抖音后台上传与转码进入编辑页面...")
            try:
                page.wait_for_selector(
                    'div[contenteditable="true"], text=重新上传, text=作品标题, text=发布设置',
                    timeout=120000,
                )
            except PlaywrightTimeoutError:
                print("⚠️ 等待编辑页超时（可能触发了风控验证或网络较慢）。请在浏览器中确认页面状态后按回车继续...")
                input("按 Enter 继续...")

            time.sleep(2.0)

            # 3. 填入标题、正文与话题标签
            fill_caption_and_hashtags(
                page=page,
                title=meta.get("title", ""),
                caption=meta.get("caption", ""),
                hashtags=meta.get("hashtags", []),
            )

            # 4. 尝试勾选「内容由AI生成」
            if meta.get("aigc_declared", True):
                try_declare_aigc(page)

            # 5. 如指定了定时发布，填写定时时间
            if schedule_str:
                try_set_schedule(page, schedule_str)

            # 6. 最终动作：默认安全停留在浏览器由人工确认
            print("\n" + "=" * 60)
            print("👀 所有可自动化的表单项已处理完毕！请你在打开的浏览器里做最后 10 秒核验：")
            print(f"   1) 如需自定义封面，可点击「选择封面」上传: {cover_path}")
            print("   2) 确认已勾选「内容由AI生成」声明")
            print("   3) 检查视频预览、标题、话题与发布时间无误")
            print("=" * 60)

            if draft_mode and auto_confirm:
                try:
                    page.locator("button:has-text('暂存离开'), button:has-text('存草稿')").first.click(timeout=4000)
                    print("💾 已点击保存草稿。")
                    time.sleep(3)
                except Exception:
                    print("⚠️ 未找到自动存草稿按钮，请在浏览器中手动点击「暂存离开 / 存草稿」。")
                    input("操作完成后按 Enter 关闭浏览器...")
            elif auto_confirm and not draft_mode:
                try:
                    page.locator("button:has-text('发布')").last.click(timeout=5000)
                    print("🚀 已点击发布！请观察浏览器是否弹出二次验证，确认发布成功后再关闭。")
                    input("确认页面提示发布成功后，按 Enter 关闭浏览器...")
                except Exception as exc:
                    print(f"⚠️ 自动点击发布失败（{exc}），请手动点击发布。")
                    input("手动发布完成后按 Enter 关闭浏览器...")
            else:
                print("✋ 当前为安全人工确认模式（未传 --auto-confirm）。")
                print("   请在浏览器中手动点击「存草稿」或「发布」，完成后回到终端按 Enter 关闭浏览器。")
                input("\n确认完成后按 Enter 退出...")

        finally:
            context.close()
    return 0


def main() -> int:
    args = parse_args()
    profile_dir = Path(args.profile_dir).expanduser().resolve()
    if args.login:
        return do_login(profile_dir=profile_dir, channel=args.chrome_channel)
    return do_upload(
        bundle_dir=Path(args.upload).expanduser().resolve(),
        profile_dir=profile_dir,
        channel=args.chrome_channel,
        draft_mode=args.draft or (not args.auto_confirm and not args.schedule),
        schedule_str=args.schedule,
        auto_confirm=args.auto_confirm,
    )


if __name__ == "__main__":
    sys.exit(main())
