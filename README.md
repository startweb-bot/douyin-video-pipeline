# 抖音 9:16「数据/代码趣味动画」自动生成 & 本机一键上传流水线

一套**零成本起步、端到端打通**的竖屏短视频（1080×1920, 9:16, 30fps）自动化原型：
- **自动生成**：内置分镜剧本 / OpenAI 兼容 LLM 一句话生成分镜 + 微软免费神经网络配音（`edge-tts`）+ 纯代码程序化动画 + 无版权科技感 BGM + 抖音安全区动态字幕 + 封面图 + MP4 `AIGC` 合规元数据。
- **开箱即传**：仓库 `demos/` 已自带两套完整成品包（`video.mp4` + `cover.jpg` + `meta.json`），克隆到你电脑上无需重新渲染即可直接测试上传到抖音。
- **两种本机上传方式**：可视化本地工作室 `local_studio.py`（点按钮操作）或一条命令全链路 `run_pipeline.py --upload-douyin`。

---

## 一、最省事用法：本机一键启动可视化工作室（推荐）

在你自己的电脑（macOS / Windows，常用国内网络）上克隆仓库后：

```bash
git clone https://github.com/startweb-bot/douyin-video-pipeline.git
cd douyin-video-pipeline
```

* **macOS / Linux**：运行 `bash start_mac_linux.sh`
* **Windows**：直接双击 `start_windows.bat`

脚本会自动创建虚拟环境、安装依赖，并打开本机控制台（`http://127.0.0.1:8787`）：
1. 点击右上角 **「1. 扫码登录抖音」**，在弹出的本机 Chrome 窗口里用抖音 App 扫码登录一次（登录态持久化在 `uploader/.profiles/`，长期复用）。
2. 在「成品视频库」里直接预览 `demos/sorting_battle` 和 `demos/coin_flip_illusion`，可随时修改标题、简介、话题或填写定时发布时间。
3. 点击 **「🚀 上传到抖音创作者后台」**，Chrome 会自动打开创作者后台，完成：
   - 上传 MP4 视频并等待转码完成
   - 填入作品标题、简介与 `#话题` 标签
   - 自动上传 9:16 自定义封面 `cover.jpg`
   - 自动勾选「内容由AI生成」合规声明
   - 停留在发布页由你肉眼核验 10 秒后点击 **「存草稿」** 或 **「发布」**。

---

## 二、命令行一条龙用法（生成 + 自动上传）

```bash
# 1. 首次扫码登录（只需一次）
python uploader/douyin_uploader.py --login --chrome-channel chrome

# 2. 检查登录态是否有效
python uploader/douyin_uploader.py --check --chrome-channel chrome

# 3. 直接测试上传仓库自带的成品包（存草稿/安全停留模式）
python uploader/douyin_uploader.py --upload demos/sorting_battle --draft --chrome-channel chrome

# 4. 生成新视频并立刻衔接上传到抖音
python run_pipeline.py --episode coin_flip_illusion --upload-douyin --draft --chrome-channel chrome

# 5. 接入 LLM（如 DeepSeek）输入任意主题，生成并自动上传
export LLM_API_KEY="你的API_KEY"
export LLM_BASE_URL="https://api.deepseek.com/v1"
export LLM_MODEL="deepseek-chat"
python run_pipeline.py --topic "为什么哈希表查找只需要 O(1) 时间？" --upload-douyin --draft --chrome-channel chrome
```

---

## 三、如果扫码提示「该二维码异常」怎么办？（真实 Chrome CDP 模式）

部分电脑上抖音会识别到 Playwright 启动的自动化浏览器而提示二维码异常。**最稳的解法是直接接管你日常真实 Chrome**：

1. 先完全退出当前运行的 Chrome，再用远程调试端口启动日常 Chrome：
   * **macOS**：
     ```bash
     /Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome --remote-debugging-port=9222
     ```
   * **Windows (PowerShell)**：
     ```powershell
     & "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222
     ```
2. 在这个真实 Chrome 里正常打开 `https://creator.douyin.com/` 并扫码登录。
3. 之后无论是用控制台还是命令行，加上 `--cdp-url http://127.0.0.1:9222` 即可直接复用你已登录的真实 Chrome 上传：
   ```bash
   python uploader/douyin_uploader.py --upload demos/sorting_battle --cdp-url http://127.0.0.1:9222 --draft
   ```

---

## 四、合规与安全说明

1. **为什么不要在海外云服务器跑上传**：抖音对海外机房 IP 与无头浏览器（headless）风控极严，务必在**自己日常电脑 + 固定国内网络 + 有头模式**下低频操作。
2. **AIGC 强制标识**：依据《人工智能生成合成内容标识办法》，本流水线已自动在 MP4 容器写入 `AIGC` 元数据，并在上传脚本中尝试勾选「内容由AI生成」开关；发布前请务必肉眼确认该开关已勾选。
3. **验证与风控**：遇到短信二次验证或安全校验弹窗时，脚本不会强行绕过，请直接在可见浏览器中手动完成后继续。
