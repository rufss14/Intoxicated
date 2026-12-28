"""Reads Revolution Macro's log and copies its settings. It does not control the macro. No GTK."""
import re
import time

import roblox_data

MACRO_ID = "com.revolutionmacro.RevolutionMacro"
SETTINGS = ".config/RevolutionMacro/settings.yaml"
STARTED, STOPPED = "INFO: Starting Macro", "INFO: Macro Stopped"
_LINE = re.compile(r"^(?:\[\d\d:\d\d:\d\d\] )?(INFO|ERROR): (.*)")
_PRIVATE = re.compile(r"^(\s*[\w-]*(?:token|webhook|password|secret)[\w-]*:)[ \t]+\S.*$", re.I | re.M)


def log_folder(inst):
    return inst.home / ".var/app" / MACRO_ID / ".local/state/RevolutionMacro/logs"


class MacroLog:
    """What the macro did since it was last started, read from its newest log bit by bit."""

    def __init__(self, inst):
        self.folder, self.path, self.position = log_folder(inst), None, 0
        self.reset()

    def reset(self):
        self.playing, self.since, self.ended = False, 0, 0
        self.hops = self.failed_opens = 0
        self.error, self.error_at = "", 0

    def poll(self):
        """Read what is new. Returns whether the macro stopped playing in it."""
        files = []
        for path in self.folder.glob("*.log"):
            try:
                files.append((path.stat().st_mtime, path))
            except OSError:
                pass  # it was just deleted
        changed, newest = max(files, default=(0, None))
        if not newest:
            return False
        if newest != self.path:
            self.path, self.position = newest, 0
            self.reset()
        try:
            with newest.open("rb") as f:
                f.seek(self.position)
                text = f.read(16 << 20).rpartition(b"\n")  # an unfinished line comes later
        except OSError:
            return False
        self.position += len(text[0]) + len(text[1])
        was_playing = self.playing
        for line in text[0].decode(errors="replace").splitlines():
            self.read(line, changed)
        return was_playing and not self.playing

    def read(self, line, when):
        found = _LINE.match(line)
        if not found:
            return
        kind, text = found.groups()
        if kind == "ERROR":
            self.error, self.error_at = roblox_data.redact(text)[:100], when
            self.failed_opens += text.startswith("Failed to open Roblox")
        elif text.startswith("Starting Macro"):
            self.reset()
            self.playing, self.since = True, when
        elif text.startswith("Macro Stopped"):
            self.playing, self.ended = False, when
        elif text.startswith("Hopping Server"):
            self.hops += 1
        elif text.startswith("Attached to existing Roblox window"):
            self.failed_opens = 0


def copy_settings(source, target):
    """Copy the macro's settings between instances, without sign-ins, tokens or webhooks."""
    old, new = source.home / SETTINGS, target.home / SETTINGS
    text = _PRIVATE.sub(r'\1 ""', old.read_text())
    new.parent.mkdir(parents=True, exist_ok=True)
    if new.exists():
        roblox_data.write_atomic(new.with_name(f"settings-before-{int(time.time())}.yaml"),
                                new.read_text())
    roblox_data.write_atomic(new, text)
