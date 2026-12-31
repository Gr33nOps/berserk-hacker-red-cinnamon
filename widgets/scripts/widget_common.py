"""Shared placement and power-saving helpers for the desktop widgets."""

import os

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib

try:
    gi.require_version("Wnck", "3.0")
    from gi.repository import Wnck
except (ImportError, ValueError):
    # Without Wnck the widgets still work; they just never pause when covered.
    Wnck = None


PANEL_HEIGHT = 36
LEFT_MARGIN = 14
STACK_HEIGHT = 458  # 176 matrix + 16 gap + 132 music + 24 gap + 110 quote


def primary_geometry():
    display = Gdk.Display.get_default()
    monitor = display.get_primary_monitor() or display.get_monitor(0)
    return monitor.get_geometry() if monitor else None


def place_in_stack(window, offset):
    """Pin a widget in the left stack, and keep it there when displays change."""
    def move(*_args):
        area = primary_geometry()
        if area is not None:
            free = max(0, area.height - PANEL_HEIGHT - STACK_HEIGHT)
            window.move(area.x + LEFT_MARGIN,
                        area.y + PANEL_HEIGHT + free // 2 + offset)
        return False

    move()
    screen = window.get_screen()
    screen.connect("monitors-changed", move)
    screen.connect("size-changed", move)


class PowerSaver:
    """Report when a widget cannot be seen, and when the laptop is on battery.

    Everything here is signal driven, so watching costs nothing while idle.
    """

    def __init__(self, window, on_change):
        self.window = window
        self.on_change = on_change
        self.covered = False
        self.locked = False
        self.on_battery = False
        self._pending = 0
        self._watch_windows()
        self._watch_lock()
        self._watch_battery()

    @property
    def hidden(self):
        return self.covered or self.locked

    def _update(self, **values):
        changed = False
        for name, value in values.items():
            if getattr(self, name) != value:
                setattr(self, name, value)
                changed = True
        if changed:
            self.on_change()

    # Windows above the widget -------------------------------------------------
    def _watch_windows(self):
        self.screen = Wnck.Screen.get_default() if Wnck else None
        if self.screen is None:
            return
        for signal in ("active-window-changed", "active-workspace-changed",
                       "window-closed"):
            self.screen.connect(signal, self._queue_check)
        self.screen.connect("window-opened", self._window_opened)
        self.window.connect("configure-event",
                            lambda *_args: self._queue_check() or False)

    def _window_opened(self, _screen, other):
        for signal in ("state-changed", "geometry-changed", "workspace-changed"):
            other.connect(signal, self._queue_check)
        self._queue_check()

    def _queue_check(self, *_args):
        # Moving a window emits a burst of signals; evaluate them once.
        if not self._pending:
            self._pending = GLib.timeout_add(250, self._check_windows)

    def _check_windows(self):
        self._pending = 0
        gdk_window = self.window.get_window()
        if gdk_window is None:
            return False
        scale = self.window.get_scale_factor()
        _ok, x, y = gdk_window.get_origin()
        left, top = x * scale, y * scale
        right = left + gdk_window.get_width() * scale
        bottom = top + gdk_window.get_height() * scale
        workspace = self.screen.get_active_workspace()
        covered = False
        own_pid = os.getpid()
        for other in self.screen.get_windows():
            if (other.get_window_type() != Wnck.WindowType.NORMAL
                    or other.get_pid() == own_pid):
                continue
            if other.is_minimized() or (
                    workspace and not other.is_visible_on_workspace(workspace)):
                continue
            ox, oy, width, height = other.get_client_window_geometry()
            if (ox <= left and oy <= top
                    and ox + width >= right and oy + height >= bottom):
                covered = True
                break
        self._update(covered=covered)
        return False

    # Lock screen --------------------------------------------------------------
    def _watch_lock(self):
        try:
            self._session = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error:
            return
        self._session.signal_subscribe(
            None, "org.cinnamon.ScreenSaver", "ActiveChanged", None, None,
            Gio.DBusSignalFlags.NONE,
            lambda *args: self._update(locked=bool(args[5].unpack()[0])))

    # Battery ------------------------------------------------------------------
    def _watch_battery(self):
        def changed(proxy, *_args):
            value = proxy.get_cached_property("OnBattery")
            self._update(on_battery=bool(value and value.unpack()))

        def ready(_source, result):
            try:
                self._upower = Gio.DBusProxy.new_for_bus_finish(result)
            except GLib.Error:
                return
            self._upower.connect("g-properties-changed", changed)
            changed(self._upower)

        Gio.DBusProxy.new_for_bus(
            Gio.BusType.SYSTEM, Gio.DBusProxyFlags.NONE, None,
            "org.freedesktop.UPower", "/org/freedesktop/UPower",
            "org.freedesktop.UPower", None, ready)
