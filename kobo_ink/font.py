"""Single-stroke text from Hershey fonts (.jhf files in kobo_ink/fonts)."""
import os

FONT_DIR = os.path.join(os.path.dirname(os.path.realpath(__file__)), "fonts")
FONTS = {
    "sans": "futural",       # clean single-line sans (default)
    "serif": "timesr",       # roman with thick-thin doubled strokes
    "script": "scripts",     # joined handwriting
    "cursive": "cursive",    # lighter joined handwriting
    "bold": "futuram",       # heavier sans (double strokes)
}
# Hershey glyphs sit on a grid where capitals span y = -12 (top) to +9 (baseline).
CAP_TOP, BASELINE = -12.0, 9.0
CAP_HEIGHT = BASELINE - CAP_TOP
LINE_HEIGHT = 40.0

_cache = {}


def load(name="sans"):
    key = FONTS.get(name, name)
    if key in _cache:
        return _cache[key]
    path = os.path.join(FONT_DIR, key + ".jhf")
    if not os.path.exists(path):
        raise ValueError(f"unknown font '{name}' (have: {', '.join(sorted(FONTS))})")
    with open(path, encoding="latin-1") as handle:
        text = handle.read().replace("\r", "")
    glyphs = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if len(line) < 8:
            continue
        count = int(line[5:8])
        data = line[8:]
        while len(data) < count * 2 and i < len(lines):
            data += lines[i]
            i += 1
        left, right = ord(data[0]) - 82, ord(data[1]) - 82
        strokes, current = [], []
        for j in range(1, count):
            a, b = data[2 * j], data[2 * j + 1]
            if a == " " and b == "R":
                if current:
                    strokes.append(current)
                current = []
            else:
                current.append((ord(a) - 82, ord(b) - 82))
        if current:
            strokes.append(current)
        glyphs.append((left, right, strokes))
    _cache[key] = glyphs
    return glyphs


def _glyph(glyphs, ch):
    index = ord(ch) - 32
    if 0 <= index < len(glyphs):
        return glyphs[index]
    return glyphs[ord("?") - 32]


def measure(text, cap_height, font="sans"):
    glyphs = load(font)
    scale = cap_height / CAP_HEIGHT
    return sum((_glyph(glyphs, ch)[1] - _glyph(glyphs, ch)[0]) for ch in text) * scale


def wrap(text, cap_height, width, font="sans"):
    """Greedy word wrap; explicit newlines are kept."""
    lines = []
    for paragraph in text.split("\n"):
        words, line = paragraph.split(), ""
        for word in words:
            candidate = word if not line else line + " " + word
            if line and measure(candidate, cap_height, font) > width:
                lines.append(line)
                line = word
            else:
                line = candidate
        lines.append(line)
    return lines


def layout(text, x, y, cap_height, font="sans", width=None, align="left", line_spacing=1.0):
    """Polylines for `text`. (x, y) is the top-left of the first line's capitals.

    Returns (polylines, (x0, y0, x1, y1)).
    """
    glyphs = load(font)
    scale = cap_height / CAP_HEIGHT
    lines = wrap(text, cap_height, width, font) if width else text.split("\n")
    advance = LINE_HEIGHT * scale * line_spacing
    out = []
    x1 = x
    for row, line in enumerate(lines):
        line_width = measure(line, cap_height, font)
        if align == "center":
            cursor = x + ((width or line_width) - line_width) / 2.0 if width else x - line_width / 2.0
        elif align == "right":
            cursor = x + (width - line_width) if width else x - line_width
        else:
            cursor = x
        top = y + row * advance
        for ch in line:
            left, right, strokes = _glyph(glyphs, ch)
            for stroke in strokes:
                out.append([(cursor + (px - left) * scale, top + (py - CAP_TOP) * scale) for px, py in stroke])
            cursor += (right - left) * scale
        x1 = max(x1, cursor)
    height = (len(lines) - 1) * advance + cap_height * (1 + 7.0 / CAP_HEIGHT)  # room for descenders
    x0 = min([p[0] for s in out for p in s], default=x)
    return out, (x0, y, max(x1, x0), y + height)
