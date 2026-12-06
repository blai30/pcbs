# Proto75

Proto75 (placeholder name) is a 75% keyboard built from scratch, with a plate gasket mount and a case that opens from the top. It has the same key layout as the Fuji75 PCB v1.1.0 in this repo, but none of the Fuji parts: no stock outline, plate DXF, daughterboard, or branding. The case follows CNC rules (1.5 mm inside corner radius, 1.5 mm thinnest wall) and is prototyped on a 3D printer. It's an experiment first, and it may never get ordered.

![Assembled case](case/images/assembled.png)

## Build steps

1. Layout, plate, and case: built
2. PCB: key grid, flex cuts lined up with the plate's, RP2040 next to the S1 connector, all parts on the bottom
3. Firmware: QMK and VIA, ported from the Fuji75 board to the new pins and the S1's power budget

Everything is built from one shared layout file. The code is the source of truth.

## Layout

`layout.json` is the key layout in KLE format (opens in keyboard-layout-editor.com):

- 82 keys, 75% with an F-row
- Stepped caps lock (1.25u top, 1.75u bottom)
- 1u Alt, Fn, and Ctrl in the bottom right
- Nav column: Insert, Delete, PgUp, and PgDn, 0.5u right of the main block
- Screw-in PCB-mount stabilizers on Backspace, Left Shift, Enter, and the spacebar (flipped, wire behind the switch line). Right Shift (1.75u) has none

The key area is 314.3 x 123.8 mm. The spot above Insert has no key and stays flat and blank for a future badge.

## Files

- `layout.json`: key layout (KLE)
- `layout.py`: every shared number (keys, plate outline, tabs, pads, screw spots, hooks, daughterboards, stack-up, and the case's `PARAMETERS` and `DERIVED` values). Plain Python and shapely. KiCad's Python and FreeCAD's Python both import it
- `test_layout.py`: checks `layout.py` without any CAD
- `scripts/plate.py`: builds the plate
- `plate/proto75-plate.kicad_pcb`: FR4 plate, ordered as a PCB
- `plate/proto75-plate.dxf`: the same plate for laser cutting PC
- `case/case.py`: builds `case/proto75-case.FCStd` (`case/sketching.py` holds its sketch helpers)
- `case/check.py`: checks the case model
- `case/export.py`: writes STEP and STL files to `case/exports/` (gitignored)
- `case/render.py`: writes the renders in `case/images/`

The `pcb/` and `firmware/` folders come in steps 2 and 3.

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

Case model. It needs the FreeCAD 1.1 GUI and leaves the model open when done. Close the model in FreeCAD first. Rerunning overwrites any changes made in FreeCAD.

```sh
"C:/Program Files/FreeCAD 1.1/bin/freecad.exe" boards/proto75/case/case.py
```

For a scripted build, set `PROTO75_QUIT=1` (`PROTO75_QUIT=1 "C:/Program Files/FreeCAD 1.1/bin/freecad.exe" boards/proto75/case/case.py` in bash). FreeCAD closes on its own when the build finishes or fails. The model is built for the C5 daughterboard. For the S1, set `PROTO75_DAUGHTERBOARD=S1` on both `case.py` and `check.py`. The tuning values live in the model's `Params` VarSet, and their start values come from `PARAMETERS` in `layout.py`.

Case checks (about 16 minutes). It prints each failure and exits with 1 if there are any:

```sh
"C:/Program Files/FreeCAD 1.1/bin/freecadcmd.exe" boards/proto75/case/check.py
```

It checks:

- Every printed and test body is one valid solid
- Bottomed-out keycaps clear every screw head and tongue
- The plate floats with full gasket travel outside the tongues
- The hooks engage, and the top case swings shut without hitting the bottom case
- The screws can get in
- Each half fits a 256 mm bed
- A max-size USB-C plug fits the USB-C opening
- The CNC rules

Then it changes 12 tuning values one at a time and reruns the fit checks. The CNC check and the test slices run on the base model only. The halves are checked only under the seam and lap values.

Four features are exempt from the CNC check:

- Weight bar pocket: printed case only. The CNC case is solid aluminum, with no bar
- Hook grooves: cut from the back with a 2 mm cutter (the groove is only 2.1 mm tall)
- Hook teeth: the tooth's top face is an undercut. They need a T-slot cutter or a separate tooth part
- Daughterboard posts: tapped or self-tapped screw bosses. The check holds their walls to 1.0 mm instead

Exports and renders:

```sh
"C:/Program Files/FreeCAD 1.1/bin/freecadcmd.exe" boards/proto75/case/export.py
"C:/Program Files/FreeCAD 1.1/bin/freecad.exe" boards/proto75/case/render.py
```

`export.py` writes the four printed halves and the seven test slices. `render.py` closes FreeCAD on its own and doesn't save the model.

## Renders

- [Assembled](case/images/assembled.png)
- [Exploded](case/images/exploded.png)
- [Back](case/images/back.png): the USB-C port at the center, below the hook line
- [Section](case/images/section.png): through the Right Shift screw, seen from the right
- [Bottom case from the top](case/images/bottom-top-view.png)

![Exploded view](case/images/exploded.png)

## Stack-up

Measured perpendicular to the plate, at rest:

| Layer | Thickness (mm) | Depth below plate top (mm) |
| --- | --- | --- |
| Plate (PC 1.5, FR4 1.6) | 1.5 to 1.6 | 1.6 |
| Plate foam (plate bottom to PCB top, MX standard) | 3.4 | 5.0 |
| PCB | 1.6 | 6.6 |
| Hotswap sockets | 1.85 | 8.45 |
| Air gap (covers gasket travel) | 1.2 | 9.65 |
| Case foam | 2.0 | 11.65 |
| Floor at the front edge | 2.5 | 14.15 |

The floor's 2.5 mm is the minimum floor thickness, measured vertically at the cavity's front edge. It isn't perpendicular to the plate like the other rows.

The top case sits 3.5 mm above the plate top. The case is 335.8 mm wide, 16.6 mm tall at the front edge, and about 34 mm tall at the back, with a 7° typing angle. The PCB in the model is `pcb_outline()`.

## Plate

- 14 mm switch cutouts and 7 x 16 mm stabilizer cutouts
- 13 tabs (5 front, 6 back, 1 on each side), plain rounded rectangles 12 mm wide and 5 mm out from the plate edge. No back tab sits over the daughterboard pocket
- A round drilled hole for each screw spacer, 0.75 mm bigger than the spacer all around. The plate floats on the spacers
- Every drilled hole keeps 1.5 mm of plate to any cutout or edge
- No boot button window. The boot button goes on the PCB's bottom as a backup

The default flex cuts meet JLCPCB's rule of 3 mm between a routed slot and any other cutout or edge. One runs along the gap between the F-row and the number row, and one down the gap left of the nav column. They split the plate into three flex zones: the F-row, the main block, and the nav column.

`--row-cuts` adds 1 mm cuts between every key row, with staggered 3 mm bridges. They stop 1.5 mm from every cutout and skip the 3 mm check. They're for PCBWay, or for a PC plate from a laser cutting service. Run the default again afterward to put the plate files back:

```sh
"C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/scripts/plate.py --row-cuts
```

## Case

The top case is a frame around the keys with dividers between the key groups, and a shell that drapes over the bottom case's outside walls. The top case rests on the bottom case's rim all the way around except behind the daughterboard pocket, where the back skirt covers the gap. That hard stop sets the gasket squeeze, not screw torque.

Gasket mount: each plate tab sits between a bottom pad on a ledge in the bottom case and a top pad in the top case. The plate touches nothing else, except at the three screws. There the tongues stop it 0.3 mm (`TongueGap`) above rest. The pads are 10 x 4.2 mm, cut from 2.4 mm self-adhesive PORON, and each one sits in a 0.6 mm pocket. They're squeezed about 25% at rest. The 0.1 mm between a PC and an FR4 plate changes that by a few percent, and one case fits both.

Back: 4 hooks, none at the center. Each is a tooth on the inside of the top case's back skirt that catches a groove in the bottom case's back face. The back skirt stops at the hook line. Below it, the bottom case's back face shows, with the USB-C opening in it. The opening's top sits 2.5 mm below the hook line. The shell and the hooks have 0.3 mm of clearance for the top case to swing shut on the hooks.

Front and right: 3 hidden M2 screws, two under the spacebar and one under the right end of Right Shift. Each goes down through a thin tongue of the top case just above the plate, then through a spacer tube in the plate and PCB holes, into a heat-set insert in a boss in the bottom case. The spacer is the hard stop. The screw heads sit on the tongues under the keycaps, inside the skirt walls. The front-left corner has no screw. An optional M1.6 screw under Tab has a starting point in `layout.py` (`enabled` on the `Tab` screw) if that corner turns out loose. It still needs its own insert, a stop, and a plate hole sized for it.

Daughterboard pocket: a UDB USB-C daughterboard sits sunk into the floor at the back center, with its USB-C port on the case's center line. The default is the C5 (18 x 16.5 mm). It rests on four 3.6 mm corner posts and a ledge along the pocket's back wall. The posts clear the USB-C receptacle's shell legs under the board. M2 self-tapping screws go into 1.6 mm pilot holes (a CNC case would tap M2 there). A plug bay in front of it holds the cable plug. `PROTO75_DAUGHTERBOARD=S1` builds the case for the S1 instead (two posts with M3 inserts, off center). `check.py` checks whichever board the model was built for. The cable runs from the daughterboard to the PCB (the channel comes in step 2).

The back wedge has a pocket for a steel flat bar (printed case only). The halves print on a 256 mm bed in PETG (5 walls, 40% gyroid). The bottom halves join with a lap joint and two M3 screws from the floor top into inserts. The top halves are cut straight at the center and glued. The seams are staggered.

## Parts

- 2.4 mm (3/32") self-adhesive PORON sheet, for 26 pads (13 top, 13 bottom)
- 3 M2 x 14 ISO 14580 low-head screws
- 3 spacer tubes, 4 mm OD x 10 mm, for M2
- 3 M2 x 3 heat-set inserts (screw bosses)
- 2 M3 x 5 x 4 heat-set inserts (lap joint)
- 2 M3 x 10 screws for the lap joint (ISO 14580 heads, in counterbores)
- 30 x 8 x 300 mm steel flat bar
- UDB C5 daughterboard with its cable and 4 M2 x 5 self-tapping screws
- Or a UDB S1 daughterboard with its 4-pin Pico-EZmate cable, 2 M3 x 5 x 4 heat-set inserts, and 2 M3 screws (length not set yet)
- Plate foam and 2 mm case foam
- Stick-on rubber feet

## Test prints

Print these slices before the full case, in this order:

1. `PadTestBottom` and `PadTestTop`: one front tab's pad pockets (pad squeeze)
2. `HookTestBottom` and `HookTestTop`: one hook (fit and rattle)
3. `TongueTestBottom` and `TongueTestTop`: the Right Shift screw's boss and tongue (insert, screw head below the keycap)
4. `BoardTest`: the daughterboard pocket (fit, USB-C opening)

## Assembly

Before the first assembly, press in the inserts, join the bottom halves with the lap screws, glue the top halves, drop in the weight bar, screw in the daughterboard, lay in the case foam, stick the pads into their pockets, and stick on the feet.

1. Install the switches through the plate into the PCB.
2. Set the plate on the bottom pads.
3. Drop a spacer through each screw hole onto its boss.
4. Plug in the daughterboard cable.
5. Hook the top case in at the back and lower the front.
6. Drive the 3 screws.
7. Put on the keycaps.

Opening reverses it. Pull the spacebar and Right Shift keycaps first, take out the 3 screws, then lift the front of the top case and unhook it at the back. A thin PORON strip on each hook tooth stops rattle if the fit turns out loose.

## Open items

- S1 fuse: the UDB-S schematic lists a 0.5 A hold PTC (likely, not confirmed on the S1's BOM). That caps the LED budget in step 3
- JLCPCB publishes no web rule for drilled NPTH holes. The 1.5 mm is our own margin
- 2.4 mm PORON in a self-adhesive version isn't confirmed. If it can't be had, the squeeze depends only on the pad thickness (2.0 mm gives about 20%)
