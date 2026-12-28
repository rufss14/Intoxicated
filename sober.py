"""Runs an instance with Sober, a Flatpak that also runs Roblox's Android app. No GTK.

An option for those who need it. When two Sobers run, one of them aborts after a few minutes, so
Intoxicated only starts one at a time. Sober's license bans reverse engineering, so everything
here comes from its files, sockets, logs and process state. It is never modified.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import roblox_data

NAME = "Sober"
APP_ID = "org.vinegarhq.Sober"
INSTALL = f"flatpak install flathub {APP_ID}"
DATA = Path(".var/app") / APP_ID
CACHE = DATA / "cache"
CONFIG = DATA / "config/sober/config.json"
APP_DATA = DATA / "data/sober/appData"
# Roblox creates this file once Sober gets past first-run setup.
SETUP_MARKER = APP_DATA / "rbx-storage.db"
ROBLOX_FILES = DATA / "data/sober/packages", DATA / "data/sober/assets"
# Copied into new instances to skip a download. Cookies are never copied.
SEED = CONFIG, *ROBLOX_FILES

PROBLEMS = (
    ("frozen instance of this app", "Another Sober was detected",
     "Stop this instance and start it again from Intoxicated."),
    ("SL_RESULT_SUCCESS", "Sober crashed",
     "This happens when another Sober runs too. Close that one, or run this instance with Nightcap."),
    ("Failed to fetch remote manifest", "Sober could not go online",
     "Check your internet connection, then start it again."),
    ("Could not resolve hostname", "Sober could not go online",
     "Check your internet connection, then start it again."),
    ("not installed", "Sober is not installed", f"Run: {INSTALL}"),
)


def installed():
    return bool(shutil.which("flatpak")) and subprocess.run(
        ["flatpak", "info", "--show-ref", APP_ID], capture_output=True).returncode == 0


def command(inst, uri, sound_id):
    # All Sober sound looks the same otherwise, so one instance could not be muted alone.
    flags = ["--unshare=ipc", f"--env=PULSE_PROP=application.id={sound_id}"]
    if inst.meta["separate_desktop"]:
        # Sober prefers Wayland, which would open it on the user's own desktop.
        flags += ["--nosocket=wayland", "--socket=x11"]
    return ["flatpak", "run", *flags, APP_ID, *(["--", uri] if uri else [])]


def environment(inst, env, sound_id):
    return env


def root_prefix(inst):
    """Command prefix giving a process empty copies of the folders all Sober instances share.

    Flatpak gives every instance of an app the same /tmp and XDG_RUNTIME_DIR, whatever HOME is.
    Mounting needs root, and the mounts end with the process.
    """
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not runtime:
        return []  # Flatpak then uses a folder in HOME, which is not shared
    script = ('while [ "$1" != -- ]; do mkdir -p -m 700 "$1" && '
              'mount -t tmpfs -o mode=0700 tmpfs "$1" || exit 1; shift; done; shift; exec "$@"')
    return ["unshare", "--mount", "--propagation", "slave", "--", "sh", "-c", script, "hide",
            f"{runtime}/.flatpak/{APP_ID}", f"{runtime}/app/{APP_ID}", "--"]


def running():
    """Return whether any Sober runs, also one that Intoxicated did not start."""
    for path in Path("/proc").glob("[0-9]*/comm"):
        try:
            # Not the file's owner: that is root for a program that protects its memory.
            if path.read_text() == "sober\n" and re.search(
                    rf"^Uid:\t{os.getuid()}\t", path.with_name("status").read_text(), re.M):
                return True
        except OSError:
            pass  # it ended
    return False


def ended_well(text):
    return "clean_exit_success" in text


def on_home_page(text):
    """Return whether a log ends on Roblox's home page. False if that is not certain."""
    pages = re.findall(r'^(?:.*\] (launchUGCGame): '
                       r'|info: app_interface\$json: \{"place_id":"(\d+)","type":"game_loaded"\})',
                       text, re.M)
    return bool(pages) and pages[-1] == ("", "0")


# --- config.json ---

class ConfigError(Exception):
    pass


# key, title, explanation, default, choices (None means on/off)
SETTINGS = (
    ("graphics_optimization_mode", "Graphics", "Performance looks worse but runs faster",
     "balanced", (("performance", "Performance"), ("balanced", "Balanced"), ("quality", "Quality"))),
    ("use_opengl", "Use OpenGL", "Try this if Vulkan does not work on your computer", False, None),
    ("enable_hidpi", "HiDPI", "Sharper picture on high-resolution screens", False, None),
    ("enable_gamemode", "GameMode", "Let the system prioritise the game", True, None),
    ("touch_mode", "Touch controls", "Show Roblox's touchscreen controls", "off",
     (("off", "Off"), ("on", "On"), ("fake-off", "Hidden (fake off)"))),
    ("close_on_leave", "Close when leaving a game", "Quit instead of returning to the home screen",
     True, None),
    ("use_console_experience", "Console interface", "Use Roblox's controller-friendly layout",
     False, None),
    ("discord_rpc_enabled", "Discord status", "Show what you are playing on Discord", False, None),
)
SETTING_KEYS = {s[0] for s in SETTINGS} | {"use_libsecret"}


def _split_config(path):
    """Return (leading comment lines, settings). Sober puts // comments above the JSON."""
    try:
        lines = path.read_text().splitlines()
    except FileNotFoundError:
        return [], {}
    except (OSError, UnicodeDecodeError) as e:
        raise ConfigError(f"Sober's settings file can't be read: {e}") from e
    n = 0
    while n < len(lines) and (not lines[n].strip() or lines[n].lstrip().startswith("//")):
        n += 1
    try:
        data = json.loads("\n".join(lines[n:]))
    except ValueError as e:
        raise ConfigError("Sober's settings file is damaged, so it was left unchanged") from e
    if not isinstance(data, dict):
        raise ConfigError("Sober's settings file is damaged, so it was left unchanged")
    return lines[:n], data


def read_config(path):
    return _split_config(path)[1]


def write_config(path, changes):
    unknown = set(changes) - SETTING_KEYS
    if unknown:
        raise ConfigError(f"unknown settings: {', '.join(sorted(unknown))}")
    header, data = _split_config(path)
    data.update(changes)
    roblox_data.write_atomic(path, "\n".join([*header, json.dumps(data, indent=4)]) + "\n")


def adapt_config(path):
    """Change what would go wrong in a copy of the user's own settings."""
    try:
        # The system keyring is shared, so using it could mix up logins.
        write_config(path, {"use_libsecret": False})
    except ConfigError:
        path.unlink()  # damaged original: let Sober write a new one
