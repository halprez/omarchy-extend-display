# Extend Display for Omarchy

A bar widget for [Omarchy](https://omarchy.org) that turns the monitors of another Omarchy computer
into **real extra displays** of your own: new screens for your windows, not a mirror. Connect with one
click, disconnect with another, and your windows come back.

![Two borrowed monitors, one of them in portrait](assets/screens.webp)

*Two monitors of a desktop computer, showing the desktop of a laptop next to it.*

## Features

- **Real displays**: each borrowed monitor is a new Hyprland screen with its own workspaces.
- **One or several monitors** at once, landscape or portrait.
- **You decide what you lend**: nothing is shared until you turn it on, monitor by monitor, with its
  resolution, rotation, scale and smoothness. You can let the other computer change them, or not.
- **Placed where you want**: left, right, above or below your own screen, in the order you choose.
- **Asks the first time**: someone has to say yes on the computer that lends its screens.
- **Take it back** whenever you need your monitor.
- **Cleans up after itself**: if the network drops or the picture stops, your windows return and the
  monitors go back to how they were.
- **Keyboard and mouse** of the other computer work on your desktop too, or not: it is a switch.
- **Sets itself up**: *Prepare* shows what is missing on both computers and installs it if you agree.
- Keyboard friendly, follows your Omarchy theme, English and Spanish.

| Not connected | Connected |
|---|---|
| ![Not connected](assets/bar-off.png) | ![Connected](assets/bar-on.png) |

## The panel

![Choosing screens, connected, and lending](assets/panel.png)

From left to right: choosing the screens of another computer, connected to them, and lending your own.

## Install

You need two computers with Omarchy on the same network or [Tailscale](https://tailscale.com), and
SSH access without a password **from the one that uses the screens to the one that lends them**
(Tailscale SSH works). If SSH is not ready, *Prepare* tells you what to do.

On the computer that will **use** the screens:

```bash
omarchy plugin add https://github.com/halprez/omarchy-extend-display.git --enable
~/.config/omarchy/plugins/halprez.extend-display/bin/extend-display-setup
```

The second command is *Prepare*, also a button in the panel when something is missing. It checks both
computers, lists every change and asks once before making any:

- [Sunshine](https://github.com/LizardByte/Sunshine) here, to send the picture. Its general service
  stays off.
- [Moonlight](https://github.com/moonlight-stream/moonlight-qt) and this plugin on the other computer,
  to show it.
- If you use `ufw`, a rule that opens the needed ports only for that computer.

`sudo` may ask for your password in that terminal; the plugin never sees it.

## Usage

1. On the computer that **lends**: open the panel, go to **Lend** and turn on *Lend this screen*.
2. On the computer that **uses** them: open the panel, choose the computer and its screens, and press
   **Connect**.
3. The first time, say **yes** on the computer that lends.

Connecting takes about 10 to 20 seconds.

| On the bar | |
|---|---|
| Click | Open the panel |
| Right click | Connect with the last choices / disconnect |

| In the panel | |
|---|---|
| `↑` `↓` | Move |
| `←` `→` | Change the value |
| `Enter` | Choose |
| `Del` | Back to the default value |

### Keybinding

To connect and disconnect with a key, in `~/.config/hypr/bindings.lua`:

```lua
o.bind("SUPER + ALT + E", "Extend Display", "~/.config/omarchy/plugins/halprez.extend-display/bin/extend-display toggle")
```

To open the panel instead, use `omarchy-shell halprez.extend-display toggle`.

### Commands

`bin/extend-display`, in the plugin folder:

```
extend-display connect | disconnect | toggle   Use the chosen screens, or stop
extend-display server <host>                   Choose the computer that lends
extend-display refresh                         Read again what it lends
extend-display input yes|no                    Let its keyboard and mouse control this computer
extend-display forget                          Unpair from it
extend-display status --json                   Everything the panel shows
```

## How it works

The computer that uses the screens creates a virtual display in Hyprland for each one and streams it
with its own Sunshine instance. The other one shows it full screen with Moonlight. Both agree on the
details over SSH, with a [small protocol](docs/protocol.md).

These Sunshine instances are separate from any Sunshine of yours: `~/.config/sunshine` is never read
or changed.

## Privacy and security

- **Connect only to computers you trust.** While connected, the computer that lends its screens
  receives your picture and, unless you turn the switch off, controls your desktop with its keyboard
  and mouse.
- With that switch on, `Ctrl + Alt + Shift + F1`…`F13` on the lending computer can make Sunshine show
  your other screens. It cannot be disabled on its own: turn the switch off if that matters to you.
- *Lend* and *Allow changes* are for convenience, not a security barrier: whoever can log in to your
  computer over SSH can already do more than that.
- Everything stays between your two computers. Settings, pairings and logs live in
  `~/.local/state/extend-display/`.

## Troubleshooting

- **The picture stutters**: use a cable or a faster network. The panel warns you if the lending
  computer is on a network card of 100 Mb/s or slower.
- **The other computer lends nothing**: on it, turn on a screen in **Lend**, then press *Check again*.
- **Different versions**: run *Prepare* again; it updates the plugin on the other computer.
- **Anything else**: the panel says what failed, and the logs are in `~/.local/state/extend-display/`.

## Notes

- Tested with two computers on Omarchy 4.6, Hyprland 0.57, Sunshine 2026.914 and Moonlight 6.2, with
  1080p monitors over Tailscale. HDR, suspending while connected and unplugging a borrowed monitor have
  not been tested on real hardware.
- Not affiliated with LizardByte or Moonlight.
- Inspired by [Pontella](https://github.com/paell0/pontella),
  [omarchy-virtual-display](https://github.com/Adamya-Gupta/omarchy-virtual-display) and
  [sunshine-hyprland-virtual-display](https://github.com/jhonsnake/sunshine-hyprland-virtual-display).
  No code is taken from them.

## Uninstall

Remove first what *Prepare* set up, then the plugin:

```bash
~/.config/omarchy/plugins/halprez.extend-display/bin/extend-display-setup remove
omarchy plugin remove halprez.extend-display
```

It asks before uninstalling Sunshine or Moonlight, and before touching the other computer.

## License

[MIT](LICENSE)
