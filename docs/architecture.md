# Architecture

Findings here come from watching Sober 1.8.0 from the outside: its files, sockets, logs
and processes. Sober's license bans reverse engineering, so nothing here relies on
disassembly, patching or reading its memory. Keep it that way.

## The single-instance check

Sober listens on `127.0.0.1:55097`. When a second Sober shares the same loopback
interface, one of two things was seen:

- the first instance quits, or
- both run for about 20 seconds, then the second shows "There's a frozen instance of
  this app running in the background".

| Tried | Result |
|---|---|
| Separate `HOME` only | Fails. Files are not how instances find each other |
| `--unshare=ipc` | Fails on its own. Kept as harmless extra isolation |
| `--unshare=network` | Fails. Sober needs the internet to start |
| Private network with internet | Works. Each instance owns its own port 55097 |

Tests must last longer than 20 seconds. A 13-second test once looked like success.

## How an instance is launched

`run()` in `intoxicated.py` builds one nested command:

```text
systemd-run --user --scope     usage figures and limits (skipped without systemd)
  pasta                        private network with internet, no root needed
    unshare --user             maps us back from root to the real user
      flatpak run              Sober, with HOME set to the instance's folder
```

- **pasta options:** `-t/-u/-T/-U none` turn off port forwarding in both directions, and
  `--no-map-gw` keeps the host unreachable through the gateway address.
- **unshare:** pasta makes us root inside its namespace. D-Bus and Flatpak need the real
  user ID, so it is mapped back.
- **Sound:** `PULSE_PROP` gives an instance's sound its own `application.id`. Without it all Sober
  sound looks the same, and `apply_mutes()` could not mute one instance alone.
- **Environment:** `FLATPAK_USER_DIR` and `XAUTHORITY` keep pointing at the real home, so
  per-user Flatpak installs, overrides and X11 still work. The `XDG_*_HOME` variables are
  removed, so they cannot point instances at shared folders.

## Separate desktops

`desktop.py` runs this for each instance that has the option on:

```text
unshare --pid                  killing its child ends everything below
  sway, headless backend       draws without a screen, and reads no input devices
    Xwayland :20 or higher     one X server on the GPU, divided into two screens
    wayvnc, side_screen.py     viewer access through unix sockets, with no network port
unshare ... openbox            with our own config; also one for each "desktop exec" program
```

- **Why headless:** a nested window stops being drawn when its workspace is hidden, which can
  stall the game.
- **Why one X server window:** programs get a normal X display with its own pointer.
- **Why PID namespaces:** Flatpak moves apps out of our systemd scope, and one test program
  was still running after its X server had gone. `--kill-child` alone does not work for sway,
  so `end()` kills the namespace's init.
- **Two screens:** one Xwayland window, wider than sway's only output. `divide()` tells X programs
  about two monitors, so full screen fills only the main one, which wayvnc serves. The small one
  holds Revolution Macro's window, and `side_screen.py` serves it straight from the X server. As a
  second sway output it froze whenever nothing else on the desktop changed.
- **Two pointers:** X11 allows several. The macro moves the main one, and the user gets another with
  its own keyboard on the small screen, so neither disturbs the other. F1 to F3 still go to the main
  keyboard, where the macro looks for its hotkeys. `XIWarpPointer` moves the second pointer because
  XTest would also send raw motion, which can turn a game's camera. Sober ignored short key presses
  while the main pointer was outside the game, so `keep_pointer()` moves it back if a program takes
  it away.
- **Why not x0vncserver:** it knows only the main pointer, and it crashed after some minutes with
  `xcb_xlib_threads_sequence_lost`, so the macro's window vanished. `helper()` also starts our own
  programs again if they end.
- **Input lock:** viewers of the game connect through `gate()`, which drops their input while the file
  `locked` exists. Revolution Macro shares its pointer and keyboard with the user, so a stray
  Shift turned on shift lock. `lock_while()` runs the macro and reads its log for the lines it
  writes when it starts and stops playing. If those lines change, nothing gets locked.
- **Previews:** `serve_preview()` answers each request with an uncompressed picture. The X server
  halves its size on the GPU once or twice, because copying full pictures costs several times more.
  It is a separate process because Xlib ends its process when the X server goes away. The app asks 15
  times a second, 30 for the enlarged view, and only while its window can be seen. While the macro
  plays unseen it asks every five seconds, and compares checksums to spot a frozen game.
- **Macro bridge:** Revolution Macro opens Sober with `flatpak-spawn --host flatpak run
  org.vinegarhq.Sober roblox://placeId=…`, adding `&gameInstanceId=…` to change servers. A running
  Sober cannot take a link, so it first closes it with `flatpak kill`, and it checks for Sober
  with `flatpak ps` and `pgrep`. The real flatpak-spawn needs the session bus, which would let it
  run anything on the host. `macro_bridge.py` puts a stand-in first in the macro's `PATH`, which
  sends the command over a socket. The other side never runs it: it recognises these few commands,
  answers the checks with this instance's PID, and uses `run()` and `stop()` on this instance.
  Anything else fails.
  - Opening waits until Sober ends, as `flatpak run` does.
  - The same link again while Sober runs is a retry, so it does not restart Sober.
  - `stopped-by-user` marks a stop from Intoxicated. The macro may not open Sober again until it
    starts playing anew (`locked` is newer) or the user presses Play.
  - With Sober on Roblox's home page, the macro waited over a minute for the game before it
    reopened Sober. The bridge closes Sober at Start if its log ends on that page.
- **Viewer speed:** 60 FPS, compressed. wayvnc's default is 30 FPS. 120 Hz gave an uneven
  81 FPS and no less delay. Uncompressed frames use less CPU but froze the picture for good while
  the game kept running: neatvnc 1.0.3 keeps its bandwidth estimate in an `int`, and raw frames
  over a local socket pass its limit of 2.1 GB/s.
- **Display number:** chosen by us, after checking for lock files and sockets. Xwayland's own
  `-displayfd` picked `:0` while Hyprland was using it, and replaced its socket.
- **Files:** `$XDG_RUNTIME_DIR/intoxicated/<name>-<hash>/` holds the X password, sockets, logs
  and `state.json`. It is deleted when the desktop stops.
- Sober gets `--nosocket=wayland --socket=x11`, because it prefers Wayland.

A program can still reach the real desktop through `/dev/uinput`, a compositor's control
socket or the session bus (portals, Flatpak's host access), if its permissions include them.
Remove those for each program. Flatpak always allows portals unless it gets `--no-session-bus`.

## Tracking and stopping

pasta also creates a PID namespace, so Flatpak records a PID that means something else on
the host. `flatpak ps` shows `1`, and `flatpak kill` would signal the wrong process.

Instead, the `pid` file stores the host PID of the pasta process and its kernel start
time, which guards against reused PIDs. `stop()` kills pasta's child. That child is the
namespace's init, so the kernel ends everything inside, and pasta then exits.

The process is called `passt.avx2` on some machines, so searching for `pasta` by process
name can miss it.

A session counts as **unexpected** when it ends with no Stop request and no
`clean_exit_success` in the log. Reboots and closed setup windows are not counted.

## Files on disk

```text
~/.local/share/intoxicated/       or $INTOXICATED_DIR
  settings.json                   preferences and groups
  <name>/
    instance.json                 colour, notes, limits, playtime, session state
    pid                           "<host pid> <start time>"
    output.log                    Sober's output, replaced at each start
    home/                         HOME for this Sober
      .var/app/org.vinegarhq.Sober/
        config/sober/config.json                          Sober's settings
        data/sober/cookies                                login: never read or copied
        data/sober/appData/rbx-storage.db                 exists once setup is finished
        data/sober/appData/GlobalBasicSettings_13.xml     Roblox settings, FramerateCap
        data/sober/appData/LocalStorage/appStorage.json   account name and ID
~/.cache/intoxicated/avatars/     avatar pictures, kept for 7 days
```

Missing or invalid values in our JSON files fall back to defaults, so new settings need no
migration.

`SEED` in `intoxicated.py` lists the only paths copied into new instances. Roblox's
settings file does not exist until the first session, so an inherited frame-rate cap waits
in `pending_fps` and is written at a later start.

## Code

| File | Role |
|---|---|
| `intoxicated.py` | Core: instances, launching, stopping, metadata. Also the command line |
| `desktop.py` | Hidden desktops: starting, stopping, viewing, and running programs on them |
| `sober_data.py` | Reads and edits Sober's files: config, frame rate, account, usage, logs, links, avatars |
| `intoxicated_gui.py` | GTK 4 and libadwaita app |
| `tests/screenshots.py` | Takes the pictures in `docs/images` |
| `tray.py` | Tray icon: StatusNotifierItem and DBusMenu over D-Bus, since GTK 4 has no tray API |
| `side_screen.py` | Shows the macro's window to viewers, with a pointer and keyboard of its own |
| `macro_bridge.py` | Lets the macro open and close its own instance's Sober |
| `macro_data.py` | Reads the macro's log and copies its settings |
| `report.py` | Problem reports without private details |
| `packaging/aur/PKGBUILD` | Arch package, built from GitHub |
| `install.sh` | Per-user install and uninstall |

The core and data files do not import GTK.

### Desktop app

- `Window.refresh()` runs every 2 seconds and after each action. It builds a `Data`
  snapshot per instance and updates existing widgets, so focus and menus survive. It leaves
  `settle()` to the working thread while an instance is busy.
- Windows can be as narrow as 360 pixels, and content that needs more is cut off. The GUI test
  checks this at each screenshot.
- Slow work goes through `Window.background()`, which runs it in a thread, marks the
  instances busy and holds the app open until it finishes. Only touch widgets from the main
  thread; use `GLib.idle_add` to get back.
- Stop during a launch adds the name to `cancelled`. `start_many()` checks it before each
  start.

## Tests

- `tests/test_intoxicated.py`: core and data files, in a temporary `HOME`.
- `tests/test_gui.py`: runs the real app in headless sway with a fake `flatpak`, so real pasta
  and systemd scopes are used but Sober never starts. Its tray watches a made-up D-Bus name,
  which keeps the test icon out of the real tray. A `sleep` process stands in for a desktop.

Neither starts Sober, so changes to launching still need a manual run with real, throwaway
instances.

## Roblox links

`clean_link()` rebuilds website links as `roblox://experiences/start?...` with only the
place, server and invite details. The login ticket belongs to the browser's account and
would otherwise be visible in the process list.

- The app uses `HANDLES_COMMAND_LINE`, because `HANDLES_OPEN` would pass the link through
  `GFile`, which can rewrite it.
- The desktop file has no `MimeType` on purpose. Listing it could make Intoxicated the
  default handler without the user asking.

Joining a real game from a website link has not been confirmed yet.

## When Sober updates

The port, log messages, file names and config keys above can all change. Check these first:

1. Start one instance and find its listening port from inside its network, with
   `/proc/<pid>/net/tcp`. Port 55097 appears there as `D739`.
2. Run two throwaway instances for at least 40 seconds and look for `frozen instance` in
   both `output.log` files.
3. Check that `GlobalBasicSettings_13.xml`, `appStorage.json` and `rbx-storage.db` still
   have the same names.
