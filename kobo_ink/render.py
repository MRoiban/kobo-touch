"""Tiny grayscale raster: PNG read/write and stroke drawing, for previews."""
import struct
import zlib


def read_png(path):
    """Decode a PNG into (width, height, bytearray of 8-bit gray)."""
    with open(path, "rb") as handle:
        data = handle.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, header = 8, b"", None
    while pos < len(data):
        size, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + size]
        pos += 12 + size
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat += body
    width, height, depth, color, _, _, interlace = header
    channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(color)
    if depth != 8 or channels is None or interlace:
        raise ValueError("unsupported PNG format")
    raw = zlib.decompress(idat)
    stride = width * channels
    out = bytearray(width * height)
    previous = bytearray(stride)
    offset = 0
    for y in range(height):
        kind = raw[offset]
        line = bytearray(raw[offset + 1:offset + 1 + stride])
        offset += 1 + stride
        if kind == 1:
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 255
        elif kind == 2:
            for i in range(stride):
                line[i] = (line[i] + previous[i]) & 255
        elif kind == 3:
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + ((left + previous[i]) >> 1)) & 255
        elif kind == 4:
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                b = previous[i]
                c = previous[i - channels] if i >= channels else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        if channels == 1:
            out[y * width:(y + 1) * width] = line
        elif channels == 2:
            out[y * width:(y + 1) * width] = line[0::2]
        else:
            out[y * width:(y + 1) * width] = line[1::channels]      # green
        previous = line
    return width, height, out


def write_png(path, width, height, pixels):
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw += pixels[y * width:(y + 1) * width]

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xffffffff)

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))


class Canvas:
    def __init__(self, width, height, pixels=None):
        self.width, self.height = width, height
        self.pixels = pixels if pixels is not None else bytearray(b"\xff" * (width * height))

    def dot(self, x, y, radius, value):
        w, h, px = self.width, self.height, self.pixels
        if radius <= 0:
            if 0 <= x < w and 0 <= y < h:
                px[y * w + x] = min(px[y * w + x], value)
            return
        r2 = radius * radius + radius
        for dy in range(-radius, radius + 1):
            yy = y + dy
            if not 0 <= yy < h:
                continue
            for dx in range(-radius, radius + 1):
                xx = x + dx
                if 0 <= xx < w and dx * dx + dy * dy <= r2:
                    i = yy * w + xx
                    if px[i] > value:
                        px[i] = value

    def line(self, a, b, width, value):
        radius = max(0, int(round((width - 1) / 2.0)))
        x0, y0, x1, y1 = int(a[0]), int(a[1]), int(b[0]), int(b[1])
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        err = dx + dy
        while True:
            self.dot(x0, y0, radius, value)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def polyline(self, points, width=3, value=0):
        if len(points) == 1:
            self.dot(int(points[0][0]), int(points[0][1]), max(1, int(width // 2)), value)
        for a, b in zip(points, points[1:]):
            self.line(a, b, width, value)

    def rect(self, x0, y0, x1, y1, value=120, dash=8):
        for x in range(int(x0), int(x1) + 1):
            if (x // dash) % 2 == 0:
                self.dot(x, int(y0), 0, value)
                self.dot(x, int(y1), 0, value)
        for y in range(int(y0), int(y1) + 1):
            if (y // dash) % 2 == 0:
                self.dot(int(x0), y, 0, value)
                self.dot(int(x1), y, 0, value)

    def save(self, path):
        write_png(path, self.width, self.height, self.pixels)

    def ink_fraction(self, box, threshold=120):
        """Share of ink-dark pixels inside box (x0, y0, x1, y1).

        Gray template marks (dot grids, rulings) are lighter than the
        threshold and are not counted.
        """
        x0, y0, x1, y1 = (int(v) for v in box)
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(self.width, x1), min(self.height, y1)
        if x1 <= x0 or y1 <= y0:
            return 0.0
        dark = 0
        for y in range(y0, y1):
            row = self.pixels[y * self.width + x0:y * self.width + x1]
            dark += sum(1 for v in row if v < threshold)
        return dark / float((x1 - x0) * (y1 - y0))


def difference(a, b, box=None, threshold=50):
    """Share of pixels that differ clearly between two same-size canvases."""
    if a.width != b.width or a.height != b.height:
        return 1.0
    x0, y0, x1, y1 = box if box else (0, 0, a.width, a.height)
    x0, y0 = max(0, int(x0)), max(0, int(y0))
    x1, y1 = min(a.width, int(x1)), min(a.height, int(y1))
    if x1 <= x0 or y1 <= y0:
        return 0.0
    changed = 0
    for y in range(y0, y1):
        ra = a.pixels[y * a.width + x0:y * a.width + x1]
        rb = b.pixels[y * a.width + x0:y * a.width + x1]
        if ra != rb:
            changed += sum(1 for p, q in zip(ra, rb) if abs(p - q) > threshold)
    return changed / float((x1 - x0) * (y1 - y0))


def load(path):
    width, height, pixels = read_png(path)
    return Canvas(width, height, pixels)
