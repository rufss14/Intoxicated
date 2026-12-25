<div align="center">
  <img src="data/org.intoxicated.Intoxicated-512.png" alt="Intoxicated logo" width="150">
  <h1>Intoxicated</h1>
  <p>Run several <a href="https://sober.vinegarhq.org">Sober</a> (Roblox on Linux) instances side by side,<br>
  each with its own login, and hide any of them on a desktop of its own.</p>
</div>

![Main window with four instances and the Play menu open](docs/images/main-window.png)

> [!WARNING]
> **Your accounts are at risk.** Sober does not support multiple instances, and its FAQ says Roblox
> considers the practice malicious. Macros can get accounts moderated too. Intoxicated deliberately
> gets around Sober's single-instance check, which may conflict with Sober's license agreement. It
> does not patch Sober or read its memory.

## Features

- **Separate logins.** Every instance has its own Roblox account, settings and logs.
- **Separate desktops.** Run an instance hidden, with its own pointer and keyboard. Look at it
  through a window when you want, or through a live preview in the app.
- **[Revolution Macro](#revolution-macro-for-bee-swarm-simulator) support** for Bee Swarm
  Simulator, without giving up your mouse.
- Start or stop everything, a selection, or a saved group.
- Sober's settings, frame-rate limit, low-resource mode, and CPU and memory limits per instance.
- Choose which instance opens a link from the Roblox website.
- Status, CPU, memory and session time, and a notification when an instance closes unexpectedly.
- Macro performance mode, session summary, and notifications when the macro stops by itself.
- Problem reports without login details or names.
- Mute one game or set its volume without touching your other sound. This needs `pactl`.
- Tray icon, log viewer that hides login details, file repair and a
  [command line](docs/user-guide.md#command-line).

## Install

Intoxicated is developed on Arch Linux with Hyprland. Other distributions should work if they have
these programs:

| Needed for | Programs |
|---|---|
| Everything | [Sober](https://flathub.org/apps/org.vinegarhq.Sober), `pasta`, Python 3.10 or newer, PyGObject, GTK 4, libadwaita 1.6 or newer |
| Separate desktops | sway, Xwayland, openbox, wayvnc, TigerVNC, xrandr, xdotool |
| Usage figures and limits | systemd |

On Arch:

```bash
flatpak install flathub org.vinegarhq.Sober
sudo pacman -S --needed passt python-gobject gtk4 libadwaita
sudo pacman -S --needed sway xorg-xwayland openbox wayvnc tigervnc xorg-xrandr xdotool  # separate desktops
```

Then, in a copy of this repository:

```bash
./install.sh          # installs or updates, for this user only
./install.sh remove   # uninstalls, and keeps your instances
```

On Arch, `packaging/aur/PKGBUILD` builds a package instead, with `makepkg -si` in that folder.

After an update, quit Intoxicated from its menu or the tray and open it again. Closing the window
only hides it.

## Quick start

1. Start Sober once by itself, so it downloads Roblox. New instances copy those files.
2. Open **Intoxicated**, choose **New Instance** and name it.
3. Press **Play** and log in. The login stays in that instance.
4. Repeat for each account, then use **Start All**.

The [user guide](docs/user-guide.md) covers everything else.

## Revolution Macro for Bee Swarm Simulator

[Revolution Macro](https://github.com/nosyliam/revolution-macro) normally takes over your mouse,
keyboard and screen. With Intoxicated it plays Bee Swarm Simulator on a hidden desktop while you use
your computer.

1. Install the macro yourself from its [releases](https://github.com/nosyliam/revolution-macro/releases).
   This repository contains no macro files.
2. On an instance's page, turn on **Separate desktop** and **Also start Revolution Macro**.
3. Press **Play**, then press **Start** in the macro's window. It opens the game itself.

**[Full setup guide, limits and problems](docs/revolution-macro.md)**

<img src="docs/images/instance-page.png" alt="Instance page with a live preview and the macro option" width="620">

*Screenshots use made-up accounts. The preview shows our logo in place of a game.*

## How it works

```mermaid
flowchart LR
  app[Intoxicated] --> a & b
  subgraph a [Instance in a normal window]
    n1[Private network] --> s1[Sober with its own home folder]
  end
  subgraph b [Instance on a separate desktop]
    d[Hidden sway and Xwayland] --> n2[Private network] --> s2[Sober with its own home folder]
    d --> m[Revolution Macro, optional]
  end
  d -. preview and viewer .-> app
```

- **Separate home folders** keep logins, settings and logs apart.
- **Private networks.** Sober finds other instances through a fixed local port. `pasta` gives each
  instance its own network with internet access, so each one has that port to itself.
- **Hidden desktops.** Sway runs without a screen and hosts one Xwayland display. It keeps drawing
  when nobody looks, and its pointer and keyboard are not yours. The viewer connects through a
  socket on your computer, so no network port is open.
- **Two pointers.** The macro has one, and you get another for its window. While the macro plays,
  Intoxicated drops your input to the game.

It is not a security sandbox. [Architecture](docs/architecture.md) has the details and the reasons.

## Privacy

Instances are stored in `~/.local/share/intoxicated`. That folder contains your logins, so treat it
like a password. Intoxicated never reads the login cookies. Its only own network requests fetch avatar
pictures from Roblox, and you can turn those off.

## Credits

- [Sober](https://sober.vinegarhq.org) by [VinegarHQ](https://github.com/vinegarhq), which runs Roblox
  on Linux.
- [Withdrawal](https://github.com/dim-ghub/Withdrawal) by dim-ghub, the multi-instance launcher
  for Sober that inspired this one. Intoxicated does not use its code.
- [Revolution Macro](https://github.com/nosyliam/revolution-macro) by nosyliam, the Bee Swarm Simulator
  macro.

Intoxicated is an unofficial project. It is not affiliated with or endorsed by Roblox, VinegarHQ,
Revolution Macro or Withdrawal.

## License

[MIT](LICENSE). It covers Intoxicated only, not Sober or Revolution Macro.
See [Contributing](CONTRIBUTING.md) to help.
