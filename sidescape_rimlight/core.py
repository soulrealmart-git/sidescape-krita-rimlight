"""Rim light map maths, the same as SideScape's RimLightMapWindow.Build in Unity.

Pure Python: Krita ships without numpy, so a whole image is held as one big integer with a byte per pixel
and the distance to the edge is grown with shifts, which run at C speed.

Rows run top to bottom (Krita's order).
"""
import math
import re
import sys
from itertools import accumulate, compress
from operator import add, sub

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
    "fill": 0.0,  # strength of the soft light layered over the rim; 0 leaves it out
    "fill_reach": 36.0,  # how far in from the edge that light reaches, in image pixels
    "paint": 0.44,  # strength of the painted highlights facing the light, turned into rim light
    "paint_from": 0.92,  # how bright a pixel has to be, from the shape's darkest (0) to its brightest (1)
}

_OFFSET = {"red": 2, "green": 1, "blue": 0, "alpha": 3}  # byte order is BGRA
_ANGLES = 240
_LITTLE = sys.byteorder == "little"
_NONZERO = re.compile(rb"[^\x00]")
_SOLID = bytes(1 if v >= 128 else 0 for v in range(256))
_SOFT = bytes(1 if 0 < v < 128 else 0 for v in range(256))


def _clamp01(v):
    return 0.0 if v < 0 else 1.0 if v > 1 else v


def _smooth(v):
    return v * v * (3 - 2 * v)


def _int(data):
    return int.from_bytes(data, "little")


# Looked up with first * 256 + second.
_SCREEN = bytes(255 - ((255 - a) * (255 - b) + 127) // 255 for a in range(256) for b in range(256))
_TIMES = bytes((a * b + 127) // 255 for a in range(256) for b in range(256))


def _blend(table, first, second):
    pairs = bytearray(2 * len(first))
    pairs[1 if _LITTLE else 0::2] = first
    pairs[0 if _LITTLE else 1::2] = second
    # Read two bytes at a time, each pair is already the index first * 256 + second.
    return bytearray(map(table.__getitem__, memoryview(pairs).cast("H")))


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
            self.cache = {key: value for key, value in old.cache.items() if isinstance(key, tuple) and key[0] != "layer" and key[1] == "alpha"}

    def recall(self, kind, channel, key):
        kept = self.cache.get((kind, channel))
        return kept[1] if kept and kept[0] == key else None

    def keep(self, kind, channel, key, value):
        self.cache[(kind, channel)] = (key, value)
        return value

    def distance(self, channel, threshold, width):
        """Distance to the nearest empty pixel, in 1/unit pixels, one byte per pixel; 0 = nothing there."""
        cut = None if channel == "alpha" else threshold
        key = (cut, width)
        kept = self.recall("distance", channel, key)
        if kept:
            return kept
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
        return self.keep("distance", channel, key, (total.to_bytes(size, "little"), unit))

    def facing(self, channel, threshold, width, indices):
        """Which way the edge faces at each pixel: 1.._ANGLES, or 0 where it has no direction."""
        cut = None if channel == "alpha" else threshold
        radius = max(2, int(round(width)))
        key = (cut, radius)
        kept = self.recall("facing", channel, key)
        if kept is None:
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
            kept = self.keep("facing", channel, key, (sums, {}))
        sums, known = kept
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

    def soft_light(self, channel, s):
        """A smooth wash from the chosen side: how open the shape is when looking towards the light.

        With no direction it is a soft glow inwards from the whole outline.
        """
        cut = None if channel == "alpha" else s["threshold"]
        radius = max(1, int(round(s["fill_reach"] / 2)))
        angle = s["angle"] if s["directional"] else None
        key = (cut, radius, angle)
        kept = self.recall("soft", channel, key)
        if kept is not None:
            return kept
        w, h = self.w, self.h
        inside = self.alpha.translate(_SOLID)
        if channel != "alpha":
            table = bytes(1 if v >= cut * 255 else 0 for v in range(256))
            inside = (_int(self.pixels[_OFFSET[channel]::4].translate(table)) & _int(inside)).to_bytes(w * h, "little")
        sums = self.recall("sums", channel, cut)
        if sums is None:
            sums = [[0] * (w + 1)]
            for row in range(h):
                sums.append(list(map(add, sums[-1], accumulate(inside[row * w:(row + 1) * w], initial=0))))
            self.keep("sums", channel, cut, sums)

        if angle is None:
            dx, dy, gain = 0, 0, 2.0
        else:
            dx = int(round(math.cos(math.radians(angle)) * radius))
            dy = int(round(-math.sin(math.radians(angle)) * radius))  # rows run downwards
            gain = 1.25
        area = (2 * radius + 1) ** 2
        levels = bytes(int(round(_smooth(_clamp01((1 - n / area) * gain)) * 255)) for n in range(area + 1))
        pad = 2 * radius + 2
        out = bytearray(w * h)
        for y in range(h):
            y0 = min(h, max(0, y + dy - radius))
            y1 = min(h, max(0, y + dy + radius + 1))
            band = list(map(sub, sums[y1], sums[y0]))
            band = [band[0]] * pad + band + [band[-1]] * pad
            left = pad + dx - radius
            right = left + 2 * radius + 1
            out[y * w:(y + 1) * w] = bytes(map(levels.__getitem__, map(sub, band[right:right + w], band[left:left + w])))
        result = _blend(_TIMES, out, inside.translate(bytes((0, 255)) + bytes(254)))
        return self.keep("soft", channel, key, result)

    def brightness(self):
        if "brightness" not in self.cache:
            total = sum(_int(self.pixels[offset::4].translate(bytes(v * weight // 4 for v in range(256))))
                        for offset, weight in ((0, 1), (1, 2), (2, 1)))
            self.cache["brightness"] = total.to_bytes(self.w * self.h, "little")
        return self.cache["brightness"]

    def highlights(self, start):
        """The painted brightness with its contrast raised: nothing below `start`, full at the brightest."""
        light = self.brightness()
        if "levels" not in self.cache:
            sample = sorted(bytes(compress(light, self.alpha.translate(_SOLID)))[::7])
            self.cache["levels"] = (sample[len(sample) // 50], sample[len(sample) * 49 // 50]) if sample else (0, 255)
        dark, bright = self.cache["levels"]
        low = dark + (bright - dark) * min(0.99, start)
        span = max(1.0, bright - low)
        return light.translate(bytes(int(round(255 * _smooth(_clamp01((v - low) / span)))) for v in range(256)))

    def rim(self, channel, s):
        width = s["width"]
        distance, unit = self.distance(channel, s["threshold"], width)
        soft = max(1.0, width * s["softness"])
        base = [0.0] + [_clamp01((width + 1 - max(1.0, u / unit)) / soft) for u in range(1, 256)]
        out = bytearray(self.w * self.h)
        rises = bytearray(self.w * self.h)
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
            rises[start:start + self.w] = bytes((int(round(rise * 255)),)) * self.w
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

        if s["fill"] > 0 or s["paint"] > 0:
            out = _blend(_SCREEN, out, self.layer(channel, s, rises))
        return out

    def layer(self, channel, s, rises):
        key = tuple(s[name] for name in ("threshold", "fill", "fill_reach", "paint", "paint_from",
                                         "directional", "angle", "base_dark", "base_full"))
        kept = self.recall("layer", channel, key)
        if kept is not None:
            return kept
        soft = _blend(_TIMES, self.soft_light(channel, s), rises)
        result = bytearray(len(soft))
        if s["fill"] > 0:
            result = soft.translate(bytes(int(round(v * min(1.0, s["fill"]))) for v in range(256)))
        if s["paint"] > 0:
            # A flatter version of the soft light says which side a highlight is on.
            side = soft.translate(bytes(min(255, v * 2) for v in range(256)))
            painted = _blend(_TIMES, side, self.highlights(s["paint_from"]))
            painted = painted.translate(bytes(int(round(v * min(1.0, s["paint"]))) for v in range(256)))
            result = _blend(_SCREEN, result, painted) if s["fill"] > 0 else painted
        return self.keep("layer", channel, key, result)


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
