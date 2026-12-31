#!/usr/bin/env python3
"""A compact, artwork-backed desktop player widget for Cinnamon."""

import re
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from widget_common import PowerSaver, place_in_stack


MPRIS = "org.mpris.MediaPlayer2"
MPRIS_PATH = "/org/mpris/MediaPlayer2"
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
DBUS = "org.freedesktop.DBus"
MPD_FORMAT = "[%title%|%file%]\t%artist%"
MPD_RETRY_SECONDS = 60
RESYNC_SECONDS = 10


def clock(seconds):
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    return f"{minutes}:{seconds:02d}"


def parse_clock(text):
    seconds = 0
    for part in text.split(":"):
        seconds = seconds * 60 + int(part)
    return seconds


def mpris_track(name, properties):
    """Turn one player's D-Bus properties into the fields the widget shows."""
    if properties.get("PlaybackStatus") != "Playing":
        return None
    meta = properties.get("Metadata") or {}
    artist = meta.get("xesam:artist") or ""
    if isinstance(artist, (list, tuple)):
        artist = ", ".join(str(item) for item in artist)
    title = str(meta.get("xesam:title") or "")
    if not title and meta.get("xesam:url"):
        title = Path(unquote(urlparse(str(meta["xesam:url"])).path)).name
    return {
        # "org.mpris.MediaPlayer2.chromium.instance42" is simply "chromium".
        "src": name[len(MPRIS) + 1:].split(".instance")[0].rsplit(".", 1)[-1],
        "title": title, "artist": str(artist),
        "position": (properties.get("Position") or 0) / 1e6,
        "length": (meta.get("mpris:length") or 0) / 1e6,
        "rate": properties.get("Rate") or 1.0,
    }


def mpd_track(output):
    """Parse `mpc -f MPD_FORMAT status`; None unless MPD is playing."""
    lines = output.splitlines()
    if len(lines) < 2 or not lines[1].startswith("[playing]"):
        return None
    title, _tab, artist = lines[0].partition("\t")
    times = re.search(r"(\d+(?::\d+)+)/(\d+(?::\d+)+)", lines[1])
    return {
        "src": "mpd", "title": Path(title).name if "/" in title else title,
        "artist": artist,
        "position": parse_clock(times.group(1)) if times else 0,
        "length": parse_clock(times.group(2)) if times else 0,
        "rate": 1.0,
    }


class NowPlaying:
    """Follow MPRIS players and MPD through their change notifications."""

    def __init__(self, on_change):
        self.on_change = on_change
        self.players = {}
        self.mpd = None
        self.generation = 0
        self.pending = 0
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.bus.signal_subscribe(
            DBUS, DBUS, "NameOwnerChanged", "/org/freedesktop/DBus", MPRIS,
            Gio.DBusSignalFlags.MATCH_ARG0_NAMESPACE, self.queue_refresh)
        self.bus.signal_subscribe(
            None, "org.freedesktop.DBus.Properties", "PropertiesChanged",
            MPRIS_PATH, PLAYER_IFACE, Gio.DBusSignalFlags.NONE, self.queue_refresh)
        self.bus.signal_subscribe(
            None, PLAYER_IFACE, "Seeked", MPRIS_PATH, None,
            Gio.DBusSignalFlags.NONE, self.queue_refresh)
        self.queue_refresh()
        if GLib.find_program_in_path("mpc"):
            self.watch_mpd()

    @property
    def track(self):
        return next(iter(self.players.values()), None) or self.mpd

    def queue_refresh(self, *_args):
        if not self.pending:
            self.pending = GLib.timeout_add(150, self.refresh)

    def refresh(self):
        self.pending = 0
        self.generation += 1
        self._call(DBUS, "/org/freedesktop/DBus", DBUS, "ListNames", None,
                   self._names_ready, self.generation)
        return False

    def _call(self, owner, path, iface, method, args, callback, *extra):
        def done(bus, result):
            try:
                value = bus.call_finish(result).unpack()[0]
            except GLib.Error:
                value = None
            callback(value, *extra)
        self.bus.call(owner, path, iface, method, args, None,
                      Gio.DBusCallFlags.NO_AUTO_START, 2000, None, done)

    def _names_ready(self, names, generation):
        names = [name for name in names or () if name.startswith(MPRIS + ".")]
        found, waiting = {}, set(names)

        def ready(properties, name):
            waiting.discard(name)
            track = mpris_track(name, properties or {})
            if track:
                found[name] = track
            if not waiting:
                finish()

        def finish():
            if generation == self.generation:  # Ignore out-of-date answers.
                self.players = {name: found[name] for name in names if name in found}
                self.on_change()

        for name in names:
            self._call(name, MPRIS_PATH, "org.freedesktop.DBus.Properties",
                       "GetAll", GLib.Variant("(s)", (PLAYER_IFACE,)), ready, name)
        if not names:
            finish()

    # MPD ----------------------------------------------------------------------
    def watch_mpd(self):
        """`mpc idleloop` sleeps until MPD reports a change."""
        try:
            process = Gio.Subprocess.new(
                ["mpc", "idleloop", "player"],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            return False
        self.mpd_watch = process
        stream = Gio.DataInputStream.new(process.get_stdout_pipe())

        def line_ready(source, result):
            try:
                line, _length = source.read_line_finish_utf8(result)
            except GLib.Error:
                line = None
            if line is None:  # MPD stopped or is not running.
                if self.mpd:
                    self.mpd = None
                    self.on_change()
                GLib.timeout_add_seconds(MPD_RETRY_SECONDS, self.watch_mpd)
                return
            self.refresh_mpd()
            source.read_line_async(GLib.PRIORITY_DEFAULT, None, line_ready)

        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, line_ready)
        self.refresh_mpd()
        return False

    def refresh_mpd(self):
        def done(process, result):
            try:
                _ok, output, _errors = process.communicate_utf8_finish(result)
            except GLib.Error:
                output = ""
            track = mpd_track(output or "")
            if track or self.mpd:
                self.mpd = track
                self.on_change()
        try:
            process = Gio.Subprocess.new(
                ["mpc", "-f", MPD_FORMAT, "status"],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            return
        process.communicate_utf8_async(None, None, done)

    def resync(self):
        """Correct drift for players that never announce a seek."""
        if self.players:
            self.queue_refresh()
        elif self.mpd:
            self.refresh_mpd()


class MusicWidget(Gtk.Window):
    def __init__(self):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.set_title("Music widget")
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        # Set on the GTK window so the state is still applied when it is mapped:
        # every workspace, and never on top of open apps.
        self.stick()
        self.set_keep_below(True)
        visual = self.get_screen().get_rgba_visual()
        if visual:
            self.set_visual(visual)
        self.set_app_paintable(True)
        self.set_size_request(320, 132)
        # Align beneath the matrix panel inside the full centered left stack.
        place_in_stack(self, 192)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        content.set_margin_start(8)
        content.set_margin_end(8)
        content.set_margin_top(4)
        content.set_margin_bottom(4)

        self.status = Gtk.Label(xalign=0)
        self.status.get_style_context().add_class("status")
        content.pack_start(self.status, False, False, 0)

        content.pack_start(Gtk.Box(), False, False, 8)
        self.title_label = Gtk.Label(xalign=0)
        self.title_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.title_label.set_max_width_chars(27)
        self.title_label.get_style_context().add_class("title")
        content.pack_start(self.title_label, False, False, 0)

        content.pack_start(Gtk.Box(), False, False, 3)
        self.artist = Gtk.Label(xalign=0)
        self.artist.set_ellipsize(Pango.EllipsizeMode.END)
        self.artist.set_max_width_chars(31)
        self.artist.get_style_context().add_class("artist")
        content.pack_start(self.artist, False, False, 0)

        content.pack_start(Gtk.Box(), True, True, 0)
        self.progress = Gtk.ProgressBar()
        self.progress.set_show_text(False)
        self.progress.get_style_context().add_class("track-progress")
        content.pack_start(self.progress, False, False, 0)

        content.pack_start(Gtk.Box(), False, False, 6)
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.source = Gtk.Label(xalign=0)
        self.source.get_style_context().add_class("source")
        self.time = Gtk.Label(xalign=1)
        self.time.get_style_context().add_class("time")
        footer.pack_start(self.source, True, True, 0)
        footer.pack_end(self.time, False, False, 0)
        content.pack_start(footer, False, False, 0)

        self.add(content)
        self._style()
        self.playing = None
        self.timer = 0
        self.synced_at = time.monotonic()
        self.power = PowerSaver(self, self.update_timer)
        self.playing = NowPlaying(self.refresh)
        self.refresh()

    def _style(self):
        css = b"""
          window { background-color: rgba(0, 0, 0, 0); }
          label.status { color: #d78388; font: 8pt 'JetBrainsMono Nerd Font Mono'; letter-spacing: 1px; }
          label.title { color: #eadfcf; font: 16pt 'JetBrainsMono Nerd Font Mono'; font-weight: 700; }
          label.artist { color: #d78388; font: 10pt 'JetBrainsMono Nerd Font Mono'; }
          label.source { color: #ff3347; font: 9pt 'JetBrainsMono Nerd Font Mono'; font-weight: 700; }
          label.time { color: #d78388; font: 9pt 'JetBrainsMono Nerd Font Mono'; }
          progressbar.track-progress trough { min-height: 3px; border-radius: 2px; background-color: rgba(100, 16, 29, 0.52); border: none; }
          progressbar.track-progress progress { min-height: 3px; border-radius: 2px; background-image: linear-gradient(90deg, #64101d, #ff3347); }
        """
        provider = Gtk.CssProvider()
        provider.load_from_data(css)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1000)

    def refresh(self):
        track = self.playing.track if self.playing else None
        self.synced_at = time.monotonic()
        if track:
            self.status.set_text("PLAYBACK  /  PLAYING")
            self.title_label.set_text(track["title"].strip() or "no track info")
            self.artist.set_text(track["artist"].strip() or "unknown artist")
            self.source.set_text("● " + track["src"].upper())
        else:
            self.status.set_text("PLAYBACK  /  STANDBY")
            self.title_label.set_text("nothing playing")
            self.artist.set_text("open a music app to begin")
            self.source.set_text("● PLAYER")
        self.show_position()
        self.update_timer()

    def update_timer(self):
        """Tick once a second only while a visible track is playing."""
        wanted = (self.playing is not None and self.playing.track is not None
                  and not self.power.hidden)
        if wanted and not self.timer:
            self.show_position()
            self.timer = GLib.timeout_add_seconds(1, self.tick)
        elif not wanted and self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def tick(self):
        self.show_position()
        if time.monotonic() - self.synced_at >= RESYNC_SECONDS:
            self.playing.resync()
        return True

    def show_position(self):
        track = self.playing.track if self.playing else None
        if not track:
            self.time.set_text("0:00 / 0:00")
            self.progress.set_fraction(0)
            return
        position = track["position"] + (
            time.monotonic() - self.synced_at) * track["rate"]
        if track["length"] > 0:
            position = min(position, track["length"])
            self.progress.set_fraction(max(0, position / track["length"]))
        else:
            self.progress.set_fraction(0)
        self.time.set_text(f"{clock(position)} / {clock(track['length'])}")


if __name__ == "__main__":
    window = MusicWidget()
    window.show_all()
    Gtk.main()
