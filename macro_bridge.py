#!/usr/bin/env python3
"""Lets Revolution Macro open and close its own instance's Sober, and nothing else.

The macro opens Sober by running commands outside its sandbox with flatpak-spawn. On a separate
desktop it may not do that: it could run anything, and Sober would open on the user's own
desktop. So it gets a stand-in for flatpak-spawn, which only sends the command here. This side
never runs that command. It recognises the few that the macro needs, and answers or does them
for this one instance.
"""

import fcntl
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

import desktop
import intoxicated as core

# Runs inside the macro's sandbox. -I and -S skip what it does not need, as it runs often.
STAND_IN = '''#!/usr/bin/python3 -IS
import json, os, socket, sys
with socket.socket(socket.AF_UNIX) as s:
    s.connect(os.path.join(os.path.dirname(os.path.abspath(__file__)), "bridge.sock"))
    s.sendall(json.dumps(sys.argv[1:]).encode())
    s.shutdown(socket.SHUT_WR)
    code, text = json.loads(b"".join(iter(lambda: s.recv(65536), b"")))
sys.stdout.write(text)
sys.exit(code)
'''


def folder(inst):
    """The only folder the macro's sandbox sees of the desktop's private files."""
    return desktop.folder(inst) / "bridge"


def sandbox_options(inst):
    here = folder(inst)
    return [f"--filesystem=xdg-run/{here.relative_to(os.environ['XDG_RUNTIME_DIR'])}:ro",
            f"--env=PATH={here}:/app/bin:/usr/bin"]


def understand(args, pid):
    """Return what a flatpak-spawn command asks for, as (kind, value).

    kind is "answer" with (exit code, text), "open" with a link or None, or "close". Anything
    unknown is answered with a failure. pid is the running instance's, or None.
    """
    while args and args[0].startswith("--"):  # --host, --env and such change nothing here
        args = args[1:]
    found = "answer", (0, f"{pid}\n") if pid else (1, "")
    match args:
        case ["flatpak", "run", *rest]:
            rest = [a for a in rest if not a.startswith("-")]
            if rest[:1] == [core.APP_ID] and len(rest) <= 2:
                return "open", rest[1] if len(rest) == 2 else None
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
    def __init__(self, inst):
        self.inst, self.busy, self.link = inst, threading.Lock(), None
        self.desktop = desktop.state(inst).get("desktop")

    def alive(self):
        return desktop.running(self.inst) and desktop.state(self.inst)["desktop"] == self.desktop

    def handle(self, args):
        kind, value = understand(args, self.inst.pid)
        if kind == "answer":
            return value
        try:
            return self.open(value) if kind == "open" else self.close()
        except (core.Error, OSError, ValueError) as e:
            print(f"the macro could not {kind} Sober: {e}", file=sys.stderr, flush=True)
            return 1, f"{e}\n"

    def close(self):
        with self.busy:
            if not self.inst.pid:
                return 1, ""
            print("the macro closes Sober", file=sys.stderr, flush=True)
            core.stop(self.inst.name, by_user=False)
        return 0, ""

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
            if self.inst.pid and link and link != self.link:
                core.stop(self.inst.name, by_user=False)
            if not self.inst.pid:
                print("the macro opens Sober", file=sys.stderr, flush=True)
                core.run(self.inst.name, link, macro=False)
                self.link = link
            pid = self.inst.pid
        while pid and self.inst.pid == pid and self.alive():  # as "flatpak run" does
            time.sleep(0.2)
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
        if self.inst.pid and core.sober_data.on_home_page(
                self.inst.log.read_text(errors="replace")):
            self.handle(["flatpak", "kill", core.APP_ID])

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

        server.settimeout(0.5)
        before = self.played()
        while self.alive():
            now = self.played()
            if now and now != before:
                threading.Thread(target=self.leave_home_page, daemon=True).start()
            before = now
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
        stand_in = here / "flatpak-spawn"
        stand_in.write_text(STAND_IN)
        stand_in.chmod(0o700)
        sock = here / "bridge.sock"
        sock.unlink(missing_ok=True)
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(str(sock))
            server.listen()
            Bridge(inst).serve(server)


if __name__ == "__main__":
    main(sys.argv[1])
