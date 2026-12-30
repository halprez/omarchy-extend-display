# Extend Display for Omarchy

Use the monitors of another [Omarchy](https://omarchy.org) computer as extra displays of your own,
from a widget in the bar.

> [!NOTE]
> **In development: there is nothing to install yet.** The design is written in the
> [spec (Spanish)](docs/specs/omarchy-extend-display.md). A prototype streams one display at 1080p60.

## Planned features

- **Real extra displays**: each borrowed monitor becomes a new Hyprland display, not a mirror.
- **One or several monitors** at once, portrait or landscape.
- **Choose on either side**: the lending computer decides which monitors it shares, with their
  resolution, rotation, scale and refresh rate; the other one can adjust them if allowed.
- **One click to connect or disconnect**, and your windows come back when you do.
- **Sets itself up**: installs what is missing on both computers, after showing you the list.
- English and Spanish, following your Omarchy theme.

## How it works

The computer that needs displays creates a virtual one in Hyprland and streams it with its own
[Sunshine](https://github.com/LizardByte/Sunshine) instance. The computer that lends its monitors
shows it full screen with [Moonlight](https://github.com/moonlight-stream/moonlight-qt).

## Inspired by

[Pontella](https://github.com/paell0/pontella),
[omarchy-virtual-display](https://github.com/Adamya-Gupta/omarchy-virtual-display) and
[sunshine-hyprland-virtual-display](https://github.com/jhonsnake/sunshine-hyprland-virtual-display).
No code is taken from them.

## License

[MIT](LICENSE)
