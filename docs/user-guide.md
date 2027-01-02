# User guide

## First steps

1. Start Nightcap once by itself, so it downloads Roblox. New instances copy those files.
2. In Intoxicated, choose **New Instance** and name it after the account.
3. Press **Play** and log in. The login stays in that instance.
4. Repeat for each account, then use **Start All**.

Each new instance starts with a copy of your Roblox files, about 360 MB when this
was written, and grows as you play.

## Nightcap or Sober

Choose under **Run with** on an instance's page. New instances use Nightcap if it is installed.

| | Runs together | |
|---|---|---|
| **Nightcap** | Any number | Use this for several accounts at once |
| **Sober** | One at a time | Unstable: with two, one crashes after one to four minutes |

One Sober may run beside Nightcaps, but that is hardly tested. Each program keeps a login and settings of
its own. After a change you log in again, and changing back brings the
earlier login back. Stop the instance, and its hidden desktop, before you change it.

Instances from a version of Intoxicated that only had Sober keep using Sober. To run several of them
together, change them to Nightcap. If you press **Start All** with more than one on Sober, only the first
one starts, and a message names the others.

**Settings.** New instances copy the settings of your own Nightcap or Sober, never its login. Sober's
settings are on the instance's page. Nightcap has a settings window of its own; to change them for one
instance, stop it and edit `home/.config/mocktail/config.yaml` in the instance's folder. Set the frame rate
limit in Intoxicated instead. **Re-copy Roblox files** also brings an instance your own Nightcap's newer
version of Roblox.

## Your list

**Pin** a card with the button in its corner to keep it first. The button beside Search sorts by
name, last played or running. **Help** (F1) explains each way to play.

**Activity** on an instance's page charts the hours played on each of the last 14 days. It counts
from this version on: earlier playtime has no dates.

## Status

| Status | Meaning |
|---|---|
| Ready | Set up and not running |
| Running | Running now |
| Needs setup | Never got past the first start |
| Closed unexpectedly | Ended without a normal exit. Open the instance to see why, with **View Log** |

Hold the pointer over a card to see its full names and notes.

The top of the window says how many of the instances shown are running, and what they use. The top of an
instance's page says how it is doing, with its playtime and disk use.

## Ways to play

**Play** starts an instance the way you chose last, under **How Play starts it** on its page:

| Way | What happens | Use it for |
|---|---|---|
| **Normal Window** | The game opens on your screen | The account you are playing |
| **Tucked Away** | The window goes to a hidden Hyprland workspace. A button on the card brings it back | Accounts that should stay logged in and run smoothly |
| **Hidden Desktop** | The game gets a screen, pointer and keyboard of its own | Nothing it does may reach your desktop |

Tucked Away needs Hyprland, and shares your mouse and keyboard when shown. The first start of an
instance stays on screen, so that you can log in.

The arrow beside Play has the other ways, and joining a Roblox link. While the instance runs, the arrow also
offers to view its desktop or restart the game.

## Sound

Set **Game volume** or **Mute** on the instance page. You can also mute from the tray menu, the arrow
beside Play, All Desktops or the enlarged preview. It stays muted, also
after a restart, until you unmute it. Your other sound is not affected. This needs `pactl`.

## Links

**Join with a Link…** can save a link under a name, for example a private server. Saved links then
appear behind the arrow and on the instance page. A private server link lets anyone join, so they are never put in reports.

## When something goes wrong

**Report Problem…** on the instance page saves a zip file with logs, settings and two
pictures of the game. Make it while the problem is there. Login details, names and links are taken
out of the text, but the pictures show whatever is on the game's screen, so look at them before you
share it. Nothing is sent.

`intoxicated check` shows which needed programs are missing.

## Settings

Click a card to open an instance. Stop it before changing its settings.

- **Graphics quality:** Roblox's own setting, from automatic to level 10. It appears once Roblox has saved
  its settings, after the first start.
- **Frame rate limit:** Roblox's own *Maximum Frame Rate*. New instances inherit it, but
  only from their second start, because Roblox creates its settings file during the
  first. You can also change it in Roblox's in-game menu.
- **Low-resource mode**, only for Sober: switches to performance graphics and restores your earlier
  choice when turned off.
- **Apply to All:** copies the frame rate limit to every other stopped instance, and Sober's settings to
  those with Sober. Resource limits are not copied.
- **Processor threads:** the number of processor threads the instance may use.
- **Memory:** slows the instance down above the limit rather than closing it.
  Below 2 GiB may stutter.

Limits apply at the next start. The keyring option (`use_libsecret`) of Nightcap and Sober is turned
off in new instances, because a shared keyring could mix up logins.

## Hidden desktops

Choose **Hidden Desktop** to run an instance on a hidden 1920x1080 desktop. It has its own
pointer and keyboard, so nothing on it takes focus from your windows. It keeps running
while you are not looking at it.

- **View** on the instance page shows it in a window. So do the screen button on the card and
  the tray menu, while the desktop is open. Closing that window stops nothing.
- A **live picture** of the desktop replaces the avatar on the card and appears on the instance
  page. Click it to see it as large as the app's window. **Save Screenshot** is on the page too.
- **Hide Preview**, the button on the picture, turns the pictures off for that instance and saves the
  work of making them. **Live previews** in Preferences does so for all of them.
- **Stop** beside View closes everything on the desktop, including the game. The main Stop button
  only stops the game, and the desktop keeps using memory. A bar at the top of the window then
  offers to stop it.
- **Desktop size** 1280 × 720 is lighter than 1920 × 1080.
- **Show All Desktops**, in the main window's header, appears when two or more desktops are open.
- The desktop draws at your frame rate limit, or 60 FPS if that is lower. Raising the limit makes
  View smoother and costs more processor. Press F8 in View for full screen.
- View is a remote picture, so turning the camera is awkward. Use Tucked Away if you can.
- There is no shared clipboard, so you cannot paste into the window that View opens.
- Stop the desktop before renaming or deleting the instance, or changing the option.
- If programs are missing, the option is greyed out and the command to install them is below it.

It keeps programs from opening on your desktop by accident. It is not a security sandbox:
they can still use your files and devices as far as their own permissions allow.

`intoxicated desktop exec alt1 -- command` runs another program there. The program gets the
instance's folder as its home folder, so it has separate settings and can read that login.
Give it a command that stays in the foreground: when the command exits, everything it
started closes too.

## Groups

Press the tick button in the header, select instances, then **Save as Group**. Choosing
a group, above the cards, makes Start All and Stop All act on that group only. Rename a group, change
its members or remove it in Preferences.

## Website links

Turn on **Open Roblox links** in Preferences to choose an instance when you press Play on
the Roblox website. This needs Intoxicated to be installed. Your previous link handler
comes back when you turn it off or uninstall.

Website links contain a login ticket for your browser's account. Intoxicated removes it,
so the instance uses its own login. A running instance has to restart to join.

## Keyboard

| Keys | Action |
|---|---|
| Ctrl+N | New instance |
| Ctrl+F | Search |
| Ctrl+A | While selecting, select all shown |
| Escape | Clear the search, or leave selection |
| F1 | Help |
| Ctrl+, | Preferences |
| Ctrl+Q | Quit |

## Tray

Closing the window keeps Intoxicated in the tray if your desktop has one. The
instances keep running even after you quit Intoxicated.

## Command line

`./install.sh` adds the `intoxicated` command to `~/.local/bin`. Without installing, use
`./intoxicated.py` instead.

```bash
intoxicated list
intoxicated create alt1               # copies settings and Roblox files, never a login
intoxicated run alt1                  # add a quoted Roblox link to join a game
intoxicated stop alt1
intoxicated start-all
intoxicated stop-all
intoxicated restart alt1
intoxicated mute alt1                 # or unmute
intoxicated volume alt1 40            # 0 to 100
intoxicated fps alt1 144              # stopped instances only
intoxicated rename alt1 trading       # stopped instances only
intoxicated duplicate trading alt2    # without the login
intoxicated runtime alt1 sober        # or nightcap; stopped instances only
intoxicated desktop on alt1           # or off; stopped instances only
intoxicated desktop view alt1         # also: start, stop
intoxicated desktop exec alt1 -- xterm
intoxicated delete alt2 --yes         # permanent, including the login
```

Names use letters, digits, `-` and `_`, up to 32 characters, and start with a letter or
digit.

## Files and privacy

Instances are in `~/.local/share/intoxicated/<name>`. That folder contains the account's
login, so treat it like a password.

Intoxicated reads the username, display name and user ID that Roblox stores, never the
login cookies. With **Avatar pictures** on, it sends each user ID to Roblox's thumbnail
service from your normal connection. It makes no other network requests.

The log viewer hides login details, but it works by pattern, so check a log before you
share it. The file on disk, `output.log`, is not filtered.

## Colours

Intoxicated takes its colours from pywal's `~/.cache/wal/colors.json` if you have one, and changes with it.
Without it, it follows the light or dark style of your desktop. Icons come from the *Material Symbols
Rounded* font if it is installed.

## Troubleshooting

| Problem | What to do |
|---|---|
| "Nightcap is already running" | Start every instance from Intoxicated. If it still appears, Nightcap's check may have changed; see [Architecture](architecture.md#nightcap) |
| "There's a frozen instance of this app" | The same for Sober; see [Architecture](architecture.md#sober) |
| Sober closes after one to four minutes, and its log ends with `SL_RESULT_SUCCESS` | Another Sober was running. Use Nightcap for one of them; see [Architecture](architecture.md#why-only-one-sober-can-run) |
| "already uses Sober" | Only one Sober can run. Stop the other one, or change this instance to Nightcap |
| "pasta is not installed" | Install the `passt` package |
| Bee Swarm Simulator stays on "Loading..." | It saw no mouse while it loaded. Join again and keep moving the mouse over the game until it shows |
| Nightcap or Sober did not start | Read the message, then the instance's log |
| Missing textures or slow loading | **Clear cache** on the instance page |
| Roblox is broken in one instance | **Re-copy Roblox files**. Your login is kept |
| Stuck at 60 FPS | Raise the frame rate limit, then check the CPU limit and your monitor's refresh rate |
| Settings are greyed out | Stop the instance first, and its hidden desktop if it has one |
| The app looks unchanged after an update | Quit it from its menu or the tray, then reopen it |

Do not use `flatpak kill` on instances with Sober. Flatpak records the wrong process number for them. Use
Stop.
