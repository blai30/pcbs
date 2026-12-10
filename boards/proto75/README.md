# Proto75

Proto75 (placeholder name) is a 75% keyboard built from scratch, with a plate gasket mount and a case that opens from the top. The case follows CNC rules (1.5 mm inside corner radius, 1.5 mm thinnest wall) and is prototyped on a 3D printer. It's an experiment first. The first run (5 assembled PCBs and 5 FR4 plates) was ordered from JLCPCB on 2026-12-09.

![Assembled case](case/images/assembled.png)

## Build steps

1. Layout, plate, and case: built
2. PCB: built
3. Firmware: built (QMK and VIA, see [firmware/readme.md](firmware/readme.md))

Everything is built from one shared layout file. The code is the source of truth.

## Layout

`layout.json` is the key layout in KLE format (opens in keyboard-layout-editor.com):

- 82 keys, 75% with an F-row
- Stepped caps lock (1.25u top, 1.75u bottom)
- 1u Alt, Fn, and Ctrl in the bottom right
- Nav column: Insert, Delete, PgUp, and PgDn, 0.5u right of the main block
- Screw-in PCB-mount stabilizers on Backspace, Left Shift, Enter, and the spacebar (flipped, wire behind the switch line). Right Shift (1.75u) has none

The key area is 314.3 x 123.8 mm. The spot above Insert has no key. The knob sits there.

## Files

- `layout.json`: key layout (KLE)
- `layout.py`: every shared number (keys, plate outline, tabs, pads, screw spots, hooks, daughterboards, stack-up, and the case's `PARAMETERS` and `DERIVED` values). Plain Python and shapely. KiCad's Python and FreeCAD's Python both import it
- `test_layout.py`: checks `layout.py` without any CAD
- `scripts/plate.py`: builds the plate
- `plate/proto75-plate.kicad_pcb`: FR4 plate, ordered as a PCB
- `plate/proto75-plate.dxf`: the same plate for laser cutting PC
- `case/case.py`: builds `case/proto75-case.FCStd` (`case/sketching.py` holds its sketch helpers, `case/tucking.py` the tucked form's tool shapes)
- `case/knob.py`: the printed knob, the fit and skin coupons, the inlay plugs, the light pipes, the weight bar filler, and the indicator icons the case cuts
- `case/check.py`: checks the case model
- `case/export.py`: writes STEP and STL files to `case/exports/` (gitignored)
- `case/render.py`: writes the renders in `case/images/`
- `pcb/`: KiCad project (root schematic, key matrix, LED chain, and controller sheets, the board, `proto75.kicad_dru`, and `matrix.json`)
- `lib/`: footprints, symbols, and 3D models, with their licenses
- `scripts/pcb.py`: builds the key matrix and LED chain sheets and places the key parts, outline, cuts, and holes from `layout.py`
- `scripts/check_pcb.py`: checks the board against `layout.py` and the fab rules, before or after routing
- `scripts/fab.py`: writes the JLCPCB Gerbers, BOM, and placement file to `build/fab/`
- `scripts/foam.py`: writes the plate foam and case foam cut files (one case foam per daughterboard) to `build/foam/`
- `firmware/`: QMK keyboard folder and VIA definition (`proto75-via.json`)
- `scripts/firmware.py`: writes the firmware's LED layout, key layout, and VIA keymap from `layout.py`, `matrix.json`, and the board's LED chain
- `test_firmware.py`: checks them
- `jlcpcb-order.md`: every field on JLCPCB's order form, and what to check in the placement preview

## Building

Run every command from the repo root.

Layout checks (a few seconds):

```sh
"C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/test_layout.py
```

Plate. It needs ezdxf and shapely, installed once with `"C:/Program Files/KiCad/10.0/bin/python.exe" -m pip install --user ezdxf shapely`:

```sh
"C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/scripts/plate.py
"C:/Program Files/KiCad/10.0/bin/kicad-cli.exe" pcb drc --severity-error --exit-code-violations --output boards/proto75/build/proto75-plate-drc.rpt boards/proto75/plate/proto75-plate.kicad_pcb
```

`plate.py` writes the KiCad board, the DXF, and `build/proto75-plate-gerbers.zip` (F.Cu, F.Mask, Edge.Cuts, and the NPTH drill file, for a 1-layer order). The zip has no job file. It made JLCPCB misread an earlier plate's size. The script exits with a message if a cutout runs past the outline, the plate splits into pieces, or a hole or cut breaks a fab rule.

PCB generator. It needs kbplacer, installed once with `"C:/Program Files/KiCad/10.0/bin/python.exe" -m pip install --user "kbplacer[schematic]==0.20"`:

```sh
"C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/scripts/pcb.py
```

`pcb.py` rebuilds the board and the two generated sheets from scratch. It's locked now that the board is routed: it refuses to run once the board has tracks or parts it didn't make (the controller). `--force` overwrites it anyway and throws away the routing. `--layers 4` builds a 4-layer stackup instead of 2.

PCB checks, DRC, and ERC:

```sh
"C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/scripts/check_pcb.py
"C:/Program Files/KiCad/10.0/bin/kicad-cli.exe" pcb drc --severity-error --exit-code-violations --output boards/proto75/build/proto75-drc.rpt boards/proto75/pcb/proto75.kicad_pcb
"C:/Program Files/KiCad/10.0/bin/kicad-cli.exe" sch erc --severity-error --exit-code-violations --output boards/proto75/build/proto75-erc.rpt boards/proto75/pcb/proto75.kicad_sch
```

`check_pcb.py` prints `check_pcb: ok`, or each failure and exits with 1. It checks:

- The outline matches `pcb_outline()`, and every flex cut and screw hole matches `layout.py`
- Slots keep 3 mm to every other cutout and edge, and screw holes keep 1.5 mm. No hole crosses an edge or a cut
- No board material is thinner than 1 mm
- Every part keeps 5 mm to the front and back edges
- Every stabilizer sits on its key, turned the way `layout.py` has it
- Every part is on the bottom, except the encoder (SW83) and the boot and reset buttons (SW100, SW101) on the top
- The boot and reset buttons sit on their `BOOT_BUTTONS` spots
- The encoder is in the BOM and the placement file
- No part sits lower than the hotswap sockets, except J1's plug (it gets a case foam opening)
- Every bottom courtyard keeps `SCREW_PART_CLEARANCE` (5.5 mm) from each screw's center. It prints the closest one (D70, 5.58 mm from the Right Shift screw)

The keepouts (no bottom copper within 2.5 mm of a stabilizer screw hole, where its screw head sits) are keepout areas in the stabilizer footprints. DRC checks those.

Fab files and foam:

```sh
"C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/scripts/fab.py
"C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/scripts/foam.py
```

`fab.py` writes the zipped Gerbers and drill files, the BOM, and the placement file to `build/fab/`. It reads the LCSC numbers from the schematic and stops with an error naming any part without one. [jlcpcb-order.md](jlcpcb-order.md) walks through the order form. `foam.py` writes `build/foam/` DXFs: the plate foam (between the plate and the PCB) and a case foam for each daughterboard (`proto75-case-foam-c5.dxf` and `proto75-case-foam-s1.dxf`, on the floor, with openings for the bosses, J1's plug, the cable slot and slack bay, and the encoder's leads). `check.py` builds the case foam with `foam.py`'s code and fails if the DXF doesn't match it. Run `foam.py` before it.

Firmware layouts and checks:

```sh
"C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/scripts/firmware.py
"C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/test_firmware.py
```

Case model. It needs the FreeCAD 26.3 GUI and leaves the model open when done. Close the model in FreeCAD first. Rerunning overwrites any changes made in FreeCAD.

```sh
"C:/Program Files/FreeCAD 26.3/bin/freecad.exe" boards/proto75/case/case.py
```

For a scripted build, set `PROTO75_QUIT=1` (`PROTO75_QUIT=1 "C:/Program Files/FreeCAD 26.3/bin/freecad.exe" boards/proto75/case/case.py` in bash). FreeCAD closes on its own when the build finishes or fails. The model is built for the C5 daughterboard. For the S1, set `PROTO75_DAUGHTERBOARD=S1` on both `case.py` and `check.py`. The base is tucked by default. For straight walls to the desk, set `PROTO75_CASE_FORM=straight` on both scripts the same way. `PROTO75_INDICATOR_STYLE=skin` pockets the lock icons from below under a thin skin (the default is `inlay`, cut through the top for glued-in plugs). `PROTO75_KNOB_STYLE=smooth` prints the knob without ribs (the default is `ribbed`). Set them on `case.py`, `check.py`, and `export.py`. The tuning values live in the model's `Params` VarSet, and their start values come from `PARAMETERS` in `layout.py`.

Case checks (about 15 minutes). It prints each failure and exits with 1 if there are any:

```sh
"C:/Program Files/FreeCAD 26.3/bin/freecadcmd.exe" boards/proto75/case/check.py
```

It checks:

- Every printed and test body is one valid solid
- Bottomed-out keycaps clear every screw head and tongue
- The plate floats with full gasket travel outside the tongues
- The hooks engage, and the top case swings shut from a 25 mm front lift without hitting the bottom case or the encoder (with the plate up on uncompressed pads)
- The screws can get in
- Each half fits a 256 mm bed
- A max-size USB-C plug fits the USB-C opening
- The CNC rules
- The tucked base overhangs no more than 52° from vertical, and the center of mass sits at least 20 mm inside the footprint
- The tucked seam keeps ShellClearance, the top case stays 1.8 mm off the desk, and it lifts off the ledge
- The knob opening is concentric with the encoder and 1.5 mm wider than the knob all around
- The plate tabs land on solid ledge after `ClampHeight` (1.2 mm) of travel, and the printed knob still stays 1.0 mm from the top case there
- The encoder clears the top case
- Each icon sits on its LED with `ICON_SKIN` over it (or none, inlay), in its own light chamber with walls of at least 1.2 mm
- The case over each chamber is solid except for the icon, and the chamber walls stop 0.5 mm over the plate
- Each light pipe clears the case at rest and with the plate pushed up to the chamber walls (`test_layout.py` checks that the walls overlap the pipe heads in height)
- The plate tab pockets locate the plate within `TabClearance`. Keycaps, the knob, the encoder relief, and the light pipes still clear with the plate shifted that far
- A switch puller's tine tips (1.0 x 4.5 mm, at each switch's north and south clips) reach the plate top through the top case on every switch, with the plate shifted `TabClearance` either way
- The case foam from `foam.py` fits the floor and leaves J1, the encoder's leads, and the slack bay open. The leads and a cable in the bay clear the floor at the ledge stop
- Every socket has at least 90% case foam under it, with floor or the bar filler under the foam. The sockets the cable slot or the daughterboard pocket crosses are exempt (C5: F7, F8, 8, U, J, and N. S1: F6, 7, H, and N)
- The bar filler fits its pocket over the bar
- Each spacer seat is open, with a solid rim around it
- The case between F13's opening and the knob opening is at least 1.5 mm
- The front bevel is one flat face of the right size, with at least 1.5 mm of wall over each front pad pocket

Then it changes 14 tuning values one at a time and reruns the fit checks. The CNC check, the foam DXF match, and the test slices run on the base model only. The halves are checked only under the seam and lap values, and the plate play and the switch puller check only under `TabClearance`.

Five features are exempt from the CNC check:

- Weight bar pocket: printed case only. The CNC case is solid aluminum, with no bar
- Hook grooves: cut from the back with a 2 mm cutter (the groove is only 2.1 mm tall)
- Hook teeth: the tooth's top face is an undercut. They need a T-slot cutter or a separate tooth part
- Daughterboard posts: tapped or self-tapped screw bosses. The check holds their walls to 1.0 mm instead
- Lock indicators: printed case only. The icon skin, the icons' sharp corners, and the chamber walls are under the CNC minimums. A CNC case would light its icons another way (microperforation or a resin fill)

Exports and renders:

```sh
"C:/Program Files/FreeCAD 26.3/bin/freecadcmd.exe" boards/proto75/case/export.py
"C:/Program Files/FreeCAD 26.3/bin/freecad.exe" boards/proto75/case/render.py
```

`export.py` writes the four printed halves, the seven test slices, the knob, and its two coupons. In the inlay style it also writes `IconPlugs`. It always writes `LightPipes` (three pipes, printed head down) and `BarFiller` (two pieces, printed on their flat bottoms). `render.py` closes FreeCAD on its own and doesn't save the model.

## Renders

- [Assembled](case/images/assembled.png)
- [Exploded](case/images/exploded.png)
- [Back](case/images/back.png): the USB-C port at the center, below the hook line
- [Section](case/images/section.png): through the Right Shift screw, seen from the right
- [Seam section](case/images/seam-section.png): the left side's seam, seen from the front
- [Bottom case from the top](case/images/bottom-top-view.png)
- [Corner](case/images/corner.png): F13, the lock icons, and the knob opening from above, with the top case see-through
- [Indicator section](case/images/indicator-section.png): through the icons and their light chambers, seen from the right
- [Knob and coupons](case/images/knob.png): the printed knob, the fit coupon, and the skin coupon, as printed

![Exploded view](case/images/exploded.png)

## Stack-up

Measured perpendicular to the plate, at rest:

| Layer | Thickness (mm) | Depth below plate top (mm) |
| --- | --- | --- |
| Plate (PC 1.5, FR4 1.6) | 1.5 to 1.6 | 1.6 |
| Plate foam (plate bottom to PCB top, MX standard) | 3.4 | 5.0 |
| PCB | 1.6 | 6.6 |
| Hotswap sockets | 1.85 | 8.45 |
| Case foam (touching the socket bottoms) | 3.2 | 11.65 |
| Floor at the front edge | 2.5 | 14.15 |

The floor's 2.5 mm is the minimum floor thickness, measured vertically at the cavity's front edge. It isn't perpendicular to the plate like the other rows.

The top case sits 3.5 mm above the plate top. The case is 335.8 mm wide, 16.6 mm tall at the front edge, and about 34 mm tall at the back, with a 7° typing angle. The PCB in the model is `pcb_outline()`.

## Plate

- 14 mm switch cutouts and 7.6 x 16 mm stabilizer cutouts (about 0.5 mm around the 6.6 mm housing on each side)
- 13 tabs (5 front, 6 back, 1 on each side), plain rounded rectangles 12 mm wide and 5 mm out from the plate edge. No back tab sits over the daughterboard pocket
- A round drilled hole for each screw spacer, 0.75 mm bigger than the spacer all around. The plate floats on the spacers
- Every drilled hole keeps 1.5 mm of plate to any cutout or edge
- A window over the boot and reset buttons (`button_window()`, 15.1 x 8.6 mm at x 104.45 to 119.55, y 9.95 to 18.55). It clears both button bodies by 1 mm, plus 1.5 mm more at the front for the BOOT and RESET silkscreen labels. It sits left of the spacebar switch cutout (4.4 mm of plate between them), inside the spacebar keycap's skirt
- An encoder body cutout around the knob (`encoder_cutout()`, 14.4 mm square: the PEC11R body's longer side plus 0.5 mm all around)
- A light hole over each lock indicator, the same size as its PCB window
- The plate foam has matching openings for the encoder (body and pin rows), the indicators, and the button window

The default flex cuts meet JLCPCB's rule of 3 mm between a routed slot and any other cutout or edge. One runs along the gap between the F-row and the number row and stops left of F13 (x 266.2). One runs down the gap left of the nav column. The corner right of the F-row cut (F13, the indicators, and the knob) is solid. They split the plate into three flex zones: the F-row, the main block, and the nav column.

`--row-cuts` adds 1 mm cuts between every key row, with staggered 3 mm bridges. They stop 1.5 mm from every cutout and skip the 3 mm check. They're for PCBWay, or for a PC plate from a laser cutting service. Run the default again afterward to put the plate files back:

```sh
"C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/scripts/plate.py --row-cuts
```

## PCB

The PCB is 2 layers, 1.6 mm, 1 oz copper, ENIG, with a red mask and white silkscreen (the first order). It's about 316 x 128 mm. All parts are on the bottom except the encoder and the boot and reset buttons. JLCPCB assembles 374 parts: 371 SMT parts on the bottom, and on the top the 2 SMT buttons and the through-hole encoder (the stabilizers aren't in the BOM). Every part keeps 5 mm of bare board to the front and back edges. Those are the edges JLCPCB grips. The board needs no rails, but JLCPCB added V-cut rails on the first order. Three fiducials sit on each side. FID1 to FID3 are on the bottom (FID3 is under the encoder at (308.0, 116.2)). FID4 to FID6 are on the top at (18.75, 96.0), (306.75, 19.25), and (265.0, 117.25), under solid plate.

The key matrix is 6 rows x 15 columns, with diodes from column to row (`COL2ROW`). Each key's row and column are in `pcb/matrix.json`. Each key has a Kailh hotswap socket, a SOD-123 diode, and a south-facing SK6812 MINI-E with its own 100 nF cap. The LEDs shine up through windows cut in the board.

### Knob and indicators

The top-right corner, in the F-row spot above Insert, has a rotary encoder and three lock indicator LEDs. Positions are plate coordinates from `layout.py`.

- SW83: EC11 encoder with a push switch at (304.8, 114.3) (`KNOB`). It's on the top, turned 180° so A, B, and C face the right edge. It's a Bourns PEC11R-4215K-S0024 (knurled shaft), and JLCPCB assembles it
- Encoder wiring: A on GPIO15 (`ENC_A`), B on GPIO22 (`ENC_B`), C on GND
- The push switch is a matrix key at row 0, column 14, with its own diode (D83)
- LED83, LED84, and LED85: Caps, Num, and Scroll, at x 290.3 and y 119.2, 112.85, and 106.5 (`INDICATOR_X`, `INDICATOR_YS`). Same SK6812 MINI-E, 100 nF cap, and window as the key LEDs
- The indicators sit in the LED chain right after LED14 (F13), before Insert
- The top silkscreen has an "ENC" label next to SW83

### Flex cuts

`pcb_cuts()` in `layout.py` has every cut. All of them are 1 mm wide:

- The F-row cut and nav column cut, in the same spots as the plate's. The F-row cut ends at x 266.2, `MIN_SLOT_WEB` left of F13's cutout
- One straight cut per row gap, 0.75 mm below the gap between the rows. That keeps JLCPCB's 3 mm slot rule to the LED windows above it
- The row cuts are held only at their ends, with no bridges in the middle. The plate keeps its own bridges because it holds the switches
- Each row cut starts 5 mm in from the key area's left edge and runs right to 3 mm short of the nav column cut. It stops early at the first stabilizer housing (2 mm), screw hole (1.5 mm), or LED window (3 mm) in its way. Pieces under 20 mm are dropped

Where the row cuts end with the current layout:

| Row gap | Cut (x from the key area's left edge, mm) | Stops at |
| --- | --- | --- |
| Number row / Tab | 5 to 249 | Backspace stabilizer |
| Tab / Caps Lock | 5 to 247 | Enter stabilizer |
| Caps Lock / Shift | 39 to 247 | Left Shift and Enter stabilizers |
| Shift / bottom row | 39 to 276, broken at 75 to 86 and 176 to 186 | Left Shift stabilizer, the spacebar stabilizers, the up arrow's LED window |

The block right of the cuts (under Backspace, Enter, and the up arrow) stays solid.

### Routing

Every signal reaches the controller through the end bridges (the board left at both ends of the cuts) and the front band (the part-free strip below the bottom row).

- In each row strip, the columns run sideways on the top layer to the bus at the nearer end. The row line, LED power, and the LED data chain run on the bottom layer, with short top-layer hops where something's in the way
- Left half: COL0-COL6 run along the front band and up the left edge as a bus on the bottom layer. Each row branches off the bus through a via onto the top layer
- Right half: COL7-COL14 and the rows run along the front band and up the solid block right of Backspace and Enter, then over the nav cut into the F-row
- The LED data chain snakes row by row through the end bridges
- COL14 reaches the encoder's push switch up the right end bridge on the top layer
- ENC_B runs along the front edge and ENC_A along the lane behind the bottom row. Both go up the right end bridge to the encoder. That bridge has no free lanes left
- GND is poured on both layers over the whole board and stitched with vias, including across the end bridges

## Controller

The controller sits under the spacebar, between the two spacebar screws:

- RP2040, W25Q16JV flash (2 MB), 12 MHz crystal, AP2112K 3.3 V regulator
- USBLC6-2SC6 ESD protection and 27 Ohm resistors on D+ and D-
- AO3401A reverse power block on VBUS
- TPS2553 LED power switch, turned on with `LED_EN` and reporting over-current on `LED_FAULT`
- 74AHCT1G125 level shifter on the LED data line (3.3 V to 5 V)
- `LED_SENSE`: LED_5V through a 15k and 10k divider into an ADC pin
- SWD pads, at the controller's front edge
- Boot and reset buttons on the top: SW100 (BOOT) at (108, 15) and SW101 (RESET) at (116, 15), left of the spacebar switch (`BOOT_BUTTONS`). BOOT pulls QSPI_SS low through R4. RESET pulls RUN low. "BOOT" and "RESET" labels on the top silkscreen sit in front of them, inside the plate window

GPIO map (also on the bottom silkscreen, along the front edge beside the controller):

| GPIO | Net |
| --- | --- |
| 1-8 | COL7-COL14 |
| 9-14 | ROW0-ROW5 |
| 15 | ENC_A |
| 17 | LED_EN |
| 18 | LED_DATA |
| 19 | LED_FAULT |
| 20 | COL6 |
| 22 | ENC_B |
| 23-28 | COL5-COL0 (GPIO23 is COL5, GPIO28 is COL0) |
| 29 (ADC3) | LED_SENSE |
| 0, 16, 21 | Not connected |

Firmware notes (the firmware is in [firmware/](firmware/readme.md)):

- The knob is an encoder on GPIO15 (A) and GPIO22 (B). Its push switch is row 0, column 14
- The lock indicators are LED indices 14 to 16 (Caps, Num, Scroll) with `LED_FLAG_INDICATOR`
- Every key LED from Insert on shifts by 3. Insert is index 17. There are 85 LEDs, indices 0 to 84
- The firmware keeps LED_5V on for the indicators, even with the key lighting off (about 90 mA idle, fine on every daughterboard)

Boot: hold Esc while plugging in the cable (QMK Bootmagic, Esc is row 0, column 0). That's the main way into the bootloader. A board with blank flash comes up as the RP2040 drive on its own. The backup is the buttons. Pull the spacebar keycap and press them through the plate window left of the spacebar switch (a toothpick works). Hold BOOT (SW100, the left one) and tap RESET (SW101, the right one). Or hold BOOT while plugging in the cable. The board stays in the case.

SWD: five pads on the bottom, labeled RUN, DIO, CLK, GND, and 3V3 on the silkscreen (left to right, looking at the bottom with the front edge toward you).

## Power

VBUS comes in on J1 and goes through the reverse block to VCC. The regulator makes 3.3 V from it. The TPS2553 switches VCC to LED_5V for the 82 key LEDs and the 3 indicators. R5 (18k) sets its current limit to about 1.4 A (1.34 A min, 1.52 A max). That limit is only a backstop. The firmware's LED budget does the real limiting. The budget depends on the daughterboard:

| Daughterboard | Weakest link | LED budget |
| --- | --- | --- |
| C5 JST (default) | JST-SH, 1 A per contact | about 950 mA |
| C5 Molex | Pico-EZmate, 1.5 A per contact | about 1.3 A |
| S1 | 0.5 A polyfuse | about 450 mA |

The C5's own polyfuse holds 1.5 A. The firmware can't tell which daughterboard is plugged in. The budget is the Daughterboard setting in VIA.

LED_5V leaves the controller on two feeds: one along the front band to the left side, and one straight into the right half. The worst LED drop (1 oz copper, even load over the 82 key LEDs):

| LED current | Drop |
| --- | --- |
| 450 mA | 97 mV |
| 950 mA | 204 mV |
| 1.3 A | 279 mV |

## USB

J1 is a 4-pin Pico-EZmate header (XKB X1224WRS-04-LPV01, LCSC C528030) on the bottom, at the controller's back edge, opening toward the back. It's right angle and 1.4 mm tall. UDB keeps the same 1:1 pinout on both its connector types:

| J1 pin | Signal |
| --- | --- |
| 1 | VBUS |
| 2 | D- |
| 3 | D+ |
| 4 | GND |
| Mounting pads | GND |

The cable runs along the floor from the daughterboard to J1, in a slot in the case foam. About 60 mm of the 170 mm cable is slack. It lies flat in a U-shaped loop in the slack bay, a 38 x 12 mm opening in the case foam left of J1, over a 0.6 mm recess in the floor (under the spacebar, between the bottom row's and the Shift row's sockets). J1's connector is rated for about 10 plug-ins. Cables:

- C5 JST: Molex Pico-EZmate to JST-SH, 17 cm (CannonKeys)
- C5 Molex: Molex Pico-EZmate to Pico-EZmate, 17 cm
- S1: its own Pico-EZmate to Pico-EZmate cable, 170 mm

## Case

The top case is a frame around the keys with dividers between the key groups, and a shell that drapes over the bottom case's outside walls. The top case rests on the bottom case's rim all the way around except behind the daughterboard pocket, where the back skirt covers the gap. That hard stop sets the gasket squeeze, not screw torque.

The plate tab pockets in the top case are 0.2 mm (`TabClearance`) wider than the tabs all around. They locate the plate sideways. The rest of the plate keeps 0.5 mm (`PlateClearance`) to the case.

Gasket mount: each plate tab sits between a bottom pad on a ledge in the bottom case and a top pad in the top case. The plate touches nothing else, except at the three screws. There the tongues stop it 0.3 mm (`TongueGap`) above rest. The pads are 10 x 4.2 mm, cut from 2.4 mm self-adhesive PORON, and each one sits in a 0.6 mm pocket. They're squeezed about 25% at rest. The 0.1 mm between a PC and an FR4 plate changes that by a few percent, and one case fits both.

Back: 4 hooks, none at the center. Each is a tooth on the inside of the top case's back skirt that catches a groove in the bottom case's back face. The back skirt stops at the hook line. Below it, the bottom case's back face shows, with the USB-C opening in it. The opening's top sits 2.5 mm below the hook line. The shell and the hooks have 0.3 mm of clearance for the top case to swing shut on the hooks.

Front and right: 3 hidden M2 screws, two under the spacebar and one under the right end of Right Shift. Each goes down through a thin tongue of the top case just above the plate, then through a spacer tube in the plate and PCB holes, into a heat-set insert in a boss in the bottom case. Each boss top has a 4.4 mm counterbore, 0.5 mm deep, that the spacer drops into. The boss is raised 0.5 mm to keep the spacer length. The spacer is the hard stop. The screw heads sit on the tongues under the keycaps, inside the skirt walls. The front-left corner has no screw. An optional M1.6 screw under Tab has a starting point in `layout.py` (`enabled` on the `Tab` screw) if that corner turns out loose. It still needs its own insert, a stop, and a plate hole sized for it.

Daughterboard pocket: a UDB USB-C daughterboard sits sunk into the floor at the back center, with its USB-C port on the case's center line. The default is the C5 (18 x 16.5 mm). It rests on four 3.6 mm corner posts and a ledge along the pocket's back wall. The posts clear the USB-C receptacle's shell legs under the board. M2 self-tapping screws go into 1.6 mm pilot holes (a CNC case would tap M2 there). A plug bay in front of it holds the cable plug. `PROTO75_DAUGHTERBOARD=S1` builds the case for the S1 instead (two posts with M3 inserts, off center). `check.py` checks whichever board the model was built for. The cable runs from the daughterboard to J1 on the PCB, through a slot in the case foam.

Tucked base: the case keeps its full outline (the band) from the top down to the band edge. Below that, the base tucks in along a straight 40° chamfer (from vertical) down to a smaller footprint on the desk. The band edge meets the desk 25 mm back from the front face and rises along the sides to 16 mm at the back corners. Along the back, it arcs from 5.5 mm at the center up to the corners. That keeps the 2 mm wall under the USB-C opening. The front face stays straight to the desk. The back corners tuck in the most (about 13 mm) and are the grip for lifting the board. The top case's shell ends flat 1.0 mm above the band edge, over a ledge on the bottom case. The seam isn't right on the crease because one of the cases would get a thin edge there. The seam line sits 1.8 mm above the desk at the front, follows the band edge up the sides, and rises to the hook line around the back corners. See the [seam section](case/images/seam-section.png). The rubber feet go inside the smaller footprint, not out at the band. `PROTO75_CASE_FORM=straight` builds the old straight walls instead.

Front bevel: the top case's front top edge is one flat cut, 40° from the desk (`FrontBevelAngle`), from 4.2 mm back along the top (`FrontBevel`) to 2.7 mm down the front face. It runs the full width and wraps around the front corners. The front pad pockets limit its size: at 4.2 mm it leaves 1.5 mm of wall over them.

Knob: the case fits the common aluminum EC11 knob (14.4 mm across, 17 mm tall, press fit on the 18-tooth knurled shaft) or the printed one from `knob.py`. The knob opening is a round hole 1.5 mm wider than the knob all around. The printed knob gets pushed all the way onto the shaft, until the shaft tip hits the end of its bore. It then sits 2.2 mm above the case top at rest, and 1.0 mm above it with the plate pressed down to the gasket ledges (1.2 mm of travel). A bought knob gets pushed on until its bottom sits about 2.2 mm over the case top. With a bore shallower than 10.8 mm it bottoms out higher (the shaft tip is 13 mm over the case top). Check the bore depth before buying one. The encoder body sticks up 0.3 mm past the top case's underside. The top case has a round relief over it (0.5 mm of clearance on top, 1.5 mm of case left over it). The printed knob is a plain ribbed cylinder (`PROTO75_KNOB_STYLE=smooth` for no ribs). It has a 5.9 mm press-fit bore (`KNOB_BORE`) and an 8 mm recess over the bushing. It prints top face down.

Lock indicators: an A (Caps), a 1 (Num), and a down arrow (Scroll) sit in the top case between F13 and the knob, 4.5 mm tall, right over their LEDs. The icons are drawn polygons in `layout.py` (`ICON_OUTLINES`). In the default `inlay` style the icons are cut through the top, and translucent plugs (`IconPlugs`) get glued in from below. The A's plug fills its counter (the case would leave it loose). The lit A has no hole. In the `skin` style each icon is pocketed from below and leaves 0.4 mm of case (`ICON_SKIN`) over it. Unlit, the top looks plain. Lit, the icon shows through. Each icon has its own light chamber under it. Its walls hang down to 0.5 mm over the plate and keep most of the light away from the other icons, F13, and the knob.

Light pipes: a translucent printed pipe sits in each indicator's plate light hole, a slip fit (0.1 mm under the hole per side) held with a dab of glue. Its stem reaches down through the plate foam to 0.3 mm over the LED window. Its head is as deep as the hole front to back and 0.35 mm wider on the left and right, where it rests on the plate. It rises 0.6 mm over the plate top and keeps at least 0.4 mm to the chamber walls. The walls stop 0.5 mm over the plate and overlap the head in height, which reduces bleed into the next chamber. The pipes come out with the plate.

Hot-swap in the case: the switches go in and come out with the keyboard assembled and the keycaps off, using a standard wire switch puller. The case foam's top touches the socket bottoms at rest (`FoamPreload` is 0). A switch push moves the plate and PCB down into the foam until the tabs land on the gasket ledges after 1.2 mm. The partly squeezed foam and the ledges take the push instead of the PCB bending. The foam has an opening under the encoder's leads and lugs. The weight bar pocket opens through the floor behind its front edge. A printed filler (`BarFiller`) lies on the bar and fills it flush with the floor. The foam over the pocket rests on it. Measure the foam before cutting it. If it's thinner than 3.2 mm, shim under it to bring its top to the socket bottoms.

The back wedge has a pocket for a steel flat bar (printed case only). The halves print on a 256 mm bed in PETG (5 walls, 40% gyroid). The bottom halves join with a lap joint and two M3 screws from the floor top into inserts. The top halves are cut straight at the center and glued. The seams are staggered.

## Parts

- 2.4 mm (3/32") self-adhesive PORON sheet, for 26 pads (13 top, 13 bottom)
- 3 M2 x 14 ISO 14580 low-head screws
- 3 spacer tubes, 4 mm OD x 10 mm, for M2
- 3 M2 x 3 heat-set inserts (screw bosses)
- 2 M3 x 5 x 4 heat-set inserts (lap joint)
- 2 M3 x 10 screws for the lap joint (ISO 14580 heads, in counterbores)
- 30 x 8 x 300 mm steel flat bar
- UDB C5 daughterboard with 4 M2 x 5 self-tapping screws
- For the C5: a 17 cm cable, Pico-EZmate to JST-SH (C5 JST) or Pico-EZmate to Pico-EZmate (C5 Molex)
- Or a UDB S1 daughterboard with its 4-pin Pico-EZmate cable, 2 M3 x 5 x 4 heat-set inserts, and 2 M3 screws (length not set yet)
- Plate foam, and 1/8" (3.2 mm) soft open-cell case foam (PORON 4701-30 Extra Soft or a similar soft polyurethane foam, it sits on the socket bottoms)
- Bourns PEC11R-4215K-S0024 encoder (EC11, 15 mm knurled 18-tooth shaft, push switch, LCSC C7275025). JLCPCB assembles it on the PCB's top. Bourns measures the 15 mm from the mounting surface (the base of the bushing). The part is 21.5 mm tall overall, so the shaft tip sits about 13 mm above the case top (8.5 mm above the PCB). The 5 mm M7 bushing ends about 3 mm above the case top. Fallback if it's out of stock: PEC11R-4215F-S0024 (LCSC C143790), the same part with a D-shaft. The knob then needs a D bore
- Knob: a standard aluminum press-fit knob for 18-tooth knurled EC11 shafts (for example Keebio's EC11 knob, 14.4 mm across and 17 mm tall), or the printed `Knob`
- Translucent filament for the light pipes and the inlay plugs, and glue for both
- Stick-on rubber feet (inside the tucked footprint)

## Test prints

Print these slices before the full case, in this order:

1. `PadTestBottom` and `PadTestTop`: one front tab's pad pockets (pad squeeze)
2. `HookTestBottom` and `HookTestTop`: one hook (fit and rattle)
3. `TongueTestBottom` and `TongueTestTop`: the Right Shift screw's boss and tongue (insert, screw head below the keycap)
4. `BoardTest`: the daughterboard pocket (fit, USB-C opening)
5. `SkinTest`: print it in the top case's filament, skin down. It has the A at 0.2, 0.4, and 0.6 mm skins (1, 2, and 3 dots on the back), then the 1 and the arrow at `ICON_SKIN`. Hold it over a lit LED and set `ICON_SKIN` to the thinnest skin that still looks plain unlit
6. `KnobFitTest` (printed knob only): three knob stubs with 5.8, 5.9, and 6.0 mm bores (1, 2, and 3 dots), each as long as the knob's grip on the shaft. Press each one onto the encoder and set `KNOB_BORE` to the one that grips without splitting

## Assembly

Before the first assembly, press in the inserts, join the bottom halves with the lap screws, glue the top halves, drop in the weight bar and its filler, lay in the case foam, stick the pads into their pockets, and stick on the feet. Glue the light pipes into the plate's light holes (a dab each). The filler and the bar lift out by the two finger notches near the bar's right end (filler first).

1. Plug the cable into the daughterboard, then screw the daughterboard in.
2. Fit the stabilizers, then the plate foam, then the switches, with the PCB flat on a table.
3. Plug in J1 with the PCB held over the case, lay the cable in its slot and slack bay, and lower the plate's tabs onto the pads.
4. Drop a spacer through each screw hole into its boss seat.
5. Hook the top case in at the back, with the front lifted 25 mm or less, and lower it.
6. Drive the 3 screws.
7. Put on the keycaps, then the knob.

Switches swap in the case with the keycaps off. Opening reverses it. Take the knob off first (the top case swings over the encoder), then pull the spacebar and Right Shift keycaps, take out the 3 screws, lift the front of the top case, and unhook it at the back. A thin PORON strip on each hook tooth stops rattle if the fit turns out loose.

## Open items

- JLCPCB placement rotations looked right in the final placement preview, but JLCPCB confirms placement only during production. Check SW83, SW100, SW101, J1, Y1, the LEDs, and the diodes on the assembled boards
- JLCPCB can't promise the 1.5 mm encoder lead trim (about 3 mm either way). The case has 3.85 mm under the PCB at the encoder at the ledge stop. Clip any lead or lug longer than 2 mm on the assembled boards. The PEC11R lug length isn't checked against the datasheet
- JLCPCB publishes no web rule for drilled NPTH holes. The 1.5 mm is our own margin
- The light pipe slip fit (0.1 mm per side) and the cable's 1.6 mm thickness are untested
- 2.4 mm PORON in a self-adhesive version isn't confirmed. If it can't be had, the squeeze depends only on the pad thickness (2.0 mm gives about 20%)
