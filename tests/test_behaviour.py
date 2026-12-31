#!/usr/bin/env python3
"""Regression tests for the icon generator, music parsing and shell theme."""

import importlib.util
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "widgets/scripts"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ShellTheme(unittest.TestCase):
    def test_one_shadow_per_rule(self):
        """Cinnamon's St toolkit has no multi-shadow support."""
        css = (ROOT / "themes/cinnamon-Hacker-Red/cinnamon/cinnamon.css").read_text()
        for value in re.findall(r"(?:box|text)-shadow:([^;}]*)", css):
            self.assertNotIn(",", re.sub(r"\([^)]*\)", "", value))

    def test_corner_radii_have_units(self):
        for path in ROOT.glob("themes/*/gtk-[34].0/*.css"):
            for value in re.findall(r"radius:([^;}]*)", path.read_text()):
                self.assertIsNone(re.search(r"(?<![\w.#-])[1-9]\d*(?![\w.%])", value),
                                  f"{path}: {value}")


    def test_no_sass_placeholders(self):
        for path in ROOT.glob("themes/*/**/*.css"):
            self.assertNotIn("$", path.read_text(), path)


class Icons(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        home = Path(self.temp.name)
        icons = self.icons = load("redify", ROOT / "icons/redify-app-icons.py")
        self.system = home / "system"
        self.local = home / "local"
        art = home / "art"
        for path in (self.system, self.local, art):
            path.mkdir()
        self.art = art / "demo.png"
        icons.Image.new("RGBA", (64, 64), (200, 200, 200, 255)).save(self.art)
        icons.THEME = home / "theme"
        icons.TARGET = icons.THEME / "apps/256x256"
        icons.STATE_FILE = icons.THEME / "state.json"
        icons.LAUNCHER_DIRS = (self.local, self.system)
        icons.SOURCE_DIRS = (art,)
        icons.EXCLUDED_THEME_ROOTS = {icons.THEME}
        icons.UI_OVERRIDES = {"places": ("demo",)}
        icons.HOME = home
        self.refreshes = 0

        def refresh():
            self.refreshes += 1
            (icons.THEME / "icon-theme.cache").touch()
        icons.refresh_cache = refresh
        self.package = self.system / "demo.desktop"
        self.write("demo --old")

    def write(self, command):
        self.package.write_text(
            f"[Desktop Entry]\nType=Application\nExec={command}\nIcon={self.art}\n")

    def test_second_run_does_no_work(self):
        self.assertEqual(self.icons.main(), 0)
        self.assertEqual(self.refreshes, 1)
        requested = []
        original = self.icons.source_index
        self.icons.source_index = lambda names: requested.append(names) or original(names)
        self.assertEqual(self.icons.main(), 0)
        self.assertEqual(self.refreshes, 1)
        self.assertEqual(requested, [set()])

    def test_changed_artwork_is_redrawn(self):
        self.icons.main()
        self.icons.Image.new("RGBA", (32, 32), (9, 9, 9, 255)).save(self.art)
        self.icons.main()
        self.assertEqual(self.refreshes, 2)

    def test_copy_follows_update_and_uninstall(self):
        self.icons.main()
        copy = self.local / "demo.desktop"
        self.assertIn("Icon=hacker-red-demo", copy.read_text())
        self.write("demo --new")
        self.icons.main()
        self.assertIn("Exec=demo --new", copy.read_text())
        self.package.unlink()
        self.icons.main()
        self.assertFalse(copy.exists())

    def test_user_edits_survive(self):
        self.icons.main()
        copy = self.local / "demo.desktop"
        copy.write_text(copy.read_text().replace("--old", "--mine"))
        self.write("demo --new")
        self.icons.main()
        self.assertIn("--mine", copy.read_text())
        self.icons.restore_launchers()
        self.assertIn(f"Icon={self.art}", copy.read_text())
        self.assertIn("--mine", copy.read_text())

    def test_restore_removes_our_copy(self):
        self.icons.main()
        self.icons.restore_launchers()
        self.assertFalse((self.local / "demo.desktop").exists())
        self.assertTrue(self.package.exists())


class Music(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(SCRIPTS))
        cls.music = load("music", SCRIPTS / "music-widget.py")

    def test_mpd(self):
        track = self.music.mpd_track(
            "Song\tBand\n[playing] #2/9   1:05/3:20 (32%)\nvolume: 50%\n")
        self.assertEqual((track["title"], track["artist"]), ("Song", "Band"))
        self.assertEqual((track["position"], track["length"]), (65, 200))
        self.assertIsNone(self.music.mpd_track("Song\tBand\n[paused] #2/9 1:05/3:20 (32%)\n"))
        self.assertIsNone(self.music.mpd_track("volume: 50%   repeat: off\n"))

    def test_mpris(self):
        name = "org.mpris.MediaPlayer2.chromium.instance42"
        track = self.music.mpris_track(name, {
            "PlaybackStatus": "Playing", "Position": 5_000_000,
            "Metadata": {"xesam:title": "T", "xesam:artist": ["A", "B"],
                         "mpris:length": 10_000_000}})
        self.assertEqual(track["src"], "chromium")
        self.assertEqual(track["artist"], "A, B")
        self.assertEqual((track["position"], track["length"]), (5, 10))
        self.assertIsNone(self.music.mpris_track(name, {"PlaybackStatus": "Paused"}))
        self.assertIsNone(self.music.mpris_track(name, {}))


if __name__ == "__main__":
    unittest.main()
