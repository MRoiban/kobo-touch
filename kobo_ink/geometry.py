"""Polyline helpers: flattening, resampling, clipping, hatching, occlusion."""
import math


def bbox(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def length(points):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(points, points[1:]))


def resample(points, step):
    """Points every `step` along the polyline, keeping both ends and corners."""
    if len(points) < 2:
        return list(points)
    out = [points[0]]
    for a, b in zip(points, points[1:]):
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        n = max(1, int(math.ceil(d / step)))
        for i in range(1, n + 1):
            t = i / n
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


def to_pixels(points):
    """Round to whole pixels and drop consecutive duplicates."""
    out = []
    for x, y in points:
        p = (int(round(x)), int(round(y)))
        if not out or out[-1] != p:
            out.append(p)
    return out


def visible_mark(points, radius=1.1):
    """Pixel points for a stroke, with dots made big enough to show.

    A pen stroke only a pixel or two long leaves a speck that is hard to see
    (and hard to erase). Anything smaller than about 3 px is drawn as a tiny
    loop instead, which reads as a solid dot.
    """
    pixels = to_pixels(points)
    if not pixels:
        return pixels
    x0, y0, x1, y1 = bbox(pixels)
    if max(x1 - x0, y1 - y0) >= 3:
        return pixels
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    loop = [(cx + radius * math.cos(k * math.pi / 4), cy + radius * math.sin(k * math.pi / 4)) for k in range(17)]
    return [(int(round(x)), int(round(y))) for x, y in loop]


def cubic(p0, p1, p2, p3, tolerance=0.35):
    """Flatten a cubic Bezier; returns points after p0."""
    d = (math.hypot(p1[0] - p0[0], p1[1] - p0[1]) + math.hypot(p2[0] - p1[0], p2[1] - p1[1])
         + math.hypot(p3[0] - p2[0], p3[1] - p2[1]))
    n = max(2, min(400, int(math.ceil(d / max(tolerance * 8, 1.0)))))
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        a, b, c, e = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + e * p3[0],
                    a * p0[1] + b * p1[1] + c * p2[1] + e * p3[1]))
    return out


def quadratic(p0, p1, p2):
    c1 = (p0[0] + 2.0 / 3 * (p1[0] - p0[0]), p0[1] + 2.0 / 3 * (p1[1] - p0[1]))
    c2 = (p2[0] + 2.0 / 3 * (p1[0] - p2[0]), p2[1] + 2.0 / 3 * (p1[1] - p2[1]))
    return cubic(p0, c1, c2, p2)


def arc(p0, rx, ry, rotation, large, sweep, p1):
    """SVG elliptical arc from p0 to p1; returns points after p0."""
    if rx == 0 or ry == 0 or p0 == p1:
        return [p1]
    rx, ry = abs(rx), abs(ry)
    phi = math.radians(rotation)
    cp, sp = math.cos(phi), math.sin(phi)
    dx, dy = (p0[0] - p1[0]) / 2.0, (p0[1] - p1[1]) / 2.0
    x1, y1 = cp * dx + sp * dy, -sp * dx + cp * dy
    scale = (x1 * x1) / (rx * rx) + (y1 * y1) / (ry * ry)
    if scale > 1:
        rx, ry = rx * math.sqrt(scale), ry * math.sqrt(scale)
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    k = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        k = -k
    cx1, cy1 = k * rx * y1 / ry, -k * ry * x1 / rx
    cx = cp * cx1 - sp * cy1 + (p0[0] + p1[0]) / 2.0
    cy = sp * cx1 + cp * cy1 + (p0[1] + p1[1]) / 2.0
    a0 = math.atan2((y1 - cy1) / ry, (x1 - cx1) / rx)
    a1 = math.atan2((-y1 - cy1) / ry, (-x1 - cx1) / rx)
    da = a1 - a0
    if sweep and da < 0:
        da += 2 * math.pi
    elif not sweep and da > 0:
        da -= 2 * math.pi
    n = max(4, int(math.ceil(abs(da) * max(rx, ry) / 3.0)))
    n = min(n, 720)
    out = []
    for i in range(1, n + 1):
        a = a0 + da * i / n
        x, y = rx * math.cos(a), ry * math.sin(a)
        out.append((cp * x - sp * y + cx, sp * x + cp * y + cy))
    out[-1] = p1
    return out


def ellipse(cx, cy, rx, ry):
    n = max(16, min(720, int(math.ceil(2 * math.pi * max(rx, ry) / 3.0))))
    pts = [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n)]
    return pts + [pts[0]]


def clip_to_rect(points, rect):
    """Split a polyline into the pieces that lie inside rect (x0, y0, x1, y1)."""
    x0, y0, x1, y1 = rect

    def inside(p):
        return x0 <= p[0] <= x1 and y0 <= p[1] <= y1

    def cross(a, b):
        """Parameter range of segment a->b inside the rect, or None (Liang-Barsky)."""
        t0, t1 = 0.0, 1.0
        dx, dy = b[0] - a[0], b[1] - a[1]
        for p, q in ((-dx, a[0] - x0), (dx, x1 - a[0]), (-dy, a[1] - y0), (dy, y1 - a[1])):
            if p == 0:
                if q < 0:
                    return None
                continue
            r = q / p
            if p < 0:
                if r > t1:
                    return None
                t0 = max(t0, r)
            else:
                if r < t0:
                    return None
                t1 = min(t1, r)
        return t0, t1

    pieces, current = [], []
    if len(points) == 1:
        return [list(points)] if inside(points[0]) else []
    for a, b in zip(points, points[1:]):
        span = cross(a, b)
        if span is None:
            if len(current) > 1:
                pieces.append(current)
            current = []
            continue
        t0, t1 = span
        pa = (a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0)
        pb = (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1)
        if not current:
            current = [pa]
        elif t0 > 0:
            if len(current) > 1:
                pieces.append(current)
            current = [pa]
        current.append(pb)
        if t1 < 1:
            if len(current) > 1:
                pieces.append(current)
            current = []
    if len(current) > 1:
        pieces.append(current)
    return pieces


class Region:
    """A filled area: a set of closed rings with a fill rule."""

    def __init__(self, rings, evenodd=False):
        self.rings = [r for r in rings if len(r) >= 3]
        self.evenodd = evenodd
        if self.rings:
            boxes = [bbox(r) for r in self.rings]
            self.box = (min(b[0] for b in boxes), min(b[1] for b in boxes),
                        max(b[2] for b in boxes), max(b[3] for b in boxes))
        else:
            self.box = (0, 0, -1, -1)
        self._edges = None

    def area(self):
        total = 0.0
        for ring in self.rings:
            a = 0.0
            for (xa, ya), (xb, yb) in zip(ring, ring[1:] + ring[:1]):
                a += xa * yb - xb * ya
            total += abs(a) / 2
        return total

    def edges(self):
        if self._edges is None:
            edges = []
            for ring in self.rings:
                for a, b in zip(ring, ring[1:] + ring[:1]):
                    if a[1] != b[1]:
                        edges.append((a[0], a[1], b[0], b[1]))
            self._edges = edges
        return self._edges

    def contains(self, x, y):
        bx0, by0, bx1, by1 = self.box
        if x < bx0 or x > bx1 or y < by0 or y > by1:
            return False
        winding = 0
        crossings = 0
        for xa, ya, xb, yb in self.edges():
            if (ya <= y) != (yb <= y):
                xi = xa + (y - ya) * (xb - xa) / (yb - ya)
                if xi > x:
                    crossings += 1
                    winding += 1 if yb > ya else -1
        return (crossings % 2 == 1) if self.evenodd else (winding != 0)

    def hatch(self, spacing, angle_degrees, connect=True):
        """Parallel hatch lines filling the region, as polylines."""
        a = math.radians(angle_degrees)
        ca, sa = math.cos(a), math.sin(a)
        # Work in a frame rotated by -angle so hatch lines are horizontal.
        edges = []
        ys = []
        for ring in self.rings:
            rot = [(x * ca + y * sa, -x * sa + y * ca) for x, y in ring]
            for p, q in zip(rot, rot[1:] + rot[:1]):
                if p[1] != q[1]:
                    edges.append((p[0], p[1], q[0], q[1]))
                ys.append(p[1])
        if not edges:
            return []
        y = math.floor(min(ys) / spacing) * spacing + spacing / 2.0
        top = max(ys)
        segments = []
        flip = False
        while y < top:
            hits = []
            for xa, ya, xb, yb in edges:
                if (ya <= y) != (yb <= y):
                    hits.append((xa + (y - ya) * (xb - xa) / (yb - ya), 1 if yb > ya else -1))
            hits.sort()
            row = []
            winding = 0
            start = None
            for i, (x, direction) in enumerate(hits):
                before = (i % 2 == 1) if self.evenodd else (winding != 0)
                winding += direction
                after = ((i + 1) % 2 == 1) if self.evenodd else (winding != 0)
                if not before and after:
                    start = x
                elif before and not after and start is not None:
                    if x - start > 1.0:
                        row.append((start, x))
                    start = None
            if flip:
                row = [(b, a) for a, b in reversed(row)]
            flip = not flip
            for xs, xe in row:
                a = (xs * ca - y * sa, xs * sa + y * ca)
                b = (xe * ca - y * sa, xe * sa + y * ca)
                # Zigzag: when this line starts right where the previous one
                # ended, keep the pen down. Fewer strokes draw faster and
                # undo in fewer steps; the joins run along the shape's edge.
                if connect and segments and math.hypot(
                        a[0] - segments[-1][-1][0], a[1] - segments[-1][-1][1]) <= spacing * 1.8:
                    segments[-1].extend([a, b])
                else:
                    segments.append([a, b])
            y += spacing
        return segments


def remove_inside(points, region):
    """Split a (finely sampled) polyline, dropping the parts inside the region."""
    bx0, by0, bx1, by1 = region.box
    x0, y0, x1, y1 = bbox(points)
    if x1 < bx0 or x0 > bx1 or y1 < by0 or y0 > by1:
        return [points]
    pieces, current = [], []
    for p in points:
        if region.contains(p[0], p[1]):
            if len(current) > 1:
                pieces.append(current)
            current = []
        else:
            current.append(p)
    if len(current) > 1:
        pieces.append(current)
    return pieces
