"""Collects what is needed to look into a problem in one zip file, without login details."""
import os
import platform
import re
import socket
import struct
import subprocess
import time
import zipfile
import zlib
from pathlib import Path

import desktop
import macro_data
import roblox_data
import sober

PACKAGES = ("sway", "xorg-xwayland", "openbox", "wayvnc", "neatvnc", "tigervnc", "passt", "gtk4",
            "libadwaita", "mesa", "flatpak", "nightcap-bin", "nightcap-git")


def png(width, height, stride, pixels):
    """Encode BGRX pixels as a PNG file."""
    rows = bytearray()
    for y in range(height):
        row = pixels[y * stride:y * stride + width * 4]
        rgb = bytearray(width * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = row[2::4], row[1::4], row[0::4]
        rows += b"\0" + rgb

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + chunk(b"IEND", b""))


def cleaner(inst):
    """Return a function that takes private details out of a text."""
    names = {str(Path.home()): "~", inst.name: "<instance>", socket.gethostname(): "<computer>",
             os.environ.get("USER", ""): "<user>"}
    account = roblox_data.account(inst.app_data) or {}
    names |= {str(value): "<account>" for value in account.values()}
    # Longest first, as one may contain another. Very short ones would match everywhere.
    ordered = sorted((n for n in names if len(n) > 2), key=len, reverse=True)
    known = re.compile("|".join(map(re.escape, ordered)), re.I)
    lower = {n.lower(): names[n] for n in ordered}

    def clean(text):
        text = roblox_data.redact(text)
        text = re.sub(r"\b(?:https?|wss?)://\S+", "<link>", text)
        text = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "<address>", text)
        text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<email>", text)
        return known.sub(lambda m: lower[m[0].lower()], text) if ordered else text
    return clean


def output(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def summary(inst):
    meta, state = inst.meta, desktop.state(inst)
    kept = {k: v for k, v in meta.items() if k not in ("notes", "links", "colour")}
    lines = [time.strftime("%Y-%m-%d %H:%M:%S"), f"Linux {platform.release()}",
             f"Session: {os.environ.get('XDG_CURRENT_DESKTOP', '')}", f"Settings: {kept}",
             f"Game running: {bool(inst.pid)}. Desktop running: {desktop.running(inst)}. "
             f"Macro playing: {desktop.lock_active(inst)}. Size: {state.get('size')}"]
    lines.append(output("flatpak", "info", sober.APP_ID))
    lines.append(output("flatpak", "info", macro_data.MACRO_ID))
    lines.append(output("pacman", "-Q", *PACKAGES))
    lines.append(output("free", "-m"))
    lines.append(output("ps", "-u", str(os.getuid()), "-o", "pid,pcpu,rss,stat,etime,comm",
                        "--sort=-pcpu").split("\n\n")[0][:3000])
    return "\n\n".join(lines)


def make(inst, path):
    """Write the report. Each part is optional: a problem may be what keeps one from working."""
    clean, here = cleaner(inst), desktop.folder(inst)
    logs = {"game.log": inst.log, "desktop.log": here / "desktop.log",
            "programs.log": here / "programs.log"}
    macro = max(macro_data.log_folder(inst).glob("*.log"), key=lambda p: p.stat().st_mtime,
                default=None)
    if macro:
        logs["macro.log"] = macro
    path = Path(path)
    unfinished = path.with_name(path.name + ".part")
    with open(os.open(unfinished, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("summary.txt", clean(summary(inst)))
            for name, source in logs.items():
                if source.exists():
                    z.writestr(name, clean(roblox_data.tail(source, 2 << 20)))
            for number in (1, 2):  # two pictures show whether anything still moves
                try:
                    preview = desktop.Preview(inst)
                    try:
                        z.writestr(f"screen-{number}.png", png(*preview.read()))
                    finally:
                        preview.close()
                except OSError:
                    break
                time.sleep(1)
    unfinished.replace(path)
    return path
