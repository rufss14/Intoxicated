"""Reads and edits Sober's files for Intoxicated: config, account names, usage, logs, avatars."""
import json
import os
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path


APP_DATA = Path("data/sober/appData")  # Roblox's own folder. Nightcap has the same one elsewhere


def write_atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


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
    write_atomic(path, "\n".join([*header, json.dumps(data, indent=4)]) + "\n")


# --- frame rate ---

# The choices in Roblox's own "Maximum Frame Rate" menu. -1 is its default, 60.
FPS_CHOICES = (-1, 120, 144, 240)
FPS_FILE = "GlobalBasicSettings_13.xml"
_FPS = re.compile(r'(<int name="FramerateCap">)(-?\d+)(</int>)')


def read_fps(app_data):
    """Roblox's frame-rate cap, or None if it has not saved its settings yet."""
    try:
        found = _FPS.findall((app_data / FPS_FILE).read_text())
    except (OSError, UnicodeDecodeError):
        return None
    return int(found[0][1]) if len(found) == 1 else None


def write_fps(app_data, fps):
    """Set the cap. Returns False if Roblox has not saved its settings yet."""
    if read_fps(app_data) is None:
        return False
    path = app_data / FPS_FILE
    write_atomic(path, _FPS.sub(rf"\g<1>{int(fps)}\g<3>", path.read_text()))
    return True


_QUALITY = re.compile(r'(<(?:token|int) name="(?:Saved|Graphics)QualityLevel">)(-?\d+)(</)')


def read_quality(app_data):
    """Roblox's own graphics quality, 1 to 21 or 0 for automatic. None if not saved yet."""
    try:
        found = re.search(r'name="SavedQualityLevel">(-?\d+)<', (app_data / FPS_FILE).read_text())
    except (OSError, UnicodeDecodeError):
        return None
    return int(found[1]) if found else None


def write_quality(app_data, level):
    if read_quality(app_data) is not None:
        path = app_data / FPS_FILE
        write_atomic(path, _QUALITY.sub(rf"\g<1>{int(level)}\g<3>", path.read_text()))


# --- account ---

def account(app_data):
    """Names of the logged-in account, or None. Only three fields are used; never cookies."""
    try:
        data = json.loads((app_data / "LocalStorage/appStorage.json").read_text())
        user_id = str(data.get("UserId") or "")
        username = str(data.get("Username") or "")
        display = str(data.get("DisplayName") or "") or username
    except (OSError, ValueError, AttributeError):
        return None
    if not username or not user_id.isdigit() or int(user_id) <= 0:
        return None
    return {"id": user_id, "username": username, "display": display}


# --- usage ---

def usage(pid):
    """(CPU seconds used, memory bytes) for an instance's systemd scope, or None."""
    try:
        group = Path(f"/proc/{pid}/cgroup").read_text().strip().rpartition("::")[2]
        if not group.rpartition("/")[2].startswith("intoxicated-"):
            return None  # started without systemd: the cgroup would include other programs
        base = Path("/sys/fs/cgroup" + group)
        cpu = int((base / "cpu.stat").read_text().split()[1]) / 1e6
        return cpu, int((base / "memory.current").read_text())
    except (OSError, ValueError, IndexError):
        return None


# --- logs ---

SECRETS = (
    (re.compile(r"_\|WARNING:.*?\|_[\w.\-]*"), "<hidden>"),
    (re.compile(r"\b(?:roblox-player:|roblox://)\S+"), "<Roblox link hidden>"),
    (re.compile(r"\beyJ[\w\-]+(?:\.[\w\-]+)*"), "<hidden>"),
    (re.compile(r"""((?:ticket|token|cookie|authorization|roblosecurity|gameinfo|accesscode|linkcode|"""
                r"""password|secret)[\w\-]*["']?\s*[=:]\s*)(?:bearer\s+)?["']?[^\s"'&,;}]+""", re.I),
     r"\1<hidden>"),
    (re.compile(r"(?<![\w/.])[A-Za-z0-9+_\-]{40,}={0,2}"), "<hidden>"),
)

PROBLEMS = (
    ("frozen instance of this app", "Another Sober was detected",
     "Stop this instance and start it again from Intoxicated."),
    ("Failed to fetch remote manifest", "Sober could not go online",
     "Check your internet connection, then start it again."),
    ("Could not resolve hostname", "Sober could not go online",
     "Check your internet connection, then start it again."),
    ("No space left on device", "Your disk is full", "Free some space, then start it again."),
    ("not installed", "Sober is not installed", "Run: flatpak install flathub org.vinegarhq.Sober"),
)


def redact(text):
    for pattern, replacement in SECRETS:
        text = pattern.sub(replacement, text)
    return text


def tail(path, size=512 * 1024):
    """The end of a log file. Not redacted."""
    try:
        with open(path, "rb") as f:
            start = max(0, f.seek(0, os.SEEK_END) - size)
            f.seek(start)
            data = f.read().decode(errors="replace")
    except OSError:
        return ""
    return data.partition("\n")[2] if start else data


def problems(text):
    """Known problems in a log, as unique (title, advice) pairs."""
    # Roblox's own chatter is prefixed and may quote anything, so skip it.
    own = "\n".join(line for line in text.splitlines() if " Roblox: " not in line)
    return list(dict.fromkeys((title, advice) for needle, title, advice in PROBLEMS if needle in own))


def on_home_page(text):
    """Return whether a log ends on Roblox's home page. False if that is not certain."""
    if re.search(r"^\[I/Roblox\] ", text, re.M):  # Nightcap has only Roblox's own lines
        pages = re.findall(r"^\[I/Roblox\] .*\[FLog::SingleSurfaceApp\] "
                           r"(launchUGCGame|returnToLuaApp): ", text, re.M)
        return bool(pages) and pages[-1] == "returnToLuaApp"
    pages = re.findall(r'^(?:.*\] (launchUGCGame): '
                       r'|info: app_interface\$json: \{"place_id":"(\d+)","type":"game_loaded"\})',
                       text, re.M)
    return bool(pages) and pages[-1] == ("", "0")


# --- links ---

def clean_link(link):
    """Turn a Roblox link into one that carries no login.

    Links from the website contain a ticket for the browser's account. Only the place
    and server details are kept, so the instance joins as its own account.
    """
    bad = ValueError("That is not a Roblox game link Intoxicated understands")
    if len(link) > 8192 or re.search(r"[\s\x00-\x1f]", link):
        raise bad
    if link.startswith("roblox://"):
        if re.search(r"ticket|gameinfo", link, re.I):
            raise bad
        return link
    if not link.startswith("roblox-player:"):
        raise bad
    fields = dict(p.split(":", 1) for p in link.removeprefix("roblox-player:").split("+") if ":" in p)
    target = urllib.parse.unquote(fields.get("placelauncherurl", ""))
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(target).query))
    if query.get("placeId", "").isdigit():
        names = {"placeId": "placeId", "gameId": "gameInstanceId", "accessCode": "accessCode",
                 "linkCode": "linkCode", "launchData": "launchData"}
    elif query.get("userId", "").isdigit():
        names = {"userId": "userId"}
    else:
        raise bad
    kept = {new: query[old] for old, new in names.items() if query.get(old)}
    return "roblox://experiences/start?" + urllib.parse.urlencode(kept)


# --- avatars ---

AVATAR_MAX_AGE = 7 * 24 * 3600
AVATAR_MAX_BYTES = 2 * 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


def _get(url, limit):
    with urllib.request.build_opener(_NoRedirect).open(url, timeout=10) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("response too large")
    return data


def avatar_url(reply):
    url = json.loads(reply)["data"][0]["imageUrl"]
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not (parts.hostname or "").endswith(".rbxcdn.com"):
        raise ValueError("unexpected avatar address")
    return url


def avatar_file(user_id):
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return cache / "intoxicated/avatars" / f"{int(user_id)}.png"


def avatar_is_fresh(path):
    try:
        return time.time() - path.stat().st_mtime < AVATAR_MAX_AGE
    except OSError:
        return False


def fetch_avatar(user_id):
    """Download one account's headshot into the cache. Blocks; may raise."""
    path = avatar_file(user_id)
    image = _get(avatar_url(_get(
        "https://thumbnails.roblox.com/v1/users/avatar-headshot"
        f"?userIds={int(user_id)}&size=150x150&format=Png&isCircular=false", 65536)),
        AVATAR_MAX_BYTES)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(image)
    os.replace(tmp, path)
