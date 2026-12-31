#!/usr/bin/env python3
"""Maintain a future-proof red overlay for installed application icons."""

from __future__ import annotations

import fcntl
import hashlib
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import gi
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf
from PIL import Image, ImageDraw, ImageFont


HOME = Path.home()
THEME_NAME = os.environ.get("HACKER_RED_ICON_THEME", "Hacker-Red-Universal")
THEME = HOME / ".local/share/icons" / THEME_NAME
TARGET = THEME / "apps/256x256"
STATE_FILE = THEME / ".red-icon-overlay-state.json"
ORIGINAL_ICON_KEY = "X-Hacker-Red-Original-Icon"
IMAGE_SUFFIXES = {".png", ".svg", ".svgz", ".xpm", ".jpg", ".jpeg", ".webp"}
UI_OVERRIDES = {
    "categories": (
        "applications-accessories", "applications-development",
        "applications-games", "applications-graphics",
        "applications-internet", "applications-multimedia",
        "applications-office", "applications-system",
        "preferences-desktop", "preferences-system",
    ),
    "places": (
        "folder", "folder-documents", "folder-download", "folder-music",
        "folder-pictures", "folder-publicshare", "folder-templates",
        "folder-videos", "network-workgroup", "user-desktop", "user-home",
        "user-trash", "user-trash-full",
    ),
    "actions": (
        "document-open-recent", "folder-new", "folder-open",
        "system-lock-screen", "system-log-out", "system-shutdown",
    ),
    "devices": (
        "computer", "drive-harddisk", "drive-removable-media",
        "media-removable", "network-server",
    ),
    "mimetypes": (
        "application-json", "application-pdf", "application-x-archive",
        "application-x-executable", "application-x-generic",
        "application-x-shellscript", "application-x-zerosize",
        "audio-x-generic", "image-x-generic", "package-x-generic",
        "text-css", "text-html", "text-plain", "text-x-generic",
        "text-x-python", "video-x-generic",
    ),
}

# Highest precedence first, matching freedesktop desktop-file lookup.
LAUNCHER_DIRS = (
    HOME / ".local/share/applications",
    HOME / ".local/share/flatpak/exports/share/applications",
    Path("/var/lib/flatpak/exports/share/applications"),
    Path("/var/lib/snapd/desktop/applications"),
    Path("/usr/local/share/applications"),
    Path("/usr/share/applications"),
)
SOURCE_DIRS = (
    HOME / ".local/share/icons",
    HOME / ".icons",
    HOME / ".local/share/flatpak/exports/share/icons",
    Path("/var/lib/flatpak/exports/share/icons"),
    Path("/usr/local/share/icons"),
    Path("/usr/share/pixmaps"),
    Path("/usr/share/icons"),
)
EXCLUDED_THEME_ROOTS = {
    THEME.resolve(),
    Path("/usr/share/icons") / THEME_NAME,
}


def load_state() -> dict:
    try:
        data = json.loads(STATE_FILE.read_text())
        return data if data.get("version") == 3 else {"version": 3, "apps": {}}
    except (OSError, ValueError, TypeError):
        return {"version": 3, "apps": {}}


def save_state(state: dict) -> None:
    temporary = STATE_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")
    temporary.replace(STATE_FILE)


def desktop_fields(desktop_file: Path) -> dict[str, str]:
    """Read only the primary [Desktop Entry] section."""
    fields: dict[str, str] = {}
    try:
        in_entry = False
        for raw_line in desktop_file.read_text(errors="ignore").splitlines():
            line = raw_line.strip()
            if line == "[Desktop Entry]":
                in_entry = True
                continue
            if in_entry and line.startswith("["):
                break
            if in_entry and "=" in line and not line.startswith("#"):
                key, value = line.split("=", 1)
                fields.setdefault(key.strip(), value.strip())
    except OSError:
        pass
    return fields


def launcher_groups() -> dict[str, list[Path]]:
    """Collect desktop IDs and all lower-priority variants of each ID."""
    groups: dict[str, list[Path]] = {}
    for directory in LAUNCHER_DIRS:
        if directory.exists():
            for desktop_file in sorted(directory.glob("*.desktop")):
                groups.setdefault(desktop_file.name, []).append(desktop_file)
    for root in (Path("/var/lib/flatpak/app"), HOME / ".local/share/flatpak/app"):
        if not root.exists():
            continue
        pattern = "*/*/*/*/export/share/applications/*.desktop"
        for desktop_file in sorted(root.glob(pattern)):
            paths = groups.setdefault(desktop_file.name, [])
            if desktop_file not in paths:
                paths.append(desktop_file)
    return groups


def original_icon_for(paths: list[Path], primary_fields: dict[str, str]) -> str:
    remembered = primary_fields.get(ORIGINAL_ICON_KEY, "")
    if remembered:
        return remembered
    current = primary_fields.get("Icon", "")
    if current and not current.startswith("hacker-red-"):
        return current
    # Recover originals created by the previous implementation.
    for candidate in paths[1:]:
        icon = desktop_fields(candidate).get("Icon", "")
        if icon and not icon.startswith("hacker-red-"):
            return icon
    return current


def normalized_icon_key(icon: str, desktop_id: str) -> str:
    expanded = Path(os.path.expanduser(os.path.expandvars(icon)))
    if expanded.is_absolute() or "/" in icon:
        return f"hacker-red-{Path(desktop_id).stem}"
    suffix = Path(icon).suffix.lower()
    return Path(icon).stem if suffix in IMAGE_SUFFIXES else icon


def safe_icon_key(icon_key: str, desktop_id: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._+-]+", "-", icon_key).strip("-.")
    return clean or f"hacker-red-{Path(desktop_id).stem}"


def path_is_excluded(path: Path) -> bool:
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path
    return any(resolved == root or root in resolved.parents
               for root in EXCLUDED_THEME_ROOTS)


def source_score(path: Path) -> tuple[int, int, int]:
    """Prefer scalable artwork, then large application icons."""
    suffix_score = 3000 if path.suffix.lower() in {".svg", ".svgz"} else 1000
    size = 0
    for part in reversed(path.parts):
        match = re.fullmatch(r"(\d+)[xX](\d+)", part)
        if match:
            size = min(int(match.group(1)), int(match.group(2)), 512)
            break
    app_score = 200 if any(part.lower() in {"apps", "applications"}
                           for part in path.parts) else 0
    return suffix_score, size, app_score


def source_index(needed_names: set[str]) -> tuple[dict[str, Path], dict[str, Path]]:
    """Index only names requested by current launchers.

    Walking directory entries is cheap; resolving and retaining every icon in
    every installed theme is not. This keeps periodic reconciliation fast.
    """
    best: dict[str, tuple[tuple[int, int, int], Path]] = {}
    best_folded: dict[str, tuple[tuple[int, int, int], Path]] = {}
    needed_folded = {name.casefold() for name in needed_names}
    excluded = {str(root) for root in EXCLUDED_THEME_ROOTS}
    for directory in SOURCE_DIRS if needed_names else ():
        if not directory.exists() or path_is_excluded(directory):
            continue
        # Plain strings here: this visits every icon of every installed theme.
        for dirpath, dirnames, filenames in os.walk(directory):
            dirnames[:] = [name for name in dirnames
                           if f"{dirpath}/{name}" not in excluded]
            for filename in filenames:
                stem, suffix = os.path.splitext(filename)
                if (stem.casefold() not in needed_folded
                        and filename.casefold() not in needed_folded):
                    continue
                if suffix.lower() not in IMAGE_SUFFIXES:
                    continue
                path = Path(dirpath, filename)
                score = source_score(path)
                for name in (stem, filename):
                    for table, key in ((best, name), (best_folded, name.casefold())):
                        if key not in table or score > table[key][0]:
                            table[key] = (score, path)
    return ({name: path for name, (_score, path) in best.items()},
            {name: path for name, (_score, path) in best_folded.items()})


def flatpak_source(desktop_file: Path, icon: str) -> Path | None:
    parts = desktop_file.parts
    if "flatpak" not in parts or "export" not in parts:
        return None
    export_index = parts.index("export")
    icons = Path(*parts[:export_index]) / "files/share/icons"
    if not icons.exists():
        return None
    icon_name = Path(icon).stem
    matches = [path for path in icons.glob(f"**/{icon_name}.*")
               if path.suffix.lower() in IMAGE_SUFFIXES]
    return max(matches, key=source_score, default=None)


def resolve_source(desktop_file: Path, icon: str,
                   exact: dict[str, Path], folded: dict[str, Path]) -> Path | None:
    expanded = Path(os.path.expanduser(os.path.expandvars(icon)))
    direct_candidates = [expanded]
    if not expanded.is_absolute() and "/" in icon:
        direct_candidates.append(desktop_file.parent / expanded)
    for candidate in direct_candidates:
        if candidate.is_file() and not path_is_excluded(candidate):
            return candidate
    flatpak = flatpak_source(desktop_file, icon)
    if flatpak:
        return flatpak
    for name in (icon, Path(icon).name, Path(icon).stem):
        if name in exact:
            return exact[name]
        if name.casefold() in folded:
            return folded[name.casefold()]
    return None


def tint(source: Path, destination: Path) -> bool:
    """Map source luminance onto the shared crimson palette."""
    temporary = destination.with_suffix(".tmp.png")
    try:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(source), 256, 256, True)
        _ok, data = pixbuf.save_to_bufferv("png", [], [])
        image = Image.open(io.BytesIO(data)).convert("RGBA")
        luminance = image.convert("RGB").convert("L", (.2126, .7152, .0722, 0))
        # surface-3 (#2b0e15) → focus crimson (#ff3347)
        channels = [luminance.point([int(low + span * value / 255)
                                     for value in range(256)])
                    for low, span in ((43, 212), (14, 37), (21, 50))]
        image = Image.merge("RGBA", (*channels, image.getchannel("A")))
        image.save(temporary)
        temporary.replace(destination)
        return True
    except Exception as error:
        temporary.unlink(missing_ok=True)
        print(f"warning: could not tint {source}: {error}")
        return False


def generic_red_icon(name: str, destination: Path) -> bool:
    """Use a consistent monogram only when an app supplies no artwork."""
    words = [word for word in re.split(r"[._+-]+", name)
             if word and word.casefold() not in
             {"org", "com", "io", "github", "hacker", "red"}]
    monogram = "".join(word[0].upper() for word in words[-2:])[:2] or "A"
    temporary = destination.with_suffix(".tmp.png")
    try:
        canvas = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        draw = ImageDraw.Draw(canvas)
        draw.rounded_rectangle((14, 14, 242, 242), radius=54,
                               fill=(29, 11, 16, 245),
                               outline=(177, 18, 38, 255), width=5)
        draw.rounded_rectangle((25, 25, 231, 231), radius=44,
                               outline=(255, 51, 71, 210), width=2)
        font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
        font = ImageFont.truetype(str(font_path), 92) if font_path.exists() else ImageFont.load_default()
        box = draw.textbbox((0, 0), monogram, font=font)
        draw.text(((256 - (box[2] - box[0])) / 2,
                   (256 - (box[3] - box[1])) / 2 - 10),
                  monogram, font=font, fill=(215, 131, 136, 255))
        canvas.save(temporary)
        temporary.replace(destination)
        return True
    except Exception as error:
        temporary.unlink(missing_ok=True)
        print(f"warning: could not create fallback for {name}: {error}")
        return False


def source_signature(source: Path | None) -> dict:
    if source is None:
        return {"source": None, "source_mtime_ns": None, "source_size": None}
    try:
        stat = source.stat()
        return {"source": str(source), "source_mtime_ns": stat.st_mtime_ns,
                "source_size": stat.st_size}
    except OSError:
        return {"source": str(source), "source_mtime_ns": None,
                "source_size": None}


def digest(contents: str) -> str:
    return hashlib.sha256(contents.encode()).hexdigest()


def is_our_copy(path: Path, record: dict | None) -> bool:
    """True only for a launcher this script created and nobody edited since."""
    if not record:
        return False
    try:
        return digest(path.read_text(errors="ignore")) == record["sha256"]
    except OSError:
        return False


def drop_stale_copies(copies: dict[str, dict]) -> None:
    """Forget edited copies, and remove copies of apps that were uninstalled."""
    for name, record in list(copies.items()):
        override = LAUNCHER_DIRS[0] / name
        if not is_our_copy(override, record):
            del copies[name]
        elif not Path(record["source"]).is_file():
            override.unlink(missing_ok=True)
            del copies[name]


def override_absolute_icon(desktop_file: Path, original_icon: str,
                           icon_key: str, copies: dict[str, dict]) -> bool:
    expanded = Path(os.path.expanduser(os.path.expandvars(original_icon)))
    if not (expanded.is_absolute() or "/" in original_icon):
        return False
    override = LAUNCHER_DIRS[0] / desktop_file.name
    try:
        contents = desktop_file.read_text(errors="ignore")
        marker = f"{ORIGINAL_ICON_KEY}={original_icon}"
        if ORIGINAL_ICON_KEY in contents:
            contents = re.sub(rf"^{re.escape(ORIGINAL_ICON_KEY)}=.*$",
                              lambda _match: marker, contents,
                              count=1, flags=re.MULTILINE)
        else:
            contents = contents.replace(
                "[Desktop Entry]", f"[Desktop Entry]\n{marker}", 1)
        contents = re.sub(r"^Icon=.*$", lambda _match: f"Icon={icon_key}",
                          contents, count=1, flags=re.MULTILINE)
        override.parent.mkdir(parents=True, exist_ok=True)
        if not override.exists() or override.read_text(errors="ignore") != contents:
            override.write_text(contents)
        if desktop_file != override:
            copies[override.name] = {"source": str(desktop_file),
                                     "sha256": digest(contents)}
        return True
    except OSError as error:
        print(f"warning: could not create launcher override for {desktop_file}: {error}")
        return False


def restore_launchers() -> int:
    """Undo every launcher change; used by uninstall.sh."""
    copies = load_state().get("copies", {})
    restored = 0
    for path in sorted(LAUNCHER_DIRS[0].glob("*.desktop")):
        original = desktop_fields(path).get(ORIGINAL_ICON_KEY)
        if not original:
            continue
        if is_our_copy(path, copies.get(path.name)):
            path.unlink()
        else:
            contents = path.read_text(errors="ignore")
            contents = re.sub(rf"^{re.escape(ORIGINAL_ICON_KEY)}=.*\n", "",
                              contents, count=1, flags=re.MULTILINE)
            contents = re.sub(r"^Icon=.*$", lambda _match: f"Icon={original}",
                              contents, count=1, flags=re.MULTILINE)
            path.write_text(contents)
        restored += 1
    print(f"red icon overlay: {restored} launchers restored")
    return 0


def unchanged(previous: dict | None, expected: dict) -> bool:
    """True when the earlier output for this icon is still up to date."""
    if not previous or not previous.get("source"):
        return False
    if any(previous.get(key) != value for key, value in expected.items()):
        return False
    signature = source_signature(Path(previous["source"]))
    return (signature["source_mtime_ns"] is not None
            and all(previous.get(key) == value for key, value in signature.items())
            and Path(expected["destination"]).is_file())


def refresh_cache() -> None:
    updater = Path("/usr/bin/gtk-update-icon-cache")
    if updater.exists():
        subprocess.run([str(updater), "-f", "-t", str(THEME)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=False)


def main() -> int:
    TARGET.mkdir(parents=True, exist_ok=True)
    for context in UI_OVERRIDES:
        (THEME / context / "256x256").mkdir(parents=True, exist_ok=True)
    state = load_state()
    previous_apps = state.get("apps", {})
    previous_ui = state.get("ui", {})
    copies = dict(state.get("copies", {}))
    drop_stale_copies(copies)
    next_apps: dict[str, dict] = {}
    next_ui: dict[str, dict] = {}
    total = generated = reused = generic = failed = overrides = 0

    # First decide what really changed. Usually nothing did, and the slow walk
    # through every installed icon theme can be skipped.
    needed_names: set[str] = set()
    pending_ui: list[tuple[str, str, dict]] = []
    for context, names in UI_OVERRIDES.items():
        for name in names:
            key = f"{context}/{name}"
            expected = {"destination": str(THEME / context / "256x256" / f"{name}.png")}
            if unchanged(previous_ui.get(key), expected):
                next_ui[key] = previous_ui[key]
            else:
                pending_ui.append((key, name, expected))
                needed_names.add(name)

    pending_apps: list[tuple[str, Path, str, dict]] = []
    for desktop_id, paths in sorted(launcher_groups().items()):
        if desktop_id in copies:
            # Follow the packaged launcher, so app updates reach our copy.
            paths = [Path(copies[desktop_id]["source"])]
        primary = paths[0]
        fields = desktop_fields(primary)
        if fields.get("Type", "Application") != "Application" or not fields.get("Icon"):
            continue
        total += 1
        original_icon = original_icon_for(paths, fields)
        icon_key = safe_icon_key(normalized_icon_key(original_icon, desktop_id), desktop_id)
        overrides += int(override_absolute_icon(primary, original_icon, icon_key, copies))
        expected = {
            "desktop": str(primary),
            "original_icon": original_icon,
            "icon_key": icon_key,
            "destination": str(TARGET / f"{icon_key}.png"),
        }
        if unchanged(previous_apps.get(desktop_id), expected):
            next_apps[desktop_id] = previous_apps[desktop_id]
            reused += 1
            continue
        pending_apps.append((desktop_id, primary, original_icon, expected))
        needed_names.update({original_icon, Path(original_icon).name,
                             Path(original_icon).stem})

    exact, folded = source_index(needed_names)
    changed = False

    for key, name, expected in pending_ui:
        source = exact.get(name) or folded.get(name.casefold())
        destination = Path(expected["destination"])
        success = tint(source, destination) if source else generic_red_icon(name, destination)
        if success:
            changed = True
            next_ui[key] = {**expected, **source_signature(source)}
        else:
            failed += 1

    for desktop_id, primary, original_icon, expected in pending_apps:
        destination = Path(expected["destination"])
        source = resolve_source(primary, original_icon, exact, folded)
        if source is not None:
            success = tint(source, destination)
            generated += int(success)
            changed |= success
        elif destination.is_file():
            # Keep earlier artwork instead of redrawing the same fallback.
            success = True
            reused += 1
        else:
            success = generic_red_icon(expected["icon_key"], destination)
            generic += int(success)
            changed |= success
        if success:
            next_apps[desktop_id] = {**expected, **source_signature(source)}
        else:
            failed += 1

    live_destinations = {entry["destination"] for entry in next_apps.values()}
    for old_entry in previous_apps.values():
        old_destination = old_entry.get("destination")
        if (old_destination and old_destination not in live_destinations
                and Path(old_destination).is_file()):
            Path(old_destination).unlink()
            changed = True

    save_state({"version": 3, "theme": THEME_NAME, "apps": next_apps,
                "ui": next_ui, "copies": copies})
    # A new cache makes every open GTK app reload its icons, so only write one
    # when an icon was really added, changed or removed.
    if changed or not (THEME / "icon-theme.cache").exists():
        refresh_cache()
    print("red icon overlay: "
          f"{total} launchers, {generated} regenerated, {reused} reused, "
          f"{generic} fallbacks, {overrides} path overrides, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    lock_path = HOME / ".cache/hacker-red/red-icon-overlay.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("w") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("red icon overlay: another refresh is already running")
        else:
            raise SystemExit(
                restore_launchers() if "--restore-launchers" in sys.argv[1:] else main())
