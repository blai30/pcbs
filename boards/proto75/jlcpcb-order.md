# JLCPCB order

Every field on JLCPCB's PCB + assembly quote form, top to bottom. The Notes column says when a field is left at the form's default, or what the default was when it's changed. The board has never been ordered. Nothing here is confirmed against the live form yet.

Upload from `build/fab/` (run `scripts/fab.py` first):

- `proto75-gerbers.zip`: on the quote page, before filling in the form (it sets the size and layers. Those can't be edited after)
- `proto75-bom-jlcpcb.csv`: BOM, after "Next" with assembly turned on
- `proto75-cpl-jlcpcb.csv`: placement (centroid) file, same step as the BOM. It has JLCPCB's rotation offsets (`JLCPCB_ROTATION` in `fab.py`)

The plate is a separate order. `plate.py` writes its Gerbers.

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
| PCB Color | White | Default is Green |
| Silkscreen | Black | Default is White. Switches to black on its own with a white board |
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
| Assembly Side | Both Sides | Default is Top Side. 373 SMT parts are on the bottom. The encoder (SW83) is the only top part (through-hole). Standard PCBA does SMT and THT on both sides |
| PCBA Qty | 5 | Default. Each extra board adds its parts and soldering (setup, stencil, and extended part fees are once per order) |
| Edge Rails/Fiducials | No | Default is Added by JLCPCB. The board keeps 5 mm clear on both long edges. JLCPCB can assemble it without rails. The board has its own fiducials (three, on the bottom) |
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
| Depanel boards & edge rail before delivery | No | Default. There are no rails to remove |
| Solder Paste | High temp. | Default (lead-free) |
| Flying Probe Test | No | Default |
| Nitrogen reflow soldering | No | Default |
| Function test | No | Default. It needs firmware and a USB daughterboard |
| Assembly remark | Yes, paste the text below | Default is No |

Bake Components remark:

```
Please bake LED1-LED85 (SK6812MINI-E, LCSC C5149201) before reflow. They are moisture sensitive (MSL 5a). Follow the datasheet or J-STD-033 for bake time and temperature.
```

Assembly remark (the box cuts off at 500 characters, this is 465):

```
SMT on the bottom. Only SW83 (THT encoder) on top: please trim its leads to 1.5 mm or less below the board.
LED1-LED85 (SK6812MINI-E) are reverse-mount, lens facing up through the cutout. Pin 1 (GND) is the pad at the silkscreen triangle. CPL rotations include a 180 degree offset for JLCPCB's library.
SW1-SW82: coordinates are the socket body center. SW83: shaft center.
U2 (USBLC6-2SC6): pin 1 at the silkscreen triangle. Turned 180 degrees it shorts 5 V to GND.
```

The 1.5 mm lead trim keeps SW83's leads clear of the case foam under the board. The hotswap sockets stand 1.85 mm tall.

## BOM and placement

After uploading the BOM and CPL, JLCPCB matches every line by its LCSC number. Check:

- All 23 lines are matched and in stock (if a part is out of stock, stop and look for a replacement before ordering)
- 374 parts placed: 373 on the bottom and SW83 on the top (its CPL row says Top). Its coordinates are the shaft center, not KiCad's origin at pin A. The SWD pads (TP1 to TP5), the screw holes (H1 to H3), and the fiducials aren't parts and stay out of the BOM and CPL
- The four stabilizers (ST28, ST57, ST59, ST76) are excluded from the BOM in the PCB and don't show up in either file
- The encoder (SW83) is the Bourns PEC11R-4215K-S0024 (C7275025), an extended part. JLCPCB lists it for wave soldering. It had 203 in stock on 2026-12-07
- The schematic carries every LCSC number, and `fab.py` stops with an error naming any part without one. C1525 (100 nF 0402) is one line for the 85 LED capacitors (82 keys, 3 lock indicators) and the 12 controller capacitors
- Extended parts add a setup fee of about $3 each. Most of these parts are extended
- The LED line comes in unselected with a "processing is difficult" warning (reverse mount). Tick it by hand. JLCPCB reviews it after the order and emails if it needs an extra fee
- JLCPCB has been out of the Kailh socket (C2803348). Swap it for the HanElectricity CPG151101S11-2 (C49352235) with the magnifier on that line. It's the same size and fits the same footprint

## Placement preview

The preview shows each part on the board, with JLCPCB's pin 1 as a magenta dot (or a "GND" label on the LEDs) and the board's pin 1 as a black silkscreen triangle. JLCPCB's part library doesn't always match KiCad's rotations. The offsets are in `JLCPCB_ROTATION` in `fab.py` (RP2040 180, regulator 90, flash 90, U2 90, LEDs 180, encoder 270). All but the encoder's come from an earlier board that used the same parts on the bottom side. Check every part type:

- U1: the magenta dot sits at the silkscreen triangle (pin 1 at the QFN corner), and the leads line up with the pads
- U2, U3, U4, U5, Q1: the magenta dot at the silkscreen triangle, and the leads sit on the pad columns (U4's body lies the long way between its two pad columns). U2 first: turned 180 degrees it shorts 5 V to GND
- U6: the magenta dot at the silkscreen triangle. It has no offset
- J1: the connector faces the back of the board, with its mating opening toward the edge. This is a new part (X1224WRS-04-LPV01, C528030) with no offset. It's the part most likely to come in turned
- Y1: pin 1 at its silkscreen dot. It was on the top of the earlier board and is on the bottom here. Its offset is unchecked
- Diodes: the stripe (cathode) faces the row line. D1 to D82 are at the same rotation. D83 (the encoder switch's diode) is turned 90 degrees from them
- LEDs: "GND" sits on the pad next to the silkscreen triangle. All 85 have the same rotation here. The earlier board alternated them by row
- Hotswap sockets: the two pins sit in the plated holes and both metal tabs sit on their pads
- SW83 (encoder, top side): pins A, C, and B face the right board edge, the two switch pins face the left, and the shaft sits on the plate's knob position. Its 270 offset comes from LCSC's EasyEDA footprint and isn't checked yet
- SW100 and SW101: lined up with their 4 pads the same way as the footprint (either way round works, it's a 2-terminal switch)
- Resistors, capacitors: no polarity. A 90 degree turn on a 0402 would still show on the pads

Rotations that aren't confirmed against JLCPCB's preview: SW83 (new part, offset 270, the only top-side part), J1 (new part), Y1 (first time on the bottom), the LEDs (a different rotation phase than the earlier board, same offset), and the diodes (270 here, 0 for D83, 90 and 180 on the earlier board). Everything else uses an offset checked on the earlier board's bottom side.
