# Fuji75 RGB

QMK firmware for the Fuji75 RGB, a replacement hotswap PCB for the Sakura Workshop Fuji75 with an RP2040 and per-key RGB. The board design is in the parent folder.

- Keyboard maintainer: [blai30](https://github.com/blai30)
- Hardware supported: Fuji75 RGB v1.0.0 and v1.1.0

## Building

This folder is a QMK keyboard folder. Link it into a QMK checkout as `fuji75_rgb` once. The link points back here, so the source only lives in this repo.

Windows (PowerShell):

```powershell
New-Item -ItemType Junction -Path "$HOME\qmk_firmware\keyboards\fuji75_rgb" -Target "<repo>\boards\fuji75-pcb\firmware"
```

macOS and Linux:

```bash
ln -s <repo>/boards/fuji75-pcb/firmware ~/qmk_firmware/keyboards/fuji75_rgb
```

Then build in QMK MSYS (or any shell with the `qmk` CLI):

```bash
qmk compile -kb fuji75_rgb -km default
```

The firmware file is `fuji75_rgb_default.uf2` in the QMK checkout's root (eg. `~/qmk_firmware/fuji75_rgb_default.uf2`), not in this repo. Each build overwrites it.

## Flashing

Enter the bootloader one of these ways:

- Hold Esc while plugging in the cable
- Hold the boot button under the spacebar while plugging in the cable (pull the spacebar keycap first)
- Press Fn+Esc
- A board with blank flash starts in the bootloader on its own
- v1.1.0: hold the boot button and press the reset button next to it (SW101). No unplugging needed
- v1.1.0: press the reset button twice within 200 ms. Every start waits out that window before the keyboard runs

The board shows up as a drive named `RPI-RP2`. Copy the `.uf2` file onto it. It restarts on its own.

## VIA

VIA doesn't know this board. Load one of these once in VIA's Settings (turn on "Show Design tab"), then Design, then Load:

- `fuji75-via.json` for v1.1.0 (stepped caps lock)
- `fuji75-via-v1.0.0.json` for v1.0.0 (regular caps lock)

## Lock indicators

The board has no lock LEDs, so the key LEDs show them:

- Caps key: white while Caps Lock is on. While Fn is held it shows Num Lock instead
- F11: white while Scroll Lock is on

They only show while RGB is on (Fn+Insert). On v1.1.0 the LEDs also lose power while RGB is off and while the PC sleeps.

## Fn hints

Holding Fn turns off every key without an Fn action. The keys that stay lit are colored by what they do:

- Red: firmware (bootloader, Key Lock, debug)
- Yellow: system and navigation (Print Screen, Scroll Lock, Pause, Home, End)
- Green: numpad and Num Lock
- Blue: media and volume
- Purple: lighting (RGB controls, LED gauge)
- White: anything else

The colors follow the brightness setting. Pressing any lighting key (Fn+arrows, Fn+Insert) hides the hints until Fn is released, so the effect and brightness being adjusted show on every key.

It follows the live keymap, including VIA remaps. The lock indicators still show white on top.

## Idle timeout

The LEDs turn off after 10 minutes without a keypress, indicators included. The next keypress turns them back on. On v1.1.0 they lose power while off. The timeout is `rgb_matrix.timeout` in `keyboard.json` (in ms, 0 turns it off).

## Brightness

On v1.0.0 the LEDs get an 800 mA budget. 950 mA sagged the LED voltage and turned white orange.

On v1.1.0 the board measures its LED voltage and adjusts the budget between 300 and 950 mA. The JST SH connector contacts are rated 1 A, and the controller uses about 50 mA of that.

Each frame is measured before it goes out. If it would draw more than the budget, the whole frame scales down evenly. At 800 mA, one full color on every key runs at about 73%. White tops out at about 62 of 255. Fewer lit keys or mixed effects reach full brightness when they stay under budget.

The same build runs on v1.0.0 and v1.1.0. It reads GP0 at startup to tell them apart (tied to GND on v1.1.0, pulled up internally on v1.0.0).

## LED gauge

Hold Fn+Backslash to see the current budget on the number row. Each key is 100 mA, so 1 through 0 is 100 to 1000 mA. The bar goes from red at 1 to green at 0. On v1.0.0 it always shows 8 keys (800 mA). On v1.1.0 it shows 3 to 10 keys as the budget adjusts.

## Console

The firmware can print the LED power state once a second:

1. Press Fn+Backspace to turn on debug output.
2. Run `qmk console` in QMK MSYS.
3. Press Fn+Backspace again to turn it off.

Each line looks like this:

```
led: power 1, fault 0, limited 0, 4880 mV, budget 950 mA, 4170 scans/s
```

- `power`: the LED power switch is on
- `fault`: U6 reported a fault and the LEDs are off until RGB is turned back on
- `limited`: the last frame was scaled down to fit the budget
- `mV`: the averaged LED voltage (v1.1.0 only, 0 on v1.0.0)
- `budget`: the current LED budget
- `scans/s`: matrix scans per second

Debug output is off after every restart.
