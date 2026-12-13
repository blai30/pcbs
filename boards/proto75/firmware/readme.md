# Proto75

QMK firmware for the Proto75, a 75% keyboard with an RP2040, per-key RGB, a knob, and lock lights. The board design is in the parent folder.

- Keyboard maintainer: [blai30](https://github.com/blai30)
- Hardware supported: Proto75 with a UDB C5 or S1 daughterboard

## Building

This folder is a QMK keyboard folder. Link it into a QMK checkout as `proto75` once. The link points back here, so the source only lives in this repo.

Windows (PowerShell):

```powershell
New-Item -ItemType Junction -Path "$HOME\qmk_firmware\keyboards\proto75" -Target "<repo>\boards\proto75\firmware"
```

macOS and Linux:

```bash
ln -s <repo>/boards/proto75/firmware ~/qmk_firmware/keyboards/proto75
```

Then build in QMK MSYS (or any shell with the `qmk` CLI):

```bash
qmk compile -kb proto75 -km default
```

The firmware file is `proto75_default.uf2` in the QMK checkout's root (eg. `~/qmk_firmware/proto75_default.uf2`), not in this repo. Each build overwrites it.

The layouts in `keyboard.json` and `proto75-via.json` come from `scripts/firmware.py`. Run it after changing `layout.py`, `matrix.json`, or the LED chain.

## Flashing

Enter the bootloader one of these ways:

- Hold Esc while plugging in the cable
- Press Fn+Esc
- Hold BOOT and tap RESET (pull the spacebar keycap, then press them through the plate window left of the spacebar switch)
- Press the reset button twice within 200 ms (every start waits out that window before the keyboard runs)
- A board with blank flash starts in the bootloader on its own

The board shows up as a drive named `RPI-RP2`. Copy the `.uf2` file onto it. It restarts on its own.

## VIA

VIA doesn't know this board. Load `proto75-via.json` once in VIA's Settings (turn on "Show Design tab"), then Design, then Load.

The Lighting menu has a Daughterboard setting. Set it to the board in the case. It's saved on the keyboard and applies on the next frame:

- C5 JST (default): 950 mA
- C5 Molex: 1.3 A
- S1: 450 mA

## Knob

- Turn for volume, press to mute
- With Fn held: turn for brightness, press to toggle the key lighting

## Lock lights

The three icons by the knob show Caps, Num, and Scroll Lock. They're white at the brightness setting. They stay on with the key lighting off and through the idle timeout. They go out while the PC sleeps.

## Fn hints

Holding Fn turns off every key without an Fn action. The keys that stay lit are colored by what they do:

- Red: firmware (bootloader, keyboard lock, debug)
- Yellow: system and navigation (Print Screen, Scroll Lock, Pause, Home, End)
- Green: numpad and Num Lock
- Blue: media and volume
- Purple: lighting (RGB controls, LED gauge)
- White: anything else

The colors follow the brightness setting. The hints follow the live keymap, including VIA remaps. They only show while the key lighting is on.

Pressing any lighting key (Fn+arrows, Fn+Insert) hides the hints until Fn is released. The effect and brightness being adjusted then show on every key.

## Idle timeout

The key LEDs turn off after 10 minutes without a keypress. The next keypress turns them back on. The lock lights stay on. The timeout is `rgb_matrix.timeout` in `keyboard.json` (in ms, 0 turns it off).

## Brightness

Each frame is measured before it goes out. If it would draw more than the budget, the whole frame scales down evenly. A frame under the budget goes out unchanged.

The budget starts at the daughterboard's cap. If the LED voltage sags under 4.5 V, the budget drops, down to 300 mA at the lowest. It climbs back toward the cap once the voltage recovers above 4.6 V.

The lock lights follow the brightness setting. At brightness 0 they're dark too.

## LED power fault

The LED power switch cuts out on a short or overload (about 1.4 A). The LEDs stay off until the lighting toggle (Fn+Insert or Fn+knob press) or a restart.

The toggle also switches the key lighting. If the lighting was on before the fault, press it again to turn it back on.

## LED gauge

Hold Fn+Backslash to see the current budget on keys 1 through Backspace. Each key is 100 mA (all 13 keys is 1.3 A). The bar goes from red at 1 to green at Backspace. It only shows while the key lighting is on.

## Console

The firmware can print the LED power state once a second:

1. Press Fn+Backspace to turn on debug output.
2. Run `qmk console` in QMK MSYS.
3. Press Fn+Backspace again to turn it off.

Each line looks like this:

```
led: power 1, fault 0, limited 0, 4880 mV, budget 950 mA, board 0, 4170 scans/s
```

- `power`: the LED power switch is on
- `fault`: the LED power switch reported a fault and the LEDs are off until the lighting toggle
- `limited`: the last frame was scaled down to fit the budget
- `mV`: the averaged LED voltage
- `budget`: the current LED budget
- `board`: the Daughterboard setting (0 C5 JST, 1 C5 Molex, 2 S1)
- `scans/s`: matrix scans per second

Debug output is off after every restart.

## First power-up checklist

1. Press every key and the knob in VIA's key tester.
2. Turn the knob both ways. Volume changes one step per click.
3. Check the LEDs light end to end in order: Esc to F13, the three lock lights, then Insert on.
4. Turn on Caps, Num, and Scroll Lock. Each lights its icon, also with the key lighting off.
5. Plug in while holding Esc, then press Fn+Esc. Both enter the bootloader.
6. Change the Daughterboard setting and hold Fn+Backslash. The gauge's length changes with it.
7. Turn on debug output with the key lighting on. The console shows close to 5000 mV at idle.
