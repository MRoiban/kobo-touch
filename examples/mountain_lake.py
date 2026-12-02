#!/usr/bin/env python3
"""Generate examples/mountain-lake.svg: a layered pen drawing.

Shows the recommended way to make a drawing for `kobo-touch ink draw`:
a small script that emits SVG. Shapes are listed back to front; a filled
shape hides what is behind it, and a gray fill becomes hatching.

    python3 examples/mountain_lake.py > examples/mountain-lake.svg
    kobo-touch ink draw examples/mountain-lake.svg            # preview
    kobo-touch ink draw examples/mountain-lake.svg --commit   # ink it
"""
import math
import random

random.seed(7)
W, H = 1000, 1300
out = []


def add(text):
    out.append(text)


def ridge(x0, x1, base, height, peaks, jag=0.35):
    """A mountain silhouette as a closed polygon string."""
    pts = [(x0, base)]
    n = peaks * 2
    for i in range(n + 1):
        x = x0 + (x1 - x0) * i / n
        peak = i % 2 == 1
        y = base - height * (0.55 + 0.45 * random.random() if peak else 0.18 + jag * random.random())
        y -= height * 0.35 * math.sin(math.pi * i / n)
        pts.append((x + random.uniform(-12, 12), y))
    pts.append((x1, base))
    return pts


def poly(points):
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in points)


def shade(points, side=1, lum="#b8b8b8"):
    """Shadow faces: a sliver falling from each peak towards one valley, filled gray (hatched)."""
    inner = points[1:-1]
    for i in range(1, len(inner) - 1):
        a, p, b = inner[i - 1], inner[i], inner[i + 1]
        if p[1] < a[1] and p[1] < b[1]:
            foot = b if side > 0 else a
            toe = (p[0] + (foot[0] - p[0]) * 0.22, foot[1] + 6)
            add(f'<polygon points="{poly([p, foot, toe])}" fill="{lum}" stroke="black" stroke-width="0.8"/>')


def pine(x, y, h):
    w = h * 0.34
    pts = [(x, y - h)]
    levels = 4
    for i in range(1, levels + 1):
        yy = y - h + h * 0.9 * i / levels
        ww = w * i / levels
        pts.append((x + ww, yy))
        pts.append((x + ww * 0.45, yy))
    pts.append((x + w * 0.12, y - h * 0.1))
    pts.append((x + w * 0.12, y))
    pts.append((x - w * 0.12, y))
    pts.append((x - w * 0.12, y - h * 0.1))
    for i in range(levels, 0, -1):
        yy = y - h + h * 0.9 * i / levels
        ww = w * i / levels
        pts.append((x - ww * 0.45, yy))
        pts.append((x - ww, yy))
    add(f'<polygon points="{poly(pts)}" fill="#6a6a6a" stroke="black" stroke-width="1.4"/>')


add(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H + 110}">')
add(f'<rect x="0" y="0" width="{W}" height="{H}" fill="white"/>')

# Sun with rays.
sx, sy, sr = 760, 230, 70
for i in range(28):
    a = 2 * math.pi * i / 28
    r0, r1 = sr + 16, sr + (58 if i % 2 else 34)
    add(f'<line x1="{sx + r0 * math.cos(a):.1f}" y1="{sy + r0 * math.sin(a):.1f}" '
        f'x2="{sx + r1 * math.cos(a):.1f}" y2="{sy + r1 * math.sin(a):.1f}" stroke="black" stroke-width="1.2"/>')
add(f'<circle cx="{sx}" cy="{sy}" r="{sr}" fill="white" stroke="black" stroke-width="2.2"/>')

# Clouds: outlined, white, so they hide the rays behind them.
for cx, cy, s in ((250, 190, 1.0), (560, 330, 0.7)):
    d = (f"M{cx - 90 * s:.0f},{cy:.0f} a{38 * s:.0f},{38 * s:.0f} 0 0 1 {50 * s:.0f},{-34 * s:.0f} "
         f"a{50 * s:.0f},{50 * s:.0f} 0 0 1 {92 * s:.0f},{-8 * s:.0f} "
         f"a{34 * s:.0f},{34 * s:.0f} 0 0 1 {44 * s:.0f},{42 * s:.0f} z")
    add(f'<path d="{d}" fill="white" stroke="black" stroke-width="1.6"/>')

# Birds.
for bx, by, s in ((400, 150, 1.0), (455, 185, 0.7), (350, 215, 0.6)):
    add(f'<path d="M{bx - 22 * s:.0f},{by:.0f} q{11 * s:.0f},{-14 * s:.0f} {22 * s:.0f},0 '
        f'q{11 * s:.0f},{-14 * s:.0f} {22 * s:.0f},0" fill="none" stroke="black" stroke-width="1.4"/>')

# Far range, then near range, each with shadow faces.
far = ridge(-20, W + 20, 760, 380, 4)
add(f'<polygon points="{poly(far)}" fill="white" stroke="none"/>')
add(f'<polyline points="{poly(far[1:-1])}" fill="none" stroke="black" stroke-width="1.8"/>')
shade(far, 1, "#c4c4c4")
near = ridge(-20, W + 20, 800, 250, 5, jag=0.2)
add(f'<polygon points="{poly(near)}" fill="white" stroke="none"/>')
add(f'<polyline points="{poly(near[1:-1])}" fill="none" stroke="black" stroke-width="2.2"/>')
shade(near, -1, "#9a9a9a")

# Shore and lake.
add(f'<rect x="0" y="800" width="{W}" height="{H - 800}" fill="white" stroke="none"/>')
add(f'<line x1="0" y1="800" x2="{W}" y2="800" stroke="black" stroke-width="2"/>')
y = 830
while y < 1090:
    x = random.uniform(20, 120)
    while x < W - 40:
        length = random.uniform(40, 230) * (0.5 + (y - 800) / 400)
        end = min(W - 30, x + length)
        amp = 3 + (y - 800) / 60
        d = f"M{x:.0f},{y:.0f} q{(end - x) / 4:.0f},{-amp:.0f} {(end - x) / 2:.0f},0 t{(end - x) / 2:.0f},0"
        add(f'<path d="{d}" fill="none" stroke="black" stroke-width="{1.0 + (y - 800) / 260:.1f}"/>')
        x = end + random.uniform(30, 150)
    y += 14 + (y - 800) / 11

# Sun glint on the water: a column kept free of waves.
add(f'<path d="M{sx - 26},812 L{sx + 26},812 L{sx + 60},1085 L{sx - 60},1085 Z" fill="white" stroke="none"/>')
for i in range(9):
    yy = 824 + i * 30
    half = 16 + i * 5
    add(f'<line x1="{sx - half}" y1="{yy}" x2="{sx + half}" y2="{yy}" stroke="black" stroke-width="1"/>')

# Foreground bank with pines and a cabin.
bank = [(0, H), (0, 1120)]
for i in range(1, 11):
    bank.append((W * i / 10, 1120 - 46 * math.sin(i / 10 * math.pi) + random.uniform(-10, 10)))
bank += [(W, H)]
add(f'<polygon points="{poly(bank)}" fill="white" stroke="none"/>')
add(f'<polyline points="{poly(bank[1:-1])}" fill="none" stroke="black" stroke-width="2.4"/>')
for i in range(26):
    gx = random.uniform(30, W - 30)
    gy = random.uniform(1150, 1270)
    add(f'<path d="M{gx:.0f},{gy:.0f} l-5,-16 M{gx:.0f},{gy:.0f} l2,-20 M{gx:.0f},{gy:.0f} l8,-14" '
        f'fill="none" stroke="black" stroke-width="1"/>')
for px, ph in ((90, 250), (170, 320), (255, 220), (880, 300), (945, 230)):
    pine(px, 1120 - 30 * math.sin(px / W * math.pi) + 18, ph)

cx, cy = 560, 1075
add(f'<rect x="{cx}" y="{cy - 70}" width="150" height="80" fill="white" stroke="black" stroke-width="2"/>')
add(f'<polygon points="{cx - 18},{cy - 70} {cx + 75},{cy - 135} {cx + 168},{cy - 70}" fill="#555" stroke="black" '
    f'stroke-width="2"/>')
add(f'<rect x="{cx + 22}" y="{cy - 44}" width="30" height="54" fill="#222" stroke="black" stroke-width="1.5"/>')
add(f'<rect x="{cx + 84}" y="{cy - 48}" width="38" height="30" fill="white" stroke="black" stroke-width="1.5"/>')
add(f'<path d="M{cx + 103},{cy - 48} v30 M{cx + 84},{cy - 33} h38" fill="none" stroke="black" stroke-width="1"/>')
add(f'<rect x="{cx + 112}" y="{cy - 130}" width="20" height="38" fill="white" stroke="black" stroke-width="1.5"/>')
add(f'<path d="M{cx + 122},{cy - 136} c-30,-30 30,-50 0,-80 c-30,-30 30,-50 6,-84" fill="none" stroke="black" '
    f'stroke-width="1.3"/>')

# Frame.
add(f'<rect x="4" y="4" width="{W - 8}" height="{H - 8}" rx="18" fill="none" stroke="black" stroke-width="3"/>')
add(f'<text x="{W / 2}" y="{H + 78}" text-anchor="middle" font-size="46" font-family="cursive">'
    'Drawn for you by an agent</text>')
add('</svg>')
print("\n".join(out))
