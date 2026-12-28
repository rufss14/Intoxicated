"""Runs the official Roblox app in Waydroid, on an instance's separate desktop.

Waydroid is a whole Android system in a container, and a computer can only run one. Each instance
has an Android folder of its own, so it keeps its own login. Android draws into a small sway,
which is one X11 window on the desktop. Revolution Macro only knows Sober, so that window carries
Sober's name while the game is open. Nothing inside Android is changed or disguised.
No GTK.
"""
import calendar
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

import desktop
from desktop import Error

ROBLOX = "com.roblox.client"
SYSTEM = Path("/var/lib/waydroid")
FEATURES = "overlay/system/etc/permissions/no-touchscreen.xml"
TITLE_BAR = 21  # openbox's, so that the game is as big as Sober's would be
# Bee Swarm shows "Tap" instead of a key if Android reports a touchscreen.
NO_TOUCHSCREEN = """<?xml version="1.0" encoding="utf-8"?>
<!-- This computer has no touchscreen, so Android should not report one. -->
<permissions>
    <unavailable-feature name="android.hardware.touchscreen" />
    <unavailable-feature name="android.hardware.touchscreen.multitouch" />
    <unavailable-feature name="android.hardware.touchscreen.multitouch.distinct" />
    <unavailable-feature name="android.hardware.touchscreen.multitouch.jazzhand" />
</permissions>
"""
# Runs as root, inside Android. Roblox comes in parts, which "waydroid app install" cannot install.
INSTALL = """set -e
cd /data/waydroid_tmp
session=$(pm install-create -r | sed 's/.*\\[\\(.*\\)\\].*/\\1/')
for part in *.apk; do pm install-write "$session" "$part" "/data/waydroid_tmp/$part"; done
pm install-commit "$session" && echo roblox-installed
"""
# Runs in Waydroid's own Python code, because its commands cannot change Android's settings.
NO_ASSISTANT = """
import sys, types
sys.path.insert(0, sys.argv[1])
import tools.config
from tools import helpers
from tools.interfaces import IPlatform
args = types.SimpleNamespace(work=tools.config.defaults["work"], log=None)
args.config = args.work + "/waydroid.cfg"
helpers.drivers.loadBinderNodes(args)
IPlatform.get_service(args).settingsPutString(0, "assistant", "")
"""
# Runs as root. It is passed as text, so no file that another program could change is run.
SETUP = """set -eu
command -v waydroid >/dev/null || pacman -S --needed --noconfirm waydroid
[ -e "$3" ] || waydroid init -s GAPPS
printf %s "$1" | install -Dm644 /dev/stdin "$2"
sed -i 's/^mount_overlays *=.*/mount_overlays = True/' "$3"
"""
# Runs as root, because Android keeps Roblox's log private. It only prints the lines that name the
# server, from logs written to since the time in $2. The dots end it once nobody listens any more.
JOINS = """seen=
while echo .; do
    if cd "$1" 2>/dev/null; then
        log=$(ls -t -- *_last.log 2>/dev/null | head -n 1)
        if [ -f "$log" ] && [ ! -L "$log" ] && [ "$(stat -c %Y "$log")" -ge "$2" ]; then
            line=$(grep -aF "[FLog::Output] ! Joining game '" "$log" | tail -n 1)
            if [ -n "$line" ] && [ "$line" != "$seen" ]; then
                seen=$line
                printf '%s\\n' "$line"
            fi
        fi
    fi
    sleep 1
done
"""
JOIN = re.compile(r"[\w:.,-]+ \[FLog::Output\] ! Joining game '[0-9a-f-]{36}' place \d+ at [\d.]+")


def folder(inst):
    """What Waydroid uses as XDG_DATA_HOME. Android owns files in it."""
    return inst.dir / "android"


def default_folder():
    """The Android that Waydroid uses without Intoxicated."""
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "waydroid"


def has_android(inst):
    return (folder(inst) / "waydroid/data").is_dir()


def missing():
    """Return what setup() cannot do itself, or ""."""
    if not shutil.which("waydroid") and not shutil.which("pacman"):
        return "install Waydroid first"
    return ""


def needs_setup():
    """Return whether setup() has to run. Waydroid can turn its overlays off by itself."""
    if not shutil.which("waydroid"):
        return True
    try:
        config = (SYSTEM / "waydroid.cfg").read_text()
        return ("mount_overlays = True" not in config
                or (SYSTEM / FEATURES).read_text() != NO_TOUCHSCREEN)
    except OSError:
        return True


def as_root(*cmd):
    """Run a command as root, after the system has asked for the password."""
    if not shutil.which("pkexec"):
        raise Error("pkexec is not installed (package: polkit)")
    done = subprocess.run(["pkexec", *map(str, cmd)], capture_output=True, text=True)
    if done.returncode in (126, 127):
        raise Error("The password window was closed, so nothing was changed")
    if done.returncode:
        raise Error(f"it did not work: {done.stderr.strip() or 'no error message'}")
    return done.stdout


def setup():
    """Install Waydroid, download Android and prepare it, as far as each is still needed."""
    if missing():
        raise Error(f"Waydroid cannot be set up yet: {missing()}")
    as_root("/bin/sh", "-c", SETUP, "setup", NO_TOUCHSCREEN, SYSTEM / FEATURES,
            SYSTEM / "waydroid.cfg")


def adopt(inst):
    """Move the Android that Waydroid used so far, with its login, into the instance."""
    source, target = default_folder(), folder(inst)
    if session_running():
        raise Error("Waydroid is running; stop it first")
    if has_android(inst):
        raise Error(f"{inst.name} already has an Android")
    if source.is_symlink() or not (source / "data").is_dir():
        raise Error("there is no Android to move")
    target.mkdir(mode=0o700, exist_ok=True)
    try:
        os.rename(source, target / "waydroid")
    except OSError as e:
        raise Error(f"Android could not be moved: {e.strerror}") from None


def delete(inst):
    """Delete the instance's Android. The user cannot do that alone: Android owns the files."""
    path = folder(inst)
    if path.is_symlink():
        raise Error(f"{path} is a link, so it was left alone")
    if not path.exists():
        return
    try:
        path.rmdir()
    except OSError:
        as_root("/bin/rm", "-rf", "--one-file-system", "--", path.resolve())


def session_running():
    done = subprocess.run(["waydroid", "status"], capture_output=True, text=True, timeout=15)
    return "Session:\tRUNNING" in done.stdout


def wait_free(seconds=30):
    """Wait until the last Android is gone completely.

    Waydroid turns its overlays off for good if it starts while the old ones are in use.
    """
    deadline = time.monotonic() + seconds
    while f"{SYSTEM}/rootfs" in Path("/proc/mounts").read_text():
        if time.monotonic() > deadline:
            raise Error("the last Android is still closing. Try again in a moment")
        time.sleep(0.25)
    while holders := overlay_holders():
        if time.monotonic() > deadline:
            raise Error(f"{', '.join(holders)} still uses files of the last Android. Close it first")
        time.sleep(0.5)


def overlay_holders():
    """Names of programs whose sandbox still has the last Android's files."""
    found = set()
    for path in Path("/proc").glob("[0-9]*/mountinfo"):
        try:
            if f"{SYSTEM}/overlay_rw" in path.read_text():
                found.add(path.with_name("comm").read_text().strip())
        except OSError:
            pass  # it ended, or belongs to somebody else
    return sorted(found)


# --- the small sway that Android draws into ---

def sway_socket(inst):
    return desktop.folder(inst) / "android-sway.sock"


def sway(inst, *command):
    """Send a command to the instance's small sway. Returns its answer, or "" without one."""
    try:
        return subprocess.run(["swaymsg", "-s", str(sway_socket(inst)), *command], timeout=5,
                              capture_output=True, text=True).stdout
    except subprocess.TimeoutExpired:
        return ""


def windows(inst):
    """App ids of the windows that Android shows now."""
    if not desktop.accepts(sway_socket(inst)):
        return []
    try:
        todo, found = [json.loads(sway(inst, "-t", "get_tree"))], []
    except ValueError:
        return []
    while todo:
        node = todo.pop()
        if node.get("app_id"):
            found.append(node["app_id"])
        todo += node.get("nodes", []) + node.get("floating_nodes", [])
    return found


def game_open(inst):
    # The full Android view counts too: the game may be open in there, and nothing tells.
    return any(app.lower().startswith("waydroid") for app in windows(inst))


def sway_config(width, height, ready):
    # All of this has to be right from the start. Changing the input devices or reloading while
    # Android runs left some keys dead. A virtual touchscreen would make the game show "Tap".
    # Super would open Google Assistant.
    keys = "".join(f"bindcode {code} nop\n" for code in (133, 134, 205, 206, 207, 225))
    return f"""xwayland disable
output * resolution {width}x{height}
default_border none
default_floating_border none
for_window [app_id="(?i)^waydroid"] fullscreen enable
seat seat0 attach "0:0:x11-pointer"
seat seat0 attach "0:0:x11-keyboard"
seat seat0 fallback false
{keys}exec sh -c 'echo "$WAYLAND_DISPLAY" > "$0"' {shlex.quote(str(ready))}
"""


def xdotool(inst, *args):
    done = subprocess.run(["xdotool", *args], env=desktop.environment(inst, os.environ),
                          capture_output=True, text=True, timeout=10)
    return done.stdout.splitlines()


def find_window(inst):
    """Return the small sway's X11 window, or None."""
    # Its name is one that xdotool can show but not search for.
    every = "search", "--onlyvisible", "--name", ".*"
    names = zip(xdotool(inst, *every), xdotool(inst, *every, "getwindowname", "%@"))
    return next((window for window, name in names if name.startswith("wlroots")), None)


def start_sway(inst):
    """Start a new small sway, and return the name of its Wayland socket."""
    here = desktop.folder(inst)
    end_sway(inst)
    ready, config = here / "android-wayland", here / "android-sway.conf"
    ready.unlink(missing_ok=True)
    width, height = desktop.main_size(inst)
    config.write_text(sway_config(width, height - TITLE_BAR, ready))
    # The variables go in the command, because the desktop removes SWAYSOCK from the environment.
    process = desktop.execute(inst, ["env", "WLR_BACKENDS=x11", f"SWAYSOCK={sway_socket(inst)}",
                                     "sway", "--unsupported-gpu", "-c", str(config)], os.environ)
    deadline, found = time.monotonic() + 10, None
    while not (found and ready.exists() and ready.read_text().strip()):
        if process.poll() is not None or time.monotonic() > deadline:
            raise Error(f"Android's window did not open. See {here / 'programs.log'}")
        time.sleep(0.1)
        found = find_window(inst)
    (here / "android-window").write_text(found)
    return ready.read_text().strip()


def end_sway(inst):
    if desktop.accepts(sway_socket(inst)):
        sway(inst, "exit")
        deadline = time.monotonic() + 5
        while desktop.accepts(sway_socket(inst)) and time.monotonic() < deadline:
            time.sleep(0.05)


def window(inst):
    return (desktop.folder(inst) / "android-window").read_text()


def show_window(inst):
    xdotool(inst, "windowmap", "--sync", window(inst))
    # openbox shrinks a window that comes back to fit its borders, and the macro is picky about
    # size. Its borders go past the edges instead, as when the window is new.
    width, height = desktop.main_size(inst)
    xdotool(inst, "windowsize", "--sync", window(inst), str(width), str(height - TITLE_BAR))
    xdotool(inst, "windowmove", window(inst), "-1", "-1")


def hide_window(inst):
    """Take Android's window off the desktop, as Sober's would be when it closes.

    The macro would otherwise take the empty window for the game, and never send its link.
    """
    xdotool(inst, "windowunmap", window(inst))


# --- Android ---

def environment(inst, wayland):
    env = desktop.host_environment()
    return env | {"WAYLAND_DISPLAY": wayland, "XDG_SESSION_TYPE": "wayland",
                  "XDG_DATA_HOME": str(folder(inst)),
                  "GRID_UNIT_PX": "8"}  # makes the game's text and buttons as big as in Sober


def start(inst, started):
    """Start Android on the instance's desktop, and wait until it can be used.

    Calls started(process) as soon as there is a process to remember.
    """
    if missing():
        raise Error(f"Waydroid is not ready: {missing()}")
    if needs_setup():
        raise Error("Waydroid has to be set up first. Use Set Up Waydroid in the app, or run: "
                    "intoxicated waydroid setup")
    if session_running():
        raise Error("Waydroid is already running outside Intoxicated. Stop it first with: "
                    "waydroid session stop")
    wait_free()
    if folder(inst).is_symlink():
        raise Error(f"{folder(inst)} is a link")
    folder(inst).mkdir(mode=0o700, exist_ok=True)
    desktop.start(inst)
    env = environment(inst, start_sway(inst))
    with open(inst.log, "w") as log:
        process = subprocess.Popen(["waydroid", "session", "start"], env=env, stdout=log, stderr=log,
                                   stdin=subprocess.DEVNULL, start_new_session=True)
    started(process)
    deadline = time.monotonic() + 180  # the first start of a new Android is slow
    while "is ready" not in inst.log.read_text(errors="replace"):
        if process.poll() is not None or time.monotonic() > deadline:
            raise Error(f"Android did not start. See {inst.log}")
        time.sleep(0.25)
    if needs_setup():  # it can turn its overlays off while starting
        raise Error("Waydroid turned its settings file off. Set it up again, then start it")


def command(inst, *args):
    """Run a waydroid command for the running Android."""
    wayland = (desktop.folder(inst) / "android-wayland").read_text().strip()
    try:
        return subprocess.run(["waydroid", *args], env=environment(inst, wayland), timeout=30,
                              capture_output=True, text=True).stdout
    except subprocess.TimeoutExpired:
        raise Error("Android did not answer") from None


def roblox_installed(inst):
    return f"packageName: {ROBLOX}" in command(inst, "app", "list")


def package_state(folder):
    """What identifies the Roblox package in a folder, or "" if there is none."""
    return " ".join(f"{p.name}:{p.stat().st_size}" for p in sorted(folder.glob("*.apk")))


def install_roblox(inst, package):
    """Install Roblox's own package, which Sober has downloaded. Returns whether that worked.

    An Android that got Roblox from the Play Store is left alone, as that also updates it.
    """
    note, state = folder(inst) / "roblox-package", package_state(package)
    installed = roblox_installed(inst)
    if not state or installed and not (note.exists() and note.read_text() != state):
        return installed
    temporary = folder(inst) / "waydroid/data/waydroid_tmp"
    try:
        temporary.mkdir(exist_ok=True)
        for part in package.glob("*.apk"):
            shutil.copyfile(part, temporary / part.name)
        # Waydroid does not pass on the exit code.
        if "roblox-installed" not in as_root(shutil.which("waydroid"), "shell", "--",
                                             "/system/bin/sh", "-c", INSTALL):
            raise Error("Android refused the package")
    except (Error, OSError) as e:
        print(f"Roblox was not installed: {e}", file=sys.stderr)
        return installed
    finally:
        for part in temporary.glob("*.apk"):
            part.unlink()
    note.write_text(state)
    return True


def turn_off_assistant(inst):
    """Stop the Super key from opening Google Assistant. Not worth failing a start for."""
    library = Path(shutil.which("waydroid")).resolve().parent
    done = subprocess.run([sys.executable, "-B", "-c", NO_ASSISTANT, str(library)],
                          capture_output=True, text=True, timeout=20)
    if done.returncode:
        with open(inst.log, "a") as log:
            log.write(f"Google Assistant was not turned off: {done.stderr[-300:]}\n")


def joins(inst, since):
    """Yield Roblox's log line for each server it joins. Asks for the password, and ends with us."""
    logs = folder(inst) / f"waydroid/data/data/{ROBLOX}/files/appData/logs"
    with subprocess.Popen(["pkexec", "/bin/sh", "-c", JOINS, "sh", str(logs), str(int(since))],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                          errors="replace") as helper:
        for line in helper.stdout:
            if JOIN.fullmatch(line.strip()):
                yield line.strip()
    if helper.returncode:
        raise Error("without the password, the macro cannot tell which server the game is on")


def share_server(inst, line=""):
    """Put a join line where Sober would log it, or start an empty log while a game is opening.

    The macro learns its server from Sober's log and tells the other macros on its relay. Without
    that, RBC Gather takes this one to be on the wrong server, and opens the game again for ever.
    """
    base = inst.home / f".var/app/org.vinegarhq.Sober/data/sober"
    ours, sobers = base / "appData/logs", base / "sober_logs"
    for path in (ours, sobers):
        path.mkdir(parents=True, exist_ok=True)

    def console_log(seconds):
        return sobers / time.strftime("%Y-%m-%d_%H-%M-%S.log", time.localtime(seconds))

    for old in ours.glob("*_Player_00000_last.log"):  # only ever written here
        written = calendar.timegm(time.strptime(old.name.split("_")[1], "%Y%m%dT%H%M%SZ"))
        console_log(written).unlink(missing_ok=True)
        old.unlink()
    now = time.time()
    name = time.strftime("2.750.0.2046_%Y%m%dT%H%M%SZ_Player_00000_last.log", time.gmtime(now))
    (ours / name).write_text(line and f"{line}\n")
    console_log(now).write_text(line and f"info: Roblox: {line}\n")
    link = sobers / "latest.tmp"
    link.unlink(missing_ok=True)
    link.symlink_to(console_log(now))
    link.replace(sobers / "latest.log")


def show_mouse(inst, seconds=20):
    """Move the pointer to and fro by one pixel while a game is joining. Does not wait for it.

    Until a mouse or key was used, Roblox for Android takes the last input for a touch. Bee Swarm
    Simulator then turns on a thumbstick that does not exist without a touchscreen, its script
    fails, and it says "Loading..." for good. Only for joining: this must not become an anti-AFK.
    """
    width, height = desktop.main_size(inst)
    nudge = ["mousemove_relative", "1", "0", "sleep", "0.1",
             "mousemove_relative", "--", "-1", "0", "sleep", "0.1"]
    desktop.execute(inst, ["xdotool", "mousemove", str(width // 2), str(height // 2),
                           *nudge * (seconds * 5)], os.environ)


def open_game(inst, link=None):
    """Open Roblox, or a cleaned link in it. Offers it in the Play Store if it is not installed."""
    show_window(inst)  # first, so that Roblox can draw
    if not roblox_installed(inst):
        show(inst)
        command(inst, "app", "intent", "android.intent.action.VIEW",
                f"market://details?id={ROBLOX}")
        return
    show_mouse(inst)
    if link:
        command(inst, "app", "intent", "android.intent.action.VIEW", link)
    else:
        command(inst, "app", "launch", ROBLOX)
    wait_for_window(inst, "Roblox")
    (folder(inst) / "played").touch()


def played(inst):
    """Return whether Roblox was open in this Android before, so that a login is likely."""
    return (folder(inst) / "played").exists()


def show(inst):
    """Show all of Android, for the Play Store and its settings."""
    show_window(inst)
    command(inst, "show-full-ui")
    wait_for_window(inst, "Android")


def wait_for_window(inst, what):
    deadline = time.monotonic() + 30
    while not game_open(inst):
        if time.monotonic() > deadline:
            raise Error(f"{what} did not open")
        time.sleep(0.25)
    xdotool(inst, "set_window", "--classname", "sober", "--class", "org.vinegarhq.Sober",
            "--name", "Sober", window(inst))
    xdotool(inst, "windowactivate", window(inst))


def close_game(inst):
    """Close Roblox but keep Android running, which makes changing servers quick."""
    hide_window(inst)
    sway(inst, '[app_id="(?i)^waydroid"] kill')
    deadline = time.monotonic() + 10
    while game_open(inst):
        if time.monotonic() > deadline:
            raise Error("Roblox did not close")
        time.sleep(0.1)


def stop(inst):
    """Stop Android. Only call this while the instance's own session runs."""
    try:
        subprocess.run(["waydroid", "session", "stop"], capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise Error("Android did not stop") from None
    if desktop.running(inst):
        end_sway(inst)
