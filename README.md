<div align="center">
  <img src="data/org.intoxicated.Intoxicated-512.png" alt="Intoxicated logo" width="150">
  <h1>Intoxicated</h1>
  <p>Run several Roblox accounts side by side on Linux, with
  <a href="https://github.com/CoderDayton/nightcap">Nightcap</a>.<br>
  Each has its own login, and you can hide any of them on a desktop of its own.</p>
</div>

![Main window with four instances and the Play menu open](docs/images/main-window.png)

> [!WARNING]
> **Your accounts are at risk.** Neither Nightcap nor Sober supports multiple instances. Nightcap's FAQ says
> that they mean working around Roblox's restrictions, which can get your account suspended. Sober's FAQ says
> that Roblox considers them malicious. Intoxicated deliberately gets around both programs' single-instance
> checks, which may conflict with Sober's license agreement. It does not patch either program or read its
> memory. Nightcap also tells Roblox that your computer is a Windows 11 PC, which is its own default.

## Now with Nightcap

Intoxicated used to run every instance with [Sober](https://sober.vinegarhq.org). With two Sobers running, one
of them crashed after one to four minutes, and we found no way to prevent it. So Intoxicated now runs
instances with Nightcap, another program that runs Roblox on Linux. You can still choose Sober.

| | Nightcap | Sober |
|---|---|---|
| Use it for | **Several accounts at once** | One account, if you prefer Sober |
| Runs together | Any number | One at a time. A second one is refused |
| State | Recommended, and what new instances use | **Unstable in Intoxicated** |

Choose under **Run with** on an instance's page. Each program keeps a login of its own, so changing back and
forth loses nothing.

**What is tested:** two instances with Nightcap ran side by side for seven minutes on Roblox's login screen.
Longer sessions inside games are not tested yet. Please [report](CONTRIBUTING.md#reporting-a-bug) how it goes.

### Upgrading from a version with only Sober

Your instances stay, and they keep using Sober with the login they have. To run several together:

1. Install Nightcap and start it once by itself, so it downloads Roblox.
2. Open an instance in Intoxicated and set **Run with** to **Nightcap**.
3. Press **Play** and log in once. Repeat for the others.

Revolution Macro support has moved to a separate version,
[Intoxicated-Revolution](https://github.com/rufss14/Intoxicated-Revolution). It uses the same instances and
installs in place of this one.

## Features

- **Separate logins.** Every instance has its own Roblox account, settings and logs.
- **Separate desktops.** Run an instance hidden, with its own pointer and keyboard. Look at it
  through a window when you want, or through a live preview in the app.
- Start or stop everything, a selection, or a saved group.
- Frame-rate, CPU and memory limits per instance.
- Choose which instance opens a link from the Roblox website.
- Status, CPU, memory and session time, and a notification when an instance closes unexpectedly.
- Mute one game or set its volume without touching your other sound. This needs `pactl`.
- Problem reports without login details or names.
- Tray icon, log viewer that hides login details, file repair and a
  [command line](docs/user-guide.md#command-line).

<img src="docs/images/instance-page.png" alt="Instance page with a live preview of its desktop" width="620">

*Screenshots use made-up accounts. The preview shows our logo in place of a game.*

## Install

Intoxicated is developed on Arch Linux with Hyprland. Other distributions should work if they have
these programs:

| Needed for | Programs |
|---|---|
| Everything | [Nightcap](https://github.com/CoderDayton/nightcap), `pasta`, Python 3.10 or newer, PyGObject, GTK 4, libadwaita 1.6 or newer |
| Separate desktops | sway, Xwayland, openbox, wayvnc, TigerVNC |
| Usage figures and limits | systemd |
| Sober, optional | [Sober](https://flathub.org/apps/org.vinegarhq.Sober) from Flathub |

On Arch:

```bash
yay -S nightcap-bin
sudo pacman -S --needed passt python-gobject gtk4 libadwaita
sudo pacman -S --needed sway xorg-xwayland openbox wayvnc tigervnc  # separate desktops
```

Then, in a copy of this repository:

```bash
./install.sh          # installs or updates, for this user only
./install.sh remove   # uninstalls, and keeps your instances
```

On Arch, `packaging/aur/PKGBUILD` builds a package instead, with `makepkg -si` in that folder.

After an update, quit Intoxicated from its menu or the tray and open it again. Closing the window
only hides it.

Nightcap has to be installed as a normal package or program. Its Flatpak and AppImage are not used.

## Quick start

1. Start Nightcap once by itself, so it downloads Roblox. New instances copy those files.
2. Open **Intoxicated**, choose **New Instance** and name it.
3. Press **Play** and log in. The login stays in that instance.
4. Repeat for each account.

The [user guide](docs/user-guide.md) covers everything else.

## How it works

```mermaid
flowchart LR
  app[Intoxicated] --> a & b
  subgraph a [Instance in a normal window]
    n1[Private network] --> s1[Nightcap with its own home folder]
  end
  subgraph b [Instance on a separate desktop]
    d[Hidden sway and Xwayland] --> n2[Private network] --> s2[Nightcap with its own home folder]
  end
  d -. preview and viewer .-> app
```

- **Separate home folders** keep logins, settings and logs apart.
- **Private networks.** `pasta` gives each instance its own network with internet access, so they
  cannot reach each other or programs on your computer.
- **Private runtime folders.** Nightcap finds other instances through a lock file in `/run/user`, so
  each instance gets a folder of its own there.
- **Hidden desktops.** Sway runs without a screen and hosts one Xwayland display. It keeps drawing
  when nobody looks, and its pointer and keyboard are not yours. The viewer connects through a
  socket on your computer, so no network port is open.

It is not a security sandbox. [Architecture](docs/architecture.md) has the details and the reasons,
including [why only one Sober can run](docs/architecture.md#why-only-one-sober-can-run).

## Privacy

Instances are stored in `~/.local/share/intoxicated`. That folder contains your logins, so treat it
like a password. Intoxicated never reads the login cookies. Its only own network requests fetch avatar
pictures from Roblox, and you can turn those off.

## Credits

- [Nightcap](https://github.com/CoderDayton/nightcap) by CoderDayton, based on
  [Mocktail](https://github.com/komaruworld/mocktail), which runs Roblox on Linux.
- [Sober](https://sober.vinegarhq.org) by [VinegarHQ](https://github.com/vinegarhq), which runs Roblox
  on Linux.
- [Withdrawal](https://github.com/dim-ghub/Withdrawal) by dim-ghub, the multi-instance launcher
  for Sober that inspired this one. Intoxicated does not use its code.

Intoxicated is an unofficial project. It is not affiliated with or endorsed by Roblox, Nightcap, VinegarHQ
or Withdrawal.

## License

[MIT](LICENSE). It covers Intoxicated only, not Nightcap or Sober.
See [Contributing](CONTRIBUTING.md) to help.
