"""SVG -> pen strokes.

Supports what language models and drawing tools usually emit: path (all
commands), line, polyline, polygon, rect, circle, ellipse, text, g, use,
transforms, viewBox, presentation attributes, inline style and simple
<style> rules (tag, .class, #id).

A pen cannot fill, so fills are translated the way plotter artists do it:
  * a filled shape hides whatever was drawn before it (painter's model);
  * a non-white fill becomes hatching, denser for darker fills.
"""
import math
import re
import xml.etree.ElementTree as ET

from . import font as fontlib
from . import geometry as geo

NAMED = {
    "black": (0, 0, 0), "white": (255, 255, 255), "red": (255, 0, 0), "green": (0, 128, 0),
    "blue": (0, 0, 255), "yellow": (255, 255, 0), "orange": (255, 165, 0), "purple": (128, 0, 128),
    "gray": (128, 128, 128), "grey": (128, 128, 128), "silver": (192, 192, 192), "brown": (165, 42, 42),
    "pink": (255, 192, 203), "cyan": (0, 255, 255), "magenta": (255, 0, 255), "navy": (0, 0, 128),
    "teal": (0, 128, 128), "olive": (128, 128, 0), "maroon": (128, 0, 0), "lime": (0, 255, 0),
    "darkgray": (169, 169, 169), "darkgrey": (169, 169, 169), "lightgray": (211, 211, 211),
    "lightgrey": (211, 211, 211), "dimgray": (105, 105, 105), "dimgrey": (105, 105, 105),
    "gold": (255, 215, 0), "beige": (245, 245, 220), "ivory": (255, 255, 240), "tan": (210, 180, 140),
    "skyblue": (135, 206, 235), "lightblue": (173, 216, 230), "darkblue": (0, 0, 139),
    "darkgreen": (0, 100, 0), "darkred": (139, 0, 0), "crimson": (220, 20, 60), "salmon": (250, 128, 114),
    "coral": (255, 127, 80), "khaki": (240, 230, 140), "indigo": (75, 0, 130), "violet": (238, 130, 238),
    "whitesmoke": (245, 245, 245), "gainsboro": (220, 220, 220), "slategray": (112, 128, 144),
    "steelblue": (70, 130, 180), "forestgreen": (34, 139, 34), "sienna": (160, 82, 45),
    "chocolate": (210, 105, 30), "firebrick": (178, 34, 34), "tomato": (255, 99, 71),
}
UNITS = {"px": 1.0, "": 1.0, "pt": 96 / 72.0, "pc": 16.0, "mm": 96 / 25.4, "cm": 96 / 2.54, "in": 96.0,
         "em": 16.0, "rem": 16.0, "%": None}
NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
INHERITED = ("fill", "stroke", "stroke-width", "fill-rule", "font-size", "text-anchor", "visibility",
             "fill-opacity", "stroke-opacity", "stroke-linecap", "font-family", "font-weight")


def luminance(value, gradients=None):
    """0 (black) .. 1 (white), or None for no paint."""
    if value is None:
        return None
    v = value.strip().lower()
    if v in ("none", "transparent", ""):
        return None
    if v == "currentcolor":
        return 0.0
    if v.startswith("url("):
        ref = v[4:].strip(")#'\" ")
        if gradients and ref in gradients:
            return gradients[ref]
        return 0.6
    rgb = None
    if v.startswith("#"):
        h = v[1:]
        if len(h) in (3, 4):
            rgb = tuple(int(c * 2, 16) for c in h[:3])
        elif len(h) in (6, 8):
            rgb = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    elif v.startswith("rgb"):
        parts = re.findall(r"[-+]?[\d.]+%?", v)
        if len(parts) >= 3:
            rgb = tuple(float(p[:-1]) * 2.55 if p.endswith("%") else float(p) for p in parts[:3])
            if len(parts) >= 4:
                alpha = float(parts[3][:-1]) / 100 if parts[3].endswith("%") else float(parts[3])
                if alpha <= 0.02:
                    return None
    elif v.startswith("hsl"):
        parts = re.findall(r"[-+]?[\d.]+", v)
        if len(parts) >= 3:
            return max(0.0, min(1.0, float(parts[2]) / 100.0))
    elif v in NAMED:
        rgb = NAMED[v]
    if rgb is None:
        return 0.0
    r, g, b = (max(0.0, min(255.0, c)) / 255.0 for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def number(value, default=0.0, reference=None):
    if value is None:
        return default
    m = re.match(r"\s*(" + NUMBER.pattern + r")\s*([a-z%]*)", str(value))
    if not m:
        return default
    scale = UNITS.get(m.group(2).lower(), 1.0)
    if scale is None:
        return float(m.group(1)) / 100.0 * (reference if reference is not None else 100.0)
    return float(m.group(1)) * scale


# ---- transforms: (a, b, c, d, e, f) maps (x, y) -> (a x + c y + e, b x + d y + f)

IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def multiply(m, n):
    """m after n: apply n first, then m."""
    return (m[0] * n[0] + m[2] * n[1], m[1] * n[0] + m[3] * n[1],
            m[0] * n[2] + m[2] * n[3], m[1] * n[2] + m[3] * n[3],
            m[0] * n[4] + m[2] * n[5] + m[4], m[1] * n[4] + m[3] * n[5] + m[5])


def apply(m, p):
    return (m[0] * p[0] + m[2] * p[1] + m[4], m[1] * p[0] + m[3] * p[1] + m[5])


def scale_of(m):
    return math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))


def parse_transform(text):
    m = IDENTITY
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", text or ""):
        v = [float(x) for x in NUMBER.findall(args)]
        if name == "matrix" and len(v) == 6:
            t = tuple(v)
        elif name == "translate" and v:
            t = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale" and v:
            t = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == "rotate" and v:
            a = math.radians(v[0])
            t = (math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0, 0)
            if len(v) == 3:
                t = multiply(multiply((1, 0, 0, 1, v[1], v[2]), t), (1, 0, 0, 1, -v[1], -v[2]))
        elif name == "skewX" and v:
            t = (1, 0, math.tan(math.radians(v[0])), 1, 0, 0)
        elif name == "skewY" and v:
            t = (1, math.tan(math.radians(v[0])), 0, 1, 0, 0)
        else:
            continue
        m = multiply(m, t)
    return m


def parse_path(d):
    """Subpaths as (points, closed)."""
    tokens = re.findall(r"[MmZzLlHhVvCcSsQqTtAa]|" + NUMBER.pattern, d or "")
    subpaths, points = [], []
    i = 0
    cur = start = (0.0, 0.0)
    last_ctrl = None
    last_cmd = ""
    cmd = ""

    def flush(closed):
        nonlocal points
        if len(points) > 1:
            subpaths.append((points, closed))
        points = []

    def take(n):
        nonlocal i
        vals = [float(t) for t in tokens[i:i + n]]
        i += n
        return vals

    while i < len(tokens):
        t = tokens[i]
        if re.match(r"[A-Za-z]", t):
            cmd = t
            i += 1
        elif not cmd:
            i += 1
            continue
        elif cmd in "Mm" and last_cmd in "Mm":
            cmd = "L" if cmd == "M" else "l"   # implicit lineto after moveto
        rel = cmd.islower()
        c = cmd.upper()
        try:
            if c == "Z" and not re.match(r"[A-Za-z]", t):
                i += 1          # stray number after a close-path
                continue
            if c == "Z":
                if points:
                    points.append(start)
                flush(True)
                cur = start
                last_ctrl = None
            elif c == "M":
                x, y = take(2)
                flush(False)
                cur = (cur[0] + x, cur[1] + y) if rel else (x, y)
                start = cur
                points = [cur]
                last_ctrl = None
            else:
                if not points:
                    points = [cur]
                if c == "L":
                    x, y = take(2)
                    cur = (cur[0] + x, cur[1] + y) if rel else (x, y)
                    points.append(cur)
                    last_ctrl = None
                elif c == "H":
                    (x,) = take(1)
                    cur = (cur[0] + x if rel else x, cur[1])
                    points.append(cur)
                    last_ctrl = None
                elif c == "V":
                    (y,) = take(1)
                    cur = (cur[0], cur[1] + y if rel else y)
                    points.append(cur)
                    last_ctrl = None
                elif c in "CS":
                    if c == "C":
                        x1, y1, x2, y2, x, y = take(6)
                        c1 = (cur[0] + x1, cur[1] + y1) if rel else (x1, y1)
                    else:
                        x2, y2, x, y = take(4)
                        c1 = (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1]) \
                            if last_ctrl and last_cmd.upper() in "CS" else cur
                    c2 = (cur[0] + x2, cur[1] + y2) if rel else (x2, y2)
                    end = (cur[0] + x, cur[1] + y) if rel else (x, y)
                    points.extend(geo.cubic(cur, c1, c2, end))
                    last_ctrl, cur = c2, end
                elif c in "QT":
                    if c == "Q":
                        x1, y1, x, y = take(4)
                        c1 = (cur[0] + x1, cur[1] + y1) if rel else (x1, y1)
                    else:
                        x, y = take(2)
                        c1 = (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1]) \
                            if last_ctrl and last_cmd.upper() in "QT" else cur
                    end = (cur[0] + x, cur[1] + y) if rel else (x, y)
                    points.extend(geo.quadratic(cur, c1, end))
                    last_ctrl, cur = c1, end
                elif c == "A":
                    rx, ry, rot, large, sweep, x, y = take(7)
                    end = (cur[0] + x, cur[1] + y) if rel else (x, y)
                    points.extend(geo.arc(cur, rx, ry, rot, bool(large), bool(sweep), end))
                    cur = end
                    last_ctrl = None
        except ValueError:
            break   # ran out of numbers: keep what parsed so far
        last_cmd = cmd
    flush(False)
    return subpaths


class Shape:
    def __init__(self):
        self.subpaths = []        # [(points, closed)] in root user units
        self.stroke = None        # luminance or None
        self.stroke_width = 1.0   # root user units
        self.fill = None          # luminance or None
        self.fill_opacity = 1.0
        self.evenodd = False
        self.text = False


class Document:
    def __init__(self):
        self.box = (0.0, 0.0, 100.0, 100.0)   # x, y, w, h in root user units
        self.shapes = []
        self.warnings = []


def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _parse_css(text):
    rules = []
    for selector, body in re.findall(r"([^{}]+)\{([^}]*)\}", re.sub(r"/\*.*?\*/", "", text or "", flags=re.S)):
        props = dict((k.strip(), v.strip()) for k, v in
                     (item.split(":", 1) for item in body.split(";") if ":" in item))
        for sel in selector.split(","):
            rules.append((sel.strip(), props))
    return rules


def parse(source):
    """Parse SVG text into a Document."""
    root = ET.fromstring(source)
    doc = Document()
    ids = {}
    rules = []
    for el in root.iter():
        if el.get("id"):
            ids[el.get("id")] = el
        if _local(el.tag) == "style":
            rules.extend(_parse_css(el.text or ""))
    gradients = {}
    for el in root.iter():
        if _local(el.tag) in ("linearGradient", "radialGradient") and el.get("id"):
            stops = []
            for stop in el.iter():
                if _local(stop.tag) == "stop":
                    style = dict((k.strip(), v.strip()) for k, v in
                                 (i.split(":", 1) for i in (stop.get("style") or "").split(";") if ":" in i))
                    lum = luminance(stop.get("stop-color") or style.get("stop-color") or "black")
                    if lum is not None:
                        stops.append(lum)
            if stops:
                gradients[el.get("id")] = sum(stops) / len(stops)

    width = number(root.get("width"), None) if root.get("width") and "%" not in root.get("width") else None
    height = number(root.get("height"), None) if root.get("height") and "%" not in root.get("height") else None
    view = [float(v) for v in NUMBER.findall(root.get("viewBox") or "")]
    if len(view) == 4 and view[2] > 0 and view[3] > 0:
        doc.box = tuple(view)
    elif width and height:
        doc.box = (0.0, 0.0, width, height)
    else:
        doc.box = None   # computed from content below

    def properties(el, inherited):
        props = dict((k, v) for k, v in inherited.items() if k in INHERITED)
        tag = _local(el.tag)
        classes = (el.get("class") or "").split()
        for selector, body in rules:
            last = selector.split()[-1] if selector.split() else ""
            if last == tag or (last.startswith(".") and last[1:] in classes) \
                    or (last.startswith("#") and last[1:] == el.get("id")) \
                    or any(last == f"{tag}.{c}" for c in classes) or last == "*":
                props.update(body)
        for key, value in el.attrib.items():
            if _local(key) != "style" and _local(key) != "transform":
                props[_local(key)] = value
        for item in (el.get("style") or "").split(";"):
            if ":" in item:
                k, v = item.split(":", 1)
                props[k.strip()] = v.strip()
        return props

    def emit(el, props, matrix, subpaths, text=False, allow_fill=True):
        if not subpaths:
            return
        opacity = number(props.get("opacity"), 1.0)
        if props.get("display") == "none" or props.get("visibility") in ("hidden", "collapse") or opacity < 0.05:
            return
        shape = Shape()
        shape.text = text
        shape.subpaths = [([apply(matrix, p) for p in pts], closed) for pts, closed in subpaths]
        stroke = luminance(props.get("stroke"), gradients)
        stroke_opacity = number(props.get("stroke-opacity"), 1.0) * opacity
        if stroke is not None and stroke_opacity >= 0.05:
            shape.stroke = 1.0 - (1.0 - stroke) * stroke_opacity
        shape.stroke_width = number(props.get("stroke-width"), 1.0) * scale_of(matrix)
        if allow_fill:
            fill = luminance(props.get("fill", "black"), gradients)
            fill_opacity = number(props.get("fill-opacity"), 1.0) * opacity
            if fill is not None and fill_opacity >= 0.05:
                shape.fill = fill
                shape.fill_opacity = fill_opacity
        shape.evenodd = props.get("fill-rule") == "evenodd"
        if shape.stroke is None and shape.fill is None:
            return
        doc.shapes.append(shape)

    def walk(el, inherited, matrix, depth=0):
        tag = _local(el.tag)
        if tag in ("defs", "style", "title", "desc", "metadata", "clipPath", "mask", "symbol", "pattern",
                   "linearGradient", "radialGradient", "filter", "marker", "script"):
            return
        props = properties(el, inherited)
        if props.get("display") == "none":
            return
        matrix = multiply(matrix, parse_transform(el.get("transform")))
        g = lambda name, default=0.0: number(el.get(name), default)   # noqa: E731
        if tag in ("svg", "g", "a", "switch"):
            child_props = dict(props)
            for child in el:
                walk(child, child_props, matrix, depth)
        elif tag == "use" and depth < 8:
            ref = (el.get("href") or el.get("{http://www.w3.org/1999/xlink}href") or "").lstrip("#")
            target = ids.get(ref)
            if target is not None:
                m = multiply(matrix, (1, 0, 0, 1, g("x"), g("y")))
                if _local(target.tag) == "symbol":
                    for child in target:
                        walk(child, props, m, depth + 1)
                else:
                    walk(target, props, m, depth + 1)
        elif tag == "path":
            emit(el, props, matrix, parse_path(el.get("d")))
        elif tag == "line":
            emit(el, props, matrix, [([(g("x1"), g("y1")), (g("x2"), g("y2"))], False)], allow_fill=False)
        elif tag in ("polyline", "polygon"):
            v = [float(x) for x in NUMBER.findall(el.get("points") or "")]
            pts = list(zip(v[0::2], v[1::2]))
            if len(pts) > 1:
                closed = tag == "polygon"
                emit(el, props, matrix, [(pts + [pts[0]] if closed else pts, closed)])
        elif tag == "rect":
            x, y, w, h = g("x"), g("y"), g("width"), g("height")
            rx = number(el.get("rx"), None)
            ry = number(el.get("ry"), None)
            rx = ry if rx is None else rx
            ry = rx if ry is None else ry
            rx, ry = min(rx or 0.0, w / 2.0), min(ry or 0.0, h / 2.0)
            if w > 0 and h > 0:
                if rx > 0 and ry > 0:
                    d = (f"M{x + rx},{y} H{x + w - rx} A{rx},{ry} 0 0 1 {x + w},{y + ry} V{y + h - ry} "
                         f"A{rx},{ry} 0 0 1 {x + w - rx},{y + h} H{x + rx} A{rx},{ry} 0 0 1 {x},{y + h - ry} "
                         f"V{y + ry} A{rx},{ry} 0 0 1 {x + rx},{y} Z")
                    emit(el, props, matrix, parse_path(d))
                else:
                    emit(el, props, matrix,
                         [([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], True)])
        elif tag in ("circle", "ellipse"):
            rx = g("r") if tag == "circle" else g("rx")
            ry = g("r") if tag == "circle" else g("ry")
            if rx > 0 and ry > 0:
                emit(el, props, matrix, [(geo.ellipse(g("cx"), g("cy"), rx, ry), True)])
        elif tag == "text":
            content = " ".join("".join(el.itertext()).split())
            if content:
                size = number(props.get("font-size"), 16.0)
                cap = size * 0.72
                family = (props.get("font-family") or "").lower()
                face = "script" if any(k in family for k in ("cursive", "script", "hand")) else \
                    "serif" if "serif" in family and "sans" not in family else "sans"
                anchor = props.get("text-anchor", "start")
                first = el.find("{*}tspan")
                x = number(el.get("x") or (first.get("x") if first is not None else None), 0.0)
                y = number(el.get("y") or (first.get("y") if first is not None else None), 0.0)
                w = fontlib.measure(content, cap, face)
                x0 = x - w / 2.0 if anchor == "middle" else x - w if anchor == "end" else x
                lines, _ = fontlib.layout(content, x0, y - cap, cap, face)
                text_props = dict(props)
                paint = props.get("fill", "black")
                if luminance(paint, gradients) is None:
                    paint = props.get("stroke", "black")
                text_props["stroke"] = paint
                text_props["stroke-width"] = str(max(1.0, size / 14.0) if props.get("font-weight") in
                                                 ("bold", "600", "700", "800", "900") else max(0.6, size / 24.0))
                emit(el, text_props, matrix, [(line, False) for line in lines], text=True, allow_fill=False)
        elif tag in ("image", "foreignObject"):
            doc.warnings.append(f"<{tag}> is not supported and was skipped")

    walk(root, {}, IDENTITY)
    if doc.box is None:
        pts = [p for s in doc.shapes for sub, _ in s.subpaths for p in sub]
        if pts:
            x0, y0, x1, y1 = geo.bbox(pts)
            doc.box = (x0, y0, max(x1 - x0, 1.0), max(y1 - y0, 1.0))
        else:
            doc.box = (0.0, 0.0, 100.0, 100.0)
    return doc


class Ink:
    """One pen stroke on the page."""
    __slots__ = ("points", "width", "lum", "kind")

    def __init__(self, points, width, lum, kind):
        self.points, self.width, self.lum, self.kind = points, width, lum, kind


def fit(doc_box, target, align=(0.5, 0.5)):
    """Uniform scale + offset placing doc_box inside target (x, y, w, h)."""
    bx, by, bw, bh = doc_box
    tx, ty, tw, th = target
    s = min(tw / bw, th / bh)
    ox = tx + (tw - bw * s) * align[0] - bx * s
    oy = ty + (th - bh * s) * align[1] - by * s
    return s, ox, oy


def to_strokes(doc, target, page, step=3.0, fill="hatch", occlude=True, hatch_width=1.2):
    """Convert a Document into page-pixel Inks.

    target: (x, y, w, h) box the drawing is fitted into.
    page:   (x0, y0, x1, y1) hard clip rectangle.
    fill:   "hatch" (default), "outline" (ignore fill tone) or "none".
    """
    scale, ox, oy = fit(doc.box, target)
    doc_area = doc.box[2] * doc.box[3] * scale * scale
    inks = []
    stats = {"shapes": len(doc.shapes), "hatched": 0, "hidden_background": 0}

    def place(points):
        return [(p[0] * scale + ox, p[1] * scale + oy) for p in points]

    for index, shape in enumerate(doc.shapes):
        placed = [(place(points), closed) for points, closed in shape.subpaths]
        region = None
        if shape.fill is not None and fill != "none":
            region = geo.Region([pts for pts, _ in placed if len(pts) >= 3], shape.evenodd)
            if not region.rings:
                region = None
        # A light full-canvas rectangle is paper, not ink.
        background = (region is not None and index < 3 and region.area() > 0.85 * doc_area)
        if background:
            stats["hidden_background"] += 1
            if shape.fill > 0.5:
                continue
        if region is not None and occlude and shape.fill_opacity > 0.6 and not background:
            kept = []
            for ink in inks:
                for piece in geo.remove_inside(ink.points, region):
                    kept.append(Ink(piece, ink.width, ink.lum, ink.kind))
            inks = kept
        if region is not None and fill == "hatch" and not background:
            darkness = (1.0 - shape.fill) * min(1.0, shape.fill_opacity)
            if darkness > 0.1:
                stats["hatched"] += 1
                spacing = 4.0 + (1.0 - darkness) * 16.0     # 4 px (dark) .. ~18 px (pale)
                passes = [45.0] if darkness < 0.72 else [45.0, -45.0]
                width = hatch_width
                if darkness > 0.93:
                    # Solid black: a 3 px pen on a 3 px pitch leaves no paper showing.
                    passes, spacing, width = [45.0], 3.0, 3.0
                for angle in passes:
                    for segment in region.hatch(spacing, angle):
                        inks.append(Ink(geo.resample(segment, step), width, 0.0, "hatch"))
        if shape.stroke is not None and shape.stroke < 0.93:
            width = max(0.5, shape.stroke_width * scale)
            for points, _ in placed:
                if len(points) > 1:
                    inks.append(Ink(geo.resample(points, step), width, shape.stroke,
                                    "text" if shape.text else "line"))
        elif region is not None and shape.stroke is None and shape.fill < 0.93 and not background:
            # Fill without stroke: keep the silhouette readable with a thin outline.
            for points, _ in placed:
                if len(points) > 1:
                    inks.append(Ink(geo.resample(points, step), hatch_width, 0.0, "line"))

    # Like an SVG viewer, nothing is drawn outside the viewBox.
    view = (doc.box[0] * scale + ox, doc.box[1] * scale + oy,
            (doc.box[0] + doc.box[2]) * scale + ox, (doc.box[1] + doc.box[3]) * scale + oy)
    page = (max(page[0], view[0]), max(page[1], view[1]), min(page[2], view[2]), min(page[3], view[3]))
    out = []
    for ink in inks:
        for piece in geo.clip_to_rect(ink.points, page):
            pixels = geo.visible_mark(piece)
            if len(pixels) > 1:
                out.append(Ink(pixels, ink.width, ink.lum, ink.kind))
    stats["strokes"] = len(out)
    stats["points"] = sum(len(i.points) for i in out)
    stats["scale"] = scale
    return out, stats
