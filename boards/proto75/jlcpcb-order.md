# JLCPCB order

Every field on JLCPCB's PCB + assembly quote form, top to bottom. The Notes column says when a field is left at the form's default, or what the default was when it's changed. The first order (5 assembled PCBs and 5 FR4 plates) was placed with these settings on 2026-12-09.

Upload from `build/fab/` (run `scripts/fab.py` first):

- `proto75-gerbers.zip`: on the quote page, before filling in the form (it sets the size and layers. Those can't be edited after)
- `proto75-bom-jlcpcb.csv`: BOM, after "Next" with assembly turned on
- `proto75-cpl-jlcpcb.csv`: placement (centroid) file, same step as the BOM. It has JLCPCB's rotation offsets (`JLCPCB_ROTATION` in `fab.py`)

The plate is a separate order in the same cart (see [Switch plate](#switch-plate)). `plate.py` writes its Gerbers.

## PCB

| Field | Set to | Notes |
| --- | --- | --- |
| Base Material | FR-4 | Default |
| Layers | 2 | Default. Read from the Gerbers |
| Dimensions | Read from the Gerbers | Default is 100 x 100. The board is about 316.4 x 127.8 mm. No rails are added |
| PCB Qty | 5 | Default. 5 is the minimum, all 5 get assembled |
| Product Type | Industrial/Consumer electronics | Default |

### PCB Specifications

| Field | Set to | Notes |
| --- | --- | --- |
| Different Design | 1 | Default |
| Delivery Format | Single PCB | Default. The board isn't panelized |
| PCB Thickness | 1.6mm | Default. The plate and case expect it |
| PCB Color | Red | Default is Green. The first order was red. White works too (the silkscreen then switches to black) |
| Silkscreen | White | Default |
| Material Type | FR4 TG135 | Default |
| Surface Finish | ENIG | Default is OSP. ENIG gives flat pads for the QFN and the fine-pitch parts |
| Gold Thickness | 1 U" | Default. Shows up once ENIG is picked |

### High-spec Options

| Field | Set to | Notes |
| --- | --- | --- |
| Outer Copper Weight | 1 oz | Default |
| Via Covering | Tented | Default |
| Via Plating Method | Not Specified | Default |
| Min via hole size/diameter | 0.3mm/(0.4/0.45mm) | Default. Vias are 0.3 mm with 0.6 mm pads |
| Board Outline Tolerance | ±0.2mm (Regular) | Default |
| Confirm Production file | Yes | Default is No. JLCPCB sends the processed files for approval before making the boards |
| Mark on PCB | Remove Mark | Default. Otherwise JLCPCB prints an order number somewhere on the board |
| Electrical Test | Flying Probe Fully Test | Default |
| Gold Fingers | No | Default |
| Castellated Holes | No | Default |
| Edge Plating | No | Default |
| Blind Slots | No | Default. The cutouts are full-depth |
| UL Marking | No | Default |
| Humidity Indicator Card | No | Default |

### Advanced Options (PCB)

Collapsed by default.

| Field | Set to | Notes |
| --- | --- | --- |
| 4-Wire Kelvin Test | No | Default |
| Paper between PCBs | No | Default |
| Appearance Quality | IPC Class 2 Standard | Default |
| Silkscreen Technology | Ink-jet Printing Silkscreen | Default |
| Package Box | With JLCPCB logo | Default |
| Inspection Report | No | Default |
| PCB Remark | Paste the text below | Empty by default |

PCB Remark:

```
Internal cutouts are in the Edge.Cuts layer: slots and rectangular windows for reverse-mount LEDs. Please mill every Edge.Cuts cutout.
```

## PCB Assembly

Turn on the PCB Assembly switch.

| Field | Set to | Notes |
| --- | --- | --- |
| PCBA Type | Standard | Default is Economic for some sizes. Standard has no part limits |
| Assembly Side | Both Sides | Default is Top Side. 371 SMT parts are on the bottom. The top has 2 SMT parts (the boot and reset buttons, SW100 and SW101) and the through-hole encoder (SW83). Standard PCBA does SMT and THT on both sides |
| PCBA Qty | 5 | Default. Each extra board adds its parts and soldering (setup, stencil, and extended part fees are once per order) |
| Edge Rails/Fiducials | Added by Customer | Default is Added by JLCPCB, which adds two 5 mm rails (316.32 x 137.71 mm). There is no "No" option. The board keeps 5 mm clear on both long edges. JLCPCB added the 5 mm rails on the first order anyway (V-cut, with the SMT fiducials and a serial QR code). The board has its own fiducials, three per side (FID1 to FID3 on the bottom, FID4 to FID6 on the top) |
| Confirm Parts Placement | Yes | Default is No. Check the placement preview before production (see below) |
| Stencil Storage | No | Default |
| Fixture Storage | No | Default |
| Parts Selection | By Customer (Self-Service) | Default. Every BOM line has an LCSC number |

### Advanced Options

| Field | Set to | Notes |
| --- | --- | --- |
| Bake Components | Yes, paste the text below | Default is No. The LEDs are moisture sensitive (MSL 5a). Picking Yes opens a remark box |
| Photo Confirmation | No | Default. Confirm Parts Placement covers it |
| Board Cleaning | No | Default |
| Conformal Coating | No | Default |
| Packaging | Antistatic bubble film | Default |
| Special stencil | No | Default |
| Depanel boards & edge rail before delivery | Yes | Default is No. JLCPCB adds rails anyway, and Yes ($3.31 on the first order) has them removed before shipping. Set after payment under Advanced Options |
| Solder Paste | High temp. | Default (lead-free) |
| Flying Probe Test | No | Default |
| Nitrogen reflow soldering | No | Default |
| Function test | No | Default. It needs firmware and a USB daughterboard |
| Assembly remark | Yes, paste the text below | Default is No |

Bake Components remark:

```
Please bake LED1-LED85 (SK6812MINI-E, LCSC C5149201) before reflow. They are moisture sensitive (MSL 5a). Follow the datasheet or J-STD-033 for bake time and temperature.
```

Assembly remark (the box cuts off at 500 characters, this is 490):

```
SMT on both sides (SW100, SW101 on top). SW83 (THT encoder, top): please hand-solder (bottom SMT LEDs are 3 mm away), trim leads to 1.5 mm or less.
LED1-LED85 (SK6812MINI-E): reverse-mount on the bottom, lens up through the cutout. Pin 1 (GND) at the silkscreen triangle. CPL rotations include a 180 degree offset for your library.
SW1-SW82: coordinates are the socket body center. SW83: shaft center.
U2 and U4: pin 1 at the silkscreen triangle. Turned 180 degrees they short power to GND.
```

SW83's through-hole pads are 3 to 4.4 mm from LED83 to LED85 on the bottom, under the 5 mm JLCPCB wants around a wave-soldered part. Hand soldering avoids that. If JLCPCB sends a DFM question about it, answer with the same. The 1.5 mm lead trim keeps SW83's leads clear of the case foam under the board. The hotswap sockets stand 1.85 mm tall. On the first order JLCPCB replied it can't promise the 1.5 mm (about 3 mm either way). The answer was to trim as short as possible, 3.5 mm at most, and clip anything longer by hand.

## BOM and placement

After uploading the BOM and CPL, JLCPCB matches every line by its LCSC number. Check:

- All 23 lines are matched and in stock (if a part is out of stock, stop and look for a replacement before ordering)
- 374 parts placed: 371 on the bottom, and SW83, SW100, and SW101 on the top (their CPL rows say Top). SW83's coordinates are the shaft center, not KiCad's origin at pin A. The SWD pads (TP1 to TP5), the screw holes (H1 to H3), and the fiducials aren't parts and stay out of the BOM and CPL
- The four stabilizers (ST28, ST57, ST59, ST76) are excluded from the BOM in the PCB and don't show up in either file
- The encoder (SW83) is the Bourns PEC11R-4215K-S0024 (C7275025), an extended part. JLCPCB lists it for wave soldering. It had 203 in stock on 2026-12-07
- The schematic carries every LCSC number, and `fab.py` stops with an error naming any part without one. C1525 (100 nF 0402) is one line for the 85 LED capacitors (82 keys, 3 lock indicators) and the 12 controller capacitors
- Extended parts add a setup fee of about $3 each. Most of these parts are extended
- The LED line comes in unselected with a "processing is difficult" warning (reverse mount). Tick it by hand. JLCPCB reviews it after the order and emails if it needs an extra fee
- JLCPCB has been out of the Kailh socket (C2803348). Swap it for the HanElectricity CPG151101S11-2 (C49352235) with the magnifier on that line. It's the same size and fits the same footprint

## Placement preview

The preview shows each part on the board, with JLCPCB's pin 1 as a magenta dot (or a "GND" label on the LEDs) and the board's pin 1 as a black silkscreen triangle. JLCPCB's part library doesn't always match KiCad's rotations. The offsets are in `JLCPCB_ROTATION` in `fab.py` (RP2040 180, regulator 90, flash 90, U2 90, LEDs 180, J1 180, Y1 180, encoder 270). A bottom part gets the offset minus KiCad's rotation, a top part the offset plus it. The first preview, with the plus rule on the bottom too, turned every bottom part at 90 or 270 degrees around (U1, U2, U4, Q1, J1, and D1 to D82). Check every part type:

- U1: the magenta dot sits at the silkscreen triangle (pin 1 at the QFN corner), and the leads line up with the pads
- U2, U3, U4, U5, Q1: the magenta dot at the silkscreen triangle, and the leads sit on the pad columns (U4's body lies the long way between its two pad columns). U2 and U4 first: turned 180 degrees, U2 shorts 5 V to GND and U4 shorts 3.3 V to GND
- U6: the magenta dot at the silkscreen triangle. It has no offset
- J1: a top-entry header (the plug pushes straight onto the board face). Pins 1 to 4 at the front, open side toward the back, where the wires leave. This is a new part (X1224WRS-04-LPV01, C528030). Its 180 offset comes from the first preview
- Y1: pin 1 at its silkscreen dot. It was on the top of the earlier board and is on the bottom here. Its offset is unchecked
- Diodes: the stripe (cathode) faces the row line. D1 to D82 are at the same rotation. D83 (the encoder switch's diode) is turned 90 degrees from them
- LEDs: "GND" sits on the pad next to the silkscreen triangle. All 85 have the same rotation here. The earlier board alternated them by row
- Hotswap sockets: the two pins sit in the plated holes and both metal tabs sit on their pads
- SW83 (encoder, top side): pins A, C, and B face the right board edge, the two switch pins face the left, and the shaft sits on the plate's knob position. Its 270 offset was right in the first preview
- SW100 and SW101 (boot and reset, top side, under the spacebar): lined up with their 4 pads the same way as the footprint. 180 degrees is fine (it's a 2-terminal switch). 90 degrees shorts the switch closed. They have no offset. An earlier board (v1.0.0) was built with this same part on its top at rotation 0 and no offset
- Resistors, capacitors: no polarity. A 90 degree turn on a 0402 would still show on the pads

After uploading the new CPL, check that every pin 1 dot sits on its silkscreen triangle again, U1, U2, U4, Q1, J1, and a few diodes first.

## Switch plate

The FR4 plate is a second PCB order with no assembly, added to the same cart. Upload `build/proto75-plate-gerbers.zip` on a new quote page. It's a plain plate with no copper, ordered as the cheapest board that fits. Every field not listed stays at its default.

| Field | Set to | Notes |
| --- | --- | --- |
| Layers | 1 | Read from the Gerbers (top copper and mask only) |
| Dimensions | 327.38 x 136.88 mm | Read from the Gerbers. The outline includes the gasket tabs |
| PCB Qty | 5 | Default. 5 is the minimum |
| PCB Thickness | 1.6mm | Default. The case is built for 1.6 mm FR4 |
| PCB Color | White | Default is Green. Any color works. It shows between the keycaps |
| Surface Finish | Whichever is cheapest | There's no copper to finish |
| Confirm Production file | Yes | Default is No. Check that every cutout and slot is there |
| Mark on PCB | Remove Mark | Default |
| PCB Remark | Paste the text below | Empty by default |
| PCB Assembly | Off | Default |

PCB Remark (the box takes 200 characters, this is 183):

```
Keyboard switch plate, no copper. Please mill every Edge.Cuts cutout, including the 1 mm slots. The 1.1 mm webs beside the stabilizer cutouts are intended. Please produce as designed.
```

The underside may come without solder mask (bare FR4) on a 1-layer board. It faces the PCB and doesn't show.
