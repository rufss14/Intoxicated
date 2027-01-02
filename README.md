<div align="center">

<img src="data/org.intoxicated.Intoxicated-512.png" alt="Intoxicated logo" width="140">

# Intoxicated

**Play several Roblox accounts at the same time on Linux.**

Each account gets its own window and its own login.

[![Tests](https://github.com/rufss14/Intoxicated/actions/workflows/tests.yml/badge.svg)](https://github.com/rufss14/Intoxicated/actions/workflows/tests.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-8b3dff)](LICENSE) ![Platform: Linux](https://img.shields.io/badge/platform-Linux-8b3dff) ![Built with an LLM](https://img.shields.io/badge/built%20with-an%20LLM-8b3dff)

[Install](#install) · [First start](#first-start) · [User guide](docs/user-guide.md) · [Problems](docs/user-guide.md#troubleshooting)

<img src="docs/images/main-window.png" alt="Intoxicated with four Roblox accounts, each with its own Play button" width="850">

</div>

> [!WARNING]
> **Your accounts can get banned.** Roblox does not want people to run several accounts at once, and the
> programs that Intoxicated uses do not support it. [Read the risks](#risks) first, and do not use an account
> that you cannot afford to lose.

## What it does

| | |
|---|---|
| 👥 **One card for each account** | Log in once per account. Then press Play, or start them all together. |
| 📥 **Tuck Away** | On Hyprland, hide a game's window and bring it back with one button. |
| 🫥 **Hidden desktops** | Run a game out of sight, with its own mouse and keyboard. Yours stay free. |
| 📺 **Live previews** | See what every hidden game is doing, without opening it. |
| 🎚️ **Limits** | Set the frame rate, processor and memory for each account. |
| 🔇 **Sound** | Mute one game, or turn it down, without touching the others. |
| 🔗 **Links** | Press Play on the Roblox website and choose which account joins. |

### Four hidden desktops, all live

<img src="docs/images/all-desktops.png" alt="Live pictures of four hidden desktops, each showing the Roblox login screen" width="850">

*Four real copies of Roblox running together, before logging in.*

### Everything about one account on one page

<img src="docs/images/instance-page.png" alt="The page of one account, with a live picture of its hidden desktop" width="620">

## Install

**1. Install the programs it needs.** On Arch Linux:

```bash
yay -S nightcap-bin
sudo pacman -S --needed git passt python-gobject gtk4 libadwaita
```

For hidden desktops, also:

```bash
sudo pacman -S --needed sway xorg-xwayland openbox wayvnc tigervnc
```

**2. Install Intoxicated.**

```bash
git clone https://github.com/rufss14/Intoxicated.git
cd Intoxicated
./install.sh
```

**Intoxicated** is now in your app menu.

<details>
<summary><b>Other distributions</b></summary>
<br>

It is made on Arch Linux with Hyprland. Others should work if they have these programs, but are not tested:

| For | Programs |
|---|---|
| Everything | [Nightcap](https://github.com/CoderDayton/nightcap), `pasta`, Python 3.10 or newer, PyGObject, GTK 4, libadwaita 1.6 or newer |
| Hidden desktops | sway, Xwayland, openbox, wayvnc, TigerVNC |
| Limits and usage figures | systemd |
| Muting and volume | `pactl` |

Install Nightcap as a normal package or program. Its Flatpak and AppImage do not work here.

</details>

<details>
<summary><b>Update or uninstall</b></summary>
<br>

```bash
git pull && ./install.sh   # update
./install.sh remove        # uninstall, and keep your accounts
```

After an update, quit Intoxicated from its menu or the tray and open it again. Closing the window only hides it.

</details>

## First start

1. Open **Nightcap** once, so that it downloads Roblox. Then close it.
2. Open **Intoxicated** and press **New Instance**. An instance is one account.
3. Press **Play** and log in to Roblox.
4. Do the same for your other accounts.

From then on, **Start All** opens every account. To hide a game, press the arrow beside **Play** and choose
**Play on a Hidden Desktop**.

## Nightcap or Sober?

Both are programs that run Roblox on Linux. Intoxicated starts one of them for each account.

| | [Nightcap](https://github.com/CoderDayton/nightcap) | [Sober](https://sober.vinegarhq.org) |
|---|---|---|
| **Several accounts at once** | ✅ Yes | ❌ Only one |
| **State** | ✅ Recommended | ⚠️ Unstable here |

**Why not Sober?** Earlier versions used only Sober. When two ran together, one crashed after one to four
minutes, and we could not fix that. So new accounts use Nightcap. You can change this under **Run with** on an
account's page.

**What is tested?** Four copies of Nightcap ran together for seven minutes without a crash, on Roblox's
login screen. Long sessions inside games are not tested yet. Please
[tell us](CONTRIBUTING.md#reporting-a-bug) how it goes.

<details>
<summary><b>I already use Intoxicated with Sober. What now?</b></summary>
<br>

Nothing changes until you want it to. Your accounts keep Sober and stay logged in. To run several together,
install Nightcap and open it once. Then set **Run with** to **Nightcap** on each account's page, press **Play** and
log in once. Your Sober login is kept, in case you change back.

</details>

## Risks

- **Roblox can act against your accounts.** Nightcap's FAQ says that running several means working around
  Roblox's restrictions, which can get an account suspended. Sober's FAQ says that Roblox considers it
  malicious.
- **Intoxicated gets around a check.** Nightcap and Sober both refuse to run twice. Intoxicated deliberately gets
  around that, which may conflict with Sober's license agreement. It does not modify either program.
- **Nightcap tells Roblox that your computer is a Windows 11 PC.** That is its own default.
- **It is not a security sandbox.** Keep `~/.local/share/intoxicated` private, because it holds your logins.

Intoxicated never reads your login cookies. The only thing it gets from the internet itself is avatar pictures
from Roblox, and you can turn that off.

## How it works

Nightcap allows one game at a time. Intoxicated gives every game a small world of its own, so they do not see
each other:

```mermaid
flowchart LR
  app([Intoxicated]) --> a & b & c
  subgraph a [Account 1]
    a1[Own files<br>Own network] --> a2[Roblox]
  end
  subgraph b [Account 2]
    b1[Own files<br>Own network] --> b2[Roblox]
  end
  subgraph c [Account 3, hidden]
    c1[Own files<br>Own network<br>Own desktop] --> c2[Roblox]
  end
```

The [architecture page](docs/architecture.md) has the details, and there is a
[command line](docs/user-guide.md#command-line) too.

## Built with an LLM

The code, tests and documentation of this project are written with an LLM (Claude, by Anthropic), directed by
[rufss14](https://github.com/rufss14). LLMs make mistakes. If you want to be sure what it does with your
accounts, read the code first: it is plain Python, with no build step.

Found a mistake? [Open an issue](https://github.com/rufss14/Intoxicated/issues), or see
[how to help](CONTRIBUTING.md).

## Credits

- [Nightcap](https://github.com/CoderDayton/nightcap) by CoderDayton, based on
  [Mocktail](https://github.com/komaruworld/mocktail), and [Sober](https://sober.vinegarhq.org) by
  [VinegarHQ](https://github.com/vinegarhq). They run Roblox on Linux.
- [Withdrawal](https://github.com/dim-ghub/Withdrawal) by dim-ghub, the launcher that inspired this one.
  Intoxicated does not use its code.

Unofficial project. Not affiliated with or endorsed by Roblox, Nightcap, VinegarHQ, Withdrawal or Anthropic.
[MIT license](LICENSE), for Intoxicated only.
