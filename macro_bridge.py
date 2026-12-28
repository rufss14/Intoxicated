#!/usr/bin/env python3
"""Lets Revolution Macro open and close its own instance's game, and open its website.

The macro opens Sober by running commands outside its sandbox with flatpak-spawn. On a separate
desktop it may not do that: it could run anything, and Sober would open on the user's own
desktop. So it gets a stand-in for flatpak-spawn, which only sends the command here. This side
never runs that command. It recognises the few that the macro needs, and answers or does them
for this one instance.

Its login page has the same problem: xdg-open needs the session bus. That gets a stand-in too,
and only links to the macro's own website reach the user's browser.
"""

import fcntl
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import android
import desktop
import intoxicated as core
import nightcap

# Runs inside the macro's sandbox. -I and -S skip what it does not need, as it runs often.
STAND_IN = '''#!/usr/bin/python3 -IS
import json, os, socket, sys
name, args = os.path.basename(__file__), sys.argv[1:]
if name != "flatpak-spawn":
    args = [name, *args]
with socket.socket(socket.AF_UNIX) as s:
    s.connect(os.path.join(os.path.dirname(os.path.abspath(__file__)), "bridge.sock"))
    s.sendall(json.dumps(args).encode())
    s.shutdown(socket.SHUT_WR)
    code, text = json.loads(b"".join(iter(lambda: s.recv(65536), b"")))
sys.stdout.write(text)
sys.exit(code)
'''
STAND_INS = "flatpak-spawn", "xdg-open"
# Strict, because the link goes to a program outside the sandbox. A login link holds a secret,
# so it must not be logged.
WEBSITE = re.compile(r"https?://(?:[a-z0-9-]+\.)*revolutionmacro\.com(?:[/?#][!-\[\]-~]*)?")


def folder(inst):
    """The only folder the macro's sandbox sees of the desktop's private files."""
    return desktop.folder(inst) / "bridge"


def sandbox_options(inst):
    here = folder(inst)
    return [f"--filesystem=xdg-run/{here.relative_to(os.environ['XDG_RUNTIME_DIR'])}:ro",
            f"--env=PATH={here}:/app/bin:/usr/bin"]


def understand(args, pid):
    """Return what a flatpak-spawn command asks for, as (kind, value).

    kind is "answer" with (exit code, text), "open" with a link or None, "close", or
    "browse" with a link to the macro's website. Anything unknown is answered with a failure. pid is the running instance's, or None.
    """
    while args and args[0].startswith("--"):  # --host, --env and such change nothing here
        args = args[1:]
    found = "answer", (0, f"{pid}\n") if pid else (1, "")
    match args:
        case ["flatpak", "run", *rest]:
            rest = [a for a in rest if not a.startswith("-")]
            if rest[:1] == [core.APP_ID] and len(rest) <= 2:
                return "open", rest[1] if len(rest) == 2 else None
        case ["xdg-open", link] if len(link) <= 8192 and WEBSITE.fullmatch(link):
            return "browse", link
        case ["flatpak", "kill", core.APP_ID]:
            return "close", None
        case ["kill", "-TERM" | "-KILL" | "-15" | "-9", target] if pid and target == str(pid):
            return "close", None
        case ["flatpak", "ps", "--columns=application,pid,child-pid"]:
            return "answer", (0, f"{core.APP_ID}\t{pid}\t{pid}\n" if pid else "")
        case ["pgrep", *_, "-x", "sober"]:
            return found
        case ["pgrep", *_, "-f", pattern] if "vinegarhq" in pattern:
            return "answer", (0, f"{pid} {core.APP_ID}\n") if pid else (1, "")
        case ["sh", "-c", script] if "app-flatpak-org" in script and "/cgroup" in script:
            return found
    return "answer", (1, "")


class Bridge:
    # The macro starts capturing Sober's window within a second of Start. If the window goes during
    # that, it shows "Capture failed". Once it captures, it reopens Sober without a word.
    SETTLE = 3  # seconds

    def __init__(self, inst):
        self.inst, self.busy, self.link = inst, threading.Lock(), None
        self.desktop = desktop.state(inst).get("desktop")
        self.opened = False  # whether the macro opened the game that runs in Android
        self.shown = False
        self.began = time.time()

    def alive(self):
        return desktop.running(self.inst) and desktop.state(self.inst)["desktop"] == self.desktop

    def pid(self):
        """The game's PID as the macro sees it. Android goes on running after its game closed."""
        pid = self.inst.pid
        return pid if not pid or not self.inst.waydroid or android.game_open(self.inst) else None

    def handle(self, args):
        kind, value = understand(args, self.pid())
        if kind == "answer":
            return value
        if kind == "browse":
            return self.browse(value)
        try:
            return self.open(value) if kind == "open" else self.close()
        except (core.Error, OSError, ValueError) as e:
            print(f"the macro could not {kind} the game: {e}", file=sys.stderr, flush=True)
            return 1, f"{e}\n"

    def browse(self, link):
        """Open a link in the user's browser. This process still has the user's own desktop."""
        try:
            opener = subprocess.Popen(["xdg-open", link], stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                      start_new_session=True)
            code = opener.wait(timeout=5)
        except subprocess.TimeoutExpired:  # it can stay open for as long as the browser does
            threading.Thread(target=opener.wait, daemon=True).start()
            code = 0
        except OSError:
            code = 1
        print("the macro's website " + ("could not be opened" if code else "opens in the browser"),
              file=sys.stderr, flush=True)
        return code, ""

    def close(self):
        with self.busy:
            if not self.pid():
                return 1, ""
            print("the macro closes the game", file=sys.stderr, flush=True)
            if self.inst.waydroid:
                android.close_game(self.inst)
                android.share_server(self.inst)
                self.opened = False
            else:
                core.stop(self.inst.name, by_user=False)
                self.forget_server()
        return 0, ""

    def forget_server(self):
        """Empty the log that the macro reads its server from. Sober writes its own."""
        if self.inst.nightcap:
            android.share_server(self.inst)

    def open(self, link):
        if link:
            link = core.sober_data.clean_link(link)
        with self.busy:
            if not self.alive():
                raise core.Error("the desktop was stopped")
            if self.held():
                raise core.Error("the user stopped it. Start the macro again to open it")
            # A running Sober cannot take a link. The same link again means that the macro did
            # not see the window yet, and restarting would only make that take longer.
            if self.inst.pid and self.inst.waydroid:
                if not self.pid() or link and link != self.link:
                    print("the macro opens the game", file=sys.stderr, flush=True)
                    android.share_server(self.inst)  # forget the last one before the next joins
                    core.open_link(self.inst, link)
                    self.opened = True
                    self.link = link
            elif self.inst.pid and link and link != self.link:
                core.stop(self.inst.name, by_user=False)
            if not self.inst.pid:
                print("the macro opens the game", file=sys.stderr, flush=True)
                self.forget_server()
                core.run(self.inst.name, link, macro=False)
                self.opened = True
                self.link = link
            pid = self.inst.pid
        while pid and self.pid() == pid and self.alive():  # as "flatpak run" does
            time.sleep(1 if self.inst.waydroid else 0.2)
        return 0, ""

    def played(self):
        """Return when the macro last started playing, or None while it does not play."""
        try:
            return (desktop.folder(self.inst) / "locked").stat().st_mtime
        except FileNotFoundError:
            return None

    def leave_home_page(self):
        """Close a Sober that is not in a game, so that the macro opens the game itself.

        It would otherwise wait for the game in that window, and only reopen it after failing
        for over a minute.
        """
        pid, began = self.inst.pid, self.played()
        if not pid or not began:
            return
        time.sleep(self.SETTLE)
        # Not if the macro reopened Sober or stopped meanwhile. A new Sober may be joining a game.
        if self.inst.pid == pid and self.played() == began and self.outside_game():
            self.handle(["flatpak", "kill", core.APP_ID])

    def outside_game(self):
        if self.inst.waydroid:  # nothing tells, so only trust a game that the macro opened
            return not self.opened
        return core.sober_data.on_home_page(self.inst.log.read_text(errors="replace"))

    def follow_window(self):
        """Hide Android's empty window when Roblox was closed by hand or ended by itself.

        Nightcap's window goes by itself, but needs its name for the macro each time it opens.
        """
        if self.inst.nightcap and self.inst.pid:
            try:
                nightcap.show_as_sober(self.inst)
            except (core.Error, OSError, subprocess.SubprocessError) as e:
                print(f"could not name the game's window: {e}", file=sys.stderr, flush=True)
        if not self.inst.waydroid or not self.busy.acquire(blocking=False):
            return  # it is being opened or closed now
        try:
            shown = bool(self.pid())
            if self.shown and not shown and self.inst.pid:
                android.hide_window(self.inst)
                self.opened = False
            self.shown = shown
        except (core.Error, OSError, subprocess.SubprocessError) as e:
            print(f"could not follow Android's window: {e}", file=sys.stderr, flush=True)
        finally:
            self.busy.release()

    def follow_server(self):
        """Tell the macro which server the game is on, as Sober's log would."""
        try:
            for line in (nightcap.joins(self.inst.log, self.alive) if self.inst.nightcap
                         else android.joins(self.inst, self.began)):
                if not self.alive():
                    return
                android.share_server(self.inst, line)
                print("the macro can see which server the game is on", file=sys.stderr, flush=True)
        except (core.Error, OSError) as e:
            print(f"could not follow the game's server: {e}", file=sys.stderr, flush=True)

    def held(self):
        """Return whether the user stopped Sober since the macro last started playing."""
        here = desktop.folder(self.inst)
        try:
            stopped = (here / core.STOPPED).stat().st_mtime
        except FileNotFoundError:
            return False
        for _ in range(10):  # the lock follows the macro's log, so it comes a moment later
            if (self.played() or 0) > stopped:
                return False
            time.sleep(0.1)
        return True

    def serve(self, server):
        def answer(client):
            with client:
                try:
                    client.settimeout(5)
                    data = b""
                    while part := client.recv(65536):
                        data += part
                        if len(data) > 1 << 20:
                            return
                    args = json.loads(data)
                    if isinstance(args, list) and all(isinstance(a, str) for a in args):
                        client.sendall(json.dumps(self.handle(args)).encode())
                except (OSError, ValueError):
                    pass  # it gave up, or this was not the stand-in

        if self.inst.waydroid or self.inst.nightcap:
            threading.Thread(target=self.follow_server, daemon=True).start()
        server.settimeout(0.5)
        before = self.played()
        while self.alive():
            now = self.played()
            if now and now != before:
                threading.Thread(target=self.leave_home_page, daemon=True).start()
            before = now
            self.follow_window()
            try:
                client, _ = server.accept()
            except TimeoutError:
                continue
            threading.Thread(target=answer, args=(client,), daemon=True).start()


def main(name):
    inst = core.Instance(name).require()
    here = folder(inst)
    # One per desktop. Not on the desktop itself: Sober has to outlive it, and its PIDs differ.
    with open(desktop.folder(inst) / "bridge.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        here.mkdir(mode=0o700, exist_ok=True)
        for name in STAND_INS:
            (here / name).write_text(STAND_IN)
            (here / name).chmod(0o700)
        sock = here / "bridge.sock"
        sock.unlink(missing_ok=True)
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(str(sock))
            server.listen()
            Bridge(inst).serve(server)


if __name__ == "__main__":
    main(sys.argv[1])
