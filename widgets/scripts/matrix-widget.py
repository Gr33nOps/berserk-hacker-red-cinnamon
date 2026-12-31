#!/usr/bin/env python3
"""A desktop-only red matrix rain widget; no terminal emulator involved."""

import random

import cairo
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk

from widget_common import PowerSaver, place_in_stack


WIDTH, HEIGHT = 340, 176
ROW, DESCENT = 13, 4
FRAME_MS = 65            # plugged in
BATTERY_FRAME_MS = 130   # on battery
CHARS = "0123456789abcdef<>[]{}+-*/#$%&@!?"


class MatrixCanvas(Gtk.DrawingArea):
    def __init__(self):
        super().__init__()
        self.columns = [self._column(index) for index in range(0, WIDTH, 18)]
        self.connect("draw", self.draw_matrix)
        self.interval = 0
        self.timer = 0

    def run(self, interval):
        """Animate every `interval` ms; 0 stops the timer completely."""
        if interval == self.interval:
            return
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        self.interval = interval
        if interval:
            self.timer = GLib.timeout_add(interval, self.advance)

    def _column(self, x):
        return {"x": x, "y": random.randint(-HEIGHT, HEIGHT),
                "speed": random.uniform(1.3, 4.1),
                "length": random.randint(4, 12),
                "chars": [random.choice(CHARS) for _ in range(14)],
                "strip": None}

    def advance(self):
        # The rain falls at the same speed whatever the frame rate is.
        step = self.interval / FRAME_MS
        for column in self.columns:
            column["y"] += column["speed"] * step
            if column["y"] - column["length"] * ROW > HEIGHT:
                column.update(self._column(column["x"]))
        self.queue_draw()
        return True

    @staticmethod
    def _render_strip(cr, column):
        """Draw a column's glyphs once; later frames only move the result."""
        length = column["length"]
        strip = cr.get_target().create_similar(
            cairo.CONTENT_COLOR_ALPHA, 18, length * ROW + DESCENT)
        pen = cairo.Context(strip)
        pen.select_font_face("JetBrains Mono", 0, 0)
        pen.set_font_size(12)
        for offset in range(length):
            strength = 1 - offset / (length + 1)
            if offset == 0:
                # Warm-white leading glyph with a fading crimson trail.
                pen.set_source_rgba(1.0, 0.957, 0.91, 0.98)
            else:
                pen.set_source_rgba(1, 0.2, 0.278, 0.16 + strength * 0.78)
            pen.move_to(0, (length - offset) * ROW)
            pen.show_text(column["chars"][offset % len(column["chars"])])
        return strip

    def draw_matrix(self, _widget, cr):
        cr.set_source_rgba(0.027, 0.016, 0.020, 0.72)
        cr.rectangle(0, 0, WIDTH, HEIGHT)
        cr.fill()
        for column in self.columns:
            if column["strip"] is None:
                column["strip"] = self._render_strip(cr, column)
            top = round(column["y"]) - column["length"] * ROW
            if top < HEIGHT and column["y"] + DESCENT > 0:
                cr.set_source_surface(column["strip"], column["x"], top)
                cr.paint()
        return False


class MatrixWidget(Gtk.Window):
    def __init__(self):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.set_title("Matrix rain")
        self.set_wmclass("WD_MATRIX", "WD_MATRIX")
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        # Set on the GTK window so the state is still applied when it is mapped:
        # every workspace, and never on top of open apps.
        self.stick()
        self.set_keep_below(True)
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        visual = self.get_screen().get_rgba_visual()
        if visual:
            self.set_visual(visual)
        self.set_app_paintable(True)
        self.set_size_request(WIDTH, HEIGHT)
        place_in_stack(self, 0)
        self.canvas = MatrixCanvas()
        self.add(self.canvas)
        self.power = PowerSaver(self, self.update_speed)
        self.update_speed()

    def update_speed(self):
        if self.power.hidden:
            self.canvas.run(0)
        else:
            self.canvas.run(BATTERY_FRAME_MS if self.power.on_battery else FRAME_MS)


window = MatrixWidget()
window.show_all()
Gtk.main()
