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
2. Press **View** beside "Desktop open" to see the game.
3. Set up the macro in its window. Each instance has its own macro settings and sign-in. Signing in
   opens the macro's website in your normal browser. You can paste text into the window with
   Ctrl+V, but not copy text out of it.
4. Press **Start** or F1 in the macro. It joins Bee Swarm Simulator if you have not. You can now close both windows; the game and the macro keep
   running.

While the macro plays:

- Your mouse and keyboard do nothing in the game's window, so you cannot disturb it by accident.
  The macro's window always works, with a pointer of its own.
- **Stop** or F3 gives you control back. Pausing with F2 does not.

Always start the macro from Intoxicated. Started from your app menu, it controls your real mouse.

## Use less power

**Macro performance mode**, under Performance on the instance's page, sets the lowest graphics and
30 FPS. The macro looks at the game 30 times a second at most by default, so it should not need more.
How much this saves depends on your computer. If the macro starts to miss things, turn it off, and
your earlier settings come back.

## Opening the game and changing servers

The macro may open and close the game of its own instance, and open its own website in your
browser. It can open nothing else on your computer:

- Press Start with the game closed or on Roblox's home page, and the macro opens the game itself.
- To change servers, for example for **Vic Hop**, the game closes and opens again. That takes longer
  than changing servers by hand.
- If you stop the game in Intoxicated, the macro cannot open it again until you press Start in the macro
  or Play in Intoxicated.

Opening the game and changing servers work in real use with Sober. Rejoining after a kick is not tested yet.

On [Waydroid](user-guide.md#waydroid), only Roblox closes and opens again. Android keeps running.
After the first time, Roblox stays closed until you press Start, so that the macro can open it with its
own server link. If you opened Roblox yourself, the macro closes it and joins again.

## Nightcap

The macro only knows Sober. On an instance with Nightcap, Intoxicated therefore names the game's window
"Sober" on the hidden desktop, and writes the line about the current server where Sober would. Nothing
in the game or the macro is changed.

**Playing this way is not tested yet.** If the macro does not recognise the game, choose **Sober** under
**Run with** on the instance's page. That has a login of its own.

## Friend messages

When a friend's name pops up, the macro clicks it away and leaves the pointer on the honey counter.
The tooltip there hides the hive's prompt, so the macro does not see that it has a hive. It then
stays on "Game Loaded", resets and walks into walls. On a 1920 × 1080 desktop, Intoxicated moves the
pointer to the middle after a second. It does nothing else in the game.

## Password with Waydroid

When the macro opens on a Waydroid instance, the system asks for your password. Android keeps Roblox's
log private, and the macro needs one line of it: the server that the game is on. RBC Gather compares
that with your main account's server. Without the password, the macro still works alone, but RBC Gather
keeps opening the game again.

## Connecting macros with a relay

Tools such as RBC Gather need the macros on one relay. On one computer, use **Local** mode. The
instance's name is the first part of its macro's identity, so each macro has a different one.

## Problems

| Problem | What to do |
|---|---|
| The macro option is missing | Install the macro, then turn on **Separate desktop** |
| The macro never finds the game | Join Bee Swarm Simulator yourself, then press Start |
| It keeps changing servers and gets nowhere | Restarting the game may be too slow for it. Turn off **Vic Hop** in the macro of that instance |
| The macro window fills a tile on a tiling desktop | Make it float; its size is fixed |
| The macro itself makes mistakes | Ask in the macro's own community. Intoxicated only starts it |
