from __future__ import annotations

import math
import random
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .schema import EpisodeSpec, SceneSpec
from .tts_engine import CaptionSegment, SceneAudioResult

WIDTH = 1080
HEIGHT = 1920
FPS = 30

# Safe content box calibrated for Douyin 9:16 UI overlays
# (avoids top status/tabs, right like/comment/share rail, and bottom caption bar)
SAFE_LEFT = 64
SAFE_RIGHT = 968
SAFE_WIDTH = SAFE_RIGHT - SAFE_LEFT  # 904px


def hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    s = hex_color.lstrip("#")
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def hex_to_rgba(hex_color: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    r, g, b = hex_to_rgb(hex_color)
    return (r, g, b, alpha)


def ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def ease_out_back(t: float) -> float:
    t = max(0.0, min(1.0, t))
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * ((t - 1.0) ** 3) + c1 * ((t - 1.0) ** 2)


class FontManager:
    """Cross-platform CJK & Monospace font resolver with caching."""

    def __init__(self) -> None:
        self._cache: Dict[Tuple[str, int], ImageFont.FreeTypeFont] = {}
        self.bold_path, self.bold_idx = self._find_font(
            [
                ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 2),
                ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
                ("/System/Library/Fonts/PingFang.ttc", 2),
                ("/System/Library/Fonts/STHeiti Medium.ttc", 0),
                ("C:/Windows/Fonts/msyhbd.ttc", 0),
                ("C:/Windows/Fonts/simhei.ttf", 0),
            ]
        )
        self.reg_path, self.reg_idx = self._find_font(
            [
                ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 2),
                ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
                ("/System/Library/Fonts/PingFang.ttc", 0),
                ("C:/Windows/Fonts/msyh.ttc", 0),
            ]
        )
        self.mono_path, self.mono_idx = self._find_font(
            [
                ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 7),
                ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 7),
                ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", 0),
                ("/System/Library/Fonts/Menlo.ttc", 0),
                ("C:/Windows/Fonts/consolab.ttf", 0),
            ]
        )

    @staticmethod
    def _find_font(candidates: List[Tuple[str, int]]) -> Tuple[Optional[str], int]:
        for path, idx in candidates:
            if Path(path).exists():
                try:
                    ImageFont.truetype(path, 24, index=idx)
                    return path, idx
                except Exception:
                    try:
                        ImageFont.truetype(path, 24, index=0)
                        return path, 0
                    except Exception:
                        continue
        return None, 0

    def get(self, style: str, size: int) -> ImageFont.FreeTypeFont:
        key = (style, size)
        if key in self._cache:
            return self._cache[key]
        if style == "bold":
            path, idx = self.bold_path, self.bold_idx
        elif style == "mono":
            path, idx = self.mono_path, self.mono_idx
        else:
            path, idx = self.reg_path, self.reg_idx
        if path:
            font = ImageFont.truetype(path, size, index=idx)
        else:
            font = ImageFont.load_default()
        self._cache[key] = font
        return font


def build_base_background() -> Image.Image:
    """Pre-render a crisp dark cyberpunk-tech gradient + subtle grid backdrop."""
    y_grad = np.linspace(0.0, 1.0, HEIGHT, dtype=np.float32)[:, None]
    x_grad = np.linspace(0.0, 1.0, WIDTH, dtype=np.float32)[None, :]

    # Deep slate navy -> midnight indigo vertical gradient
    r = 9.0 + 10.0 * y_grad + 6.0 * (1.0 - x_grad)
    g = 14.0 + 10.0 * y_grad
    b = 28.0 + 18.0 * y_grad + 10.0 * x_grad

    # Soft cyan top-left & violet bottom-right ambient radial glows
    d1 = np.sqrt(((x_grad - 0.18) * 1.1) ** 2 + ((y_grad - 0.16) * 1.8) ** 2)
    glow1 = np.exp(-(d1 ** 2) / 0.14)
    d2 = np.sqrt(((x_grad - 0.82) * 1.1) ** 2 + ((y_grad - 0.72) * 1.8) ** 2)
    glow2 = np.exp(-(d2 ** 2) / 0.18)

    r = np.clip(r + glow1 * 8.0 + glow2 * 36.0, 0, 255)
    g = np.clip(g + glow1 * 48.0 + glow2 * 18.0, 0, 255)
    b = np.clip(b + glow1 * 62.0 + glow2 * 64.0, 0, 255)

    arr = np.stack([r, g, b], axis=-1).astype(np.uint8)
    img = Image.fromarray(arr, mode="RGB")
    draw = ImageDraw.Draw(img, "RGBA")

    # Subtle 60px tech grid
    grid_color = (148, 163, 184, 15)
    for gx in range(0, WIDTH, 60):
        draw.line([(gx, 0), (gx, HEIGHT)], fill=grid_color, width=1)
    for gy in range(0, HEIGHT, 60):
        draw.line([(0, gy), (WIDTH, gy)], fill=grid_color, width=1)

    # Subtle intersection dots
    dot_color = (56, 189, 248, 30)
    for gx in range(60, WIDTH, 180):
        for gy in range(120, HEIGHT, 180):
            draw.ellipse([gx - 2, gy - 2, gx + 2, gy + 2], fill=dot_color)

    return img


# ---------------------------------------------------------------------------
# Algorithmic pre-computations (real algorithms for sort_battle & monte_carlo)
# ---------------------------------------------------------------------------

@dataclass
class SortSnapshot:
    values: List[int]
    active: Tuple[int, int]
    sorted_indices: set
    comparisons: int
    swaps: int
    done: bool = False


def record_bubble_sort(initial: List[int]) -> List[SortSnapshot]:
    arr = list(initial)
    n = len(arr)
    snaps: List[SortSnapshot] = [SortSnapshot(list(arr), (-1, -1), set(), 0, 0, False)]
    comps = 0
    swaps = 0
    sorted_set: set = set()
    for i in range(n):
        swapped = False
        for j in range(0, n - i - 1):
            comps += 1
            if arr[j] > arr[j + 1]:
                arr[j], arr[j + 1] = arr[j + 1], arr[j]
                swaps += 1
                swapped = True
            snaps.append(SortSnapshot(list(arr), (j, j + 1), set(sorted_set), comps, swaps, False))
        sorted_set.add(n - 1 - i)
        if not swapped:
            break
    snaps.append(SortSnapshot(list(arr), (-1, -1), set(range(n)), comps, swaps, True))
    return snaps


def record_quick_sort(initial: List[int]) -> List[SortSnapshot]:
    arr = list(initial)
    n = len(arr)
    snaps: List[SortSnapshot] = [SortSnapshot(list(arr), (-1, -1), set(), 0, 0, False)]
    comps = 0
    swaps = 0
    fixed: set = set()

    def _qsort(lo: int, hi: int) -> None:
        nonlocal comps, swaps
        if lo >= hi:
            if 0 <= lo < n:
                fixed.add(lo)
            return
        pivot = arr[hi]
        i = lo
        for j in range(lo, hi):
            comps += 1
            if arr[j] < pivot:
                if i != j:
                    arr[i], arr[j] = arr[j], arr[i]
                    swaps += 1
                snaps.append(SortSnapshot(list(arr), (i, j), set(fixed), comps, swaps, False))
                i += 1
            else:
                snaps.append(SortSnapshot(list(arr), (j, hi), set(fixed), comps, swaps, False))
        arr[i], arr[hi] = arr[hi], arr[i]
        swaps += 1
        fixed.add(i)
        snaps.append(SortSnapshot(list(arr), (i, hi), set(fixed), comps, swaps, False))
        _qsort(lo, i - 1)
        _qsort(i + 1, hi)

    _qsort(0, n - 1)
    snaps.append(SortSnapshot(list(arr), (-1, -1), set(range(n)), comps, swaps, True))
    return snaps


def precompute_monte_carlo(trials: int, target: float, seed: int) -> List[float]:
    rng = random.Random(seed)
    hits = 0
    ratios: List[float] = []
    # Simulate batches so the curve reaches ~10,000 logical trials across `trials` plotted steps
    batch_size = max(1, 10000 // max(1, trials))
    total = 0
    for _ in range(trials):
        for _ in range(batch_size):
            total += 1
            if rng.random() < target:
                hits += 1
        ratios.append(hits / total)
    return ratios


# ---------------------------------------------------------------------------
# Drawing helpers
# ---------------------------------------------------------------------------

def draw_text_wrapped(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
    x: int,
    y: int,
    fill: Tuple[int, ...],
    line_gap: int = 12,
    align: str = "left",
) -> int:
    """Wrap Chinese/English mixed text cleanly inside `max_width`. Returns bottom y."""
    lines: List[str] = []
    for paragraph in text.split("\n"):
        cur = ""
        for ch in paragraph:
            test = cur + ch
            bbox = draw.textbbox((0, 0), test, font=font)
            if (bbox[2] - bbox[0]) <= max_width or not cur:
                cur = test
            else:
                lines.append(cur)
                cur = ch
        if cur:
            lines.append(cur)

    cur_y = y
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        lw = bbox[2] - bbox[0]
        lh = bbox[3] - bbox[1]
        if align == "center":
            lx = x + (max_width - lw) // 2
        else:
            lx = x
        draw.text((lx, cur_y), line, font=font, fill=fill)
        cur_y += lh + line_gap
    return cur_y


def draw_syntax_highlighted_line(
    draw: ImageDraw.ImageDraw,
    line: str,
    x: int,
    y: int,
    font: ImageFont.FreeTypeFont,
) -> None:
    """Lightweight Python syntax highlighter for crisp IDE terminal visuals."""
    stripped = line.lstrip()
    if stripped.startswith("#"):
        draw.text((x, y), line, font=font, fill=(100, 116, 139, 255))
        return

    token_pattern = re.compile(
        r"('[^']*'|\"[^\"]*\"|\b(?:def|for|in|if|else|return|import|range|len|print|while|and|or|not)\b|\b\d+(?:_\d+)*\b|[()\[\]{}:,=<>+\-/*]+|\s+|[^\s()\[\]{}:,=<>+\-/*'\"]+)"
    )
    keywords = {"def", "for", "in", "if", "else", "return", "import", "while", "and", "or", "not"}
    builtins = {"range", "len", "print"}

    cur_x = x
    for tok in token_pattern.findall(line):
        if tok.startswith(("'", '"')):
            color = (134, 239, 172, 255)  # soft emerald
        elif tok in keywords:
            color = (244, 114, 182, 255)  # neon pink
        elif tok in builtins:
            color = (56, 189, 248, 255)  # sky cyan
        elif re.fullmatch(r"\d+(?:_\d+)*", tok):
            color = (251, 191, 36, 255)  # amber
        elif re.fullmatch(r"[()\[\]{}:,=<>+\-/*]+", tok):
            color = (148, 163, 184, 255)  # slate
        else:
            color = (226, 232, 240, 255)  # crisp off-white
        draw.text((cur_x, y), tok, font=font, fill=color)
        bbox = draw.textbbox((0, 0), tok, font=font)
        cur_x += bbox[2] - bbox[0]


# ---------------------------------------------------------------------------
# Scene Renderers
# ---------------------------------------------------------------------------

class VideoRenderer:
    def __init__(self, episode: EpisodeSpec, fonts: FontManager) -> None:
        self.episode = episode
        self.fonts = fonts
        self.base_bg = build_base_background()
        self._scene_cache: Dict[str, dict] = {}
        self._prepare_scene_data()

    def _prepare_scene_data(self) -> None:
        for scene in self.episode.scenes:
            if scene.type == "sort_battle":
                size = int(scene.payload.get("array_size", 36))
                seed = int(scene.payload.get("seed", 42))
                rng = random.Random(seed)
                arr = list(range(1, size + 1))
                rng.shuffle(arr)
                self._scene_cache[scene.id] = {
                    "bubble": record_bubble_sort(arr),
                    "quick": record_quick_sort(arr),
                    "max_val": size,
                }
            elif scene.type == "monte_carlo":
                trials = int(scene.payload.get("trials", 400))
                target = float(scene.payload.get("target", 0.5))
                seed = int(scene.payload.get("seed", 7))
                self._scene_cache[scene.id] = {
                    "ratios": precompute_monte_carlo(trials, target, seed),
                    "target": target,
                }

    def _draw_global_hud(
        self,
        draw: ImageDraw.ImageDraw,
        scene: SceneSpec,
        scene_idx: int,
        total_scenes: int,
        global_progress: float,
        local_time: float,
        captions: List[CaptionSegment],
    ) -> None:
        accent = hex_to_rgba(scene.accent_color, 255)

        # Top progress bar
        bar_y = 92
        draw.rounded_rectangle(
            [SAFE_LEFT, bar_y, SAFE_RIGHT, bar_y + 8],
            radius=4,
            fill=(30, 41, 59, 200),
        )
        fill_w = max(12, int(SAFE_WIDTH * global_progress))
        draw.rounded_rectangle(
            [SAFE_LEFT, bar_y, SAFE_LEFT + fill_w, bar_y + 8],
            radius=4,
            fill=accent,
        )

        # Series badge (top-left) & AIGC disclosure pill (top-right inside safe box)
        tag_font = self.fonts.get("bold", 26)
        tag_text = f"  {self.episode.series_tag}  "
        tb = draw.textbbox((0, 0), tag_text, font=tag_font)
        tw = tb[2] - tb[0] + 20
        draw.rounded_rectangle(
            [SAFE_LEFT, 126, SAFE_LEFT + tw, 174],
            radius=24,
            fill=(15, 23, 42, 220),
            outline=hex_to_rgba(scene.accent_color, 180),
            width=2,
        )
        draw.text((SAFE_LEFT + 10, 134), tag_text, font=tag_font, fill=accent)

        if self.episode.aigc_declared:
            ai_font = self.fonts.get("reg", 22)
            ai_text = "AI 辅助生成"
            ab = draw.textbbox((0, 0), ai_text, font=ai_font)
            aw = ab[2] - ab[0] + 28
            draw.rounded_rectangle(
                [SAFE_RIGHT - aw, 128, SAFE_RIGHT, 172],
                radius=20,
                fill=(15, 23, 42, 185),
                outline=(100, 116, 139, 130),
                width=1,
            )
            draw.text((SAFE_RIGHT - aw + 14, 137), ai_text, font=ai_font, fill=(148, 163, 184, 230))

        # Scene headline & subheadline (smooth slide-in)
        enter = ease_out_cubic(local_time / 0.45)
        y_off = int((1.0 - enter) * 28)
        alpha = int(255 * enter)

        h_font = self.fonts.get("bold", 54)
        sub_font = self.fonts.get("reg", 30)
        y_after = draw_text_wrapped(
            draw,
            scene.headline,
            h_font,
            SAFE_WIDTH,
            SAFE_LEFT,
            212 + y_off,
            fill=(248, 250, 252, alpha),
            line_gap=10,
        )
        if scene.subheadline:
            draw_text_wrapped(
                draw,
                scene.subheadline,
                sub_font,
                SAFE_WIDTH,
                SAFE_LEFT,
                y_after + 6,
                fill=(148, 163, 184, alpha),
                line_gap=8,
            )

        # Douyin-style dynamic captions inside lower safe zone (y=1355..1490)
        active_cap: Optional[CaptionSegment] = None
        for cap in captions:
            if cap.start <= local_time <= cap.end + 0.08:
                active_cap = cap
                break
        if active_cap is None and captions:
            active_cap = captions[-1] if local_time > captions[-1].end else captions[0]

        if active_cap:
            cap_t = ease_out_back(min(1.0, max(0.0, (local_time - active_cap.start) / 0.16)))
            cap_font = self.fonts.get("bold", 40)
            text = active_cap.text
            cb = draw.textbbox((0, 0), text, font=cap_font)
            cw = cb[2] - cb[0]
            ch = cb[3] - cb[1]

            pad_x = 32
            pad_y = 20
            box_w = min(SAFE_WIDTH, cw + pad_x * 2)
            box_x = SAFE_LEFT + (SAFE_WIDTH - box_w) // 2
            box_y = 1365 + int((1.0 - cap_t) * 14)

            # Dark translucent caption pill with crisp neon underline
            draw.rounded_rectangle(
                [box_x, box_y, box_x + box_w, box_y + ch + pad_y * 2],
                radius=22,
                fill=(9, 13, 24, 228),
                outline=hex_to_rgba(scene.accent_color, 160),
                width=2,
            )
            # Subtle shadow + bright white text
            tx = box_x + (box_w - cw) // 2
            ty = box_y + pad_y - 4
            draw.text((tx + 2, ty + 2), text, font=cap_font, fill=(0, 0, 0, 200))
            draw.text((tx, ty), text, font=cap_font, fill=(255, 255, 255, 255))

        # Scene index indicator subtly above bottom margin
        idx_font = self.fonts.get("mono", 22)
        draw.text(
            (SAFE_LEFT, 1505),
            f"SCENE {scene_idx + 1:02d} / {total_scenes:02d}  ·  9:16 DATA MOTION",
            font=idx_font,
            fill=(100, 116, 139, 180),
        )

    def _draw_hook_card(
        self, draw: ImageDraw.ImageDraw, scene: SceneSpec, local_t: float, duration: float
    ) -> None:
        accent = hex_to_rgba(scene.accent_color, 255)
        p = scene.payload
        prog = ease_out_cubic(local_t / 0.8)

        # Central hero card
        card_top, card_bot = 390, 1240
        draw.rounded_rectangle(
            [SAFE_LEFT, card_top, SAFE_RIGHT, card_bot],
            radius=36,
            fill=(15, 23, 42, 215),
            outline=hex_to_rgba(scene.accent_color, 140),
            width=3,
        )

        # Pulsing ring behind metric
        pulse = 1.0 + 0.035 * math.sin(local_t * 4.5)
        cx, cy = SAFE_LEFT + SAFE_WIDTH // 2, 705
        r_outer = int(218 * pulse)
        draw.ellipse(
            [cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer],
            fill=hex_to_rgba(scene.accent_color, 20),
            outline=hex_to_rgba(scene.accent_color, 90),
            width=3,
        )
        r_inner = int(172 * pulse)
        draw.ellipse(
            [cx - r_inner, cy - r_inner, cx + r_inner, cy + r_inner],
            outline=hex_to_rgba(scene.accent_color, 55),
            width=2,
        )

        # Badge pill
        badge = p.get("badge", "硬核实测")
        b_font = self.fonts.get("bold", 32)
        bb = draw.textbbox((0, 0), badge, font=b_font)
        bw = bb[2] - bb[0] + 52
        draw.rounded_rectangle(
            [cx - bw // 2, 435, cx + bw // 2, 498],
            radius=31,
            fill=hex_to_rgba(scene.accent_color, 45),
            outline=accent,
            width=2,
        )
        draw.text((cx - (bb[2] - bb[0]) // 2, 448), badge, font=b_font, fill=accent)

        # Animated big metric count-up
        raw_metric = str(p.get("big_metric", "100×"))
        m = re.match(r"^(\d+(?:\.\d+)?)(.*)$", raw_metric)
        if m:
            target_num = float(m.group(1))
            suffix = m.group(2)
            cur_num = target_num * ease_out_cubic(local_t / 1.1)
            if "." in m.group(1):
                decimals = len(m.group(1).split(".")[1])
                disp_metric = f"{cur_num:.{decimals}f}{suffix}"
            else:
                disp_metric = f"{int(round(cur_num))}{suffix}"
        else:
            disp_metric = raw_metric

        # Auto-fit metric font cleanly inside the pulsing halo
        font_size = 142
        while font_size > 72:
            m_font = self.fonts.get("bold", font_size)
            mb = draw.textbbox((0, 0), disp_metric, font=m_font)
            if (mb[2] - mb[0]) <= 360:
                break
            font_size -= 10
        mw = mb[2] - mb[0]
        mh = mb[3] - mb[1]
        draw.text(
            (cx - mw // 2, cy - mh // 2 - 22),
            disp_metric,
            font=m_font,
            fill=(255, 255, 255, 255),
        )

        label = p.get("metric_label", "")
        l_font = self.fonts.get("reg", 32)
        lb = draw.textbbox((0, 0), label, font=l_font)
        draw.text(
            (cx - (lb[2] - lb[0]) // 2, 780),
            label,
            font=l_font,
            fill=(203, 213, 225, 235),
        )

        # VS comparison boxes sliding in from left & right
        vs_left = p.get("vs_left", "")
        vs_right = p.get("vs_right", "")
        if vs_left and vs_right:
            slide = int((1.0 - prog) * 90)
            box_w = 370
            box_y1, box_y2 = 965, 1135
            # Left box (coral red)
            lx = SAFE_LEFT + 36 - slide
            draw.rounded_rectangle(
                [lx, box_y1, lx + box_w, box_y2],
                radius=24,
                fill=(69, 10, 26, 210),
                outline=(255, 77, 109, 210),
                width=2,
            )
            draw_text_wrapped(
                draw,
                vs_left,
                self.fonts.get("bold", 34),
                box_w - 30,
                lx + 15,
                box_y1 + 58,
                fill=(255, 228, 230, 255),
                align="center",
            )

            # Right box (cyan/teal)
            rx = SAFE_RIGHT - 36 - box_w + slide
            draw.rounded_rectangle(
                [rx, box_y1, rx + box_w, box_y2],
                radius=24,
                fill=(6, 46, 56, 210),
                outline=accent,
                width=2,
            )
            draw_text_wrapped(
                draw,
                vs_right,
                self.fonts.get("bold", 34),
                box_w - 30,
                rx + 15,
                box_y1 + 58,
                fill=(207, 250, 254, 255),
                align="center",
            )

            # Center VS circle
            vs_font = self.fonts.get("bold", 34)
            draw.ellipse([cx - 38, 1012, cx + 38, 1088], fill=(15, 23, 42, 255), outline=(250, 204, 21, 255), width=3)
            vb = draw.textbbox((0, 0), "VS", font=vs_font)
            draw.text((cx - (vb[2] - vb[0]) // 2, 1028), "VS", font=vs_font, fill=(250, 204, 21, 255))

    def _draw_code_race(
        self, draw: ImageDraw.ImageDraw, scene: SceneSpec, local_t: float, duration: float
    ) -> None:
        p = scene.payload
        filename = p.get("filename", "demo.py")
        lines: List[str] = p.get("code_lines", [])
        groups: List[List[int]] = p.get("highlight_groups", [])

        top, bot = 385, 1265
        draw.rounded_rectangle(
            [SAFE_LEFT, top, SAFE_RIGHT, bot],
            radius=28,
            fill=(13, 19, 34, 240),
            outline=(51, 65, 85, 220),
            width=2,
        )
        # Terminal header bar
        draw.rounded_rectangle(
            [SAFE_LEFT, top, SAFE_RIGHT, top + 68],
            radius=28,
            fill=(24, 34, 56, 245),
        )
        draw.rectangle([SAFE_LEFT, top + 40, SAFE_RIGHT, top + 68], fill=(24, 34, 56, 245))
        # Traffic lights
        for idx, col in enumerate([(255, 95, 86, 255), (255, 189, 46, 255), (39, 201, 63, 255)]):
            cx = SAFE_LEFT + 38 + idx * 32
            cy = top + 34
            draw.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], fill=col)

        fn_font = self.fonts.get("mono", 25)
        draw.text((SAFE_LEFT + 148, top + 19), filename, font=fn_font, fill=(148, 163, 184, 240))

        # Active highlight group switches midway through the scene
        active_lines: set = set()
        if groups:
            g_idx = min(len(groups) - 1, int((local_t / max(0.1, duration)) * len(groups)))
            active_lines = set(groups[g_idx])

        # Progressive reveal during first 1.2s
        visible_count = max(1, min(len(lines), int((local_t / 1.1) * len(lines)) + 2))
        code_font = self.fonts.get("mono", 25)
        ln_font = self.fonts.get("mono", 22)
        row_h = 49
        start_y = top + 92

        for i, line in enumerate(lines[:visible_count]):
            ry = start_y + i * row_h
            if ry + row_h > bot - 20:
                break
            if i in active_lines:
                draw.rounded_rectangle(
                    [SAFE_LEFT + 18, ry - 4, SAFE_RIGHT - 18, ry + row_h - 6],
                    radius=10,
                    fill=hex_to_rgba(scene.accent_color, 34),
                    outline=hex_to_rgba(scene.accent_color, 110),
                    width=1,
                )
                # Left glowing accent indicator
                draw.rounded_rectangle(
                    [SAFE_LEFT + 18, ry - 4, SAFE_LEFT + 26, ry + row_h - 6],
                    radius=4,
                    fill=hex_to_rgba(scene.accent_color, 255),
                )

            # Line number
            draw.text((SAFE_LEFT + 36, ry + 4), f"{i + 1:2d}", font=ln_font, fill=(71, 85, 105, 220))
            draw_syntax_highlighted_line(draw, line, SAFE_LEFT + 88, ry + 2, code_font)

        # Blinking cursor on last visible line
        if int(local_t * 3) % 2 == 0 and visible_count <= len(lines):
            cy = start_y + (visible_count - 1) * row_h + 6
            if cy < bot - 35:
                draw.rectangle(
                    [SAFE_RIGHT - 42, cy, SAFE_RIGHT - 28, cy + 28],
                    fill=hex_to_rgba(scene.accent_color, 230),
                )

    def _draw_sort_battle(
        self, draw: ImageDraw.ImageDraw, scene: SceneSpec, local_t: float, duration: float
    ) -> None:
        cache = self._scene_cache[scene.id]
        bubble_snaps: List[SortSnapshot] = cache["bubble"]
        quick_snaps: List[SortSnapshot] = cache["quick"]
        max_val: int = cache["max_val"]

        # Synchronized step progression: both advance at the SAME algorithmic step/sec
        # so viewers visually witness Quick Sort finishing way ahead of Bubble Sort!
        total_steps = len(bubble_snaps) - 1
        step_idx = min(total_steps, int((local_t / max(0.5, duration - 0.6)) * total_steps))
        b_snap = bubble_snaps[step_idx]
        q_snap = quick_snaps[min(len(quick_snaps) - 1, step_idx)]

        panels = [
            ("冒泡排序 · Bubble Sort O(n²)", b_snap, 385, 795, (255, 77, 109, 255), len(bubble_snaps) - 1),
            ("快速排序 · Quick Sort O(n log n)", q_snap, 845, 1255, (0, 245, 212, 255), len(quick_snaps) - 1),
        ]

        title_f = self.fonts.get("bold", 30)
        stat_f = self.fonts.get("mono", 23)

        for label, snap, top, bot, color, _ in panels:
            border_col = (34, 197, 94, 230) if snap.done else color
            draw.rounded_rectangle(
                [SAFE_LEFT, top, SAFE_RIGHT, bot],
                radius=26,
                fill=(15, 23, 42, 228),
                outline=border_col,
                width=2,
            )
            draw.text((SAFE_LEFT + 28, top + 20), label, font=title_f, fill=(248, 250, 252, 255))

            # Status pill top-right of panel
            if snap.done:
                st_txt = f"✓ 完成! 仅 {snap.comparisons} 次比较"
                st_bg = (6, 78, 59, 230)
                st_fg = (52, 211, 153, 255)
            else:
                st_txt = f"比较 {snap.comparisons:3d}  |  交换 {snap.swaps:3d}"
                st_bg = (30, 41, 59, 230)
                st_fg = (203, 213, 225, 240)
            sb = draw.textbbox((0, 0), st_txt, font=stat_f)
            sw = sb[2] - sb[0] + 28
            draw.rounded_rectangle(
                [SAFE_RIGHT - sw - 22, top + 18, SAFE_RIGHT - 22, top + 62],
                radius=14,
                fill=st_bg,
            )
            draw.text((SAFE_RIGHT - sw - 8, top + 26), st_txt, font=stat_f, fill=st_fg)

            # Draw animated bars
            chart_l = SAFE_LEFT + 28
            chart_r = SAFE_RIGHT - 28
            chart_b = bot - 28
            chart_h = (bot - top) - 122
            n = len(snap.values)
            gap = 4
            bar_w = max(4, (chart_r - chart_l - gap * (n - 1)) / n)

            for i, val in enumerate(snap.values):
                bh = max(10, int((val / max_val) * chart_h))
                x1 = int(chart_l + i * (bar_w + gap))
                x2 = int(x1 + bar_w)
                y1 = chart_b - bh
                if snap.done:
                    b_col = (52, 211, 153, 255)
                elif i in snap.active:
                    b_col = (250, 204, 21, 255)  # bright yellow active comparison
                elif i in snap.sorted_indices:
                    b_col = color
                else:
                    b_col = (71, 85, 105, 220)
                draw.rounded_rectangle([x1, y1, x2, chart_b], radius=4, fill=b_col)

    def _draw_bar_chart(
        self, draw: ImageDraw.ImageDraw, scene: SceneSpec, local_t: float, duration: float
    ) -> None:
        p = scene.payload
        bars = p.get("bars", [])
        use_log = bool(p.get("log_scale", False))
        callout = p.get("callout", "")

        top, bot = 395, 1255
        draw.rounded_rectangle(
            [SAFE_LEFT, top, SAFE_RIGHT, bot],
            radius=30,
            fill=(15, 23, 42, 225),
            outline=(51, 65, 85, 210),
            width=2,
        )

        if not bars:
            return

        vals = [float(b["value"]) for b in bars]
        if use_log:
            scaled = [math.log10(max(1.0, v) + 1.0) for v in vals]
        else:
            scaled = vals
        max_s = max(scaled) or 1.0

        lbl_font = self.fonts.get("bold", 30)
        val_font = self.fonts.get("mono", 28)
        row_step = 132
        start_y = top + 48
        bar_area_w = SAFE_WIDTH - 96

        for i, (b, sv) in enumerate(zip(bars, scaled)):
            # Staggered spring animation per bar
            bar_prog = ease_out_cubic((local_t - i * 0.14) / 0.85)
            ry = start_y + i * row_step
            col = hex_to_rgba(b.get("color", "#00F5D4"), 255)

            # Label & animated numeric value
            draw.text((SAFE_LEFT + 48, ry), b["label"], font=lbl_font, fill=(241, 245, 249, 255))
            cur_v = int(round(float(b["value"]) * bar_prog))
            unit = p.get("unit", "")
            val_text = b["display"] if bar_prog >= 0.99 else f"{cur_v:,} {unit}".strip()
            vb = draw.textbbox((0, 0), val_text, font=val_font)
            draw.text((SAFE_RIGHT - 48 - (vb[2] - vb[0]), ry + 2), val_text, font=val_font, fill=col)

            # Track background
            track_y1 = ry + 48
            track_y2 = ry + 88
            draw.rounded_rectangle(
                [SAFE_LEFT + 48, track_y1, SAFE_LEFT + 48 + bar_area_w, track_y2],
                radius=14,
                fill=(30, 41, 59, 220),
            )
            # Animated glowing bar fill
            fill_w = max(18, int(bar_area_w * (sv / max_s) * bar_prog))
            draw.rounded_rectangle(
                [SAFE_LEFT + 48, track_y1, SAFE_LEFT + 48 + fill_w, track_y2],
                radius=14,
                fill=col,
            )

        if callout:
            c_font = self.fonts.get("bold", 28)
            cb = draw.textbbox((0, 0), callout, font=c_font)
            cw = min(SAFE_WIDTH - 80, cb[2] - cb[0] + 56)
            cx = SAFE_LEFT + (SAFE_WIDTH - cw) // 2
            draw.rounded_rectangle(
                [cx, bot - 110, cx + cw, bot - 42],
                radius=20,
                fill=hex_to_rgba(scene.accent_color, 35),
                outline=hex_to_rgba(scene.accent_color, 180),
                width=2,
            )
            draw.text(
                (cx + (cw - (cb[2] - cb[0])) // 2, bot - 92),
                callout,
                font=c_font,
                fill=hex_to_rgba(scene.accent_color, 255),
            )

    def _draw_monte_carlo(
        self, draw: ImageDraw.ImageDraw, scene: SceneSpec, local_t: float, duration: float
    ) -> None:
        cache = self._scene_cache[scene.id]
        ratios: List[float] = cache["ratios"]
        target: float = cache["target"]
        accent = hex_to_rgba(scene.accent_color, 255)

        top, bot = 395, 1255
        draw.rounded_rectangle(
            [SAFE_LEFT, top, SAFE_RIGHT, bot],
            radius=30,
            fill=(15, 23, 42, 225),
            outline=(51, 65, 85, 210),
            width=2,
        )

        prog = min(1.0, max(0.02, local_t / max(0.6, duration - 0.6)))
        n_vis = max(2, int(len(ratios) * prog))
        cur_ratio = ratios[n_vis - 1]
        sim_trials = int(10000 * prog)

        # Top telemetry readout
        big_f = self.fonts.get("bold", 78)
        sub_f = self.fonts.get("mono", 26)
        draw.text((SAFE_LEFT + 44, top + 34), f"{cur_ratio * 100:.2f}%", font=big_f, fill=accent)
        draw.text(
            (SAFE_LEFT + 48, top + 128),
            f"当前模拟次数 N = {sim_trials:,}  |  理论值 {target * 100:.1f}%",
            font=sub_f,
            fill=(148, 163, 184, 240),
        )

        # Plot frame
        pl, pr = SAFE_LEFT + 82, SAFE_RIGHT - 42
        pt, pb = top + 205, bot - 85
        pw = pr - pl
        ph = pb - pt
        draw.rounded_rectangle([pl, pt, pr, pb], radius=16, fill=(9, 13, 24, 210), outline=(51, 65, 85, 170), width=1)

        # Adaptive Y-axis grid & labels so both 50% and 66.7% targets sit comfortably centered
        if target > 0.6:
            y_min, y_max = 0.35, 0.90
            ticks = [0.4, 0.5, 0.6, 0.7, 0.8]
        elif target < 0.4:
            y_min, y_max = 0.10, 0.65
            ticks = [0.2, 0.3, 0.4, 0.5, 0.6]
        else:
            y_min, y_max = 0.25, 0.75
            ticks = [0.3, 0.4, 0.5, 0.6, 0.7]

        axis_f = self.fonts.get("mono", 20)
        for v in ticks:
            py = int(pb - ((v - y_min) / (y_max - y_min)) * ph)
            draw.line([(pl + 4, py), (pr - 4, py)], fill=(51, 65, 85, 90), width=1)
            draw.text((SAFE_LEFT + 18, py - 12), f"{int(v * 100)}%", font=axis_f, fill=(148, 163, 184, 200))

        # Dashed gold target reference line at exact target
        ty_clamped = max(y_min, min(y_max, target))
        t_py = int(pb - ((ty_clamped - y_min) / (y_max - y_min)) * ph)
        for dx in range(pl + 8, pr - 8, 22):
            draw.line([(dx, t_py), (min(dx + 12, pr - 8), t_py)], fill=(250, 204, 21, 220), width=3)

        # Plot convergence polyline
        pts: List[Tuple[int, int]] = []
        for idx in range(n_vis):
            px = int(pl + (idx / max(1, len(ratios) - 1)) * pw)
            val = max(y_min, min(y_max, ratios[idx]))
            py = int(pb - ((val - y_min) / (y_max - y_min)) * ph)
            pts.append((px, py))

        if len(pts) >= 2:
            draw.line(pts, fill=accent, width=5, joint="curve")
            lx, ly = pts[-1]
            draw.ellipse([lx - 14, ly - 14, lx + 14, ly + 14], fill=hex_to_rgba(scene.accent_color, 70))
            draw.ellipse([lx - 7, ly - 7, lx + 7, ly + 7], fill=(255, 255, 255, 255))

    def _draw_outro_cta(
        self, draw: ImageDraw.ImageDraw, scene: SceneSpec, local_t: float, duration: float
    ) -> None:
        p = scene.payload
        bullets: List[str] = p.get("bullets", [])
        cta: str = p.get("cta", "点赞关注，下期更精彩！")
        accent = hex_to_rgba(scene.accent_color, 255)

        top, bot = 405, 1245
        draw.rounded_rectangle(
            [SAFE_LEFT, top, SAFE_RIGHT, bot],
            radius=34,
            fill=(15, 23, 42, 225),
            outline=hex_to_rgba(scene.accent_color, 160),
            width=3,
        )

        b_font = self.fonts.get("bold", 34)
        cy = top + 72
        for i, text in enumerate(bullets):
            prog = ease_out_cubic((local_t - i * 0.25) / 0.5)
            alpha = int(255 * prog)
            x_shift = int((1.0 - prog) * 40)
            row_top = cy + i * 165
            draw.rounded_rectangle(
                [SAFE_LEFT + 44 + x_shift, row_top, SAFE_RIGHT - 44 + x_shift, row_top + 124],
                radius=22,
                fill=(30, 41, 59, int(210 * prog)),
                outline=hex_to_rgba(scene.accent_color, int(130 * prog)),
                width=2,
            )
            # Check circle
            cx = SAFE_LEFT + 94 + x_shift
            ccy = row_top + 62
            draw.ellipse([cx - 24, ccy - 24, cx + 24, ccy + 24], fill=hex_to_rgba(scene.accent_color, alpha))
            draw.text((cx - 12, ccy - 18), "✓", font=self.fonts.get("bold", 30), fill=(9, 13, 24, alpha))
            draw_text_wrapped(
                draw,
                text,
                b_font,
                SAFE_WIDTH - 220,
                SAFE_LEFT + 142 + x_shift,
                row_top + 38,
                fill=(248, 250, 252, alpha),
                line_gap=6,
            )

        # Pulsing CTA button at bottom of card
        pulse = 1.0 + 0.025 * math.sin(local_t * 6.0)
        btn_w = int((SAFE_WIDTH - 120) * pulse)
        btn_x = SAFE_LEFT + (SAFE_WIDTH - btn_w) // 2
        btn_y1, btn_y2 = bot - 155, bot - 58
        draw.rounded_rectangle(
            [btn_x, btn_y1, btn_x + btn_w, btn_y2],
            radius=48,
            fill=accent,
        )
        cta_f = self.fonts.get("bold", 34)
        cb = draw.textbbox((0, 0), cta, font=cta_f)
        draw.text(
            (SAFE_LEFT + (SAFE_WIDTH - (cb[2] - cb[0])) // 2, btn_y1 + 26),
            cta,
            font=cta_f,
            fill=(9, 13, 24, 255),
        )

    def render_frame(
        self,
        scene: SceneSpec,
        scene_idx: int,
        total_scenes: int,
        local_t: float,
        scene_dur: float,
        global_progress: float,
        captions: List[CaptionSegment],
    ) -> Image.Image:
        frame = self.base_bg.copy()
        draw = ImageDraw.Draw(frame, "RGBA")

        if scene.type == "hook_card":
            self._draw_hook_card(draw, scene, local_t, scene_dur)
        elif scene.type == "code_race":
            self._draw_code_race(draw, scene, local_t, scene_dur)
        elif scene.type == "sort_battle":
            self._draw_sort_battle(draw, scene, local_t, scene_dur)
        elif scene.type == "bar_chart":
            self._draw_bar_chart(draw, scene, local_t, scene_dur)
        elif scene.type == "monte_carlo":
            self._draw_monte_carlo(draw, scene, local_t, scene_dur)
        else:
            self._draw_outro_cta(draw, scene, local_t, scene_dur)

        self._draw_global_hud(
            draw,
            scene=scene,
            scene_idx=scene_idx,
            total_scenes=total_scenes,
            global_progress=global_progress,
            local_time=local_t,
            captions=captions,
        )
        return frame

    def render_video_stream(
        self,
        audio_results: List[SceneAudioResult],
        out_video_mp4: Path,
        preview_frames_dir: Optional[Path] = None,
    ) -> float:
        """Render all frames and pipe directly into FFmpeg H.264 encoder."""
        out_video_mp4.parent.mkdir(parents=True, exist_ok=True)
        if preview_frames_dir:
            preview_frames_dir.mkdir(parents=True, exist_ok=True)

        total_dur = sum(a.duration for a in audio_results)
        total_frames = sum(max(1, int(round(a.duration * FPS))) for a in audio_results)

        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-vcodec",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{WIDTH}x{HEIGHT}",
            "-r",
            str(FPS),
            "-i",
            "pipe:0",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "19",
            "-pix_fmt",
            "yuv420p",
            str(out_video_mp4),
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        assert proc.stdin is not None

        frame_counter = 0
        for s_idx, (scene, aud) in enumerate(zip(self.episode.scenes, audio_results)):
            n_frames = max(1, int(round(aud.duration * FPS)))
            mid_frame = n_frames // 2
            for f_i in range(n_frames):
                local_t = f_i / FPS
                g_prog = frame_counter / max(1, total_frames - 1)
                img = self.render_frame(
                    scene=scene,
                    scene_idx=s_idx,
                    total_scenes=len(self.episode.scenes),
                    local_t=local_t,
                    scene_dur=aud.duration,
                    global_progress=g_prog,
                    captions=aud.captions,
                )
                if preview_frames_dir and f_i == mid_frame:
                    img.save(preview_frames_dir / f"scene_{s_idx + 1:02d}_{scene.type}.jpg", quality=90)
                proc.stdin.write(img.tobytes())
                frame_counter += 1

        proc.stdin.close()
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"FFmpeg video encoding failed with exit code {ret}")
        return total_dur

    def render_cover(self, out_cover_jpg: Path) -> Path:
        """Generate a high-CTR 1080x1920 vertical cover image for Douyin."""
        img = self.base_bg.copy()
        draw = ImageDraw.Draw(img, "RGBA")
        accent_hex = self.episode.scenes[0].accent_color if self.episode.scenes else "#00F5D4"
        accent = hex_to_rgba(accent_hex, 255)

        # Bold top badge
        b_font = self.fonts.get("bold", 38)
        badge = self.episode.cover_badge
        bb = draw.textbbox((0, 0), badge, font=b_font)
        bw = bb[2] - bb[0] + 72
        cx = WIDTH // 2
        draw.rounded_rectangle(
            [cx - bw // 2, 340, cx + bw // 2, 418],
            radius=39,
            fill=accent,
        )
        draw.text((cx - (bb[2] - bb[0]) // 2, 355), badge, font=b_font, fill=(9, 13, 24, 255))

        # Huge cover title (centered in 3:4 profile crop safe area y=450..1350)
        t_font = self.fonts.get("bold", 94)
        y_end = draw_text_wrapped(
            draw,
            self.episode.cover_title,
            t_font,
            WIDTH - 140,
            70,
            490,
            fill=(255, 255, 255, 255),
            line_gap=26,
            align="center",
        )

        # Glowing divider bar
        draw.rounded_rectangle([cx - 180, y_end + 36, cx + 180, y_end + 48], radius=6, fill=accent)

        # Subtitle
        if self.episode.cover_subtitle:
            s_font = self.fonts.get("bold", 42)
            draw_text_wrapped(
                draw,
                self.episode.cover_subtitle,
                s_font,
                WIDTH - 160,
                80,
                y_end + 92,
                fill=(203, 213, 225, 255),
                line_gap=14,
                align="center",
            )

        # Decorative stylized mini bar-chart graphic at lower center
        bars = [0.22, 0.35, 0.58, 0.42, 0.85, 0.65, 1.0, 0.72, 0.48]
        chart_y = 1390
        chart_h = 240
        bar_w = 56
        gap = 22
        total_w = len(bars) * bar_w + (len(bars) - 1) * gap
        start_x = (WIDTH - total_w) // 2
        for i, h_ratio in enumerate(bars):
            bh = int(chart_h * h_ratio)
            bx = start_x + i * (bar_w + gap)
            col = accent if i in (4, 6) else (56, 189, 248, 175)
            draw.rounded_rectangle([bx, chart_y - bh, bx + bar_w, chart_y], radius=12, fill=col)

        out_cover_jpg.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_cover_jpg, format="JPEG", quality=93)
        return out_cover_jpg
