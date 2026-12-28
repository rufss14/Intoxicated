#!/usr/bin/env python3
"""Shows a hidden desktop's small screen to VNC viewers, with a mouse and keyboard of its own.

X11 can have several pointers. Revolution Macro moves the main one, so the user gets a second
one here, and can use the macro's window while it plays without disturbing the game.

This replaced x0vncserver, which has only the main pointer, and which crashed after some minutes
("xcb_xlib_threads_sequence_lost"), so that the macro's window vanished.
"""
import ctypes
import select
import socket
import struct
import sys
import threading
import time
from ctypes import POINTER, byref, c_char_p, c_double, c_int, c_long, c_ulong, c_void_p
from pathlib import Path

import desktop

NAME = b"viewer"
RATE = 30  # pictures a second, while something changes
# 32 bits a pixel, 24 used, little-endian, true colour, 8 bits each of red, green and blue.
PIXELS = struct.pack(">BBBBHHHBBB3x", 32, 24, 0, 1, 255, 255, 255, 16, 8, 0)
RAW, CURSOR = 0, -239


class AddMaster(ctypes.Structure):
    _fields_ = [("type", c_int), ("name", c_char_p), ("send_core", c_int), ("enable", c_int)]


class DeviceInfo(ctypes.Structure):
    _fields_ = [("id", c_int), ("name", c_char_p), ("use", c_int), ("attachment", c_int),
                ("enabled", c_int), ("num_classes", c_int), ("classes", c_void_p)]


class Seat:
    """The second pointer and keyboard, and pictures of the area they are used in."""

    def __init__(self, x, y, width, height):
        self.area = x, y, width, height
        self.lock = threading.RLock()
        self.x11, self.xi, self.xtst = (ctypes.CDLL(f"lib{n}.so.6") for n in ("X11", "Xi", "Xtst"))
        for func, result in ((self.x11.XOpenDisplay, c_void_p), (self.x11.XInternAtom, c_ulong),
                             (self.x11.XDefaultRootWindow, c_ulong),
                             (self.x11.XGetImage, POINTER(desktop.XImage)),
                             (self.x11.XkbKeycodeToKeysym, c_ulong),
                             (self.xi.XOpenDevice, c_void_p),
                             (self.xi.XIQueryDevice, POINTER(DeviceInfo))):
            func.restype = result
        self.display = c_void_p(self.x11.XOpenDisplay(None))
        if not self.display:
            raise SystemExit("could not open the desktop's display")
        # Windows can close at any moment. By default Xlib ends the program over that.
        self.ignore = ctypes.CFUNCTYPE(c_int, c_void_p, c_void_p)(lambda *_: 0)
        self.x11.XSetErrorHandler(self.ignore)
        self.root = c_ulong(self.x11.XDefaultRootWindow(self.display))
        self.wm_state = c_ulong(self.x11.XInternAtom(self.display, b"WM_STATE", 0))
        self.xi.XIQueryVersion(self.display, byref(c_int(2)), byref(c_int(3)))
        ids = self.devices()
        if NAME + b" pointer" not in ids:  # it outlives the program that made it
            self.xi.XIChangeHierarchy(self.display, byref(AddMaster(1, NAME, 1, 1)), 1)
            self.x11.XSync(self.display, 0)
            ids = self.devices()
        self.pointer, self.keyboard = ids[NAME + b" pointer"], ids[NAME + b" keyboard"]
        self.mouse, self.keys = (
            c_void_p(self.xi.XOpenDevice(self.display, c_ulong(ids[NAME + b" XTEST " + kind])))
            for kind in (b"pointer", b"keyboard"))
        self.codes = self.read_codes()

    def devices(self):
        count = c_int()
        found = self.xi.XIQueryDevice(self.display, 0, byref(count))
        ids = {found[i].name: found[i].id for i in range(count.value)}
        self.xi.XIFreeDeviceInfo(found)
        return ids

    def read_codes(self):
        """Return {keysym: (key code, whether it needs Shift)}."""
        first, last, codes = c_int(), c_int(), {}
        self.x11.XDisplayKeycodes(self.display, byref(first), byref(last))
        for shifted in (0, 1):
            for code in range(first.value, last.value + 1):
                sym = self.x11.XkbKeycodeToKeysym(self.display, code, 0, shifted)
                if sym:
                    codes.setdefault(sym, (code, bool(shifted)))
        return codes

    def move(self, x, y):
        # Not XTest: that also sends raw motion, which would turn the camera in a game.
        with self.lock:
            self.xi.XIWarpPointer(self.display, self.pointer, c_ulong(0), self.root, c_double(0),
                                  c_double(0), 0, 0, c_double(self.area[0] + x),
                                  c_double(self.area[1] + y))
            self.x11.XFlush(self.display)

    def button(self, number, down):
        with self.lock:
            if down:
                self.focus()
            self.xtst.XTestFakeDeviceButtonEvent(self.display, self.mouse, number, int(down),
                                                 None, 0, c_ulong(0))
            self.x11.XFlush(self.display)

    def focus(self):
        """Send this keyboard to the window under this pointer. The main one stays where it is."""
        window = self.child_under_pointer()
        while window and not self.is_client(window):
            children = self.children(window)
            window = children[-1] if children else 0
        if window:
            self.xi.XISetFocus(self.display, self.keyboard, c_ulong(window), c_ulong(0))

    def child_under_pointer(self):
        root, child = c_ulong(), c_ulong()
        numbers = [c_double() for _ in range(4)]
        state = (ctypes.c_byte * 64)()  # button, modifier and group states, not used
        self.xi.XIQueryPointer(self.display, self.pointer, self.root, byref(root), byref(child),
                               *map(byref, numbers), byref(state), byref(state, 16),
                               byref(state, 40))
        return child.value

    def children(self, window):
        root, parent, found, count = c_ulong(), c_ulong(), POINTER(c_ulong)(), ctypes.c_uint()
        self.x11.XQueryTree(self.display, c_ulong(window), byref(root), byref(parent),
                            byref(found), byref(count))
        result = [found[i] for i in range(count.value)] if found else []
        if found:
            self.x11.XFree(found)
        return result

    def is_client(self, window):
        """Return whether this is a program's own window, not the frame around it."""
        kind, form, count, left, data = c_ulong(), c_int(), c_ulong(), c_ulong(), c_void_p()
        self.x11.XGetWindowProperty(self.display, c_ulong(window), self.wm_state, c_long(0),
                                    c_long(0), 0, c_ulong(0), byref(kind), byref(form),
                                    byref(count), byref(left), byref(data))
        if data:
            self.x11.XFree(data)
        return bool(kind.value)

    def key(self, code, down, main=False):
        with self.lock:
            if main:
                self.xtst.XTestFakeKeyEvent(self.display, code, int(down), c_ulong(0))
            else:
                self.xtst.XTestFakeDeviceKeyEvent(self.display, self.keys, code, int(down), None,
                                                  0, c_ulong(0))
            self.x11.XFlush(self.display)

    def picture(self):
        with self.lock:
            image = self.x11.XGetImage(self.display, self.root, *self.area, c_ulong(-1), 2)
            if not image:
                return None
            data = ctypes.string_at(image.contents.data,
                                    image.contents.bytes_per_line * image.contents.height)
            self.x11.XDestroyImage(image)
            return data


class SelectionRequest(ctypes.Structure):
    """XSelectionRequestEvent: a program asks for the clipboard."""
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                *((n, c_ulong) for n in ("owner", "requestor", "selection", "target", "property",
                                         "time"))]


class SelectionNotify(ctypes.Structure):
    """XSelectionEvent: the answer to a SelectionRequest."""
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                *((n, c_ulong) for n in ("requestor", "selection", "target", "property", "time"))]


class Event(ctypes.Union):
    _fields_ = [("type", c_int), ("request", SelectionRequest), ("notify", SelectionNotify),
                ("pad", c_long * 24)]


class Clipboard:
    """Gives the desktop's programs text that the user pastes.

    It has a connection of its own, as a program can ask for the text at any time.
    """
    LIMIT = 200_000  # bytes. More would not fit in one X request

    def __init__(self):
        self.x11, self.lock, self.text = ctypes.CDLL("libX11.so.6"), threading.Lock(), b""
        for name, result in (("XOpenDisplay", c_void_p), ("XDefaultRootWindow", c_ulong),
                             ("XCreateSimpleWindow", c_ulong), ("XInternAtom", c_ulong)):
            getattr(self.x11, name).restype = result
        self.display = c_void_p(self.x11.XOpenDisplay(None))
        if not self.display:
            raise SystemExit("could not open the desktop's display")
        root = c_ulong(self.x11.XDefaultRootWindow(self.display))
        self.window = c_ulong(self.x11.XCreateSimpleWindow(self.display, root, 0, 0, 1, 1, 0,
                                                           c_ulong(0), c_ulong(0)))
        self.clipboard, self.targets, self.atom, *self.kinds = (
            self.x11.XInternAtom(self.display, name, 0) for name in
            (b"CLIPBOARD", b"TARGETS", b"ATOM", b"UTF8_STRING", b"text/plain;charset=utf-8"))
        self.x11.XSync(self.display, 0)
        threading.Thread(target=self.run, daemon=True).start()

    def put(self, text):
        data = text.encode()
        if len(data) > self.LIMIT:
            print("the clipboard is too large to paste", file=sys.stderr, flush=True)
            return
        with self.lock:
            self.text = data
            self.x11.XSetSelectionOwner(self.display, c_ulong(self.clipboard), self.window,
                                        c_ulong(0))
            self.x11.XSync(self.display, 0)  # before the key press that pastes it
            self.answer()  # XSync may have read events, and run() would not notice those

    def run(self):
        connection = self.x11.XConnectionNumber(self.display)
        while True:
            select.select([connection], [], [])
            with self.lock:
                self.answer()

    def answer(self):
        event = Event()
        while self.x11.XPending(self.display):
            self.x11.XNextEvent(self.display, byref(event))
            if event.type == 30:  # SelectionRequest
                self.reply(event.request)
        self.x11.XFlush(self.display)

    def reply(self, asked):
        place = asked.property or asked.target  # old programs name no property
        if asked.target == self.targets:
            offered = (c_ulong * 3)(self.targets, *self.kinds)
            kind, size, data, count = self.atom, 32, offered, len(offered)
        elif asked.target in self.kinds:
            kind, size, data, count = asked.target, 8, self.text, len(self.text)
        else:
            place = 0  # refused
        if place:
            self.x11.XChangeProperty(self.display, c_ulong(asked.requestor), c_ulong(place),
                                     c_ulong(kind), size, 0, data, count)
        event = Event(notify=SelectionNotify(31, 0, 1, self.display, asked.requestor,
                                             asked.selection, asked.target, place, asked.time))
        self.x11.XSendEvent(self.display, c_ulong(asked.requestor), 0, c_long(0), byref(event))


class Viewer(desktop.InputFilter):
    """One connected viewer. Its input goes to the seat, so there is nothing to pass on."""
    SHIFTS = {0xffe1, 0xffe2}
    CONTROLS = {0xffe3, 0xffe4}
    INSERT = 0xff63

    def __init__(self, seat, client, used=None, clipboard=None):
        super().__init__(lambda: False)
        self.seat, self.client, self.used = seat, client, used
        self.held, self.pressed, self.wants, self.full, self.cursor = {}, 0, False, True, False
        self.wake = threading.Condition()
        self.clipboard, self.copied = clipboard, None

    def filter(self, message):
        kind = message[0]
        if kind == 0 and message[4:17] != PIXELS[:13]:
            raise ValueError("the viewer asked for other colours")
        if kind == 2:
            count = struct.unpack_from(">H", message, 2)[0]
            self.cursor = CURSOR in struct.unpack_from(f">{count}i", message, 4)
        elif kind == 3:
            with self.wake:
                self.wants, self.full = True, self.full or not message[1]
                self.wake.notify()
        elif kind in (4, 255):
            self.type(*(struct.unpack(">xB2xI", message) if kind == 4
                        else struct.unpack(">2xHI4x", message)))
        elif kind == 5:
            self.point(message[1] & 0x7f, *struct.unpack_from(">HH", message, 2))
        elif kind == 6 and struct.unpack_from(">i", message, 4)[0] >= 0:
            self.copied = message[8:].decode("latin-1")  # what the protocol uses
        return b""

    def paste(self):
        """Pass on what the user copied. Only now, because the viewer sends everything they copy,
        such as passwords, and any program on the desktop can read its clipboard."""
        if self.copied and self.clipboard:
            self.clipboard.put(self.copied)
        self.copied = None

    def check_shortcut(self, sym):
        held = set(self.held)
        control = held & self.CONTROLS
        if control and sym in map(ord, "vV") or held & self.SHIFTS and sym == self.INSERT:
            self.paste()
        elif control and sym in map(ord, "cCxX"):
            self.copied = None  # the macro's own text is newer

    def point(self, buttons, x, y):
        self.seat.move(x, y)
        if buttons:
            self.note_use()
        if buttons & ~self.pressed & 4:  # the right button, whose menu can have Paste
            self.paste()
        for bit in range(7):
            if (buttons ^ self.pressed) >> bit & 1:
                self.seat.button(bit + 1, buttons >> bit & 1)
        self.pressed = buttons

    def type(self, down, sym):
        if down:
            self.note_use()
            self.check_shortcut(sym)
        # Revolution Macro's hotkeys have to come from the main keyboard.
        main = sym in self.KEYS
        if not down:
            if sym in self.held:
                self.seat.key(self.held.pop(sym), False, main)
            return
        code, shifted = self.seat.codes.get(sym, (None, False))
        if code is None:
            return
        shift = self.seat.codes[0xffe1][0]
        # The viewer sends the character, which may need Shift here and not on the user's layout.
        extra = shifted and not self.SHIFTS & set(self.held) and sym not in self.SHIFTS
        if extra:
            self.seat.key(shift, True)
        self.seat.key(code, True, main)
        if extra:
            self.seat.key(shift, False)
        self.held[sym] = code

    def note_use(self):
        """Let the app tell a macro that the user stopped from one that stopped by itself."""
        if self.used:
            self.used.touch()

    def let_go(self):
        for sym in list(self.held):
            self.type(False, sym)
        for bit in range(7):
            if self.pressed >> bit & 1:
                self.seat.button(bit + 1, False)
        self.pressed = 0

    def send_pictures(self):
        width, height = self.seat.area[2:]
        before = None
        try:
            while True:
                with self.wake:
                    self.wake.wait_for(lambda: self.wants)
                picture = self.seat.picture()
                if picture and (self.full or picture != before):
                    self.wants = self.full = False
                    parts = [struct.pack(">HHHHi", 0, 0, width, height, RAW) + picture]
                    if self.cursor:
                        # Invisible, so that the viewer shows the user's own.
                        parts.append(struct.pack(">HHHHi", 0, 0, 1, 1, CURSOR) + bytes(5))
                        self.cursor = False
                    self.client.sendall(struct.pack(">BxH", 0, len(parts)) + b"".join(parts))
                    before = picture
                time.sleep(1 / RATE)
        except OSError:
            pass  # it left

    def serve(self, title):
        with self.client:
            try:
                # Version, no password, accepted, then the size, colours and title.
                self.client.sendall(b"RFB 003.008\n")
                self.read_until(2)
                self.client.sendall(b"\1\1")
                self.read_until(1)
                self.client.sendall(bytes(4))
                self.read_until(0)
                self.client.sendall(struct.pack(">HH", *self.seat.area[2:]) + PIXELS
                                    + struct.pack(">I", len(title)) + title)
                threading.Thread(target=self.send_pictures, daemon=True).start()
                self.feed(b"")
                while data := self.client.recv(1 << 16):
                    self.feed(data)
            except (OSError, ValueError) as e:
                print(f"viewer connection ended: {e}", file=sys.stderr, flush=True)
            finally:
                self.let_go()

    def read_until(self, left):
        """Read what the viewer sends before its first message, up to this many parts left."""
        while len(self.greeting) > left:
            data = self.client.recv(1)
            if not data:
                raise ConnectionError("it left early")
            self.feed(data)


def main(sock, title, *area):
    seat, clipboard = Seat(*map(int, area)), Clipboard()
    Path(sock).unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(sock)
        server.listen()
        while True:
            viewer = Viewer(seat, server.accept()[0], Path(sock).with_name("used"),
                            clipboard)
            threading.Thread(target=viewer.serve, args=(title.encode(),), daemon=True).start()


if __name__ == "__main__":
    main(*sys.argv[1:])
