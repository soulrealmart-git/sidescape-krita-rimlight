"""The lit preview: URP's 2D light combine (CombinedShapeLightShared.hlsl) done with QPainter.

    colour = sprite * (global light + multiply lights) + additive lights

in linear colour, as in a Linear colour space project. A "with Mask" blend style scales the light by the
mask's red channel, which is the rim light map.
"""
from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtGui import QColor, QColorSpace, QImage, QPainter, QRadialGradient

# Name, how the light is combined, whether the rim light map limits it. The four styles of a URP 2D Renderer.
BLEND_STYLES = (
    ("Additive with Mask", "additive", True),
    ("Multiply with Mask", "multiply", True),
    ("Additive", "additive", False),
    ("Multiply", "multiply", False),
)

_DEEP = QImage.Format_RGBA64_Premultiplied
_BACKGROUND = QColor(49, 49, 49)


def _linear(image):
    """A deep copy of an sRGB image in linear colour."""
    deep = image.convertToFormat(_DEEP)
    deep.setColorSpace(QColorSpace(QColorSpace.SRgb))
    deep.convertToColorSpace(QColorSpace(QColorSpace.SRgbLinear))
    return deep


def _srgb(image):
    image.setColorSpace(QColorSpace(QColorSpace.SRgbLinear))
    image.convertToColorSpace(QColorSpace(QColorSpace.SRgb))
    return image.convertToFormat(QImage.Format_RGB32)


def _paint(target, source, mode, opacity=1.0):
    painter = QPainter(target)
    painter.setCompositionMode(mode)
    painter.setOpacity(opacity)
    painter.drawImage(0, 0, source)
    painter.end()


def _add(target, source, amount):
    """target += source * amount, for any amount from 0 up."""
    while amount > 0:
        _paint(target, source, QPainter.CompositionMode_Plus, min(1.0, amount))
        amount -= 1.0


class Scene:
    """One sprite and its rim light map, ready to be lit many times a second."""

    def __init__(self, art):
        self.width, self.height = art.width(), art.height()
        self.alpha = art.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        opaque = art.convertToFormat(QImage.Format_ARGB32)
        self.albedo = _linear(opaque.convertToFormat(QImage.Format_RGB32)
                              if not art.hasAlphaChannel() else self._without_alpha(opaque))
        self.mask = None
        base = QImage(self.width, self.height, QImage.Format_RGB32)
        base.fill(_BACKGROUND)
        self.background = _linear(base)

    def set_mask(self, mask):
        self.mask = mask.convertToFormat(_DEEP)  # already linear: Unity imports the map with sRGB off

    @staticmethod
    def _without_alpha(image):
        # Reading ARGB32 as RGB32 keeps the straight colours of half transparent pixels.
        bits = image.constBits()
        bits.setsize(image.byteCount())
        return QImage(bytes(bits), image.width(), image.height(), image.width() * 4, QImage.Format_RGB32).copy()

    def render(self, x, y, radius, color, intensity, ambient, style):
        """x, y, radius in image pixels. Returns an sRGB image."""
        _, mode, masked = BLEND_STYLES[style]
        light = QImage(self.width, self.height, _DEEP)
        light.fill(QColor(0, 0, 0))
        # The light's colour is converted to linear; its falloff is already a linear factor.
        swatch = QImage(1, 1, QImage.Format_RGB32)
        swatch.fill(color)
        linear = _linear(swatch).pixelColor(0, 0)
        gradient = QRadialGradient(QPointF(x, y), max(1.0, radius))
        for step in range(9):
            at = step / 8.0
            stop = QColor(linear)
            stop.setAlphaF((1.0 - at) ** 2)  # close to the default falloff of a point Light 2D
            gradient.setColorAt(at, stop)
        painter = QPainter(light)
        painter.fillRect(light.rect(), gradient)
        painter.end()
        if masked:
            _paint(light, self.mask, QPainter.CompositionMode_Multiply)

        level = int(round(max(0.0, min(1.0, ambient)) * 65535))
        flat = QImage(self.width, self.height, _DEEP)
        flat.fill(QColor.fromRgba64(level, level, level, 65535))
        lit = self.albedo.copy()
        _paint(lit, flat, QPainter.CompositionMode_Multiply)
        if mode == "multiply":
            product = self.albedo.copy()
            _paint(product, light, QPainter.CompositionMode_Multiply)
            _add(lit, product, intensity)
        else:
            _add(lit, light, intensity)

        _paint(lit, self.alpha, QPainter.CompositionMode_DestinationIn)
        result = self.background.copy()
        _paint(result, lit, QPainter.CompositionMode_SourceOver)
        return _srgb(result)
