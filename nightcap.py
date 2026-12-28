"""Runs an instance with Nightcap, which runs Roblox's Android app as a normal program. No GTK.

Nightcap allows one game per user. Its lock is in /run/user/<uid> whatever HOME is, so each
instance gets a runtime folder of its own, with only the parts a game needs. Nightcap itself is
not changed, and what it tells Roblox about the computer is left to Nightcap.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import desktop
from desktop import Error

NAME = "Nightcap"
PROGRAM = "mocktail"  # Nightcap kept the name of the project it comes from
INSTALL = "package: nightcap-bin"
DATA, CACHE = Path(".local/share/mocktail"), Path(".cache/mocktail")
CONFIG = Path(".config/mocktail/config.yaml")
APP_DATA = DATA / "android/data/files/appData"
SETUP_MARKER = APP_DATA / "rbx-storage.db"
# Roblox's program files. Replaced together, because current.json names a folder in payloads.
ROBLOX_FILES = DATA / "payloads", DATA / "current.json"
# Copied into new instances to skip a download. The auth folder is never copied.
SEED = CONFIG, CONFIG.with_name("fflags.json"), DATA / "asset_overlay", *ROBLOX_FILES

PROBLEMS = (
    ("already running for this user", "Another Nightcap was detected",
     "Stop this instance and start it again from Intoxicated."),
    ("Could not resolve hostname", "Nightcap could not go online",
     "Check your internet connection, then start it again."),
)

# Keeps a view of the real folder just long enough to pick the wanted parts from it. --rbind,
# because the kernel refuses to show a folder without the mounts inside it.
RUNTIME = '''run=$1; stage=$2; shift 2
mkdir -p "$stage" && mount --rbind "$run" "$stage" &&
    mount -t tmpfs -o mode=0700 tmpfs "$run" || exit 1
while [ "$1" != -- ]; do
    if [ -d "$stage/$1" ]; then mkdir -p "$run/$1"
    else mkdir -p "$(dirname "$run/$1")"; : > "$run/$1"; fi
    mount --bind "$stage/$1" "$run/$1" || exit 1
    shift
done
shift; umount -l "$stage"; exec "$@"'''


def installed():
    return bool(shutil.which(PROGRAM))


def set_option(text, section, key, value):
    """Set one option in the text of Nightcap's config.yaml, or take it out if value is None.

    Line by line, because Python has no YAML reader and the comments should stay.
    """
    lines = text.splitlines()
    head = next((n for n, line in enumerate(lines)
                 if re.fullmatch(rf"{section}:\s*(#.*)?", line)), None)
    if head is None:
        return text if value is None else "\n".join([*lines, f"{section}:", f"  {key}: {value}", ""])
    end = next((n for n in range(head + 1, len(lines)) if re.match(r"[^\s#]", lines[n])), len(lines))
    body = [line for line in lines[head + 1:end] if not re.match(rf"\s+{key}:", line)]
    indent = next((re.match(r"\s*", line)[0] for line in body if re.match(r"\s+[^\s#]", line)), "  ")
    new = [] if value is None else [f"{indent}{key}: {value}"]
    return "\n".join([*lines[:head + 1], *new, *body, *lines[end:], ""])


def adapt_config(path):
    """Change what would go wrong in a copy of the user's own settings."""
    text = path.read_text()
    # The system keyring is shared, so using it could mix up logins.
    text = set_option(text, "auth", "use_libsecret", "false")
    # It would override Roblox's own limit, which Intoxicated sets.
    path.write_text(set_option(text, "graphics", "frame_rate_limit", None))


def runtime_parts(inst):
    """What the game may see of the user's runtime folder, as paths inside it."""
    run = Path(os.environ["XDG_RUNTIME_DIR"])
    parts = [run / "pulse", run / "pipewire-0"]
    if inst.meta["separate_desktop"]:
        parts.append(desktop.folder(inst) / "Xauthority")
    else:
        parts += [run / "bus", run / "discord-ipc-0",
                  run / os.environ.get("WAYLAND_DISPLAY", "wayland-0"),
                  Path(os.environ.get("XAUTHORITY") or run)]
    return [str(p.relative_to(run)) for p in parts
            if p != run and p.is_relative_to(run) and p.exists()]


def root_prefix(inst):
    """Command prefix giving a process its own runtime folder. Needs to be root, as in pasta."""
    run = os.environ.get("XDG_RUNTIME_DIR")
    if not run:
        raise Error("Nightcap needs XDG_RUNTIME_DIR to be set")
    # Slave, or the mounts would outlive the instance.
    return ["unshare", "--mount", "--propagation", "slave", "--", "sh", "-c", RUNTIME, "runtime",
            run, str(inst.dir / "runtime"), *runtime_parts(inst), "--"]


def command(inst, uri, sound_id):
    program = shutil.which(PROGRAM)
    if not program:
        raise Error(f"Nightcap is not installed ({INSTALL})")
    return [program, "--play", *([uri] if uri else [])]  # --play skips its own launcher


def environment(inst, env, sound_id):
    env = env | {"PULSE_PROP": f"application.id={sound_id}", "SDL_AUDIO_DRIVER": "pulseaudio"}
    if inst.meta["separate_desktop"]:
        # Without the session bus, or its tray icon and dialogs open on the user's own desktop.
        env.pop("DBUS_SESSION_BUS_ADDRESS", None)
        return env | {"SDL_VIDEODRIVER": "x11"}
    return env | {"SDL_VIDEODRIVER": "wayland,x11"}


def ended_well(text):
    """Return whether a log ends with Nightcap closing normally.

    It restarts itself once after downloading Roblox's menus, so an earlier exit does not count.
    """
    found = re.findall(r"^\[diagnostic\] native runtime exit_status=(\d+)|^  \[window\] Creating ",
                       text, re.M)
    return bool(found) and found[-1] == "0"


def on_home_page(text):
    """Return whether a log ends on Roblox's home page. False if that is not certain."""
    pages = re.findall(r"^\[I/Roblox\] .*\[FLog::SingleSurfaceApp\] "
                       r"(launchUGCGame|returnToLuaApp): ", text, re.M)
    return bool(pages) and pages[-1] == "returnToLuaApp"
