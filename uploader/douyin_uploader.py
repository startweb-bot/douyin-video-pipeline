#!/usr/bin/env python3
"""
抖音创作者服务平台（creator.douyin.com）本机上传助手（Playwright）。

2026 实战加固特性：
1. 支持两种最稳登录模式：
   - 默认有头持久化模式（--chrome-channel chrome，复用本机 Chrome 与持久化目录）；
   - 真实浏览器 CDP 接管模式（--cdp-url http://127.0.0.1:9222，直接连接你日常已登录的真实 Chrome，
     彻底规避自动化指纹导致的「该二维码异常」问题）。
2. 基于 Cookie（sessionid / sessionid_ss / sid_tt）+ 页面状态双检测，避免 SPA 页面跳转误判。
3. 支持 --check 会话体检、多账号 --account 隔离、自动上传 9:16 封面 cover.jpg、等待转码完成、
   填入标题/简介/话题、尝试勾选「内容由AI生成」、支持定时发布与默认安全人工确认模式。
4. 合规底线：绝不尝试绕过验证码或短信验证；遇到风控弹窗会暂停，由你在可见浏览器中手动完成。

常用命令：
  1) 首次本机扫码登录：
     python uploader/douyin_uploader.py --login --chrome-channel chrome

  2) 检查登录态是否有效：
     python uploader/douyin_uploader.py --check --chrome-channel chrome

  3) 上传成品包（默认安全停留在确认页，供你最后 10 秒核验后点击发布/存草稿）：
     python uploader/douyin_uploader.py --upload demos/sorting_battle --draft --chrome-channel chrome

  4) 连接已打开的真实 Chrome（先用 --remote-debugging-port=9222 启动 Chrome）：
     python uploader/douyin_uploader.py --upload demos/sorting_battle --cdp-url http://127.0.0.1:9222 --draft
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

from playwright.sync_api import BrowserContext, Page, TimeoutError as PlaywrightTimeoutError, sync_playwright

CREATOR_HOME_URL = "https://creator.douyin.com/"
CREATOR_UPLOAD_URL = "https://creator.douyin.com/creator-micro/content/upload"
PROFILES_ROOT = Path(__file__).resolve().parent / ".profiles"


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="抖音创作者服务平台本机上传助手（有头模式 / CDP 真实浏览器，安全合规优先）"
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--login",
        action="store_true",
        help="打开可见浏览器前往抖音创作者中心扫码/手机号登录，并持久化本机登录态",
    )
    mode.add_argument(
        "--check",
        action="store_true",
        help="检查当前账号的本机登录态（Cookie）是否依然有效",
    )
    mode.add_argument(
        "--upload",
        type=str,
        help="指定单个成品包目录（包含 video.mp4, cover.jpg, meta.json）",
    )
    mode.add_argument(
        "--upload-batch",
        nargs="+",
        type=str,
        help="批量上传多个成品包目录（配合 --cdp-url 会在真实 Chrome 中逐个打开并填好发布页）",
    )
    parser.add_argument(
        "--account",
        type=str,
        default="default",
        help="本地账号别名（多账号隔离持久化目录，默认: default）",
    )
    parser.add_argument(
        "--profile-dir",
        type=str,
        default="",
        help="自定义浏览器持久化目录（留空则使用 uploader/.profiles/<account>）",
    )
    parser.add_argument(
        "--chrome-channel",
        type=str,
        default="",
        help="推荐使用本机真实浏览器通道（如 chrome 或 msedge）；留空使用 Playwright 内置 Chromium",
    )
    parser.add_argument(
        "--cdp-url",
        type=str,
        default="",
        help="可选：通过 CDP 接管已打开的真实 Chrome（例如 http://127.0.0.1:9222）",
    )
    parser.add_argument(
        "--draft",
        action="store_true",
        help="存草稿 / 安全停留模式（默认推荐）",
    )
    parser.add_argument(
        "--schedule",
        type=str,
        default="",
        help='定时发布时间，格式 "YYYY-MM-DD HH:MM"（需在未来 2 小时至 14 天内）',
    )
    parser.add_argument(
        "--no-cover",
        action="store_true",
        help="跳过自动上传 cover.jpg 自定义封面",
    )
    parser.add_argument(
        "--auto-confirm",
        action="store_true",
        help="自动点击最终「暂存离开 / 发布」按钮（未传时会在最后一步暂停让你人工点确认）",
    )
    parser.add_argument(
        "--non-interactive",
        action="store_true",
        help="非交互终端模式（如从本地 Web Studio 启动时使用，避免阻塞在 input()）",
    )
    return parser.parse_args(argv)


def resolve_profile_dir(account: str, custom_dir: str = "") -> Path:
    if custom_dir:
        return Path(custom_dir).expanduser().resolve()
    safe_acc = "".join(c if c.isalnum() or c in "-_" else "_" for c in account.strip()) or "default"
    return (PROFILES_ROOT / safe_acc).resolve()


def open_browser(
    playwright,
    profile_dir: Path,
    channel: str = "",
    cdp_url: str = "",
) -> Tuple[BrowserContext, Page, bool]:
    """Open either a CDP-attached real Chrome or a persistent headed Chromium context.
    Returns (context, page, should_close_context)."""
    if cdp_url:
        print(f"🔌 正在通过 CDP 连接本机真实浏览器: {cdp_url}")
        browser = playwright.chromium.connect_over_cdp(cdp_url)
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()
        return context, page, False

    profile_dir.mkdir(parents=True, exist_ok=True)
    kwargs = dict(
        user_data_dir=str(profile_dir),
        headless=False,
        viewport={"width": 1380, "height": 900},
        locale="zh-CN",
        timezone_id="Asia/Shanghai",
        args=["--disable-blink-features=AutomationControlled"],
    )
    if channel:
        kwargs["channel"] = channel
    try:
        context = playwright.chromium.launch_persistent_context(**kwargs)
    except Exception as exc:
        if channel:
            print(f"⚠️ 未能启动本机通道 '{channel}' ({exc})，自动回退到 Playwright 内置 Chromium...")
            kwargs.pop("channel", None)
            context = playwright.chromium.launch_persistent_context(**kwargs)
        else:
            raise
    page = context.pages[0] if context.pages else context.new_page()
    return context, page, True


DOUYIN_AUTH_COOKIE_NAMES = {"sessionid", "sessionid_ss"}

UNAUTH_INDICATORS = [
    "text=扫码登录",
    "text=验证码登录",
    "text=手机号登录",
    "text=立即登录",
    "text=我是创作者",
    "text=登录/注册",
    "text=打开抖音",
    "text=抖音扫码",
]


def find_system_chrome() -> Optional[str]:
    """Locate a genuine installed Chrome/Edge binary on macOS, Windows, or Linux."""
    import os
    import shutil

    local_app = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        # macOS
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        # Windows (system & per-user installs)
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        str(Path(local_app) / "Google" / "Chrome" / "Application" / "chrome.exe") if local_app else "",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        str(Path(local_app) / "Microsoft" / "Edge" / "Application" / "msedge.exe") if local_app else "",
        # Linux
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ]
    for path in candidates:
        if path and Path(path).exists():
            return path
    for cmd in ("google-chrome", "chromium", "chrome", "msedge"):
        found = shutil.which(cmd)
        if found:
            return found
    return None


def launch_real_chrome(
    port: int = 9222,
    account: str = "default",
    start_url: str = CREATOR_HOME_URL,
) -> Tuple[bool, str]:
    """Launch a genuine standalone Chrome/Edge with remote-debugging-port and an isolated
    --user-data-dir so it never collides with an already-open session and works on Chrome 136+."""
    import subprocess
    import urllib.request

    # If CDP port is already responding, reuse it directly
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1.5) as resp:
            if resp.status == 200:
                return True, f"已检测到本机真实浏览器调试端口 http://127.0.0.1:{port} 正在运行，可直接登录或上传。"
    except Exception:
        pass

    chrome_bin = find_system_chrome()
    if not chrome_bin:
        return False, "未在本机找到 Chrome / Edge 浏览器，请先安装 Google Chrome 或 Microsoft Edge。"

    safe_acc = "".join(c if c.isalnum() or c in "-_" else "_" for c in account.strip()) or "default"
    data_dir = (Path(__file__).resolve().parent / ".real_chrome_profile" / safe_acc).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        chrome_bin,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={data_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        start_url,
    ]
    popen_kwargs: dict = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    else:
        popen_kwargs["start_new_session"] = True

    subprocess.Popen(cmd, **popen_kwargs)
    return True, f"已启动独立真实浏览器（端口 {port}，目录 {data_dir.name}）。请在弹出的窗口中扫码登录抖音，登录完成后保持该窗口打开，再点击「上传到抖音」！"


def get_found_auth_cookies(context: BrowserContext) -> List[str]:
    try:
        cookies = context.cookies(["https://creator.douyin.com", "https://www.douyin.com"])
    except Exception:
        cookies = context.cookies()
    found = sorted(
        {
            c.get("name", "")
            for c in cookies
            if c.get("name") in DOUYIN_AUTH_COOKIE_NAMES and c.get("value")
        }
    )
    return found


def has_unauth_prompt(page: Page) -> bool:
    for sel in UNAUTH_INDICATORS:
        try:
            if page.locator(sel).first.is_visible(timeout=400):
                return True
        except Exception:
            continue
    return False


def is_logged_in(context: BrowserContext, page: Page) -> bool:
    """Strict login check: requires real Douyin session cookies, logged-in creator-micro URL,
    and absence of login/QR prompts (prevents false positives on the public landing page)."""
    url = (page.url or "").lower()
    if not url or "login" in url or "passport" in url:
        return False

    if has_unauth_prompt(page):
        return False

    auth_cookies = get_found_auth_cookies(context)
    if not auth_cookies:
        return False

    if "/creator-micro/" in url:
        return True

    return False


def wait_for_manual_login(context: BrowserContext, page: Page, timeout_sec: int = 600) -> None:
    print("\n🔐 请在弹出的浏览器窗口中完成抖音创作者中心登录（用手机抖音 App 扫码或手机号验证码）。", flush=True)
    print("   浏览器不会提前自动关闭，请放心扫码并等待进入创作者后台...\n", flush=True)
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        if page.is_closed():
            raise RuntimeError("浏览器窗口已被手动关闭。")
        if is_logged_in(context, page):
            cookies = get_found_auth_cookies(context)
            print(f"✅ 已检测到真实登录成功！（URL: {page.url}, Cookies: {', '.join(cookies)}）", flush=True)
            return
        time.sleep(2)
    raise TimeoutError("等待登录超时（10 分钟），请重新操作。")


def check_login_status(account: str = "default", profile_dir: str = "", channel: str = "", cdp_url: str = "") -> bool:
    pdir = resolve_profile_dir(account, profile_dir)
    if not cdp_url and not pdir.exists():
        print(f"ℹ️ 账号 '{account}' 尚未初始化本机登录目录，请先点击「1. 打开真实 Chrome 扫码登录」。", flush=True)
        return False
    with sync_playwright() as p:
        context, page, should_close = open_browser(p, pdir, channel=channel, cdp_url=cdp_url)
        try:
            page.goto(CREATOR_UPLOAD_URL, wait_until="domcontentloaded", timeout=60000)
            time.sleep(3.5)
            ok = is_logged_in(context, page)
            cookies = get_found_auth_cookies(context)
            print(f"🔎 当前页面: {page.url}", flush=True)
            print(f"🔎 认证 Cookie: {', '.join(cookies) if cookies else '无'}", flush=True)
            if ok:
                print(f"✅ 账号 '{account}' 登录态有效，可直接上传视频！", flush=True)
            else:
                print(f"⚠️ 账号 '{account}' 尚未登录或登录态已失效，请在打开的 Chrome 中扫码登录。", flush=True)
            return ok
        finally:
            if should_close:
                context.close()
            else:
                page.close()


def do_login(account: str = "default", profile_dir: str = "", channel: str = "", cdp_url: str = "") -> int:
    pdir = resolve_profile_dir(account, profile_dir)
    with sync_playwright() as p:
        context, page, should_close = open_browser(p, pdir, channel=channel, cdp_url=cdp_url)
        try:
            page.goto(CREATOR_HOME_URL, wait_until="domcontentloaded", timeout=60000)
            time.sleep(2.5)
            for sel in ["text=我是创作者", "text=立即登录"]:
                try:
                    btn = page.locator(sel).first
                    if btn.is_visible(timeout=1500):
                        btn.click()
                        break
                except Exception:
                    continue
            print("\n🔐 浏览器窗口已打开并保持等待，绝不会提前自动关闭！", flush=True)
            print("   请用抖音 App 扫码登录；看到自己的创作者后台头像后，直接关闭浏览器窗口即可保存登录态。", flush=True)
            # Keep open until user closes the browser window (guaranteed never to vanish mid-scan)
            try:
                page.wait_for_event("close", timeout=0)
            except Exception:
                pass
            print("✅ 登录窗口已关闭，会话已保存到本机目录。", flush=True)
        finally:
            if should_close:
                try:
                    context.close()
                except Exception:
                    pass
    return 0


def _dismiss_overlays(page: Page) -> None:
    """Clear hashtag dropdowns and onboarding tooltips that can intercept clicks."""
    try:
        page.keyboard.press("Escape")
        time.sleep(0.25)
        page.evaluate(
            """() => {
                if (document.activeElement && document.activeElement.blur) {
                    document.activeElement.blur();
                }
                document.querySelectorAll('.shepherd-element, .shepherd-modal-overlay-container').forEach(el => el.remove());
            }"""
        )
    except Exception:
        pass


def wait_for_publish_page(page: Page, timeout_sec: int = 90) -> None:
    """Wait until Douyin transitions from /upload to /post/video or /publish."""
    print("⏳ 等待跳转到抖音视频发布编辑页...", flush=True)
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        url = (page.url or "").lower()
        if "/content/post/video" in url or "/content/publish" in url:
            print(f"📄 已进入发布编辑页: {page.url}", flush=True)
            return
        try:
            if page.locator('input[placeholder*="填写作品标题"], div.zone-container[contenteditable="true"]').first.is_visible(timeout=500):
                print(f"📄 发布表单已出现: {page.url}", flush=True)
                return
        except Exception:
            pass
        time.sleep(0.8)
    print(f"⚠️ 未检测到标准发布页 URL（当前: {page.url}），继续尝试定位表单...", flush=True)


def wait_for_upload_finished(page: Page, timeout_sec: int = 180) -> None:
    """Wait until Douyin finishes uploading & transcoding the video file."""
    print("⏳ 等待视频上传与转码完成（检测「重新上传」标识）...", flush=True)
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            if page.locator('[class^="long-card"] div:has-text("重新上传"), text=重新上传').first.is_visible(timeout=600):
                print("✅ 视频已上传完成！", flush=True)
                return
        except Exception:
            pass
        time.sleep(2.0)
    print("⚠️ 等待「重新上传」超时，继续执行后续步骤。", flush=True)


def fill_caption_and_hashtags(page: Page, title: str, caption: str, hashtags: List[str]) -> None:
    """Fill 2026 Douyin Creator Center title (<=30 chars), description, and #hashtags."""
    # 1. 等待作品标题框渲染（post/video 页在视频上传期间可能延迟 10~40s 才挂载表单）
    short_title = title.strip()[:30]
    title_loc = page.locator(
        'input[placeholder*="填写作品标题"], input[placeholder*="好的作品标题"], input.semi-input[placeholder*="标题"]'
    ).first
    try:
        print("⏳ 等待标题与简介表单渲染...", flush=True)
        title_loc.wait_for(state="visible", timeout=90000)
        title_loc.scroll_into_view_if_needed(timeout=3000)
        title_loc.click()
        title_loc.fill(short_title)
        print(f"📝 已填入作品标题: {short_title}", flush=True)
    except Exception as exc:
        print(f"⚠️ 未自动定位到标题输入框（{exc}），继续尝试填写简介...", flush=True)

    # 2. 定位正文简介与话题编辑器（2026 抖音 DOM: div.zone-container[contenteditable="true"]）
    editor = None
    for sel in [
        'div.zone-container[contenteditable="true"]',
        'div[data-placeholder*="作品简介"]',
        'div[data-placeholder*="添加作品简介"]',
        'div[contenteditable="true"]',
    ]:
        loc = page.locator(sel).first
        try:
            loc.wait_for(state="visible", timeout=15000 if editor is None else 2500)
            editor = loc
            break
        except Exception:
            continue

    if editor is None:
        print("⚠️ 未自动定位到简介输入框（后台 DOM 可能改版），请在浏览器中手动粘贴文案。", flush=True)
        return

    editor.scroll_into_view_if_needed(timeout=3000)
    editor.click()
    time.sleep(0.4)
    # 兼容 macOS (Meta+A) 与 Windows/Linux (Control+A) 清空已有占位内容
    select_all = "Meta+A" if sys.platform == "darwin" else "Control+A"
    page.keyboard.press(select_all)
    page.keyboard.press("Backspace")
    time.sleep(0.25)

    # 先写入正文简介（使用 insert_text 避免中文输入法丢字）
    if caption and caption.strip():
        page.keyboard.insert_text(caption.strip())
        time.sleep(0.35)
        print("📝 已填入作品简介正文。", flush=True)

    # 再逐个写入 #话题 标签
    written_tags = 0
    for tag in (hashtags or [])[:5]:
        clean_tag = tag.lstrip("#").strip()
        if not clean_tag:
            continue
        page.keyboard.insert_text(f" #{clean_tag}")
        time.sleep(0.75)
        page.keyboard.press("Space")
        time.sleep(0.35)
        written_tags += 1

    # 收起话题联想浮层，避免遮挡后续封面/自主声明点击
    _dismiss_overlays(page)
    print(f"🏷️ 已填入 {written_tags} 个话题标签。", flush=True)


def try_upload_cover(page: Page, cover_path: Path) -> bool:
    """Attempt to upload the 9:16 vertical cover image (cover.jpg)."""
    if not cover_path.exists():
        return False
    print(f"🖼️ 正在尝试自动上传竖屏封面: {cover_path.name}", flush=True)
    _dismiss_overlays(page)
    try:
        # 1. 点击「选择封面 / 编辑封面 / 设置竖封面」打开弹窗
        opened = False
        for sel in ["text=选择封面", "text=编辑封面", "text=设置竖封面", "text=设置封面"]:
            loc = page.locator(sel).first
            try:
                if loc.is_visible(timeout=2000):
                    loc.scroll_into_view_if_needed(timeout=2000)
                    loc.click(force=True)
                    opened = True
                    time.sleep(1.5)
                    break
            except Exception:
                continue
        if not opened:
            print("ℹ️ 未找到「选择封面 / 编辑封面」入口，可在发布页手动上传封面。", flush=True)
            return False

        # 2. 切到「上传封面」标签（如存在）
        try:
            tab = page.locator("text=上传封面").first
            if tab.is_visible(timeout=2500):
                tab.click(force=True)
                time.sleep(1.0)
        except Exception:
            pass

        # 3. 精准定位「点击上传文件」拖拽区内的图片 file input（避开 AI 参考图 input）
        img_input = None
        drag_area = page.locator(".semi-upload-drag-area").filter(has_text="点击上传文件").first
        if drag_area.count() > 0:
            cand = drag_area.locator("..").locator('input[type="file"]').first
            if cand.count() > 0:
                img_input = cand
        if img_input is None:
            img_input = page.locator('input.semi-upload-hidden-input[accept*="image"], input[type="file"][accept*="image"]').last

        img_input.set_input_files(str(cover_path))
        time.sleep(2.5)

        # 4. 点击弹窗「完成 / 确定」
        for done_sel in [
            ".semi-modal-content button:has-text('完成')",
            "button.semi-button-primary:has-text('完成')",
            "button:has-text('完成')",
            "button:has-text('确定')",
        ]:
            btn = page.locator(done_sel).last
            try:
                if btn.is_visible(timeout=2500):
                    btn.click(force=True)
                    time.sleep(1.2)
                    print("✅ 已自动上传并应用自定义封面！", flush=True)
                    return True
            except Exception:
                continue

        print("ℹ️ 封面图已选择，如弹窗未自动关闭请手动点击「完成」。", flush=True)
        return True
    except Exception as exc:
        print(f"⚠️ 自动上传封面跳过（{exc}），你可以在浏览器中手动上传: {cover_path}", flush=True)
        return False


def try_declare_aigc(page: Page) -> bool:
    """Toggle Douyin's 2026 '自主声明 -> 内容由AI生成 -> 确定' modal flow."""
    print("🤖 正在查找「自主声明 -> 内容由AI生成」合规选项...", flush=True)
    _dismiss_overlays(page)
    try:
        # 1. 定位并点击自主声明入口
        entry = None
        for etext in ["请选择自主声明", "请选择声明类型", "添加自主声明", "自主声明", "作品声明"]:
            cand = page.get_by_text(etext).first
            if cand.count() > 0:
                entry = cand
                break
        if entry is None:
            page.mouse.wheel(0, 1200)
            time.sleep(0.8)
            for etext in ["请选择自主声明", "请选择声明类型", "添加自主声明", "自主声明", "作品声明"]:
                cand = page.get_by_text(etext).first
                if cand.count() > 0:
                    entry = cand
                    break

        if entry is not None:
            try:
                entry.scroll_into_view_if_needed(timeout=3000)
            except Exception:
                pass
            entry.click(timeout=5000, force=True)
            time.sleep(1.2)

        # 2. 在「请选择声明类型」弹窗中选择「内容由AI生成」
        dialog = page.locator(".semi-modal-content").filter(has_text="请选择声明类型").first
        if dialog.count() == 0:
            dialog = page.locator(".semi-modal-body").filter(has_text="请选择声明类型").first

        if dialog.count() > 0:
            option = dialog.locator("label.semi-radio").filter(has_text="内容由AI生成").first
            if option.count() > 0:
                option.click(timeout=5000, force=True)
            else:
                dialog.get_by_text("内容由AI生成").first.click(timeout=5000, force=True)
            time.sleep(0.5)

            confirm_btn = dialog.locator("button.semi-button-primary").filter(has_text="确定").first
            if confirm_btn.count() == 0:
                confirm_btn = page.get_by_role("button", name="确定").first
            confirm_btn.click(timeout=5000, force=True)
            time.sleep(0.6)
            print("✅ 已自动勾选「自主声明 -> 内容由AI生成」！", flush=True)
            return True

        # 兜底：部分版本直接内联展示选项
        for label in ["text=内容由AI生成", "text=由AI生成"]:
            loc = page.locator(label).first
            if loc.is_visible(timeout=1500):
                loc.click(force=True)
                print("✅ 已勾选「内容由AI生成」声明。", flush=True)
                return True
    except Exception as exc:
        print(f"⚠️ 自动勾选「内容由AI生成」失败（{exc}），请在发布前手动勾选！", flush=True)
        return False

    print("⚠️ 未匹配到「内容由AI生成」弹窗，请务必在发布前手动勾选！", flush=True)
    return False


def try_set_schedule(page: Page, schedule_str: str) -> bool:
    try:
        dt = datetime.strptime(schedule_str.strip(), "%Y-%m-%d %H:%M")
    except ValueError:
        print(f"⚠️ 定时格式错误（应为 YYYY-MM-DD HH:MM）: {schedule_str}", flush=True)
        return False

    formatted = dt.strftime("%Y-%m-%d %H:%M")
    try:
        page.locator("text=定时发布").first.click(timeout=3000)
        time.sleep(0.6)
        dt_input = page.locator('.semi-input[placeholder="日期和时间"], input[placeholder*="日期和时间"], input[placeholder*="发布时间"]').first
        dt_input.click(timeout=3000)
        select_all = "Meta+A" if sys.platform == "darwin" else "Control+A"
        page.keyboard.press(select_all)
        page.keyboard.type(formatted)
        page.keyboard.press("Enter")
        print(f"⏰ 已填入定时发布时间: {formatted}", flush=True)
        return True
    except Exception as exc:
        print(f"⚠️ 自动填写定时发布失败（{exc}），请在浏览器中手动选择时间: {formatted}", flush=True)
        return False


def upload_bundle(
    bundle_dir: Path,
    account: str = "default",
    profile_dir: str = "",
    channel: str = "",
    cdp_url: str = "",
    draft_mode: bool = True,
    schedule_str: str = "",
    upload_cover: bool = True,
    auto_confirm: bool = False,
    non_interactive: bool = False,
) -> int:
    bundle_dir = bundle_dir.expanduser().resolve()
    meta_path = bundle_dir / "meta.json"
    if not meta_path.exists():
        print(f"❌ 找不到 {meta_path}，请先运行 run_pipeline.py 生成成品包（或指定 demos/sorting_battle）。")
        return 1

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    video_path = (bundle_dir / meta["video_file"]).resolve()
    cover_path = (bundle_dir / meta.get("cover_file", "cover.jpg")).resolve()
    if not video_path.exists():
        print(f"❌ 找不到视频文件: {video_path}")
        return 1

    pdir = resolve_profile_dir(account, profile_dir)
    print("=" * 62, flush=True)
    print(f"🎬 准备上传抖音成品包: {bundle_dir.name}", flush=True)
    print(f"   账号标识: {account}", flush=True)
    print(f"   视频文件: {video_path.name} ({meta.get('duration_seconds')}s, {meta.get('resolution')})", flush=True)
    print(f"   封面文件: {cover_path.name if cover_path.exists() else '无'}", flush=True)
    print(f"   AI 声明 : {'是（法规必填）' if meta.get('aigc_declared', True) else '否'}", flush=True)
    print("=" * 62, flush=True)

    with sync_playwright() as p:
        context, page, should_close = open_browser(p, pdir, channel=channel, cdp_url=cdp_url)
        try:
            page.goto(CREATOR_UPLOAD_URL, wait_until="domcontentloaded", timeout=60000)
            time.sleep(2.5)

            if not is_logged_in(context, page):
                print("⚠️ 当前尚未登录或登录态已过期。", flush=True)
                wait_for_manual_login(context, page)
                page.goto(CREATOR_UPLOAD_URL, wait_until="domcontentloaded", timeout=60000)
                time.sleep(2.5)

            # 1. 选择并上传视频文件（精准定位上传页 input）
            print("⬆️ 正在选择并上传视频文件...", flush=True)
            file_input = page.locator(
                "input.upload-btn-input, div[class^='container'] input[accept], input[type='file'][accept*='video'], input[type='file']"
            ).first
            file_input.wait_for(state="attached", timeout=30000)
            file_input.set_input_files(str(video_path))

            # 2. 等待页面跳转到 /content/post/video 或 /content/publish
            wait_for_publish_page(page, timeout_sec=90)
            time.sleep(1.2)

            # 3. 填入作品标题、简介正文与话题标签（内部自动等待表单渲染完成）
            fill_caption_and_hashtags(
                page=page,
                title=meta.get("title", ""),
                caption=meta.get("caption", ""),
                hashtags=meta.get("hashtags", []),
            )

            # 4. 等待视频本身上传完成（出现「重新上传」）
            wait_for_upload_finished(page, timeout_sec=180)
            time.sleep(1.0)
            print(f"🔎 上传后当前页面 URL: {page.url} (frames={len(page.frames)})", flush=True)

            # 5. 上传 9:16 封面图
            if upload_cover and cover_path.exists():
                try_upload_cover(page, cover_path)

            # 6. 勾选「自主声明 -> 内容由AI生成」
            if meta.get("aigc_declared", True):
                try_declare_aigc(page)

            # 7. 如指定定时发布，填入时间
            if schedule_str:
                try_set_schedule(page, schedule_str)

            # 保存一张当前发布页截图，方便排查抖音后台 DOM 改版
            try:
                dbg_png = Path(__file__).resolve().parent / "last_upload_debug.png"
                page.screenshot(path=str(dbg_png), full_page=False)
                print(f"📸 已保存发布页快照: {dbg_png.name}", flush=True)
            except Exception:
                pass

            print("\n" + "=" * 62)
            print("👀 所有可自动化的表单项已处理完毕！请切换到刚才打开的 Chrome 标签页核验：")
            print("   1) 确认视频画面正常、封面已生效")
            print("   2) 确认已勾选「内容由AI生成」声明")
            print("   3) 确认标题、话题、发布时间无误后，手动点击「存草稿」或「发布」")
            print("=" * 62)

            if draft_mode and auto_confirm:
                clicked = False
                for sel in ["button:has-text('暂存离开')", "button:has-text('存草稿')"]:
                    try:
                        loc = page.locator(sel).first
                        if loc.is_visible(timeout=2500):
                            loc.click()
                            clicked = True
                            print("💾 已自动点击保存草稿！")
                            time.sleep(3)
                            break
                    except Exception:
                        continue
                if not clicked:
                    print("⚠️ 未自动匹配到存草稿按钮，请在浏览器中手动点击。")
            elif auto_confirm and not draft_mode:
                try:
                    page.locator("button:has-text('发布')").last.click(timeout=5000)
                    print("🚀 已点击发布！请观察浏览器是否弹出短信二次验证，确认发布成功后再关闭窗口。")
                except Exception as exc:
                    print(f"⚠️ 自动点击发布失败（{exc}），请在浏览器中手动点击发布。")

            # CDP 模式下真实 Chrome 独立运行，脚本直接结束释放任务锁，不关闭 Chrome 标签页！
            if not should_close:
                print("✅ 已把视频推送到你本机真实 Chrome 的抖音发布页！标签页会保持打开，你可以继续在 Studio 操作其他任务。", flush=True)
            elif non_interactive:
                print("🖥️ 浏览器将保持打开，供你预览并手动点击「存草稿 / 发布」；关闭浏览器窗口后任务自动结束。", flush=True)
                try:
                    page.wait_for_event("close", timeout=0)
                except Exception:
                    pass
            else:
                print("✋ 请在浏览器中确认完成（点「存草稿」或「发布」），完成后回到终端按 Enter 关闭浏览器...")
                try:
                    input()
                except EOFError:
                    pass
        finally:
            if should_close:
                try:
                    context.close()
                except Exception:
                    pass
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    if args.login:
        return do_login(
            account=args.account,
            profile_dir=args.profile_dir,
            channel=args.chrome_channel,
            cdp_url=args.cdp_url,
        )
    if args.check:
        ok = check_login_status(
            account=args.account,
            profile_dir=args.profile_dir,
            channel=args.chrome_channel,
            cdp_url=args.cdp_url,
        )
        return 0 if ok else 2

    if args.upload_batch:
        rc = 0
        for idx, bpath in enumerate(args.upload_batch, start=1):
            print(f"\n📦 [{idx}/{len(args.upload_batch)}] 开始批量上传: {bpath}", flush=True)
            code = upload_bundle(
                bundle_dir=Path(bpath),
                account=args.account,
                profile_dir=args.profile_dir,
                channel=args.chrome_channel,
                cdp_url=args.cdp_url,
                draft_mode=args.draft or (not args.auto_confirm and not args.schedule),
                schedule_str=args.schedule,
                upload_cover=not args.no_cover,
                auto_confirm=args.auto_confirm,
                non_interactive=args.non_interactive,
            )
            if code != 0:
                rc = code
        return rc

    return upload_bundle(
        bundle_dir=Path(args.upload),
        account=args.account,
        profile_dir=args.profile_dir,
        channel=args.chrome_channel,
        cdp_url=args.cdp_url,
        draft_mode=args.draft or (not args.auto_confirm and not args.schedule),
        schedule_str=args.schedule,
        upload_cover=not args.no_cover,
        auto_confirm=args.auto_confirm,
        non_interactive=args.non_interactive,
    )


if __name__ == "__main__":
    sys.exit(main())
