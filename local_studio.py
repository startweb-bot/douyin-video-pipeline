#!/usr/bin/env python3
"""
本地可视化控制台（Local Douyin Studio）—— 零额外依赖（纯 Python 标准库）。

在你自己电脑上运行：
  python local_studio.py
浏览器将自动打开 http://127.0.0.1:8787 ：
  1) 预览 demos/ 与 output/ 下所有 9:16 成品视频与封面
  2) 一键点击「扫码登录抖音」或配置本机 Chrome CDP 连接
  3) 直接编辑标题/简介/话题/定时时间
  4) 一键触发「生成新视频」或「上传到抖音创作者后台」并实时查看终端日志
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parent
BUNDLE_ROOTS = [ROOT_DIR / "demos", ROOT_DIR / "output"]

# Global in-memory job runner state (single local user)
JOB_LOCK = threading.Lock()
CURRENT_PROC: Any = None
CURRENT_JOB: Dict[str, Any] = {
    "running": False,
    "name": "",
    "status": "idle",
    "exit_code": None,
    "logs": [],
}


def stop_current_job() -> bool:
    global CURRENT_PROC
    with JOB_LOCK:
        proc = CURRENT_PROC
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass
            CURRENT_JOB["logs"].append("🛑 已手动停止当前任务。")
        CURRENT_PROC = None
        CURRENT_JOB["running"] = False
        CURRENT_JOB["status"] = "stopped"
    return True


def scan_bundles() -> List[Dict[str, Any]]:
    bundles: List[Dict[str, Any]] = []
    for base in BUNDLE_ROOTS:
        if not base.exists():
            continue
        for meta_file in sorted(base.glob("*/meta.json")):
            bdir = meta_file.parent
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            rel = bdir.relative_to(ROOT_DIR).as_posix()
            video_file = bdir / meta.get("video_file", "video.mp4")
            cover_file = bdir / meta.get("cover_file", "cover.jpg")
            if not video_file.exists():
                continue
            bundles.append(
                {
                    "id": rel,
                    "source": base.name,
                    "slug": meta.get("slug", bdir.name),
                    "title": meta.get("title", bdir.name),
                    "caption": meta.get("caption", ""),
                    "hashtags": meta.get("hashtags", []),
                    "duration_seconds": meta.get("duration_seconds", 0),
                    "resolution": meta.get("resolution", "1080x1920"),
                    "aigc_declared": meta.get("aigc_declared", True),
                    "size_mb": round(video_file.stat().st_size / (1024 * 1024), 2),
                    "video_url": f"/files/{urllib.parse.quote(rel + '/' + video_file.name)}",
                    "cover_url": f"/files/{urllib.parse.quote(rel + '/' + cover_file.name)}"
                    if cover_file.exists()
                    else "",
                }
            )
    return bundles


def list_episodes() -> List[str]:
    ep_dir = ROOT_DIR / "episodes"
    return sorted(p.stem for p in ep_dir.glob("*.json")) if ep_dir.exists() else []


def start_background_job(name: str, cmd: List[str]) -> bool:
    with JOB_LOCK:
        if CURRENT_JOB["running"]:
            return False
        CURRENT_JOB["running"] = True
        CURRENT_JOB["name"] = name
        CURRENT_JOB["status"] = "running"
        CURRENT_JOB["exit_code"] = None
        CURRENT_JOB["logs"] = [f"$ {' '.join(cmd)}"]

    def _worker() -> None:
        global CURRENT_PROC
        try:
            import os

            env = dict(os.environ)
            env["PYTHONUNBUFFERED"] = "1"
            env["PYTHONUTF8"] = "1"
            env["PYTHONIOENCODING"] = "utf-8"
            proc = subprocess.Popen(
                cmd,
                cwd=str(ROOT_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
            )
            with JOB_LOCK:
                CURRENT_PROC = proc
            assert proc.stdout is not None
            for line in proc.stdout:
                with JOB_LOCK:
                    CURRENT_JOB["logs"].append(line.rstrip("\n"))
                    if len(CURRENT_JOB["logs"]) > 400:
                        CURRENT_JOB["logs"] = CURRENT_JOB["logs"][-400:]
            rc = proc.wait()
            with JOB_LOCK:
                CURRENT_PROC = None
                CURRENT_JOB["running"] = False
                CURRENT_JOB["exit_code"] = rc
                CURRENT_JOB["status"] = "done" if rc == 0 else "error"
        except Exception as exc:
            with JOB_LOCK:
                CURRENT_PROC = None
                CURRENT_JOB["logs"].append(f"[ERROR] {exc}")
                CURRENT_JOB["running"] = False
                CURRENT_JOB["exit_code"] = 1
                CURRENT_JOB["status"] = "error"

    threading.Thread(target=_worker, daemon=True).start()
    return True


STUDIO_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>抖音 9:16 趣味动画工作室 · Local Studio</title>
  <style>
    :root { --bg:#0b1020; --card:#131b2e; --border:#253352; --accent:#00f5d4; --accent2:#38bdf8; --text:#f1f5f9; --muted:#94a3b8; }
    * { box-sizing: border-box; }
    body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif; background:var(--bg); color:var(--text); }
    header { padding:20px 28px; border-bottom:1px solid var(--border); display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:14px; background:#0f172a; }
    h1 { margin:0; font-size:20px; display:flex; align-items:center; gap:10px; }
    .pill { font-size:12px; padding:3px 10px; border-radius:99px; background:rgba(0,245,212,.14); color:var(--accent); border:1px solid rgba(0,245,212,.4); }
    .toolbar { display:flex; flex-wrap:wrap; gap:10px; align-items:center; }
    input, select, textarea { background:#0b1224; color:var(--text); border:1px solid var(--border); border-radius:10px; padding:8px 12px; font-size:13px; }
    button { cursor:pointer; border:none; border-radius:10px; padding:9px 15px; font-weight:600; font-size:13px; transition:.15s; }
    .btn-primary { background:var(--accent); color:#09101d; }
    .btn-primary:hover { filter:brightness(1.08); }
    .btn-secondary { background:#1e293b; color:var(--text); border:1px solid var(--border); }
    .btn-secondary:hover { border-color:var(--accent2); }
    main { max-width:1280px; margin:22px auto; padding:0 22px 60px; display:grid; grid-template-columns: 1fr 380px; gap:20px; }
    @media (max-width: 980px) { main { grid-template-columns: 1fr; } }
    .panel { background:var(--card); border:1px solid var(--border); border-radius:16px; padding:18px; }
    .panel h2 { margin:0 0 14px; font-size:16px; display:flex; justify-content:space-between; align-items:center; }
    .bundles { display:grid; grid-template-columns: repeat(auto-fill, minmax(360px, 1fr)); gap:16px; }
    .bcard { background:#0e1628; border:1px solid var(--border); border-radius:14px; padding:14px; display:flex; flex-direction:column; gap:10px; }
    .bhead { display:flex; gap:12px; }
    .bhead video { width:126px; height:224px; border-radius:10px; background:#000; object-fit:cover; flex-shrink:0; border:1px solid #334155; }
    .bmeta { flex:1; display:flex; flex-direction:column; gap:8px; min-width:0; }
    .bmeta label { font-size:11px; color:var(--muted); display:block; margin-bottom:2px; }
    .bmeta input, .bmeta textarea { width:100%; font-size:12px; padding:6px 8px; }
    .bmeta textarea { resize:vertical; min-height:54px; }
    .bactions { display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin-top:4px; }
    .tag { font-size:11px; color:var(--muted); }
    .logbox { background:#070b14; border:1px solid var(--border); border-radius:12px; padding:12px; font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; line-height:1.5; height:420px; overflow:auto; white-space:pre-wrap; color:#cbd5e1; }
    .tip { font-size:12px; color:var(--muted); line-height:1.6; margin-top:10px; }
    .row { display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin-bottom:10px; }
  </style>
</head>
<body>
<header>
  <h1>🎬 抖音 9:16 趣味动画工作室 <span id="cdpBadge" class="pill">真实 Chrome 未启动</span></h1>
  <div class="toolbar">
    <input id="account" value="default" style="width:100px" title="账号别名" placeholder="账号别名" />
    <button class="btn-primary" onclick="launchRealChrome()">🌐 1. 打开真实 Chrome 登录抖音</button>
    <input id="cdpUrl" value="" style="width:195px" placeholder="CDP: http://127.0.0.1:9222" />
    <select id="channel" title="备选浏览器通道">
      <option value="chrome">本机 Chrome</option>
      <option value="msedge">本机 Edge</option>
      <option value="">Playwright Chromium</option>
    </select>
    <button class="btn-secondary" onclick="runCheck()">检查登录态</button>
  </div>
</header>

<main>
  <div style="display:flex;flex-direction:column;gap:18px;">
    <section class="panel">
      <h2>⚡ 一键生成新视频</h2>
      <div class="row">
        <select id="episodeSelect"></select>
        <button class="btn-primary" onclick="runGenerate('episode')">零成本生成内置剧本</button>
      </div>
      <div class="row">
        <input id="topicInput" style="flex:1" placeholder="或输入任意主题（需先设置 LLM_API_KEY），例如：为什么哈希表查找是 O(1)？" />
        <button class="btn-secondary" onclick="runGenerate('topic')">LLM 自动生成</button>
      </div>
    </section>

    <section class="panel">
      <h2>📦 成品视频库（可直接预览并一键上传到抖音） <button class="btn-secondary" onclick="loadBundles()">刷新列表</button></h2>
      <div id="bundles" class="bundles"></div>
    </section>
  </div>

  <aside class="panel" style="height:fit-content;position:sticky;top:18px;">
    <h2>🖥️ 实时运行日志 <span style="display:flex;gap:8px;align-items:center;"><span id="jobStatus" class="pill">空闲</span><button class="btn-secondary" style="padding:4px 10px;font-size:12px;" onclick="stopJob()">停止任务</button></span></h2>
    <div id="logs" class="logbox">点击右上角「🌐 1. 打开真实 Chrome 登录抖音」即可启动独立真实浏览器，绝不会提前自动关闭！</div>
    <div class="tip">
      <b>最稳 2 步上传流程（推荐）：</b><br/>
      1. 点右上角 <b>「🌐 1. 打开真实 Chrome 登录抖音」</b>：会自动启动一个独立的真实 Chrome（不和你日常 Chrome 冲突，也不会自动关闭），你在里面安心用手机抖音 App 扫码登录并进入创作者后台。<br/>
      2. 保持该 Chrome 窗口打开，回到这里点视频下方的 <b>「🚀 上传到抖音创作者后台」</b>，脚本会自动在这个真实 Chrome 里打开新标签页完成上传、填文案封面、勾选 AI 声明，停在发布页等你点发布或存草稿！
    </div>
  </aside>
</main>

<script>
async function api(path, body=null) {
  const opts = body ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)} : {};
  const r = await fetch(path, opts);
  return r.json();
}

function getAuthOpts() {
  return {
    account: document.getElementById('account').value.trim() || 'default',
    channel: document.getElementById('channel').value,
    cdp_url: document.getElementById('cdpUrl').value.trim()
  };
}

async function launchRealChrome() {
  const res = await api('/api/launch_chrome', {account: document.getElementById('account').value.trim() || 'default', port: 9222});
  if (res.ok) {
    document.getElementById('cdpUrl').value = res.cdp_url;
    document.getElementById('logs').textContent = '✅ ' + res.message;
    pollCdp();
  } else {
    alert('❌ ' + res.error);
  }
}

async function pollCdp() {
  try {
    const r = await api('/api/cdp_status');
    const b = document.getElementById('cdpBadge');
    if (r.alive) {
      b.textContent = '🟢 真实 Chrome 已就绪 (9222)';
      if (!document.getElementById('cdpUrl').value.trim()) {
        document.getElementById('cdpUrl').value = r.cdp_url;
      }
    } else {
      b.textContent = '⚪ 真实 Chrome 未启动';
    }
  } catch (e) {}
}

async function loadEpisodes() {
  const data = await api('/api/episodes');
  const sel = document.getElementById('episodeSelect');
  sel.innerHTML = data.episodes.map(e => `<option value="${e}">内置剧本：${e}</option>`).join('');
}

async function loadBundles() {
  const data = await api('/api/bundles');
  const box = document.getElementById('bundles');
  if (!data.bundles.length) {
    box.innerHTML = '<div class="tag">暂无成品视频，请先点击上方按钮生成。</div>';
    return;
  }
  box.innerHTML = data.bundles.map((b, i) => `
    <div class="bcard" data-id="${b.id}">
      <div class="bhead">
        <video src="${b.video_url}" poster="${b.cover_url}" controls preload="metadata"></video>
        <div class="bmeta">
          <div class="tag">${b.id} · ${b.duration_seconds}s · ${b.size_mb} MB</div>
          <div>
            <label>作品标题（≤30字）</label>
            <input id="t_${i}" value="${b.title.replace(/"/g,'&quot;')}" />
          </div>
          <div>
            <label>作品简介</label>
            <textarea id="c_${i}">${b.caption}</textarea>
          </div>
          <div>
            <label>话题标签（逗号分隔）</label>
            <input id="h_${i}" value="${(b.hashtags||[]).join(', ')}" />
          </div>
          <div>
            <label>定时发布（可选，如 2026-12-28 19:00）</label>
            <input id="s_${i}" placeholder="留空则默认草稿/手动发布" />
          </div>
        </div>
      </div>
      <div class="bactions">
        <button class="btn-secondary" onclick="saveMeta('${b.id}', ${i})">保存文案修改</button>
        <button class="btn-primary" onclick="uploadBundle('${b.id}', ${i})">🚀 上传到抖音创作者后台</button>
      </div>
    </div>
  `).join('');
}

async function saveMeta(bundleId, i, silent=false) {
  const payload = {
    bundle_id: bundleId,
    title: document.getElementById('t_'+i).value,
    caption: document.getElementById('c_'+i).value,
    hashtags: document.getElementById('h_'+i).value.split(/[,，]/).map(s=>s.trim()).filter(Boolean)
  };
  const res = await api('/api/save_meta', payload);
  if (!silent) alert(res.ok ? '✅ 已保存文案配置' : ('❌ 保存失败: ' + res.error));
}

async function runLogin() {
  const res = await api('/api/login', getAuthOpts());
  if (!res.ok) alert(res.error);
}

async function runCheck() {
  const res = await api('/api/check', getAuthOpts());
  if (!res.ok) alert(res.error);
}

async function stopJob() {
  await api('/api/stop_job', {});
  pollStatus();
}

async function runGenerate(mode) {
  const payload = mode === 'episode'
    ? {episode: document.getElementById('episodeSelect').value}
    : {topic: document.getElementById('topicInput').value.trim()};
  if (mode === 'topic' && !payload.topic) return alert('请先输入主题');
  const res = await api('/api/generate', payload);
  if (!res.ok) alert(res.error);
}

async function uploadBundle(bundleId, i) {
  await saveMeta(bundleId, i, true);
  const res = await api('/api/upload', {
    ...getAuthOpts(),
    bundle_id: bundleId,
    schedule: document.getElementById('s_'+i).value.trim()
  });
  if (!res.ok) alert(res.error);
}

let wasRunning = false;
async function pollStatus() {
  try {
    const s = await api('/api/job');
    const st = document.getElementById('jobStatus');
    st.textContent = s.running ? `运行中: ${s.name}` : (s.status === 'done' ? '完成' : s.status === 'error' ? '异常' : '空闲');
    const lb = document.getElementById('logs');
    if (s.logs && s.logs.length) {
      lb.textContent = s.logs.join('\\n');
      lb.scrollTop = lb.scrollHeight;
    }
    if (wasRunning && !s.running) loadBundles();
    wasRunning = s.running;
  } catch (e) {}
}

loadEpisodes();
loadBundles();
pollCdp();
setInterval(pollStatus, 1200);
setInterval(pollCdp, 3000);
</script>
</body>
</html>
"""


class StudioHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return  # Keep terminal clean

    def _send_json(self, obj: Dict[str, Any], code: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            body = STUDIO_HTML.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/api/bundles":
            self._send_json({"ok": True, "bundles": scan_bundles()})
            return

        if path == "/api/episodes":
            self._send_json({"ok": True, "episodes": list_episodes()})
            return

        if path == "/api/job":
            with JOB_LOCK:
                self._send_json(dict(CURRENT_JOB))
            return

        if path == "/api/cdp_status":
            alive = False
            try:
                with urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=0.8) as resp:
                    alive = resp.status == 200
            except Exception:
                alive = False
            self._send_json({"ok": True, "alive": alive, "cdp_url": "http://127.0.0.1:9222"})
            return

        if path.startswith("/files/"):
            rel = urllib.parse.unquote(path[len("/files/") :])
            target = (ROOT_DIR / rel).resolve()
            # Restrict strictly to demos/ and output/
            allowed = any(str(target).startswith(str(r.resolve())) for r in BUNDLE_ROOTS)
            if not allowed or not target.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            ctype, _ = mimetypes.guess_type(str(target))
            data = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            self.wfile.write(data)
            return

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        data = self._read_json()
        py = sys.executable

        if path == "/api/stop_job":
            stop_current_job()
            self._send_json({"ok": True})
            return

        if path == "/api/launch_chrome":
            from uploader.douyin_uploader import launch_real_chrome

            port = int(data.get("port", 9222))
            ok, msg = launch_real_chrome(port=port, account=data.get("account", "default"))
            if ok:
                self._send_json({"ok": True, "cdp_url": f"http://127.0.0.1:{port}", "message": msg})
            else:
                self._send_json({"ok": False, "error": msg})
            return

        if path == "/api/save_meta":
            bid = data.get("bundle_id", "")
            bdir = (ROOT_DIR / bid).resolve()
            meta_file = bdir / "meta.json"
            if not meta_file.exists():
                self._send_json({"ok": False, "error": "找不到 meta.json"}, 404)
                return
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            meta["title"] = data.get("title", meta.get("title", ""))
            meta["caption"] = data.get("caption", meta.get("caption", ""))
            meta["hashtags"] = data.get("hashtags", meta.get("hashtags", []))
            meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            self._send_json({"ok": True})
            return

        if path in ("/api/login", "/api/check"):
            flag = "--login" if path == "/api/login" else "--check"
            cmd = [py, "uploader/douyin_uploader.py", flag, "--account", data.get("account", "default")]
            if data.get("channel"):
                cmd += ["--chrome-channel", data["channel"]]
            if data.get("cdp_url"):
                cmd += ["--cdp-url", data["cdp_url"]]
            ok = start_background_job("抖音扫码登录" if flag == "--login" else "检查抖音登录态", cmd)
            self._send_json({"ok": ok, "error": "" if ok else "已有任务正在运行，请等待当前任务完成。"})
            return

        if path == "/api/generate":
            cmd = [py, "run_pipeline.py"]
            if data.get("topic"):
                cmd += ["--topic", data["topic"]]
            else:
                cmd += ["--episode", data.get("episode", "sorting_battle")]
            ok = start_background_job("生成 9:16 短视频", cmd)
            self._send_json({"ok": ok, "error": "" if ok else "已有任务正在运行，请等待当前任务完成。"})
            return

        if path == "/api/upload":
            bid = data.get("bundle_id", "")
            cmd = [
                py,
                "uploader/douyin_uploader.py",
                "--upload",
                bid,
                "--account",
                data.get("account", "default"),
                "--draft",
                "--non-interactive",
            ]
            if data.get("channel"):
                cmd += ["--chrome-channel", data["channel"]]
            if data.get("cdp_url"):
                cmd += ["--cdp-url", data["cdp_url"]]
            if data.get("schedule"):
                cmd += ["--schedule", data["schedule"]]
            ok = start_background_job(f"上传抖音: {bid}", cmd)
            self._send_json({"ok": ok, "error": "" if ok else "已有任务正在运行，请等待当前任务完成。"})
            return

        self.send_error(HTTPStatus.NOT_FOUND)


def main() -> int:
    parser = argparse.ArgumentParser(description="启动本机抖音短视频可视化控制台")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    url = f"http://127.0.0.1:{args.port}"
    server = ThreadingHTTPServer(("127.0.0.1", args.port), StudioHandler)
    print(f"🎬 本机抖音短视频工作室已启动: {url}")
    print("   按 Ctrl+C 停止服务。")
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止服务。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
