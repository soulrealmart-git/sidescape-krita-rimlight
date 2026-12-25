"""Rim light map maths, the same as SideScape's RimLightMapWindow.Build in Unity.

Pure Python: Krita ships without numpy, so a whole image is held as one big integer with a byte per pixel
and the distance to the edge is grown with shifts, which run at C speed.

Rows run top to bottom (Krita's order).
"""
import math
import re
from itertools import accumulate
from operator import add

DEFAULTS = {
    "width": 7.0,  # rim thickness in image pixels
    "softness": 0.8,  # 0 hard edge, 1 fades across the whole width
    "base_dark": 0.1,  # no rim up to this fraction of the object's height
    "base_full": 0.3,  # full rim from this fraction
    "directional": False,
    "angle": 60.0,  # degrees towards the light, 0 = right, 90 = up
    "red": False,
    "green": False,
    "blue": False,
    "alpha": True,
    "threshold": 0.5,  # a colour channel counts as inside from this value
    "columns": 1,  # frames of a sprite sheet, each measured on its own
    "rows": 1,
}

_OFFSET = {"red": 2, "green": 1, "blue": 0, "alpha": 3}  # byte order is BGRA
_ANGLES = 240
_NONZERO = re.compile(rb"[^\x00]")
_SOLID = bytes(1 if v >= 128 else 0 for v in range(256))
_SOFT = bytes(1 if 0 < v < 128 else 0 for v in range(256))


def _clamp01(v):
    return 0.0 if v < 0 else 1.0 if v > 1 else v


def _smooth(v):
    return v * v * (3 - 2 * v)


def _int(data):
    return int.from_bytes(data, "little")


def _content(bgra, stride, x, y, width, height):
    """The smallest box inside the frame that holds every pixel with any alpha."""
    left, right, top, bottom = width, 0, None, None
    for row in range(height):
        start = (y + row) * stride + x * 4
        alpha = bgra[start + 3:start + width * 4:4]
        trimmed = alpha.lstrip(b"\0")
        if trimmed:
            left = min(left, width - len(trimmed))
            right = max(right, len(alpha.rstrip(b"\0")))
            top = row if top is None else top
            bottom = row
    if top is None:
        return x, y, 0, 0
    return x + left, y + top, right - left, bottom - top + 1


class _Cell:
    """One frame, with an empty one pixel border so art touching the frame still has an outline there."""

    def __init__(self, bgra, image_width, x, y, width, height):
        stride = image_width * 4
        x, y, width, height = _content(bgra, stride, x, y, width, height)
        self.x, self.y, self.width, self.height = x, y, width, height
        self.w, self.h = width + 2, height + 2
        empty = bytes(self.w * 4)
        rows = [empty]
        for row in range(y, y + height):
            start = row * stride + x * 4
            rows.append(bytes(4) + bgra[start:start + width * 4] + bytes(4))
        rows.append(empty)
        self.pixels = b"".join(rows)
        self.alpha = self.pixels[3::4]
        solid = self.alpha.translate(_SOLID)
        first = solid.find(1)
        # The base of the object comes from its alpha, whichever channel is being outlined.
        self.top = first // self.w if first >= 0 else None
        self.bottom = solid.rfind(1) // self.w if first >= 0 else None
        self.cache = {}

    def inherit(self, old):
        """Keep what an earlier version of this frame worked out, as far as it still holds."""
        if (self.x, self.y, self.w, self.h) != (old.x, old.y, old.w, old.h) or self.alpha != old.alpha:
            return
        if self.pixels == old.pixels:
            self.cache = old.cache
        else:  # painted inside the same shape: the alpha outline is unchanged
            self.cache = {key: value for key, value in old.cache.items() if key[1] == "alpha"}

    def distance(self, channel, threshold, width):
        """Distance to the nearest empty pixel, in 1/unit pixels, one byte per pixel; 0 = nothing there."""
        cut = None if channel == "alpha" else threshold
        key = ("distance", channel, cut, width)
        if key in self.cache:
            return self.cache[key]
        unit, diagonal = (5, 7) if (width + 1) * 5 <= 250 else (2, 3)
        size = self.w * self.h
        alpha = self.pixels[3::4]
        if channel == "alpha":
            inside = _int(alpha.translate(_SOLID))
        else:
            table = bytes(1 if v >= cut * 255 else 0 for v in range(256))
            inside = _int(self.pixels[_OFFSET[channel]::4].translate(table)) & _int(alpha.translate(_SOLID))

        full = _int(b"\x01" * size)
        across, down = 8, 8 * self.w
        reached = [full ^ inside]  # reached[k]: pixels within k/unit of an empty one
        total = inside
        for k in range(1, int((width + 1) * unit) + 1):
            grown = reached[k - 1]
            if k >= unit:
                s = reached[k - unit]
                grown |= (s << across) | (s >> across) | (s << down) | (s >> down)
            if k >= diagonal:
                s = reached[k - diagonal]
                grown |= (s << (down + across)) | (s >> (down + across)) | (s << (down - across)) | (s >> (down - across))
            grown &= full
            reached.append(grown)
            total += full ^ grown
        if channel == "alpha":
            total += _int(alpha.translate(_SOFT)) * unit  # half transparent fringe counts as the edge
        result = (total.to_bytes(size, "little"), unit)
        self.cache[key] = result
        return result

    def facing(self, channel, threshold, width, indices):
        """Which way the edge faces at each pixel: 1.._ANGLES, or 0 where it has no direction."""
        cut = None if channel == "alpha" else threshold
        radius = max(2, int(round(width)))
        key = ("facing", channel, cut, radius)
        if key not in self.cache:
            if channel == "alpha":
                values = self.pixels[3::4]
            else:
                table = bytes(255 if v >= cut * 255 else 0 for v in range(256))
                values = (_int(self.pixels[_OFFSET[channel]::4].translate(table)) &
                          _int(self.pixels[3::4].translate(bytes(255 if v >= 128 else 0 for v in range(256))))
                          ).to_bytes(self.w * self.h, "little")
            previous = [0] * (self.w + 1)
            sums = [previous]
            for row in range(self.h):
                line = accumulate(values[row * self.w:(row + 1) * self.w], initial=0)
                previous = list(map(add, previous, line))
                sums.append(previous)
            self.cache[key] = (sums, {})
        sums, known = self.cache[key]
        w, h = self.w, self.h

        def box(x, y):
            x0, x1 = max(0, x - radius), min(w, x + radius + 1)
            y0, y1 = max(0, y - radius), min(h, y + radius + 1)
            return sums[y1][x1] - sums[y0][x1] - sums[y1][x0] + sums[y0][x0]

        for i in indices:
            if i not in known:
                y, x = divmod(i, w)
                right = box(x - 1, y) - box(x + 1, y)
                up = box(x, y + 1) - box(x, y - 1)
                if right or up:
                    turn = math.atan2(up, right) / (2 * math.pi)
                    known[i] = 1 + int(round(turn * _ANGLES)) % _ANGLES
                else:
                    known[i] = 0
        return known

    def rim(self, channel, s):
        width = s["width"]
        distance, unit = self.distance(channel, s["threshold"], width)
        soft = max(1.0, width * s["softness"])
        base = [0.0] + [_clamp01((width + 1 - max(1.0, u / unit)) / soft) for u in range(1, 256)]
        out = bytearray(self.w * self.h)
        height = self.bottom - self.top + 1
        tables = {}
        for y in range(1, self.h - 1):
            level = (self.bottom - y + 0.5) / height
            if s["base_full"] > s["base_dark"]:
                rise = _smooth(_clamp01((level - s["base_dark"]) / (s["base_full"] - s["base_dark"])))
            else:
                rise = 1.0 if level >= s["base_dark"] else 0.0
            if rise <= 0:
                continue
            table = tables.get(rise)
            if table is None:
                table = tables[rise] = bytes(int(round(v * rise * 255)) for v in base)
            start = y * self.w
            out[start:start + self.w] = distance[start:start + self.w].translate(table)

        if s["directional"]:
            lit = [m.start() for m in _NONZERO.finditer(out)]
            facing = self.facing(channel, s["threshold"], width, lit)
            light = math.radians(s["angle"])

            def factor(dot):
                return _smooth(_clamp01((dot + 0.2) / 0.9))

            factors = [factor(0.0)]
            factors += [factor(math.cos(2 * math.pi * a / _ANGLES - light)) for a in range(_ANGLES)]
            for i in lit:
                out[i] = int(out[i] * factors[facing[i]] + 0.5)
        return out


class Source:
    """The image being painted. Keeps what has been worked out, so moving a slider is quick."""

    def __init__(self, bgra, width, height, previous=None):
        self.bgra, self.width, self.height = bytes(bgra), width, height
        self._cells = {}
        same_size = previous is not None and (previous.width, previous.height) == (width, height)
        self._previous = previous._cells if same_size else {}

    def cells(self, columns, rows):
        key = (columns, rows)
        if key not in self._cells:
            xs = [round(self.width * i / columns) for i in range(columns + 1)]
            ys = [round(self.height * i / rows) for i in range(rows + 1)]
            self._cells[key] = [
                _Cell(self.bgra, self.width, x0, y0, x1 - x0, y1 - y0)
                for y0, y1 in zip(ys, ys[1:]) for x0, x1 in zip(xs, xs[1:])
                if x1 > x0 and y1 > y0
            ]
            for cell, old in zip(self._cells[key], self._previous.pop(key, ())):
                cell.inherit(old)
        return self._cells[key]


def build(source, settings):
    """The rim light map as width*height grey bytes."""
    s = dict(DEFAULTS, **settings)
    result = bytearray(source.width * source.height)
    channels = [c for c in ("red", "green", "blue", "alpha") if s[c]]
    for cell in source.cells(int(s["columns"]), int(s["rows"])):
        if cell.top is None:
            continue
        rim = None
        for channel in channels:
            one = cell.rim(channel, s)
            rim = one if rim is None else bytearray(map(max, rim, one))  # the brighter channel stays
        if rim is None:
            continue
        for row in range(cell.height):
            start = (row + 1) * cell.w + 1
            target = (cell.y + row) * source.width + cell.x
            result[target:target + cell.width] = rim[start:start + cell.width]
    return bytes(result)
