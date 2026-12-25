"""The Rim Light Map docker."""
import json
import math
import os
import time

from krita import DockWidget, Extension, Krita
from PyQt5.QtCore import QEvent, QPointF, QRect, Qt, QTimer
from PyQt5.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import (QApplication, QBoxLayout, QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDockWidget,
                             QDoubleSpinBox, QFormLayout, QGridLayout, QHBoxLayout, QScrollArea, QLabel, QMessageBox, QPushButton, QSlider, QToolButton,
                             QVBoxLayout, QWidget)

from . import core, lighting

SUFFIX = "_RimLight"
SETTINGS_GROUP = "sidescape_rimlight"
DOCKER_ID = "sidescape_rimlight"
# The preview light only: nothing here changes the saved map. x, y are from the image centre, in longest sides.
LIGHT_DEFAULTS = {"style": 0, "color": "#73ccff", "intensity": 2.0, "radius": 1.0, "ambient": 0.25,
                  "x": 0.35, "y": -0.45, "rotate": False, "speed": 45.0}


def map_path(document_path):
    stem = os.path.splitext(document_path)[0]
    return stem + SUFFIX + ".png"


def grey_image(data, width, height):
    return QImage(data, width, height, width, QImage.Format_Grayscale8).copy()


def bgra_of(image):
    image = image.convertToFormat(QImage.Format_ARGB32)
    bits = image.constBits()
    bits.setsize(image.byteCount())
    return bytes(bits)


def section_icon(kind, color):
    """An eye for the preview settings, sliders for the rim light settings."""
    pixmap = QPixmap(44, 44)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(color, 3))
    if kind == "preview":
        painter.drawEllipse(QRect(4, 11, 36, 22))
        painter.setBrush(color)
        painter.drawEllipse(QRect(16, 16, 12, 12))
    else:
        for y, x in ((10, 28), (22, 12), (34, 24)):
            painter.drawLine(5, y, 39, y)
            painter.setBrush(color)
            painter.drawEllipse(QPointF(x, y), 4, 4)
    painter.end()
    return QIcon(pixmap)


def read_pixels(document, active_layer):
    """(BGRA bytes, width, height) of what is being painted."""
    width, height = document.width(), document.height()
    if not active_layer:
        return bgra_of(document.projection(0, 0, width, height)), width, height
    node = document.activeNode()
    if node is None:
        return None
    if node.colorModel() != "RGBA" or node.colorDepth() != "U8":
        raise ValueError("Active Layer needs an 8-bit RGBA layer. Switch Source to Whole Image.")
    return bytes(node.projectionPixelData(0, 0, width, height)), width, height


class Preview(QWidget):
    """Shows the picture with room around it, and lets the light be dragged."""

    def __init__(self, dragged):
        super().__init__()
        self.image = None
        self.light = None  # (x, y) from the image centre in longest sides; None hides the marker
        self.dragged = dragged
        self.setMinimumSize(120, 120)

    def show_image(self, image):
        self.image = image
        self.update()

    def target(self):
        room = 0.8 if self.light else 1.0
        size = self.image.size().scaled(self.size() * room, Qt.KeepAspectRatio)
        return QRect((self.width() - size.width()) // 2, (self.height() - size.height()) // 2,
                     size.width(), size.height())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(30, 30, 30))
        if self.image is None:
            return
        target = self.target()
        painter.setRenderHint(QPainter.SmoothPixmapTransform, target.width() < self.image.width())
        painter.drawImage(target, self.image)
        if self.light:
            side = max(target.width(), target.height())
            point = QPointF(target.center()) + QPointF(self.light[0] * side, self.light[1] * side)
            painter.setRenderHint(QPainter.Antialiasing)
            for color, thickness in ((QColor(0, 0, 0), 4), (QColor(255, 230, 120), 2)):
                painter.setPen(QPen(color, thickness))
                painter.drawEllipse(point, 8, 8)

    def mousePressEvent(self, event):
        self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event):
        if not event.buttons() & Qt.LeftButton or self.image is None or not self.light:
            return
        target = self.target()
        side = max(target.width(), target.height())
        offset = QPointF(event.pos()) - QPointF(target.center())
        self.dragged(offset.x() / side, offset.y() / side)


class Slider(QWidget):
    def __init__(self, low, high, decimals, changed):
        super().__init__()
        self.scale = 10 ** decimals
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(int(low * self.scale), int(high * self.scale))
        self.box = QDoubleSpinBox()
        self.box.setDecimals(decimals)
        self.box.setRange(low, high)
        self.box.setSingleStep(1.0 / self.scale)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.slider, 1)
        layout.addWidget(self.box)
        self.slider.valueChanged.connect(lambda v: self.box.setValue(v / self.scale))
        self.box.valueChanged.connect(lambda v: self.slider.setValue(int(round(v * self.scale))))
        self.box.valueChanged.connect(lambda v: changed())

    def value(self):
        return self.box.value()

    def set(self, value):
        self.box.setValue(value)


class RimLightPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.source = None
        self.source_key = None
        self.image = None  # what was last read from Krita, to tell whether the painting changed
        self.scene_stale = True
        self.dirty = True
        self.loading = True
        self.cost = 0.0
        self.next_poll = 0.0
        self.next_build = 0.0
        self.pen_down = False
        self.frame_pending = False
        self.framed_at = 0.0
        self.scene = None
        self.map_image = None
        self.light = dict(LIGHT_DEFAULTS)
        self.turned_at = 0.0
        self._build_ui()
        self._load_settings()
        self._load_light()
        self.loading = False

        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self.tick)
        self.spin = QTimer(self)
        self.spin.setInterval(33)
        self.spin.timeout.connect(self.turn_light)

    def _build_ui(self):
        self.preview = Preview(self.drag_light)
        rim_page, view_page = QWidget(), QWidget()
        form = QFormLayout(rim_page)
        view = QFormLayout(view_page)

        self.source_box = QComboBox()
        self.source_box.addItems(["Whole Image", "Active Layer"])
        self.view_box = QComboBox()
        self.view_box.addItems(["Light 2D Preview", "Map Only"])
        self.size_box = QComboBox()
        for label, size in (("512 px (fast)", 512), ("1024 px", 1024), ("Full size", 0)):
            self.size_box.addItem(label, size)
        for box in (self.source_box, self.size_box):
            box.currentIndexChanged.connect(self.reread)
        self.view_box.currentIndexChanged.connect(self.changed)
        form.addRow("Source", self.source_box)
        view.addRow("View", self.view_box)
        view.addRow("Preview Size", self.size_box)

        self.width_slider = Slider(1, 64, 1, self.changed)
        self.softness = Slider(0, 1, 2, self.changed)
        self.base_dark = Slider(0, 1, 2, self.changed)
        self.base_full = Slider(0, 1, 2, self.changed)
        form.addRow("Rim Width (px)", self.width_slider)
        form.addRow("Softness", self.softness)
        form.addRow("Dark Up To", self.base_dark)
        form.addRow("Full From", self.base_full)

        arrows = QGridLayout()
        self.directions = QButtonGroup(self)
        choices = [("\u2196", 135), ("\u2191", 90), ("\u2197", 45), ("\u2190", 180), ("All", -1),
                   ("\u2192", 0), ("\u2199", 225), ("\u2193", 270), ("\u2198", 315)]
        for index, (label, angle) in enumerate(choices):
            button = QToolButton()
            button.setText(label)
            button.setCheckable(True)
            button.setFixedSize(40, 26)
            self.directions.addButton(button, angle + 1)  # id 0 = All
            arrows.addWidget(button, index // 3, index % 3)
        self.directions.buttonClicked.connect(self.pick_direction)
        form.addRow("Rim Direction", arrows)
        self.angle = Slider(0, 360, 0, self.changed)
        form.addRow("Light Angle", self.angle)

        channels = QHBoxLayout()
        self.channels = {}
        for name in ("red", "green", "blue", "alpha"):
            check = QCheckBox(name[0].upper())
            check.toggled.connect(self.changed)
            self.channels[name] = check
            channels.addWidget(check)
        form.addRow("Source Channel", channels)
        self.threshold = Slider(0.05, 0.95, 2, self.changed)
        form.addRow("Colour Threshold", self.threshold)

        form.addRow(QLabel("<b>Soft Light</b><br>Layered on the side of the Rim Direction"))
        self.fill = Slider(0, 1, 2, self.changed)
        self.fill_reach = Slider(4, 120, 0, self.changed)
        self.paint = Slider(0, 1, 2, self.changed)
        self.paint_from = Slider(0, 1, 2, self.changed)
        form.addRow("Smooth", self.fill)
        form.addRow("From Paint", self.paint)
        form.addRow("Bright From", self.paint_from)
        form.addRow("Reach (px)", self.fill_reach)

        heading = QLabel("<b>Preview Light</b><br>Drag it on the picture")
        view.addRow(heading)
        self.style_box = QComboBox()
        self.style_box.addItems([name for name, _, _ in lighting.BLEND_STYLES])
        self.style_box.currentIndexChanged.connect(self.light_changed)
        view.addRow("Blend Style", self.style_box)
        self.color_button = QPushButton()
        self.color_button.clicked.connect(self.pick_color)
        view.addRow("Light Color", self.color_button)
        self.intensity = Slider(0, 8, 2, self.light_changed)
        self.radius = Slider(0.1, 3, 2, self.light_changed)
        self.ambient = Slider(0, 1, 2, self.light_changed)
        view.addRow("Intensity", self.intensity)
        view.addRow("Radius", self.radius)
        view.addRow("Global Light", self.ambient)
        self.rotate = QCheckBox("Rotate clockwise")
        self.rotate.toggled.connect(self.light_changed)
        view.addRow("", self.rotate)
        self.speed = Slider(5, 360, 0, self.light_changed)
        view.addRow("Degrees / sec", self.speed)

        reset = QPushButton("Reset Settings")
        reset.clicked.connect(self.reset)
        self.save_button = QPushButton("Save")
        self.save_button.setMinimumHeight(36)
        self.save_button.clicked.connect(self.save)
        self.status = QLabel()
        self.status.setWordWrap(True)

        # The two groups of settings hide behind an icon each; pressing the open one closes it.
        self.pages = []
        icons = QVBoxLayout()
        icons.setSpacing(4)
        color = self.palette().color(self.foregroundRole())
        for index, (kind, title, page) in enumerate((("preview", "Preview", view_page), ("rim", "Rim Light", rim_page))):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.setWidget(page)
            scroll.setMinimumWidth(page.sizeHint().width() + 20)
            button = QToolButton()
            button.setCheckable(True)
            button.setIcon(section_icon(kind, color))
            button.setIconSize(button.iconSize() * 1.4)
            button.setToolTip(title + " settings")
            button.clicked.connect(lambda checked, i=index: self.open_page(i if checked else -1))
            icons.addWidget(button)
            self.pages.append((button, scroll))
        icons.addStretch()

        self.content = QBoxLayout(QBoxLayout.LeftToRight)
        self.content.addWidget(self.preview, 1)
        for _, scroll in self.pages:
            self.content.addWidget(scroll)
        middle = QHBoxLayout()
        middle.addLayout(self.content, 1)
        middle.addLayout(icons)

        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(reset)
        bottom.addWidget(self.save_button)
        reset.setText("Reset")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(middle, 1)
        layout.addLayout(bottom)
        stored = Krita.instance().readSetting(SETTINGS_GROUP, "page", "-1")
        self.open_page(int(stored) if stored in ("0", "1") else -1)

    def open_page(self, index):
        for i, (button, scroll) in enumerate(self.pages):
            button.setChecked(i == index)
            scroll.setVisible(i == index)
        Krita.instance().writeSetting(SETTINGS_GROUP, "page", str(index))
        self.arrange()

    def arrange(self):
        """Settings beside the picture, or under it when the docker is narrow."""
        narrow = self.width() < 560
        self.content.setDirection(QBoxLayout.TopToBottom if narrow else QBoxLayout.LeftToRight)
        for _, scroll in self.pages:
            scroll.setMaximumWidth(16777215 if narrow else scroll.minimumWidth() + 40)
            self.content.setStretchFactor(scroll, 1 if narrow else 0)

    def resizeEvent(self, event):
        self.arrange()
        super().resizeEvent(event)

    # Settings

    def settings(self):
        angle = self.directions.checkedId()
        values = {"width": self.width_slider.value(), "softness": self.softness.value(),
                  "base_dark": self.base_dark.value(), "base_full": self.base_full.value(),
                  "directional": angle != 0, "angle": self.angle.value(),
                  "threshold": self.threshold.value(),
                  "fill": self.fill.value(), "fill_reach": self.fill_reach.value(),
                  "paint": self.paint.value(), "paint_from": self.paint_from.value()}
        values.update({name: check.isChecked() for name, check in self.channels.items()})
        return values

    def apply(self, values):
        self.width_slider.set(values["width"])
        self.softness.set(values["softness"])
        self.base_dark.set(values["base_dark"])
        self.base_full.set(values["base_full"])
        self.angle.set(values["angle"])
        self.threshold.set(values["threshold"])
        self.fill.set(values["fill"])
        self.fill_reach.set(values["fill_reach"])
        self.paint.set(values["paint"])
        self.paint_from.set(values["paint_from"])
        for name, check in self.channels.items():
            check.setChecked(values[name])
        button = self.directions.button(int(values["angle"]) + 1) if values["directional"] else self.directions.button(0)
        if button:
            button.setChecked(True)
        else:  # an in-between angle: no arrow is pressed
            self.directions.setExclusive(False)
            for other in self.directions.buttons():
                other.setChecked(False)
            self.directions.setExclusive(True)
        self.update_enabled()

    def _load_settings(self):
        values = dict(core.DEFAULTS)
        try:
            stored = json.loads(Krita.instance().readSetting(SETTINGS_GROUP, "settings", "{}"))
            values.update({k: v for k, v in stored.items() if k in values})
        except ValueError:
            pass
        self.apply(values)

    def reset(self):
        self.loading = True
        self.apply(dict(core.DEFAULTS))
        self.apply_light(dict(LIGHT_DEFAULTS))
        self.loading = False
        self.changed()
        self.light_changed()

    # Preview light

    def apply_light(self, values):
        self.light = dict(values)
        self.style_box.setCurrentIndex(values["style"])
        self.color_button.setStyleSheet("background-color: %s" % values["color"])
        for name in ("intensity", "radius", "ambient", "speed"):
            getattr(self, name).set(values[name])
        self.rotate.setChecked(values["rotate"])

    def _load_light(self):
        values = dict(LIGHT_DEFAULTS)
        try:
            stored = json.loads(Krita.instance().readSetting(SETTINGS_GROUP, "light", "{}"))
            values.update({k: v for k, v in stored.items() if k in values})
        except ValueError:
            pass
        self.apply_light(values)

    def store_light(self):
        Krita.instance().writeSetting(SETTINGS_GROUP, "light", json.dumps(self.light))

    def light_changed(self, *_):
        if self.loading:
            return
        self.light.update(style=self.style_box.currentIndex(), intensity=self.intensity.value(),
                          radius=self.radius.value(), ambient=self.ambient.value(),
                          speed=self.speed.value(), rotate=self.rotate.isChecked())
        self.turned_at = time.monotonic()
        self.store_light()
        self.request_picture()

    def pick_color(self):
        color = QColorDialog.getColor(QColor(self.light["color"]), self, "Light Color")
        if color.isValid():
            self.light["color"] = color.name()
            self.color_button.setStyleSheet("background-color: %s" % color.name())
            self.light_changed()

    def drag_light(self, x, y):
        self.rotate.setChecked(False)
        self.light.update(x=x, y=y)
        self.request_picture()

    def turn_light(self):
        now = time.monotonic()
        step = math.radians(self.light["speed"]) * min(0.25, now - self.turned_at)
        self.turned_at = now
        if not self.light["rotate"] or self.scene is None or self.view_box.currentIndex() == 1 or self.window().isMinimized():
            return
        # Screen y runs downwards, so adding to the angle turns clockwise.
        x, y = self.light["x"], self.light["y"]
        angle, distance = math.atan2(y, x) + step, math.hypot(x, y)
        self.light.update(x=distance * math.cos(angle), y=distance * math.sin(angle))
        self.request_picture()

    def show_picture(self):
        if self.view_box.currentIndex() == 1:
            self.preview.light = None
            self.preview.show_image(self.map_image)
            return
        if self.scene is None or self.scene.mask is None:
            return
        scene, light = self.scene, self.light
        side = max(scene.width, scene.height)
        self.preview.light = (light["x"], light["y"])
        self.preview.show_image(scene.render(
            scene.width / 2 + light["x"] * side, scene.height / 2 + light["y"] * side, light["radius"] * side,
            QColor(light["color"]), light["intensity"], light["ambient"], light["style"]))

    def pick_direction(self, button):
        angle = self.directions.id(button) - 1
        if angle >= 0:
            self.angle.set(angle)
        self.changed()

    def update_enabled(self):
        self.angle.setEnabled(self.directions.checkedId() != 0)
        self.threshold.setEnabled(any(self.channels[c].isChecked() for c in ("red", "green", "blue")))

    def changed(self, *_):
        if self.loading:
            return
        self.update_enabled()
        self.dirty = True
        Krita.instance().writeSetting(SETTINGS_GROUP, "settings", json.dumps(self.settings()))

    def reread(self, *_):
        self.source_key = None
        self.changed()

    def stroking(self):
        return self.pen_down or QApplication.mouseButtons() != Qt.NoButton

    def eventFilter(self, source, event):
        # A tablet pen does not always show up as a held mouse button.
        if event.type() == QEvent.TabletPress:
            self.pen_down = True
        elif event.type() in (QEvent.TabletRelease, QEvent.MouseButtonRelease):
            self.pen_down = False
        return False

    def request_picture(self):
        """Many light moves arrive between two frames; only the last one is drawn."""
        if not self.frame_pending:
            self.frame_pending = True
            wait = max(0.0, self.framed_at + 0.033 - time.monotonic())
            QTimer.singleShot(int(wait * 1000), self.draw_frame)

    def draw_frame(self):
        self.frame_pending = False
        self.framed_at = time.monotonic()
        self.show_picture()

    # Live preview: Krita has no "canvas changed" signal, so the pixels are compared a few times a second.

    def showEvent(self, event):
        self.dirty = True
        self.timer.start()
        self.turned_at = time.monotonic()
        self.spin.start()
        QApplication.instance().installEventFilter(self)
        super().showEvent(event)

    def hideEvent(self, event):
        self.timer.stop()
        self.spin.stop()
        QApplication.instance().removeEventFilter(self)
        self.pen_down = False
        self.store_light()
        super().hideEvent(event)

    def tick(self):
        if self.window().isMinimized():
            return
        # A changed setting is redrawn at once; the canvas itself is only looked at now and then.
        if time.monotonic() < (self.next_build if self.dirty else self.next_poll):
            return
        # Reading the canvas in the middle of a stroke would make the brush stutter.
        if self.stroking() and not self.dirty:
            return
        started = time.monotonic()
        try:
            self.refresh()
        except ValueError as error:
            self.fail(str(error))
        except Exception as error:  # shown in the window; a timer must not raise a dialog every tick
            self.fail("Preview failed: %s" % error)
        # A large image then takes at most about a third of Krita's time.
        self.cost = time.monotonic() - started
        self.next_poll = time.monotonic() + max(0.15, self.cost * 3)
        self.next_build = time.monotonic() + self.cost  # leaves Krita as long as was just used

    def fail(self, message):
        self.status.setText(message)
        self.scene = self.map_image = None
        self.preview.show_image(None)
        self.save_button.setEnabled(False)
        self.source = self.source_key = self.image = None

    def refresh(self):
        document = Krita.instance().activeDocument()
        if document is None:
            return self.fail("Open an image to start.")
        limit = self.size_box.currentData()
        # While a slider is held, the picture already in hand is enough.
        dragging = self.dirty and self.source_key is not None and self.stroking()
        fresh = False
        if not dragging:
            fresh = self.read(document, limit)
            if fresh is None:
                return self.fail("Select a layer.")
        if not fresh and not self.dirty:
            return
        self.dirty = False

        source = self.source
        settings = self.settings()
        scale = source.width / document.width()
        settings["width"] = max(1.0, settings["width"] * scale)
        settings["fill_reach"] *= scale
        values = core.build(source, settings)
        self.map_image = grey_image(values, source.width, source.height)
        if self.view_box.currentIndex() == 0:
            if self.scene is None or self.scene_stale:
                art = QImage(source.bgra, source.width, source.height, source.width * 4, QImage.Format_ARGB32)
                self.scene = lighting.Scene(art.copy())
                self.scene_stale = False
            self.scene.set_mask(self.map_image)
        self.show_picture()
        self.save_button.setEnabled(any(self.channels[c].isChecked() for c in self.channels))
        self.update_status(document)

    def read(self, document, limit):
        """Takes in the painting if it changed: True, False if it did not, None without a layer."""
        width, height = document.width(), document.height()
        layer = self.source_box.currentIndex() == 1
        if layer:
            read = read_pixels(document, True)
            if read is None:
                return None
            image = read[0]
        else:
            image = document.projection(0, 0, width, height)
        key = (width, height, limit, layer)
        if key == self.source_key and image == self.image:  # compared in C++, without copying
            return False

        scale = min(1.0, limit / max(width, height)) if limit else 1.0
        if layer or scale < 1.0:
            full = QImage(image, width, height, width * 4, QImage.Format_ARGB32) if layer else image
            if scale < 1.0:
                full = full.scaled(max(1, round(width * scale)), max(1, round(height * scale)),
                                   Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            small = full
        else:
            small = image
        self.source = core.Source(bgra_of(small), small.width(), small.height(), self.source)
        self.image, self.source_key, self.scene_stale = image, key, True
        return True

    def update_status(self, document):
        lines = []
        if not any(c.isChecked() for c in self.channels.values()):
            lines.append("Tick at least one channel.")
        if self.channels["alpha"].isChecked() and self.source.bgra[3::4].count(255) == self.source.width * self.source.height:
            lines.append("No transparency: hide the background layer or use Active Layer to outline by alpha.")
        path = document.fileName()
        lines.append("Saves to " + os.path.basename(map_path(path)) if path else "Save your painting first.")
        self.status.setText("\n".join(lines))

    # Save: always from full size pixels, beside the file being painted.

    def save(self):
        document = Krita.instance().activeDocument()
        if document is None:
            return
        path = document.fileName()
        if not path:
            QMessageBox.information(self, "Rim Light Map", "Save your painting first (Ctrl+S), so the map has a folder to go to.")
            return
        if os.path.splitext(path)[0].endswith(SUFFIX):
            QMessageBox.information(self, "Rim Light Map", "This image is already a rim light map. Switch to the source image.")
            return
        target = map_path(path)
        if os.path.exists(target) and QMessageBox.question(
                self, "Rim Light Map",
                os.path.basename(target) + " already exists and will be overwritten, including any hand painting.",
                QMessageBox.Save | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Save:
            return
        self.status.setText("Saving...")
        self.status.repaint()
        try:
            read = read_pixels(document, self.source_box.currentIndex() == 1)
            if read is None:
                raise ValueError("Select a layer.")
            bgra, width, height = read
            values = core.build(core.Source(bgra, width, height), self.settings())
            if not grey_image(values, width, height).save(target, "PNG"):
                raise ValueError("Could not write " + target)
        except Exception as error:
            QMessageBox.warning(self, "Rim Light Map", "Save failed: %s" % error)
            return
        self.status.setText("Saved " + target)
        self.next_poll = time.monotonic() + 3.0  # leave the message up


class RimLightDocker(DockWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Rim Light Map")
        self.setWidget(RimLightPanel(self))

    def canvasChanged(self, canvas):
        pass  # the panel follows the active document by itself


class RimLightExtension(Extension):
    def setup(self):
        pass

    def createActions(self, window):
        action = window.createAction("sidescape_rimlight_window", "Rim Light Map", "tools/scripts")
        main = window.qwindow()
        action.triggered.connect(lambda: self.open(main))

    def open(self, main):
        docker = main.findChild(QDockWidget, DOCKER_ID)
        if docker:
            docker.show()
            docker.raise_()
