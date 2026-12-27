# 抖音 9:16「数据/代码趣味动画」自动生成 & 本机半自动发布流水线

一套**零成本起步、可插拔升级**的竖屏短视频（1080×1920, 9:16, 30fps）自动化原型：
- **零成本模式**：内置分镜剧本 + 微软免费神经网络配音（`edge-tts`）+ 纯代码程序化动画（真实算法可视化 / 语法高亮代码终端 / 动态柱状图 / 蒙特卡洛收敛曲线）+ 无版权程序化科技感 BGM + 抖音安全区动态字幕 + 高点击率封面图 + AIGC 合规元数据。
- **低成本扩展**：配置任意 OpenAI 兼容 API（DeepSeek / 通义千问 / OpenAI / Gemini 等），即可输入一句话主题自动生成全新分镜并渲染成片。
- **本机安全发布**：配套 `uploader/douyin_uploader.py`（Playwright 有头模式），支持在你自己电脑上复用登录态自动填表、勾选 AI 声明、存草稿或设定时发布。

---

## 目录结构

```text
douyin-video-pipeline/
├── run_pipeline.py             # 一键生成成品包主入口
├── requirements.txt            # Python 依赖
├── episodes/                   # 内置分镜剧本（可直接修改或新增 JSON）
│   ├── sorting_battle.json     # 冒泡排序 VS 快速排序 实时动画对决
│   └── coin_flip_illusion.json # 赌徒谬误：10,000 次抛硬币蒙特卡洛模拟
├── pipeline/
│   ├── schema.py               # 分镜数据结构定义
│   ├── script_generator.py     # 内置剧本加载 + OpenAI 兼容 LLM 生成器
│   ├── tts_engine.py           # Edge-TTS 中文配音 + 字幕自动切分与对齐（带离线兜底）
│   ├── bgm_synth.py            # 纯 NumPy 无版权科技风 BGM & 转场音效合成
│   ├── renderer.py             # 1080×1920 9:16 30fps 动画渲染引擎 & 封面生成器
│   └── packager.py             # FFmpeg 混音封装、SRT 导出、AIGC 元数据写入
└── uploader/
    └── douyin_uploader.py      # 本机运行的抖音创作者后台上传助手（Playwright）
```

---

## 一、环境安装（本机运行）

1. 确保系统已安装 **Python 3.10+** 与 **FFmpeg**（`ffmpeg -version` 可用）。
2. 安装 Python 依赖：

```bash
pip install -r requirements.txt
playwright install chromium   # 仅本机运行抖音上传脚本时需要
```

---

## 二、一键生成 9:16 成品短视频

### 1. 零成本直接跑内置剧本

```bash
# 剧本 1：冒泡排序 vs 快速排序实时对决
python run_pipeline.py --episode sorting_battle

# 剧本 2：连出 5 次反面后第 6 次真是 90% 吗？（蒙特卡洛模拟）
python run_pipeline.py --episode coin_flip_illusion
```

运行完成后，会在 `output/<slug>/` 下产出完整发布包：
- `video.mp4`：1080×1920（9:16）30fps H.264 成品视频（含配音、BGM、安全区动态字幕、AIGC 元数据）
- `cover.jpg`：1080×1920 抖音高点击率封面图
- `subtitles.srt`：时间轴字幕文件
- `meta.json`：标题、正文、话题标签与合规配置（供上传脚本读取）
- `publish_checklist.txt`：人工核验清单
- `preview_frames/`：每个场景的关键帧抽帧图，方便快速审片

### 2. 接入 LLM 一句话生成新主题（可选）

支持 DeepSeek、通义千问、OpenAI 等任意兼容接口：

```bash
export LLM_API_KEY="你的API_KEY"
export LLM_BASE_URL="https://api.deepseek.com/v1"
export LLM_MODEL="deepseek-chat"

python run_pipeline.py --topic "为什么哈希表查找只需要 O(1) 时间？用动画讲透"
```

---

## 三、本机上传到抖音创作者服务平台

> ⚠️ **合规与风控提示**
> - 请在**你自己的日常电脑 + 固定国内网络**下运行上传脚本，不要在海外云服务器或无头模式（headless）下高频批量发号。
> - 遇到扫码登录、短信验证或滑块风控时，直接在弹出的浏览器窗口里手动完成，脚本会自动等待并继续。
> - 依据《人工智能生成合成内容标识办法》及抖音规则，AI 辅助生成视频请务必勾选「内容由AI生成」声明。

### 第一步：首次扫码登录（持久化本机登录态）

```bash
python uploader/douyin_uploader.py --login
```

### 第二步：半自动上传成品包（默认安全停留在发布页由你核验）

```bash
# 推荐：自动上传视频、填标题/话题、勾选 AI 声明，最后停留在页面由你肉眼核验后点发布或存草稿
python uploader/douyin_uploader.py --upload output/sorting_battle --draft

# 如需填入抖音官方定时发布时间：
python uploader/douyin_uploader.py --upload output/sorting_battle --schedule "2026-12-28 19:00"
```

如希望调用本机已安装的 Chrome（指纹更接近日常使用），可加上 `--chrome-channel chrome`。
