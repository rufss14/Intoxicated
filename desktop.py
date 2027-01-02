"""Separate desktops: a hidden X11 desktop per instance, with its own pointer and keyboard.

sway runs without a screen or input devices, and shows one full-screen Xwayland. Programs
started here can only reach that X server, so they never touch the user's own windows.
Of the game it only knows the window's class. No GTK.
"""
import ctypes
import fcntl
import hashlib
import json
import os
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

TOOLS = {"sway": "sway", "Xwayland": "xorg-xwayland", "openbox": "openbox", "wayvnc": "wayvnc"}
MAIN_SIZES = "1920x1080", "1280x720"
# Each of these would lead a program back to the user's own desktop.
HOST_VARS = ("WAYLAND_DISPLAY", "WAYLAND_SOCKET", "SWAYSOCK", "I3SOCK", "DISPLAY",
             "HYPRLAND_INSTANCE_SIGNATURE", "NIRI_SOCKET", "XDG_CURRENT_DESKTOP",
             "XDG_SESSION_DESKTOP", "DESKTOP_SESSION")
# Not openbox's default: that has four virtual desktops, and scrolling on the background moves
# to an empty one. Alt+Tab and clicking the background bring back minimised windows.
# Focus follows the pointer, and clicks in windows have no binding: with one, openbox holds each click
# back and sends it again, and a quick click then reached the game twice.
OPENBOX = """<?xml version="1.0" encoding="UTF-8"?>
<openbox_config xmlns="http://openbox.org/3.4/rc">
  <focus><focusNew>yes</focusNew><followMouse>yes</followMouse></focus>
  <theme><titleLayout>NLMC</titleLayout></theme>
  <desktops><number>1</number><popupTime>0</popupTime></desktops>
  <keyboard>
    <keybind key="A-Tab"><action name="NextWindow"/></keybind>
  </keyboard>
  <mouse>
    <context name="Titlebar">
      <mousebind button="Left" action="Press">
        <action name="Focus"/><action name="Raise"/>
      </mousebind>
      <mousebind button="Left" action="Drag"><action name="Move"/></mousebind>
    </context>
    <context name="Maximize">
      <mousebind button="Left" action="Click"><action name="ToggleMaximize"/></mousebind>
    </context>
    <context name="Close">
      <mousebind button="Left" action="Click"><action name="Close"/></mousebind>
    </context>
    <context name="Root">
      <mousebind button="Left" action="Press">
        <action name="ShowMenu"><menu>client-list-combined-menu</menu></action>
      </mousebind>
    </context>
  </mouse>
  <applications>
    <application class="io.github.CoderDayton.nightcap" name="mocktail" type="normal">
      <maximized>yes</maximized>
    </application>
  </applications>
</openbox_config>
"""


class Error(Exception):
    pass


def start_time(pid):
    """Kernel start time of a live process; guards against reused PIDs."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
    except (FileNotFoundError, ProcessLookupError):
        return None
    return None if fields[0] in "ZX" else fields[19]


def folder(inst):
    """Private folder for sockets. Short, because socket paths are limited to 107 bytes."""
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not runtime:
        raise Error("separate desktops need XDG_RUNTIME_DIR to be set")
    # The hash keeps instances with the same name in different INTOXICATED_DIRs apart.
    tag = hashlib.sha256(str(inst.dir.resolve()).encode()).hexdigest()[:8]
    return Path(runtime) / "intoxicated" / f"{inst.name}-{tag}"


def state(inst):
    try:
        return json.loads((folder(inst) / "state.json").read_text())
    except (OSError, ValueError, Error):
        return {}


def save_state(inst, data):
    path = folder(inst) / "state.json"
    new = path.with_suffix(".new")
    new.write_text(json.dumps(data))
    os.replace(new, path)


def running(inst):
    pid, started = state(inst).get("desktop", (0, ""))
    return bool(pid) and start_time(pid) == started


@contextmanager
def locked(inst):
    """Hold while changing any desktop.

    Two starting together would choose the same display number, and two programs saving their
    PIDs together would lose one of them.
    """
    parent = folder(inst).parent
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(parent / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def host_environment():
    return {k: v for k, v in os.environ.items() if k not in HOST_VARS}


def environment(inst, base):
    """base, changed so that programs open on this instance's desktop."""
    display = state(inst).get("display")
    if display is None:
        raise Error(f"{inst.name}'s desktop was stopped")
    env = {k: v for k, v in base.items() if k not in HOST_VARS}
    # Without these, toolkits may still find the user's compositor under its default name.
    return env | {"DISPLAY": f":{display}", "XDG_SESSION_TYPE": "x11",
                  "XAUTHORITY": str(folder(inst) / "Xauthority"),
                  "GDK_BACKEND": "x11", "QT_QPA_PLATFORM": "xcb"}


def contained(cmd):
    """Run cmd so that end() also ends everything it started.

    Flatpak moves apps to a systemd scope of their own, and some linger after their X server
    is gone, so neither can be relied on. A PID namespace cannot be left.
    Slave, so that what is mounted here never reaches the rest of the computer.
    """
    return ["unshare", "--user", "--map-current-user", "--pid", "--fork", "--kill-child=SIGKILL",
            "--propagation", "slave", "--mount-proc", "--", *cmd]


def end(pid):
    """Kill a contained() process. Its child is the namespace's init, so nothing survives.

    Killing only pid is not enough: --kill-child has no effect on programs with file
    capabilities, such as sway.
    """
    try:
        for child in Path(f"/proc/{pid}/task/{pid}/children").read_text().split():
            os.kill(int(child), signal.SIGKILL)
        os.kill(pid, signal.SIGKILL)
    except (FileNotFoundError, ProcessLookupError):
        pass  # it ended by itself


def launch(inst, cmd, env, log):
    with open(folder(inst) / log, "a") as out:
        proc = subprocess.Popen(contained(cmd), env=env, stdin=subprocess.DEVNULL, stdout=out,
                                stderr=subprocess.STDOUT, start_new_session=True)
    # A process that has already ended must not be saved as None, which would match later.
    return proc, [proc.pid, start_time(proc.pid) or "ended"]


def write_cookie(path):
    """An X password file, so other programs cannot connect to the display."""
    def field(data):
        return struct.pack(">H", len(data)) + data
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        # 0xffff matches any host name and display number.
        f.write(struct.pack(">H", 0xffff) + field(b"") + field(b"")
                + field(b"MIT-MAGIC-COOKIE-1") + field(os.urandom(16)))


def x_files(display):
    return Path(f"/tmp/.X{display}-lock"), Path(f"/tmp/.X11-unix/X{display}")


def free_display():
    # Do not use Xwayland's -displayfd: it ignores another server's lock file and can
    # replace the socket of the user's own display.
    try:
        abstract = Path("/proc/net/unix").read_text().split()
    except OSError:
        abstract = []
    for number in range(20, 200):
        if (not any(os.path.lexists(p) for p in x_files(number))
                and f"@/tmp/.X11-unix/X{number}" not in abstract):
            return number
    raise Error("no free X display was found")


def remove_x_files(data):
    """Delete what a killed X server left, unless another server now uses its number."""
    if "display" not in data or accepts(x_files(data["display"])[1]):
        return
    # An interrupted start saves no inodes. Its files would block the number until a reboot.
    for path, inode in zip(x_files(data["display"]), data.get("x_inodes", (None, None))):
        try:
            if inode in (None, path.lstat().st_ino):
                path.unlink()
        except OSError:
            pass


def accepts(path):
    with socket.socket(socket.AF_UNIX) as s:
        try:
            s.connect(str(path))
        except OSError:
            return False
    return True


def start(inst):
    """Start the desktop, or do nothing if it is already running."""
    with locked(inst):
        data = state(inst)
        # sway can outlive its X server, or a start that was interrupted.
        if not (running(inst) and data.get("ready") and accepts(x_files(data["display"])[1])):
            _start(inst)


def main_size(inst):
    size = inst.meta["desktop_size"]
    return tuple(map(int, (size if size in MAIN_SIZES else MAIN_SIZES[0]).split("x")))


def frame_rate(inst):
    """Frames a second for the desktop and View: the game's own limit, and no fewer than 60.

    A higher rate costs more processor while View is open, so only those who raised the limit pay.
    """
    return min(max(inst.fps, 60), 240)


def _start(inst):
    for tool, package in TOOLS.items():
        if not shutil.which(tool):
            raise Error(f"{tool} is not installed (package: {package}). "
                        "It is needed for separate desktops")
    _stop(inst)  # clears what a crashed desktop left
    here = folder(inst)
    here.mkdir(mode=0o700)
    write_cookie(here / "Xauthority")
    display = free_display()
    width, height = main_size(inst)
    rate = frame_rate(inst)
    quoted = {k: shlex.quote(str(here / k)) for k in ("Xauthority", "vnc.sock", "vncctl.sock")}
    (here / "sway.conf").write_text(f"""xwayland disable
output HEADLESS-1 resolution {width}x{height}@{rate}Hz position 0 0
default_border none
default_floating_border none
floating_maximum_size -1 x -1
for_window [app_id=".*"] floating enable, move absolute position 0 0
exec Xwayland :{display} -auth {quoted['Xauthority']} -geometry {width}x{height} -noreset -nolisten tcp
exec wayvnc --config=/dev/null --disable-resizing --max-fps={rate} --name={inst.name} \
--socket={quoted['vncctl.sock']} \
--unix-socket {quoted['vnc.sock']}
""")
    (here / "openbox.xml").write_text(OPENBOX)
    env = host_environment() | {
        "WLR_BACKENDS": "headless", "WLR_LIBINPUT_NO_DEVICES": "1", "XDG_SESSION_TYPE": "wayland",
        # sway names this socket after its PID, which repeats between PID namespaces.
        "SWAYSOCK": str(here / "sway.sock")}
    proc, desktop = launch(inst, ["sway", "--unsupported-gpu", "-c", str(here / "sway.conf")],
                           env, "desktop.log")
    deadline = time.monotonic() + 10

    def wait_for(ready, process, log):
        while not ready():
            if process.poll() is not None or time.monotonic() > deadline:
                raise Error(f"the desktop did not start. See {here / log}")
            time.sleep(0.05)

    try:
        data = {"desktop": desktop, "display": display, "apps": [], "size": [width, height]}
        save_state(inst, data)
        wait_for(lambda: accepts(x_files(display)[1]), proc, "desktop.log")
        data["x_inodes"] = [p.lstat().st_ino for p in x_files(display)]
        save_state(inst, data)
        wait_for(lambda: accepts(here / "vnc.sock"), proc, "desktop.log")
        ready = here / "openbox-ready"
        manager = _execute(inst, ["openbox", "--config-file", str(here / "openbox.xml"),
                                  "--startup", f"touch {shlex.quote(str(ready))}"],
                           host_environment())
        wait_for(ready.exists, manager, "programs.log")
        # Run again if it ends, until the desktop does.
        _execute(inst, ["sh", "-c", 'while :; do "$@"; sleep 1; done', "preview", sys.executable,
                        "-B", __file__, "preview", str(here), str(width), str(height)],
                 host_environment())
        save_state(inst, state(inst) | {"ready": True})
    except BaseException:
        end(proc.pid)  # in case saving its PID is what failed
        _stop(inst, keep_logs=True)  # the message points to them
        raise


class XImage(ctypes.Structure):
    """The start of Xlib's XImage. Only Xlib creates these, so the rest is left out."""
    _fields_ = [("width", ctypes.c_int), ("height", ctypes.c_int), ("xoffset", ctypes.c_int),
                ("format", ctypes.c_int), ("data", ctypes.c_void_p), ("byte_order", ctypes.c_int),
                ("bitmap_unit", ctypes.c_int), ("bitmap_bit_order", ctypes.c_int),
                ("bitmap_pad", ctypes.c_int), ("depth", ctypes.c_int),
                ("bytes_per_line", ctypes.c_int), ("bits_per_pixel", ctypes.c_int)]


class PictureAttributes(ctypes.Structure):
    """XRenderPictureAttributes. Only subwindow_mode is used."""
    _fields_ = [("repeat", ctypes.c_int), ("alpha_map", ctypes.c_ulong),
                *((n, ctypes.c_int) for n in ("alpha_x", "alpha_y", "clip_x", "clip_y")),
                ("clip_mask", ctypes.c_ulong), ("graphics_exposures", ctypes.c_int),
                ("subwindow_mode", ctypes.c_int), ("poly_edge", ctypes.c_int),
                ("poly_mode", ctypes.c_int), ("dither", ctypes.c_ulong),
                ("component_alpha", ctypes.c_int)]


class Grabber:
    """Takes pictures of the main screen, halved in size by the X server, so on the GPU."""

    def __init__(self, width, height):
        x11, xr = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXrender.so.1")
        ulong, pointer = ctypes.c_ulong, ctypes.c_void_p
        for func, result in ((x11.XOpenDisplay, pointer), (x11.XDefaultRootWindow, ulong),
                             (x11.XDefaultVisual, pointer), (x11.XCreatePixmap, ulong),
                             (x11.XGetImage, ctypes.POINTER(XImage)),
                             (xr.XRenderFindVisualFormat, pointer),
                             (xr.XRenderCreatePicture, ulong)):
            func.restype = result
        self.x11, self.lock = x11, threading.Lock()
        self.display = display = pointer(x11.XOpenDisplay(None))
        if not display:
            raise SystemExit("could not open the desktop's display")
        root = ulong(x11.XDefaultRootWindow(display))
        visual = pointer(x11.XDefaultVisual(display, x11.XDefaultScreen(display)))
        depth = x11.XDefaultDepth(display, x11.XDefaultScreen(display))
        kind = pointer(xr.XRenderFindVisualFormat(display, visual))
        attributes = PictureAttributes(subwindow_mode=1)  # include the windows on the screen
        halve = ((ctypes.c_int * 3) * 3)((2 << 16, 0, 0), (0, 2 << 16, 0), (0, 0, 1 << 16))
        self.sizes, self.pictures = [(width, height)], []
        self.drawables = [root]
        for level in range(3):
            source = ulong(xr.XRenderCreatePicture(display, self.drawables[level], kind, 1 << 8,
                                                   ctypes.byref(attributes)))
            self.pictures.append(source)
            if level < 2:
                xr.XRenderSetPictureTransform(display, source, ctypes.byref(halve))
                xr.XRenderSetPictureFilter(display, source, b"bilinear", None, 0)
                width, height = (n // 2 for n in self.sizes[level])
                self.sizes.append((width, height))
                self.drawables.append(ulong(x11.XCreatePixmap(display, root, width, height, depth)))
        self.composite = xr.XRenderComposite

    def grab(self, halvings):
        """Return a header and BGRX pixels, or None."""
        with self.lock:
            for level in range(halvings):
                self.composite(self.display, 1, self.pictures[level], ctypes.c_ulong(0),
                               self.pictures[level + 1], 0, 0, 0, 0, 0, 0, *self.sizes[level + 1])
            image = self.x11.XGetImage(self.display, self.drawables[halvings], 0, 0,
                                       *self.sizes[halvings], ctypes.c_ulong(-1), 2)  # ZPixmap
            if not image:
                return None
            head = image.contents
            size = struct.pack(">3I", head.width, head.height, head.bytes_per_line)
            data = ctypes.string_at(head.data, head.bytes_per_line * head.height)
            self.x11.XDestroyImage(image)  # head is gone after this
            return size + data


def serve_preview(here, width, height):
    """Answer each byte from a viewer with one picture, halved in size that many times.

    A separate process, because Xlib ends the process when its X server goes away.
    """
    grabber = Grabber(width, height)

    def serve(client):
        with client:
            try:
                while asked := client.recv(1):
                    client.sendall(grabber.grab(min(asked[0], 2)) or b"")
            except OSError:
                pass  # it stopped waiting

    with socket.socket(socket.AF_UNIX) as server:
        (here / "preview.sock").unlink(missing_ok=True)
        server.bind(str(here / "preview.sock"))
        server.listen()
        while True:
            threading.Thread(target=serve, args=(server.accept()[0],), daemon=True).start()


class Preview:
    """A connection that fetches pictures of a desktop's main screen. Raises OSError."""

    def __init__(self, inst):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(3)
        try:
            self.sock.connect(str(folder(inst) / "preview.sock"))
        except OSError:
            self.close()
            raise

    def read(self, halvings=0):
        """Return (width, height, bytes per line, BGRX pixels)."""
        self.sock.sendall(bytes([halvings]))
        width, height, stride = struct.unpack(">3I", self._exactly(12))
        return width, height, stride, bytes(self._exactly(stride * height))

    def _exactly(self, count):
        data = bytearray(count)
        view = memoryview(data)
        while view:
            got = self.sock.recv_into(view)
            if not got:
                raise ConnectionError("the preview ended")
            view = view[got:]
        return data

    def close(self):
        self.sock.close()


def execute(inst, cmd, base):
    """Run a program on the desktop. It ends when the desktop is stopped.

    The program must stay in the foreground: when it exits, everything it started ends too.
    """
    with locked(inst):
        return _execute(inst, cmd, base)


def _execute(inst, cmd, base):
    if not running(inst):
        raise Error(f"{inst.name}'s desktop is not running")
    if not shutil.which(cmd[0]):
        raise Error(f"{cmd[0]} was not found")
    proc, app = launch(inst, cmd, environment(inst, base), "programs.log")
    try:
        data = state(inst)
        data["apps"] = [a for a in data["apps"] if start_time(a[0]) == a[1]] + [app]
        save_state(inst, data)
    except BaseException:
        end(proc.pid)
        raise
    return proc


def stop(inst):
    with locked(inst):
        _stop(inst)


def _stop(inst, keep_logs=False):
    data = state(inst)
    started_here = [*data.get("apps", ()), data.get("desktop", (0, ""))]
    alive = [(pid, started) for pid, started in started_here if pid and start_time(pid) == started]
    for pid, _ in alive:
        end(pid)
    deadline = time.monotonic() + 5
    while any(start_time(pid) == started for pid, started in alive):
        if time.monotonic() > deadline:
            raise Error(f"{inst.name}'s desktop did not stop")
        time.sleep(0.05)
    remove_x_files(data)
    here = folder(inst)
    if keep_logs:
        (here / "state.json").unlink(missing_ok=True)
    elif here.exists():
        shutil.rmtree(here)


def view(inst):
    """Show the desktop in a window. Closing that window stops nothing."""
    if not shutil.which("vncviewer"):
        raise Error("vncviewer is not installed (package: tigervnc)")
    # Never Raw: neatvnc 1.0.3 keeps its bandwidth estimate in an int. Uncompressed frames over a
    # local socket pass 2.1 GB/s, which overflows it, and the picture then freezes for good.
    # Without the last two options it shows an error when the desktop is stopped.
    subprocess.Popen(["vncviewer", "-RemoteResize=0", "-Shared=1", "-SendClipboard=0",
                      "-AcceptClipboard=0", "-AutoSelect=0", "-PreferredEncoding=Tight",
                      "-PointerEventInterval=0", "-ReconnectOnError=0", "-AlertOnFatalError=0",
                      str(folder(inst) / "vnc.sock")],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


if __name__ == "__main__" and sys.argv[1] == "preview":  # runs on the desktop, and ends with it
    serve_preview(Path(sys.argv[2]), *map(int, sys.argv[3:]))
