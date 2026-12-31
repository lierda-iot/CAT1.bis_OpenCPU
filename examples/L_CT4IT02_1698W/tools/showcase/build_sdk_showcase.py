#!/usr/bin/env python3
"""Render the current V17 showcase from the V16 checked evidence archive.

This is the single canonical showcase generator. The evidence archive,
source manifest and historical builders live under docs/internal; the
public tree keeps only this script and the final GIF.

Usage:
    python -B examples/L_CT4IT02_1698W/tools/showcase/build_sdk_showcase.py

The script requires the internal archive; a public clone contains only the
already-built GIF and cannot regenerate it.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat


HERE = Path(__file__).resolve()
PROJECT = HERE.parents[2]
ROOT = HERE.parents[4]
VERSION = "v17"
ARCHIVE_ROOT = ROOT / "docs" / "internal" / "examples" / "L_CT4IT02_1698W" / "docs" / "showcase"
OUT = ARCHIVE_ROOT / VERSION
BASE = OUT.with_name("v16")
EVIDENCE = OUT / "evidence"
MANIFEST = OUT / "sdk-app-showcase-source-manifest.json"
GIF_NAME = "Lierda CAT.1bit.opensdk-app-showcase.gif"
PUBLIC_GIF = PROJECT / "docs" / "showcase" / GIF_NAME

# --- The nine helpers formerly imported from shared/v4, inlined so this file stands alone. ---


def font_path(name: str) -> str:
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    candidate = windir / "Fonts" / name
    if candidate.is_file():
        return str(candidate)
    raise FileNotFoundError("required font missing: %s" % candidate)


FONTS = {
    "cn": font_path("msyh.ttc"),
    "cn_bold": font_path("msyhbd.ttc"),
    "en": font_path("segoeui.ttf"),
    "en_semibold": font_path("seguisb.ttf"),
    "mono": font_path("consola.ttf"),
}


@lru_cache(maxsize=None)
def load_font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONTS[kind], size)


@lru_cache(maxsize=None)
def circle_mask(diameter: int) -> Image.Image:
    big = Image.new("L", (diameter * 4, diameter * 4), 0)
    ImageDraw.Draw(big).ellipse((0, 0, diameter * 4 - 1, diameter * 4 - 1), fill=255)
    return big.resize((diameter, diameter), Image.Resampling.LANCZOS)


def fit_square(image: Image.Image, diameter: int) -> Image.Image:
    image = image.convert("RGB")
    side = min(image.size)
    left = (image.width - side) // 2
    top = (image.height - side) // 2
    image = image.crop((left, top, left + side, top + side))
    return image.resize((diameter, diameter), Image.Resampling.LANCZOS)


def tracked(draw: ImageDraw.ImageDraw, xy: tuple[float, float], text: str,
            use_font: ImageFont.FreeTypeFont, fill: tuple[int, int, int],
            tracking: float = 1.2) -> float:
    x, y = xy
    for char in text:
        draw.text((x, y), char, font=use_font, fill=fill)
        x += draw.textlength(char, font=use_font) + tracking
    return x


def tracked_width(draw: ImageDraw.ImageDraw, text: str,
                  use_font: ImageFont.FreeTypeFont, tracking: float = 1.2) -> float:
    return sum(draw.textlength(char, font=use_font) + tracking for char in text)


@dataclass(frozen=True)
class Scene:
    id: str
    kind: str
    title: str
    title_en: str
    desc: str
    features: tuple[str, ...]
    images: tuple[Path, ...]
    source_type: str
    source_label: str
    source_date: str
    license: str = ""
    screen: str = "round"
    state_sources: tuple[tuple[str, str, str], ...] | None = None


def rel(path: Path) -> str:
    return path.resolve().relative_to(ROOT.resolve()).as_posix()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def scene_source(scene: Scene, state: int) -> tuple[str, str, str]:
    if scene.state_sources:
        return scene.state_sources[min(state, len(scene.state_sources) - 1)]
    return scene.source_type, scene.source_label, scene.source_date


SIZE = (864, 486)
LEFT, RIGHT = 48, 816
SCREEN, SCREEN_XY = 360, (48, 58)
TEXT_X = 454
RULE_Y, FOOTER_Y = 440, 452
CHAPTERS = 21

# Ten named tokens replace six names plus five inline hex values. Every colour
# used by this renderer comes from here, so a palette change stays one edit.
TOKENS = {
    "bg_base": "#0b1726",
    "bg_elev": "#10233a",
    "bg_inset": "#071520",
    "line_hair": "#1d3348",
    "line_base": "#36516a",
    "text_primary": "#f4f8ff",
    "text_secondary": "#b6c8dd",
    "accent_primary": "#68eed4",
    "accent_secondary": "#5aa9ff",
    "accent_warn": "#ffc46b",
}

# Six type steps replace nineteen ad-hoc sizes. A page uses at most three.
TYPE = {"mono": 12, "meta": 14, "body": 17, "lead": 22, "title": 44, "display": 56}

SOURCE_NAMES = {
    "asset": "素材帧", "device": "真机归档", "simulator": "模拟器",
    "upstream": "上游模拟器", "generated": "能力示意",
}
# Archive and upstream frames are not captured in this run, so their badge is
# the only place the amber token is allowed to appear.
STALE_SOURCES = {"asset", "device", "upstream", "generated"}
SECTION_NAMES = {"home": "板卡", "menu": "入口", "app": "应用", "demo": "演示", "hardware": "系统"}

# Each line fits the left panel. The source manifest retains the detailed context.
COPY = {
    "boot_splash": "自选品牌开机画面",
    "board_map": "点按热区，查看板载硬件",
    "menu": "左右滑动，点按打开应用",
    "explore": "扫码了解项目",
    "settings": "切换首页，调节亮度与音量",
    "watch": "地球表盘显示时间与日期",
    "photos": "绑定设备，推送图片\n浏览照片与 GIF",
    "attitude": "查看三轴姿态与倾斜角度",
    "salary": "按工作时段计算实时收入",
    "location": "查看经纬度与地名",
    "music": "流式 MP3、播放进度与音量",
    "pomodoro": "专注、短休与长休循环",
    "quiz": "答题看解析，刷新连对纪录",
    "tetris": "旋转落块，挑战最高分",
    "recorder": "一键录音，随时回放",
    "ai_voice_assistant": "通过蜂窝网络进行语音对话",
    "tank": "养鱼、逛商店、解锁里程碑",
    "keymon": "查看按键事件与最近记录",
    "audio_meter": "读取麦克风峰值与均值",
    "battery_ui": "一屏查看电量、充电与电压",
    "hardware": "聚焦蜂窝连接、音频和圆屏显示",
}

FLOW_V13 = (
    ("USER", "用户", "一句话需求", "一个想法"),
    ("AGENT", "AI Agent", "写码 · 编译", "模拟器 · 烧录"),
    ("SIMULATOR", "PC 模拟器", "先出图", "秒级预览"),
    ("BOARD", "真机", "烧录运行", "本板画面"),
    ("SCREENSHOT", "截图", "取证交付", "PNG · 清单"),
)

CAPABILITIES_V13 = (
    ("01", "选板", "先确认目标板卡，再进入规格与构建"),
    ("02", "规格", "产品专家：可观察验收、只读 review、用户确认"),
    ("03", "协作", "固件开发专家 / 审查 / 测试专家：隔离提案，handoff 可恢复"),
    ("04", "证据", "build / sim / device / checklist 分层记录"),
    ("05", "收口", "输入、源码或构建变化即过期；缺证保持 NOT RUN"),
)


def write(draw, xy, content, level, color=None, *, kind="cn", width=None, anchor="lt"):
    """Draw one text run at a named type step, refusing to overflow its box."""
    font = load_font(kind, TYPE[level])
    if width is not None:
        left, _, right, _ = draw.textbbox(xy, content, font=font, anchor=anchor)
        if right - left > width:
            raise ValueError(f"Text exceeds {width}px: {content}")
    draw.text(xy, content, font=font, fill=color or TOKENS["text_primary"], anchor=anchor)


def brackets(draw):
    """Four 10px corner marks: cheap structure without another filled panel.

    They sit at y=16/436 so the header (27-41) and the 440px rule stay clear.
    """
    color = TOKENS["line_base"]
    for x, y, dx, dy in ((LEFT - 16, 16, 1, 1), (RIGHT, 16, -1, 1),
                         (LEFT - 16, 436, 1, -1), (RIGHT, 436, -1, -1)):
        draw.line((x, y, x + 10 * dx, y), fill=color, width=1)
        draw.line((x, y, x, y + 10 * dy), fill=color, width=1)


def canvas(section, index=None):
    frame = Image.new("RGB", SIZE, TOKENS["bg_base"])
    draw = ImageDraw.Draw(frame)
    brackets(draw)
    draw.rounded_rectangle((LEFT, 29, LEFT + 8, 37), radius=2, fill=TOKENS["accent_primary"])
    write(draw, (LEFT + 18, 27), "Lierda CAT.1bit OpenCPU SDK", "meta", kind="en_semibold")
    # Six pixels of clearance keep the label off the top-right corner bracket.
    header = f"{section} · {index}" if index else section
    write(draw, (RIGHT - 6, 27), header, "meta", TOKENS["text_secondary"], anchor="rt")
    draw.line((LEFT, RULE_Y, RIGHT, RULE_Y), fill=TOKENS["line_base"], width=1)
    return frame, draw


def footer(draw, label, progress):
    write(draw, (LEFT, FOOTER_Y), label, "mono", TOKENS["text_secondary"])
    # 21 segments of 7px with 3px gaps fill the 207px rail exactly.
    step, seg, gap = 21, 7, 3
    filled = max(0, min(step, round(progress * step)))
    for slot in range(step):
        x = 609 + slot * (seg + gap)
        color = TOKENS["accent_primary"] if slot < filled else TOKENS["line_hair"]
        draw.rectangle((x, 457, x + seg, 461), fill=color)


def place_screen(frame, image, shape="circle"):
    x, y = SCREEN_XY
    draw = ImageDraw.Draw(frame)
    if shape == "rect":
        fitted = image.copy()
        fitted.thumbnail((SCREEN, SCREEN), Image.Resampling.LANCZOS)
        left = x + (SCREEN - fitted.width) // 2
        top = y + (SCREEN - fitted.height) // 2
        draw.rounded_rectangle((left - 11, top - 11, left + fitted.width + 10,
                                top + fitted.height + 10), radius=13,
                               outline=TOKENS["line_base"], width=1)
        draw.rounded_rectangle((left - 6, top - 6, left + fitted.width + 5,
                                top + fitted.height + 5), radius=11,
                               fill=TOKENS["bg_elev"], outline=TOKENS["accent_secondary"],
                               width=1)
        frame.paste(fitted, (left, top))
        return

    fitted = fit_square(image, SCREEN)
    draw.ellipse((x - 11, y - 11, x + SCREEN + 10, y + SCREEN + 10),
                 outline=TOKENS["line_base"], width=1)
    draw.ellipse((x - 6, y - 6, x + SCREEN + 5, y + SCREEN + 5),
                 fill=TOKENS["bg_elev"], outline=TOKENS["line_base"], width=1)
    draw.arc((x - 5, y - 5, x + SCREEN + 4, y + SCREEN + 4), 200, 244,
             fill=TOKENS["accent_secondary"], width=1)
    frame.paste(fitted, (x, y), circle_mask(SCREEN))


def screen(frame, path, shape="circle"):
    with Image.open(path) as source:
        place_screen(frame, source.convert("RGB"), shape)


def opening():
    frame, draw = canvas("SDK Showcase")
    picks = (
        EVIDENCE / "boot-05.png",
        EVIDENCE / "board-map-home.png",
        EVIDENCE / "menu-06-settings.png",
        EVIDENCE / "photos-page.png",
        EVIDENCE / "attitude-page.png",
    )
    diameter, gap, y = 148, 16, 44
    total_width = len(picks) * diameter + (len(picks) - 1) * gap
    start = (SIZE[0] - total_width) // 2
    inset = Image.new("RGB", (diameter, diameter), TOKENS["bg_inset"])
    for index, path in enumerate(picks):
        with Image.open(path) as source:
            thumb = fit_square(source.convert("RGB"), diameter - 14)
        # A 6% tone-down keeps a white boot frame from punching a hole in the
        # dark poster; the source PNG keeps its pixels unchanged.
        thumb = Image.blend(thumb, inset.resize(thumb.size), 0.06)
        x = start + index * (diameter + gap)
        draw.ellipse((x, y, x + diameter, y + diameter), fill=TOKENS["bg_inset"],
                     outline=TOKENS["line_base"], width=1)
        frame.paste(thumb, (x + 7, y + 7), circle_mask(diameter - 14))

    title_font = load_font("en_semibold", TYPE["display"])
    cx = SIZE[0] // 2
    for line, color, top, tracking in (
        ("Lierda CAT.1bit", TOKENS["text_primary"], 198, 0.5),
        ("OPENSDK SHOWCASE", TOKENS["accent_primary"], 258, 1.2),
    ):
        width = tracked_width(draw, line, title_font, tracking)
        if width > SIZE[0] - 96:
            raise ValueError(f"Opening title exceeds the safe width: {width}px")
        tracked(draw, ((SIZE[0] - width) / 2, top), line, title_font, color, tracking)

    write(draw, (cx, 346), "一句话，一个想法，一块会动的屏。", "lead",
          TOKENS["text_secondary"], kind="cn_bold", anchor="mt")
    write(draw, (cx, 378), "VIBE CODING · 2.1 INCH ROUND 360×360", "mono",
          TOKENS["accent_secondary"], kind="en_semibold", anchor="mt")
    write(draw, (LEFT, 406), "L_CT4IT02_1698W", "mono", TOKENS["text_secondary"])
    write(draw, (RIGHT, 406), f"{CHAPTERS} CHAPTERS · 864×486", "mono",
          TOKENS["text_secondary"], anchor="rt")
    footer(draw, "SDK SHOWCASE", 0)
    return frame


def flow_page(active=None):
    frame, draw = canvas("Vibe Coding")
    write(draw, (LEFT, 78), "VIBE CODING", "meta", TOKENS["accent_primary"], kind="en_semibold")
    write(draw, (LEFT, 112), "从一句话，到一块会动的屏", "title", kind="cn_bold", width=768)
    write(draw, (LEFT, 172), "用户提需求，AI Agent 负责实现；模拟器先试错，真机留下最终证据。",
          "body", TOKENS["text_secondary"], width=768)

    width, gap, top, height = 144, 11, 232, 132
    for index, (role, title, line1, line2) in enumerate(FLOW_V13):
        x = LEFT + index * (width + gap)
        current = active == index
        draw.rounded_rectangle((x, top, x + width, top + height), radius=14,
                               fill=TOKENS["bg_elev"],
                               outline=TOKENS["accent_primary"] if current else TOKENS["line_hair"],
                               width=2 if current else 1)
        if current:
            draw.rounded_rectangle((x + 2, top + 18, x + 5, top + height - 18), radius=2,
                                   fill=TOKENS["accent_primary"])
        write(draw, (x + 16, top + 18), role, "mono",
              TOKENS["accent_primary"] if current else TOKENS["accent_secondary"],
              kind="en_semibold", width=110)
        write(draw, (x + 16, top + 42), title, "lead", kind="cn_bold", width=110)
        write(draw, (x + 16, top + 86), line1, "meta", TOKENS["text_secondary"], width=110)
        write(draw, (x + 16, top + 106), line2, "meta", TOKENS["text_secondary"], width=110)
        if index < len(FLOW_V13) - 1:
            mid_x, mid_y = x + width + gap / 2, top + height / 2
            draw.line((mid_x - 4, mid_y - 7, mid_x + 2, mid_y), fill=TOKENS["line_base"], width=2)
            draw.line((mid_x + 2, mid_y, mid_x - 4, mid_y + 7), fill=TOKENS["line_base"], width=2)
    draw.line((LEFT, 390, LEFT + 24, 390), fill=TOKENS["accent_primary"], width=2)
    write(draw, (LEFT + 36, 382), "每一步都留下可核对的产物", "body", TOKENS["text_secondary"])
    footer(draw, "从需求到验收", 1)
    return frame


def capabilities_page(active=None):
    frame, draw = canvas("Vibe Coding")
    write(draw, (LEFT, 70), "VIBECODING CAPABILITIES", "meta", TOKENS["accent_primary"],
          kind="en_semibold")
    write(draw, (LEFT, 104), "把一句话，做成可复核的闭环", "title", kind="cn_bold", width=768)
    write(draw, (LEFT, 164), "产品、固件、审查和测试围绕同一份证据协作，结论随输入变化重新核对。",
          "body", TOKENS["text_secondary"], width=768)

    # Five 38px rows with 8px gaps end at y=418, clear of the 440px rule.
    top, row_h, gap = 196, 38, 8
    for index, (number, title, detail) in enumerate(CAPABILITIES_V13):
        y = top + index * (row_h + gap)
        current = active == index
        draw.rounded_rectangle((LEFT, y, RIGHT, y + row_h), radius=10, fill=TOKENS["bg_elev"],
                               outline=TOKENS["accent_primary"] if current else TOKENS["line_hair"],
                               width=2 if current else 1)
        draw.rounded_rectangle((LEFT + 12, y + 7, LEFT + 51, y + 31), radius=8,
                               fill=TOKENS["bg_inset"], outline=TOKENS["line_hair"], width=1)
        write(draw, (LEFT + 31, y + 19), number, "mono", TOKENS["accent_secondary"],
              kind="en_semibold", anchor="mm")
        write(draw, (LEFT + 68, y + 7), title, "lead", kind="cn_bold", width=86)
        write(draw, (LEFT + 174, y + 10), detail, "meta", TOKENS["text_secondary"], width=594)
    footer(draw, "Vibecoding 能力", 1)
    return frame


def hardware_art():
    art = Image.new("RGB", (SCREEN, SCREEN), TOKENS["bg_base"])
    draw = ImageDraw.Draw(art)
    center, radius = SCREEN // 2, 166
    draw.ellipse((center - radius, center - radius, center + radius, center + radius),
                 fill=TOKENS["bg_inset"], outline=TOKENS["line_base"], width=1)
    draw.ellipse((center - radius + 9, center - radius + 9,
                  center + radius - 9, center + radius - 9),
                 outline=TOKENS["accent_secondary"], width=1)
    # 24 ticks: the ring reads as an instrument bezel at playback size.
    for step in range(24):
        angle = math.radians(step * 15)
        for r0, r1 in ((radius - 20, radius - 14),):
            draw.line((center + r0 * math.cos(angle), center + r0 * math.sin(angle),
                       center + r1 * math.cos(angle), center + r1 * math.sin(angle)),
                      fill=TOKENS["line_base"], width=1)
    for offset in range(-120, 121, 30):
        draw.line((center - 118, center + offset, center + 118, center + offset),
                  fill=TOKENS["line_hair"], width=1)
        draw.line((center + offset, center - 118, center + offset, center + 118),
                  fill=TOKENS["line_hair"], width=1)

    chip = (center - 61, center - 61, center + 61, center + 61)
    draw.rounded_rectangle(chip, radius=10, fill=TOKENS["bg_elev"],
                           outline=TOKENS["accent_secondary"], width=2)
    for offset in range(-48, 49, 16):
        draw.line((center + offset, center - 73, center + offset, center - 61),
                  fill=TOKENS["accent_secondary"], width=2)
        draw.line((center + offset, center + 61, center + offset, center + 73),
                  fill=TOKENS["accent_secondary"], width=2)
        draw.line((center - 73, center + offset, center - 61, center + offset),
                  fill=TOKENS["accent_secondary"], width=2)
        draw.line((center + 61, center + offset, center + 73, center + offset),
                  fill=TOKENS["accent_secondary"], width=2)
    write(draw, (center, center - 13), "NT26F8D0", "body", kind="en_semibold", anchor="mm")
    write(draw, (center, center + 20), "OPENCPU", "mono", TOKENS["text_secondary"],
          kind="en_semibold", anchor="mm")

    for x, y, label in ((center, center - 135, "CAT.1"), (center + 135, center, "LCD"),
                        (center, center + 135, "AUDIO"), (center - 135, center, "GNSS")):
        draw.rounded_rectangle((x - 35, y - 12, x + 35, y + 12), radius=6,
                               fill=TOKENS["bg_elev"], outline=TOKENS["line_hair"], width=1)
        write(draw, (x, y), label, "mono", TOKENS["accent_secondary"],
              kind="en_semibold", anchor="mm")
    return art


def application(scene, state, order, total):
    frame, draw = canvas(SECTION_NAMES[scene.kind], f"{order:02d}/{total:02d}")
    write(draw, (TEXT_X, 118), scene.title_en, "meta", TOKENS["accent_primary"],
          kind="en_semibold", width=360)
    write(draw, (TEXT_X, 152), scene.title, "title", kind="cn_bold", width=362)
    for i, line in enumerate(COPY[scene.id].splitlines()):
        write(draw, (TEXT_X, 222 + 30 * i), line, "lead", TOKENS["text_secondary"], width=362)

    source, source_label, _ = scene_source(scene, state)
    badge = "归档＋模拟" if source_label == "真机归档+模拟器标签" else SOURCE_NAMES[source]
    tint = TOKENS["accent_warn"] if source in STALE_SOURCES else TOKENS["accent_secondary"]
    draw.line((TEXT_X, 336, RIGHT, 336), fill=TOKENS["line_hair"], width=1)
    write(draw, (TEXT_X, 348), "SOURCE", "mono", TOKENS["line_base"], kind="en_semibold")
    draw.rounded_rectangle((TEXT_X, 368, TEXT_X + 128, 398), radius=15,
                           fill=TOKENS["bg_elev"], outline=TOKENS["line_hair"], width=1)
    write(draw, (TEXT_X + 64, 383), badge, "meta", tint, anchor="mm")
    if scene.images:
        screen(frame, scene.images[state], scene.screen)
    else:
        place_screen(frame, hardware_art(), scene.screen)
    footer(draw, "圆屏体验" if scene.kind != "hardware" else "OpenCPU 平台", order / total)
    return frame


def closing():
    frame, draw = canvas("应用展示")
    write(draw, (LEFT, 148), "先预览，再上板。", "display", kind="cn_bold")
    write(draw, (LEFT, 244), "用看得见的结果验收。", "lead", TOKENS["accent_primary"])
    draw.line((LEFT, 306, RIGHT, 306), fill=TOKENS["line_hair"], width=1)
    write(draw, (LEFT, 318), "L_CT4IT02_1698W · 864×486", "mono", TOKENS["text_secondary"])
    write(draw, (RIGHT, 318), "2026-12-24", "mono", TOKENS["text_secondary"], anchor="rt")
    footer(draw, "SDK SHOWCASE", 1)
    return frame


def state_ms(scene_id, state, count):
    if scene_id == "boot_splash":
        return 280 if state + 1 < count else 700
    if scene_id == "photos":
        return 1100 if state < 2 else 100
    if scene_id == "board_map" and state == 0:
        return 1700
    if count == 1:
        return 1900
    if scene_id in {"recorder", "pomodoro", "location"}:
        return 1050
    return 820


def build(scenes):
    frames, durations, chapters, timeline = [], [], [], []

    def add(chapter_id, stills, times, preview=None):
        timeline.append({"id": chapter_id, "start_frame": len(frames),
                         "frame_count": len(stills), "duration_ms": sum(times)})
        frames.extend(stills)
        durations.extend(times)
        chapters.append(stills[0] if preview is None else preview)

    add("opening", [opening()], [2400])
    add("vibe_flow", [flow_page(i) for i in range(len(FLOW_V13))],
        [780, 780, 780, 780, 1300], flow_page())
    add("vibe_capabilities", [capabilities_page(i) for i in range(len(CAPABILITIES_V13))],
        [780, 780, 780, 780, 1300], capabilities_page())
    for order, scene in enumerate(scenes, 1):
        count = max(1, len(scene.images))
        add(scene.id, [application(scene, i, order, len(scenes)) for i in range(count)],
            [state_ms(scene.id, i, count) for i in range(count)])
    add("closing", [closing()], [2400])
    return frames, durations, chapters, timeline


def record(path, **extra):
    return {"path": rel(path), "bytes": path.stat().st_size,
            "sha256": sha256(path), **extra}


def quantize(frame, colors):
    return frame.quantize(colors=colors, method=Image.Quantize.MEDIANCUT,
                          dither=Image.Dither.NONE)


def error(reference, encoded):
    return sum(ImageStat.Stat(ImageChops.difference(reference, encoded)).mean) / 3


def save_gif(path, frames, durations):
    paletted = [quantize(frame, 256) for frame in frames]
    paletted[0].save(path, save_all=True, append_images=paletted[1:],
                     duration=durations, loop=0, optimize=False, disposal=1,
                     include_color_table=True)
    decoded_errors, baseline_errors = [], []
    with Image.open(path) as saved:
        if saved.n_frames != len(frames) or saved.size != SIZE or saved.info.get("loop") != 0:
            raise ValueError("GIF structure does not match the planned playback")
        for index, (reference, expected_ms) in enumerate(zip(frames, durations)):
            saved.seek(index)
            if saved.info.get("duration") != expected_ms:
                raise ValueError(f"GIF frame {index}: expected {expected_ms} ms")
            decoded = saved.convert("RGB")
            if ImageChops.difference(decoded, paletted[index].convert("RGB")).getbbox():
                raise ValueError(f"GIF frame {index} changed during encoding")
            decoded_errors.append(error(reference, decoded))
            baseline_errors.append(error(reference, quantize(reference, 128).convert("RGB")))

    return record(path, size=list(SIZE), input_frames=len(frames), frames=len(frames),
                  duration_s=sum(durations) / 1000, gif_play_frame_ms=100,
                  duration_counts=dict(sorted(Counter(durations).items())),
                  palette_mode="per-frame adaptive 256-color local color table",
                  mean_rgb_mae=round(sum(decoded_errors) / len(frames), 3),
                  max_frame_rgb_mae=round(max(decoded_errors), 3),
                  same_frames_128_color_mean_rgb_mae=round(sum(baseline_errors) / len(frames), 3))


def save_png(path, image):
    image.save(path, optimize=True)
    return record(path, size=list(image.size))


def contact_sheet(chapters):
    width, height, gap, cols = 384, 216, 12, 5
    rows = (len(chapters) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * width + (cols + 1) * gap,
                              rows * height + (rows + 1) * gap), TOKENS["bg_base"])
    for i, chapter in enumerate(chapters):
        sheet.paste(chapter.resize((width, height), Image.Resampling.LANCZOS),
                    (gap + (i % cols) * (width + gap), gap + (i // cols) * (height + gap)))
    return sheet


def scenes_from_base():
    """Load the V16 inventory and re-point every image at this version's copies."""
    source = json.loads((BASE / "sdk-app-showcase-source-manifest.json").read_text(encoding="utf-8"))
    if source["version"] != "v16":
        raise ValueError("V17 input lock must be the V16 source manifest")
    scenes = []
    for entry in source["scenes"]:
        expected = COPY[entry["id"]].replace("\n", "；")
        if entry["summary"] != expected:
            raise ValueError(f"{entry['id']}: copy differs from the V16 manifest")
        if entry["id"] == "salary":
            # V17 presentation-only rename; the product app/source stays unchanged.
            entry["title"] = "Pay Day"
            entry["title_en"] = "PAY DAY"
        paths, state_sources = [], []
        for image in entry["images"]:
            path = EVIDENCE / Path(image["path"]).name
            if sha256(path) != image["sha256"]:
                raise ValueError(f"V17 evidence differs from V16: {path.name}")
            image["path"] = rel(path)
            paths.append(path)
            state_sources.append((image["source_type"], image["source_label"], image["source_date"]))
        scenes.append(Scene(entry["id"], entry["kind"], entry["title"], entry["title_en"],
                                    entry["summary"], tuple(entry["features"]), tuple(paths),
                                    "generated", "能力示意", "", entry["license_status"],
                                    entry["screen"], tuple(state_sources)))
    hardware = next(scene for scene in scenes if scene.id == "hardware")
    if tuple(hardware.features) != ("CAT.1", "AUDIO", "LCD", "GNSS"):
        raise ValueError("V17 expects the V16 hardware feature set")
    return source, scenes


def main():
    if not OUT.is_dir():
        raise SystemExit(
            f"showcase internal archive not found: {OUT}; "
            "this generator requires docs/internal evidence (a public clone ships only the GIF)"
        )
    source, scenes = scenes_from_base()
    frames, durations, chapters, timeline = build(scenes)
    photos = next(chapter for chapter in timeline if chapter["id"] == "photos")
    start = photos["start_frame"] + 2
    if durations[start:start + 30] != [100] * 30 or durations.count(100) != 30:
        raise ValueError("Photos must contain exactly 30 consecutive 100 ms animation frames")

    # Previews and the source manifest stay in the internal archive. Only the
    # final GIF is published to the public docs/showcase directory.
    outputs = {
        "contact_sheet": save_png(OUT / "sdk-app-showcase-contact-sheet.png", contact_sheet(chapters)),
        "cover": save_png(OUT / "sdk-app-showcase-cover.png", chapters[0]),
        "vibe_flow_diagram": save_png(OUT / "vibe-coding-flow.png", flow_page()),
        "vibe_capabilities_diagram": save_png(OUT / "vibecoding-capabilities.png",
                                              capabilities_page()),
    }
    PUBLIC_GIF.parent.mkdir(parents=True, exist_ok=True)
    tmp_gif = OUT / ("." + GIF_NAME + ".tmp.gif")
    try:
        gif = save_gif(tmp_gif, frames, durations)
        gif["path"] = rel(PUBLIC_GIF)
        os.replace(tmp_gif, PUBLIC_GIF)
    finally:
        if tmp_gif.exists():
            tmp_gif.unlink()
    outputs = {"gif": gif, **outputs}
    source.update(version=VERSION, evidence_baseline="v16", timeline=timeline, outputs=outputs,
        license_note="第三方上游素材许可为 PolyForm Noncommercial。",
                  vibe_flow={"steps": FLOW_V13}, vibe_capabilities={"steps": CAPABILITIES_V13},
                  design={
                      "tokens": TOKENS,
                      "type_scale": TYPE,
                      "layout": {"canvas": list(SIZE), "left": LEFT, "right": RIGHT,
                                 "rule_y": RULE_Y, "footer_y": FOOTER_Y,
                                 "screen": [*SCREEN_XY, SCREEN], "text_column_x": TEXT_X,
                                 "progress_segments": 21, "corner_brackets": True},
                      "thumbnail_treatment": "6% tone-down inside the disc; source pixels unchanged",
                  })
    MANIFEST.write_text(json.dumps(source, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[showcase-{VERSION}] {PUBLIC_GIF}")


if __name__ == "__main__":
    main()
