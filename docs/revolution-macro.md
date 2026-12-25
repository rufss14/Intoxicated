# Revolution Macro and Bee Swarm Simulator

[Revolution Macro](https://github.com/nosyliam/revolution-macro) is a separate program that plays
Bee Swarm Simulator. It needs the mouse, the keyboard and a view of the game, so it normally takes
over your computer. Intoxicated can run it with the game on a hidden desktop instead, so you can
keep working.

> **Your account is at risk.** Roblox can moderate accounts that use macros or multiple instances,
> and Sober's license bans macros. A hidden desktop does not change that and hides nothing from
> Roblox. Do not use an account you cannot afford to lose.

Intoxicated contains no part of Revolution Macro. You install it yourself, from its own developer.

## Set up once

1. Install Intoxicated and the programs for separate desktops, as the [README](../README.md#install)
   describes.
2. Download `RevolutionMacro.flatpak` from the macro's
   [releases](https://github.com/nosyliam/revolution-macro/releases) or from
   [revolutionmacro.com](https://revolutionmacro.com). Its Linux version is a beta. Then:

   ```bash
   flatpak install --user ./RevolutionMacro.flatpak
   ```

3. In Intoxicated, create an instance. Press **Play**, log in to Roblox, then press **Stop**.
4. On the instance's page, turn on **Separate desktop**, then **Also start Revolution Macro**.

![Instance page with both options on](images/instance-page.png)

## Play

1. Press **Play**. The game starts on the hidden desktop, and the macro's window opens on yours.
2. Press **View** beside "Desktop open" to see the game, and join Bee Swarm Simulator.
3. Set up the macro in its window. Each instance has its own macro settings and sign-in.
4. Press **Start** or F1 in the macro. You can now close both windows; the game and the macro keep
   running.

While the macro plays:

- Your mouse and keyboard do nothing in the game's window, so you cannot disturb it by accident.
  In the macro's window only left clicks work.
- **Stop** or F3 gives you control back. Pausing with F2 does not.

Always start the macro from Intoxicated. Started from your app menu, it controls your real mouse.

<!-- SERVER-HOPPING: replace this section if hopping and opening the game are supported. -->
## What does not work

Intoxicated keeps the macro away from your real desktop. That also stops it from starting Sober, so:

- Join the game yourself before you press Start in the macro.
- Turn off **Vic Hop** and anything else that changes servers.
- After a kick, press **Play** again.
<!-- /SERVER-HOPPING -->

## Problems

| Problem | What to do |
|---|---|
| The macro option is missing | Install the macro, then turn on **Separate desktop** |
| The macro never finds the game | Join Bee Swarm Simulator first, then press Start |
| It keeps changing servers and gets nowhere | Turn off **Vic Hop** in the macro of that instance |
| The macro window fills a tile on a tiling desktop | Make it float; its size is fixed |
| The macro itself makes mistakes | Ask in the macro's own community. Intoxicated only starts it |
