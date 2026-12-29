# -*- coding: utf-8 -*-
"""生成 TradingFlow 品牌图标：黑底、白色线条上升 K 线趋势。

用法：.venv\\Scripts\\python.exe scripts\\make_icon.py
产物：assets/tradingflow.png、tradingflow-256.png、tradingflow-mark.png、tradingflow.ico、favicon.ico、logo.svg
设计为原创几何图形，不复制任何现有券商/行情软件 Logo。
"""
from __future__ import annotations

import os
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")
SIZE = 1024
SS = 2
BG = (5, 6, 7, 255)
WHITE = (255, 255, 255, 255)
GRID = (38, 41, 46, 255)
MUTED = (150, 155, 162, 255)

# x, open, close, high, low（y 越小价格越高）
CANDLES = [
    (250, 706, 650, 758, 614),
    (400, 596, 520, 636, 486),
    (550, 492, 402, 532, 362),
    (700, 402, 302, 446, 258),
    (850, 286, 188, 322, 148),
]


def _scaled_points(size: int):
    k = size / 1024.0
    return [(x * k, o * k, c * k, h * k, l * k) for x, o, c, h, l in CANDLES]


def render(size: int = SIZE, with_background: bool = True, ss: int = SS) -> Image.Image:
    s = size * ss
    img = Image.new("RGBA", (s, s), BG if with_background else (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    k = s / 1024.0

    if with_background:
        # 细网格：低对比，不抢 K 线主体
        for x in (160, 320, 480, 640, 800, 960):
            d.line((x * k, 120 * k, x * k, 904 * k), fill=GRID, width=max(1, int(2 * k)))
        for y in (160, 320, 480, 640, 800):
            d.line((96 * k, y * k, 928 * k, y * k), fill=GRID, width=max(1, int(2 * k)))

    # 上升趋势主线与箭头
    trend = [(176 * k, 824 * k), (864 * k, 176 * k)]
    d.line(trend, fill=WHITE, width=max(2, int(15 * k)), joint="curve")
    d.polygon([(864 * k, 176 * k), (792 * k, 190 * k), (846 * k, 248 * k)], fill=WHITE)

    # 五根白色线框/实体 K 线，形成阶梯式上升
    for x, o, c, h, l in _scaled_points(s):
        d.line((x, h, x, l), fill=WHITE, width=max(2, int(10 * k)))
        top, bottom = min(o, c), max(o, c)
        d.rounded_rectangle((x - 42 * k, top, x + 42 * k, bottom), radius=max(2, int(8 * k)), fill=WHITE)

    # 底部短横线强化“图表”感
    d.rounded_rectangle((176 * k, 884 * k, 848 * k, 900 * k), radius=max(2, int(8 * k)), fill=MUTED)

    if with_background:
        mask = Image.new("L", (s, s), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, s - 1, s - 1), radius=int(214 * k), fill=255)
        img.putalpha(mask)
    return img.resize((size, size), Image.LANCZOS)


def save_outputs() -> None:
    os.makedirs(ASSETS, exist_ok=True)
    master = render(1024)
    master.save(os.path.join(ASSETS, "tradingflow.png"), "PNG", optimize=True)
    master.resize((256, 256), Image.LANCZOS).save(os.path.join(ASSETS, "tradingflow-256.png"), "PNG", optimize=True)
    render(512, with_background=False).save(os.path.join(ASSETS, "tradingflow-mark.png"), "PNG", optimize=True)
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    frames = [master.resize((s, s), Image.LANCZOS) for s in sizes]
    frames[-1].save(os.path.join(ASSETS, "tradingflow.ico"), format="ICO", sizes=[(s, s) for s in sizes], append_images=frames[:-1])
    import shutil
    shutil.copyfile(os.path.join(ASSETS, "tradingflow.ico"), os.path.join(ASSETS, "favicon.ico"))

    candles_svg = "".join(
        '<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#fff" stroke-width="10" stroke-linecap="round"/>'
        '<rect x="%.1f" y="%.1f" width="84" height="%.1f" rx="8" fill="#fff"/>'
        % (x, h, x, l, x - 42, min(o, c), abs(c - o))
        for x, o, c, h, l in CANDLES
    )
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024" role="img" aria-label="TradingFlow 上升 K 线标志">
<title>TradingFlow · 交易终端</title>
<rect width="1024" height="1024" rx="214" fill="#050607"/>
<g stroke="#26292e" stroke-width="2">
<line x1="160" y1="120" x2="160" y2="904"/><line x1="320" y1="120" x2="320" y2="904"/><line x1="480" y1="120" x2="480" y2="904"/><line x1="640" y1="120" x2="640" y2="904"/><line x1="800" y1="120" x2="800" y2="904"/><line x1="960" y1="120" x2="960" y2="904"/>
<line x1="96" y1="160" x2="928" y2="160"/><line x1="96" y1="320" x2="928" y2="320"/><line x1="96" y1="480" x2="928" y2="480"/><line x1="96" y1="640" x2="928" y2="640"/><line x1="96" y1="800" x2="928" y2="800"/>
</g>
<line x1="176" y1="824" x2="864" y2="176" stroke="#fff" stroke-width="15" stroke-linecap="round"/>
<polygon points="864,176 792,190 846,248" fill="#fff"/>
%s
<rect x="176" y="884" width="672" height="16" rx="8" fill="#969ba2"/>
</svg>""" % candles_svg
    with open(os.path.join(ASSETS, "logo.svg"), "w", encoding="utf-8") as f:
        f.write(svg)
    print("generated TradingFlow assets:")
    for name in ("tradingflow.png", "tradingflow-256.png", "tradingflow-mark.png", "tradingflow.ico", "favicon.ico", "logo.svg"):
        print("  %-22s %8d bytes" % (name, os.path.getsize(os.path.join(ASSETS, name))))


if __name__ == "__main__":
    save_outputs()
