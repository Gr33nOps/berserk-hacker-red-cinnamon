#!/usr/bin/env python3
"""Keep Hidamari's full-screen wallpaper window transparent to mouse input."""

import select
import time

from Xlib import X, display
from Xlib.error import XError
from Xlib.ext import shape


SETTLE_SECONDS = 0.5   # let a new window finish setting itself up
RECHECK_SECONDS = 60   # safety net if a window changes without being mapped


def apply_clickthrough(dpy):
    screen = dpy.screen()

    def visit(window):
        try:
            klass = window.get_wm_class() or ()
            geometry = window.get_geometry()
            if ("hidamari" in [part.lower() for part in klass]
                    and geometry.width >= screen.width_in_pixels
                    and geometry.height >= screen.height_in_pixels):
                shape.rectangles(window, shape.SO.Set, shape.SK.Input,
                                 X.YXBanded, 0, 0, [])
            for child in window.query_tree().children:
                visit(child)
        except XError:
            pass  # The window closed while it was being inspected.

    visit(screen.root)
    dpy.sync()


def main():
    dpy = display.Display()
    # Windows vanish at any time; do not print an error for each of them.
    dpy.set_error_handler(lambda *_args: None)
    dpy.screen().root.change_attributes(event_mask=X.SubstructureNotifyMask)
    interesting = {X.MapNotify, X.ReparentNotify}
    while True:
        apply_clickthrough(dpy)
        deadline = time.monotonic() + RECHECK_SECONDS
        while (remaining := deadline - time.monotonic()) > 0:
            if not dpy.pending_events():
                select.select([dpy], [], [], remaining)
            changed = False
            while dpy.pending_events():
                changed |= dpy.next_event().type in interesting
            if changed:
                deadline = min(deadline, time.monotonic() + SETTLE_SECONDS)


if __name__ == "__main__":
    main()
