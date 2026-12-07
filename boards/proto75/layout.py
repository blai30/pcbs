"""Shared layout for Proto75: keys, plate, screws, tabs, case, and stack-up. Plain Python and shapely.

Two frames, in mm:
- Plate: origin at the key area's front-left corner (the arrow keys' front edge), x to the right, y
  toward the back, w up from the plate's top face. The plate, PCB, and every wall and screw are
  built in this frame. kicad_xy() converts to KiCad (y down).
- Case: X from the left face, Y from the top front edge toward the back, Z up from the desk.
"""

import json
import math
import os
from dataclasses import dataclass

from shapely import LineString, MultiPoint, Point, box, unary_union

HERE = os.path.dirname(os.path.abspath(__file__))
LAYOUT_JSON = os.path.join(HERE, "layout.json")

UNIT = 19.05
# Keycap skirts are one unit minus this, both ways.
KEYCAP_GAP = 1.05
# A pressed keycap's skirt walls come down to about 2.5 mm above the plate. Screw heads stay this far
# inside the keycap edge.
SKIRT_WALL = 1.5
SWITCH_CUTOUT = 14.0
# MX top housing, above the plate.
SWITCH_HOUSING = 15.6
# Keep-out margin around housings.
HOUSING_MARGIN = 0.3
CUTOUT_RADIUS = 0.5
# KiCad position of the plate frame's origin.
KICAD_ORIGIN = (50.0, 200.0)


@dataclass(frozen=True)
class Key:
    name: str
    # Switch center.
    x: float
    y: float
    # Keycap width at the skirt, in units.
    units: float
    # The key's slot (before the keycap gap): left and front edges.
    left: float
    bottom: float

    def keycap(self):
        """The keycap skirt's footprint."""
        half = KEYCAP_GAP / 2
        return box(self.left + half, self.bottom + half, self.left + self.units * UNIT - half, self.bottom + UNIT - half)

    def inside_skirt(self):
        """Where a screw head can sit under this keycap: inside the skirt walls."""
        return self.keycap().buffer(-SKIRT_WALL, join_style="mitre")


def parse_kle(rows):
    """Keys from keyboard-layout-editor.com JSON rows. Handles x, y, w, w2, and l (stepped)."""
    raw = []
    y = 0.0
    for row in rows:
        x, width, bottom_width, stepped = 0.0, 1.0, None, False
        for item in row:
            if isinstance(item, dict):
                x += item.get("x", 0)
                y += item.get("y", 0)
                width = item.get("w", width)
                bottom_width = item.get("w2", bottom_width)
                stepped = item.get("l", stepped)
                continue
            label = item.split("\n")[-1] or "Space"
            units = max(width, bottom_width or width)
            # A stepped key's switch sits under its raised top part, at the left.
            switch = width / 2 if stepped else units / 2
            raw.append((label, x, y, units, switch))
            x += width
            width, bottom_width, stepped = 1.0, None, False
        y += 1
    depth = max(key_y for _, _, key_y, _, _ in raw) + 1
    keys, seen = [], set()
    for label, key_x, key_y, units, switch in raw:
        # The second Shift, Ctrl, and Alt are the right ones.
        name = "Right " + label if label in seen else label
        seen.add(label)
        bottom = (depth - key_y - 1) * UNIT
        keys.append(Key(name, (key_x + switch) * UNIT, bottom + UNIT / 2, units, key_x * UNIT, bottom))
    return keys


with open(LAYOUT_JSON, encoding="utf-8") as file:
    KEYS = parse_kle(json.load(file))
KEY = {key.name: key for key in KEYS}
AREA_WIDTH = max(key.left + key.units * UNIT for key in KEYS)
AREA_DEPTH = max(key.bottom + UNIT for key in KEYS)


def kicad_xy(x, y):
    return (KICAD_ORIGIN[0] + x, KICAD_ORIGIN[1] - y)


def rounded_box(left, bottom, right, top, radius=CUTOUT_RADIUS):
    return box(left, bottom, right, top).buffer(-radius).buffer(radius, quad_segs=8)


# Stabilizers: each housing's distance from the switch, by keycap width.
STAB_SPANS = {2.0: 11.90625, 2.25: 11.90625, 6.25: 50.00625}
# PCB holes relative to each housing in the standard orientation, as (y, diameter): the small hole
# toward the back, the big one toward the front. The wire runs along the big-hole side.
STAB_SMALL_HOLE = (6.985, 3.048)
STAB_BIG_HOLE = (-8.255, 3.9878)
# Flipped (big holes toward the back) to put the wire behind the switch line.
FLIPPED_STABS = {"Space"}
# Housing keep-out, standard orientation: half width, then front and back edges from the key's y.
STAB_HOUSING_HALF = 3.5
STAB_HOUSING_Y = (-10.5, 8.8)
# The wire's sweep, either side of the big holes' line.
STAB_WIRE_HALF = 2.0
# Plate cutout per housing, standard orientation: width, then front and back edges from the key's y.
STAB_CUTOUT = (7.0, -9.0, 7.0)


@dataclass(frozen=True)
class Stabilizer:
    key: Key
    span: float
    flipped: bool

    def sign(self):
        # Flips y offsets for a flipped stabilizer.
        return -1 if self.flipped else 1

    def housings(self):
        return [self.key.x - self.span, self.key.x + self.span]

    def holes(self):
        """PCB holes as (x, y, diameter)."""
        return [(x, self.key.y + self.sign() * offset, diameter) for x in self.housings() for offset, diameter in (STAB_SMALL_HOLE, STAB_BIG_HOLE)]

    def housing_boxes(self):
        """Each housing's footprint on the PCB."""
        low, high = sorted(self.sign() * value for value in STAB_HOUSING_Y)
        return [box(x - STAB_HOUSING_HALF, self.key.y + low, x + STAB_HOUSING_HALF, self.key.y + high) for x in self.housings()]

    def keepout(self):
        """Housings plus the wire's sweep."""
        wire_y = self.key.y + self.sign() * STAB_BIG_HOLE[0]
        wire = box(self.key.x - self.span, wire_y - STAB_WIRE_HALF, self.key.x + self.span, wire_y + STAB_WIRE_HALF)
        return unary_union(self.housing_boxes() + [wire])

    def cutouts(self):
        width, front, back = STAB_CUTOUT
        low, high = sorted(self.sign() * value for value in (front, back))
        return [rounded_box(x - width / 2, self.key.y + low, x + width / 2, self.key.y + high) for x in self.housings()]


STABILIZERS = [Stabilizer(key, STAB_SPANS[key.units], key.name in FLIPPED_STABS) for key in KEYS if key.units in STAB_SPANS]


def switch_cutouts():
    half = SWITCH_CUTOUT / 2
    return [rounded_box(key.x - half, key.y - half, key.x + half, key.y + half) for key in KEYS]


def key_cutouts():
    """Every switch and stabilizer cutout in the plate."""
    return switch_cutouts() + [cutout for stabilizer in STABILIZERS for cutout in stabilizer.cutouts()]


def housing_keepouts():
    """Switch and stabilizer housings, wires, and margins: no screw head goes here."""
    half = SWITCH_HOUSING / 2 + HOUSING_MARGIN
    switches = [box(key.x - half, key.y - half, key.x + half, key.y + half) for key in KEYS]
    return unary_union(switches + [stabilizer.keepout().buffer(HOUSING_MARGIN, join_style="mitre") for stabilizer in STABILIZERS])


# Plate: the key area plus this margin all around.
PLATE_MARGIN = 1.5
PLATE_CORNER = 1.0
# Drilled holes keep this much plate to any cutout or edge. JLC's 3 mm rule is for routed slots.
MIN_HOLE_WEB = 1.5


@dataclass(frozen=True)
class Screw:
    name: str
    x: float
    y: float
    # Screw size (M2 or M1.6), head diameter and height.
    size: float
    head: float
    head_height: float
    # Spacer tube outside diameter, 0 for none (the screw passes through a plain hole).
    spacer: float
    enabled: bool = True

    def hole(self):
        """The round hole in the plate and PCB."""
        passing = self.spacer or self.size
        return Point(self.x, self.y).buffer((passing + 2 * SPACER_CLEARANCE) / 2, quad_segs=16)

    def head_disk(self):
        return Point(self.x, self.y).buffer(self.head / 2, quad_segs=16)


SPACER_CLEARANCE = 0.75
M2 = {"size": 2.0, "head": 3.8, "head_height": 1.55, "spacer": 4.0}
M16 = {"size": 1.6, "head": 3.0, "head_height": 1.25, "spacer": 0.0}


# A screw tongue is a pad of the head radius plus this, around the screw.
TONGUE_MARGIN = 1.5
# Each spacebar screw's tongue keeps this much room to the stabilizer housing next to it.
TONGUE_HOUSING_CLEARANCE = 2.3


def _spacebar_screw_x(side):
    """TONGUE_HOUSING_CLEARANCE from the stabilizer housing on that side, toward the switch."""
    space = KEY["Space"]
    stabilizer = next(stab for stab in STABILIZERS if stab.key is space)
    housing = stabilizer.housings()[0 if side < 0 else 1]
    reach = STAB_HOUSING_HALF + TONGUE_HOUSING_CLEARANCE + M2["head"] / 2 + TONGUE_MARGIN
    return housing - side * reach


# Screws 4.5 mm in from the spacebar's front edge: inside its skirt, clear of the wire behind.
SPACEBAR_SCREW_Y = KEY["Space"].bottom + 4.5
SCREWS = [
    Screw("Space left", _spacebar_screw_x(-1), SPACEBAR_SCREW_Y, **M2),
    Screw("Space right", _spacebar_screw_x(1), SPACEBAR_SCREW_Y, **M2),
    Screw("Right Shift", KEY["Right Shift"].left + KEY["Right Shift"].units * UNIT - 4.7, KEY["Right Shift"].y, **M2),
    # Optional, for the front-left corner if the printed case lifts there.
    Screw("Tab", KEY["Tab"].left + 3.95, KEY["Tab"].y, enabled=False, **M16),
]


def screws():
    return [screw for screw in SCREWS if screw.enabled]


def screw_key(screw):
    """The key a screw hides under."""
    return KEY[screw.name.split(" ")[0] if screw.name.startswith("Space") else screw.name]


# Gasket tabs: plain rounded rectangles out from the plate's main edge.
TAB_WIDTH = 12.0
TAB_DEPTH = 5.0
TAB_RADIUS = 1.5
FRONT_TABS = (25.0, 70.0, 131.0, 220.0, 285.0)
# Roughly symmetric about the daughterboard, with a gap over its pocket.
BACK_TABS = (25.0, 72.0, 120.0, 194.0, 241.0, 290.0)
LEFT_TABS = (40.0,)
RIGHT_TABS = (70.0,)
# Each pad sits on its tab only. Its depth leaves the top pad pocket a CNC_WALL rib to the key openings.
PAD_SIZE = (10.0, 4.2)
# Pad corners are rounded so the pockets (PadClearance larger) get the 1.5 mm CNC corner radius.
PAD_CORNER = 1.2
# Edge chamfer on openings (USB-C rim, key openings).
SOFT_CHAMFER = 0.5
# The smallest inside corner radius a cutter leaves, and the thinnest wall (the CNC minimums).
CNC_RADIUS = 1.5
CNC_WALL = 1.5
# The thinnest wall around a daughterboard post's screw hole: a tapped or self-tapped screw boss, not a wall the
# cutter has to leave standing on its own.
MIN_POST_WALL = 1.0


def plate_main():
    """The plate's rectangle, before tabs and cutouts."""
    return rounded_box(-PLATE_MARGIN, -PLATE_MARGIN, AREA_WIDTH + PLATE_MARGIN, AREA_DEPTH + PLATE_MARGIN, PLATE_CORNER)


def tabs():
    """Every tab as (side, polygon). Each overlaps the main edge by 1 mm so the union is clean."""
    left, front, right, back = -PLATE_MARGIN, -PLATE_MARGIN, AREA_WIDTH + PLATE_MARGIN, AREA_DEPTH + PLATE_MARGIN
    half = TAB_WIDTH / 2
    result = [("front", rounded_box(x - half, front - TAB_DEPTH, x + half, front + 1, TAB_RADIUS)) for x in FRONT_TABS]
    result += [("back", rounded_box(x - half, back - 1, x + half, back + TAB_DEPTH, TAB_RADIUS)) for x in BACK_TABS]
    result += [("left", rounded_box(left - TAB_DEPTH, y - half, left + 1, y + half, TAB_RADIUS)) for y in LEFT_TABS]
    result += [("right", rounded_box(right - 1, y - half, right + TAB_DEPTH, y + half, TAB_RADIUS)) for y in RIGHT_TABS]
    return result


def pads():
    """Pad footprints, centered on the part of each tab past the main edge."""
    width, depth = PAD_SIZE
    result = []
    for side, tab in tabs():
        x0, y0, x1, y1 = tab.bounds
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if side == "front":
            cy = -PLATE_MARGIN - TAB_DEPTH / 2
        elif side == "back":
            cy = AREA_DEPTH + PLATE_MARGIN + TAB_DEPTH / 2
        elif side == "left":
            cx = -PLATE_MARGIN - TAB_DEPTH / 2
        else:
            cx = AREA_WIDTH + PLATE_MARGIN + TAB_DEPTH / 2
        along_x = side in ("front", "back")
        half_x, half_y = (width / 2, depth / 2) if along_x else (depth / 2, width / 2)
        result.append(rounded_box(cx - half_x, cy - half_y, cx + half_x, cy + half_y, PAD_CORNER))
    return result


def plate_outline():
    return unary_union([plate_main()] + [tab for _, tab in tabs()]).simplify(0.002)


def plate_holes():
    """Switch and stabilizer cutouts plus the screw holes."""
    return key_cutouts() + [screw.hole() for screw in screws()]


# Parts keep this much board to the PCB's front and back edges (JLCPCB assembles without rails).
PART_EDGE_CLEARANCE = 5.0
# How far bottom-side parts reach from a switch center: the LED window south, the socket pads north.
PART_REACH_SOUTH = 6.6
PART_REACH_NORTH = 6.33
# The PCB's left and right edges, outside the key area.
PCB_SIDE_MARGIN = 1.0


def pcb_outline():
    """The PCB: every bottom-side part keeps PART_EDGE_CLEARANCE to the front and back edges."""
    front = min(key.y for key in KEYS) - PART_REACH_SOUTH - PART_EDGE_CLEARANCE
    back = max(key.y for key in KEYS) + PART_REACH_NORTH + PART_EDGE_CLEARANCE
    return rounded_box(-PCB_SIDE_MARGIN, front, AREA_WIDTH + PCB_SIDE_MARGIN, back, PLATE_CORNER)


def cavity_bounds():
    """The bottom case cavity's rectangle before PlateClearance: room for the plate and the PCB."""
    return unary_union([plate_main(), pcb_outline()]).bounds


# Flex cuts. Routed slots keep JLC's 3 mm to every cutout and edge.
CUT_WIDTH = 1.0
MIN_SLOT_WEB = 3.0
# --row-cuts (other fabs): cuts stop this far from any cutout.
ROW_CUT_CLEARANCE = 1.5
BRIDGE_WIDTH = 3.0
# Default cuts: along the F-row gap, and down the gap left of the nav column (above the up arrow).
F_ROW_GAP_Y = KEY["Esc"].bottom - (KEY["Esc"].bottom - (KEY["1"].bottom + UNIT)) / 2
NAV_GAP_X = (KEY["Backspace"].left + KEY["Backspace"].units * UNIT + KEY["Insert"].left) / 2
F_ROW_CUT = (F_ROW_GAP_Y, 5.0, AREA_WIDTH - 5.0, (78.0, 157.0, 236.0))
NAV_CUT = (NAV_GAP_X, KEY["\u2191"].y + SWITCH_CUTOUT / 2 + MIN_SLOT_WEB + CUT_WIDTH / 2 + 1.0, F_ROW_GAP_Y - CUT_WIDTH - MIN_SLOT_WEB)
# --row-cuts: between key rows, bridges staggered row to row.
ROW_CUT_YS = [KEY[name].bottom for name in ("1", "Tab", "Caps Lock", "Shift")]
ROW_CUT_BRIDGES = ((60.0, 140.0, 220.0, 300.0), (100.0, 180.0, 260.0))


def slot(start, end):
    """A round-ended cut from start to end (its centerline)."""
    return LineString([start, end]).buffer(CUT_WIDTH / 2, quad_segs=8)


def _cut_pieces(fixed, start, end, bridges, horizontal):
    """A straight cut from start to end along the fixed coordinate, with a bridge at each center."""
    edges = [start] + [edge for center in bridges for edge in (center - BRIDGE_WIDTH / 2, center + BRIDGE_WIDTH / 2)] + [end]
    radius = CUT_WIDTH / 2
    pieces = []
    for i in range(0, len(edges), 2):
        piece_start, piece_end = edges[i] + radius, edges[i + 1] - radius
        pieces.append(slot((piece_start, fixed), (piece_end, fixed)) if horizontal else slot((fixed, piece_start), (fixed, piece_end)))
    return pieces


def default_cuts():
    y, x0, x1, bridges = F_ROW_CUT
    x, y0, y1 = NAV_CUT
    return _cut_pieces(y, x0, x1, bridges, True) + _cut_pieces(x, y0, y1, (), False)


def row_cuts():
    radius = CUT_WIDTH / 2
    keep_out = unary_union(key_cutouts() + [screw.hole() for screw in screws()]).buffer(ROW_CUT_CLEARANCE + radius + 0.02, quad_segs=16)
    cuts = []
    for index, y in enumerate(ROW_CUT_YS):
        bridges = ROW_CUT_BRIDGES[index % 2]
        edges = [5.0] + [edge for center in bridges for edge in (center - BRIDGE_WIDTH / 2, center + BRIDGE_WIDTH / 2)] + [AREA_WIDTH - 5.0]
        for i in range(0, len(edges), 2):
            line = LineString([(edges[i] + radius, y), (edges[i + 1] - radius, y)]).difference(keep_out)
            cuts += [piece.buffer(radius, quad_segs=8) for piece in getattr(line, "geoms", [line]) if piece.length > 2]
    return cuts


# Reverse-mount LED windows in the PCB (routed cutouts), south of each switch: width, height, center offset.
# The size is the drawn Edge.Cuts window of lib/proto75.pretty/LED_MX_6028R.kicad_mod, centered on the footprint
# origin, which sits LED_OFFSET from the switch center (test_layout checks both).
LED_WINDOW = (3.5, 3.14)
LED_OFFSET = -5.08
# PCB row cuts: shifted off each row line so they keep MIN_SLOT_WEB to the LED windows above it, plus the
# half stroke KiCad adds to the footprint window.
PCB_CUT_OFFSET = 0.75
# Where the row cuts start, from the key area's left edge.
PCB_CUT_START = 5.0
HOUSING_CUT_CLEARANCE = 2.0
MIN_CUT_LENGTH = 20.0


def led_windows():
    half_width, half_height = LED_WINDOW[0] / 2, LED_WINDOW[1] / 2
    return [box(key.x - half_width, key.y + LED_OFFSET - half_height, key.x + half_width, key.y + LED_OFFSET + half_height) for key in KEYS]


def pcb_row_cuts():
    """One straight cut per row gap, held only at its ends. A cut stops at the first stabilizer housing,
    screw hole, or LED window in its way. Pieces shorter than MIN_CUT_LENGTH are dropped."""
    radius = CUT_WIDTH / 2
    # The 0.01 covers the buffer's polygon approximation of the round corners.
    keep_out = unary_union(
        [shape.buffer(HOUSING_CUT_CLEARANCE + radius + 0.01) for stabilizer in STABILIZERS for shape in stabilizer.housing_boxes()]
        + [screw.hole().buffer(MIN_HOLE_WEB + radius) for screw in screws()]
        + [window.buffer(MIN_SLOT_WEB + radius) for window in led_windows()]
    )
    # Stop MIN_SLOT_WEB short of the nav column cut.
    end = NAV_CUT[0] - CUT_WIDTH - MIN_SLOT_WEB
    cuts = []
    for row_y in ROW_CUT_YS:
        y = row_y - PCB_CUT_OFFSET
        line = LineString([(PCB_CUT_START + radius, y), (end - radius, y)]).difference(keep_out)
        cuts += [piece.buffer(radius, quad_segs=8) for piece in getattr(line, "geoms", [line]) if piece.length + CUT_WIDTH >= MIN_CUT_LENGTH]
    return cuts


def pcb_cuts():
    """Every PCB flex cut: the plate's default cuts plus the row cuts."""
    return default_cuts() + pcb_row_cuts()


# Keycaps, for clearance checks: a pressed keycap's skirt walls come down to this height above the
# plate. Inside the walls nothing comes lower than this (spare spacebar stems included).
KEYCAP_BOTTOM_OUT = 2.5
KEYCAP_INNER = 6.0
@dataclass(frozen=True)
class Daughterboard:
    """A UDB USB-C daughterboard, measured from its board center (case X right, case Y back)."""
    name: str
    width: float
    depth: float
    corner: float
    thickness: float
    holes: tuple
    post_diameter: float
    # The hole in each post: a heat-set insert hole or a screw's pilot hole.
    screw_hole: float
    screw_depth: float
    usb_offset: float
    usb_size: tuple
    usb_overhang: float
    # How far the board's back edge sits in front of where usb_overhang alone puts it. The receptacle's face
    # then sits this far in front of the port face (UsbPortY), and the plug reaches in through the opening.
    port_setback: float
    usb_center_above_board: float
    # The receptacle's through-hole shell legs on the board's bottom, as (x, y, width, depth) oval pads (long along
    # y). The legs and their solder stick out under the board, so the posts and ledge keep clear of them.
    usb_legs: tuple
    connector: tuple
    connector_size: tuple
    plug_bay: tuple
    tall: float

    def outline(self):
        # The hull of the four corner circles, so full-round ends (corner = depth / 2, the S1) work too.
        x, y = self.width / 2 - self.corner, self.depth / 2 - self.corner
        return MultiPoint([(-x, -y), (x, -y), (x, y), (-x, y)]).buffer(self.corner, quad_segs=16).convex_hull

    def leg_pads(self):
        """The shell legs' oval pads, grown by LEG_CLEARANCE."""
        return [
            LineString([(x, y - (depth - width) / 2), (x, y + (depth - width) / 2)]).buffer(width / 2 + LEG_CLEARANCE)
            for x, y, width, depth in self.usb_legs
        ]

    def back_ledge(self):
        """Depth of the ledge along the pocket's back wall, from the wall forward. It keeps CNC_WALL (plus 0.1 mm)
        between the floor pocket and the full USB-C opening, which dips below the board."""
        return CNC_WALL + 0.1 - (USB_OPENING_START + self.usb_overhang + self.port_setback - BOARD_CLEARANCE)

    def port_to_center(self):
        """Case Y distance from the port face (UsbPortY) forward to the board's center."""
        return self.usb_overhang + self.port_setback + self.depth / 2


# UDB S1 (unified-daughterboard.github.io S1 drawings): 40 x 9 mm with R4.5 ends, two M3 holes 33 mm apart. The
# Pico-EZmate header is on top. The plug and cable bend need S1 tall above the board. The receptacle's shell
# legs come from the UDB-S KiCad board (HRO TYPE-C-31-M-12 footprint). M3 heat-set inserts in the posts.
S1 = Daughterboard(
    name="S1", width=40.0, depth=9.0, corner=4.5, thickness=1.6, holes=((-16.5, 0.0), (16.5, 0.0)),
    post_diameter=7.0, screw_hole=4.0, screw_depth=4.5,
    usb_offset=7.6, usb_size=(8.94, 7.3, 3.26), usb_overhang=1.3, port_setback=0.0, usb_center_above_board=1.63,
    usb_legs=((3.28, 3.2, 1.3, 1.7), (11.92, 3.2, 1.3, 1.7), (3.28, -0.98, 1.1, 2.2), (11.92, -0.98, 1.1, 2.2)),
    connector=(-9.5, 0.0), connector_size=(6.6, 4.5, 1.49), plug_bay=(0.0, 0.0), tall=3.5,
)
# UDB C5.0 (UDB-C repo STEP models, uDB-C3 JST and uDB-C4 Molex): 18 x 16.5 mm, R2, four M2 holes 14 x 12.5 mm
# apart. The receptacle's back face is flush with the back edge. The cable header sits at the front edge
# facing forward (the size covers both the JST-SH and the Pico-EZmate version), and its plug needs a bay in
# front of the board. The shell legs come from the UDB-C KiCad board. Flush, its pocket would leave too thin a
# back wall above the USB-C opening, so it sits 1 mm forward of the port face. The posts are as big as they can be
# and keep LEG_CLEARANCE to the front shell legs' pads. M2 self-tapping screws go into 1.6 mm pilot holes (a CNC
# case taps M2 there), no inserts.
C5 = Daughterboard(
    name="C5", width=18.0, depth=16.5, corner=2.0, thickness=1.6, holes=((-7.0, -6.25), (-7.0, 6.25), (7.0, -6.25), (7.0, 6.25)),
    post_diameter=3.6, screw_hole=1.6, screw_depth=4.0,
    usb_offset=0.0, usb_size=(8.94, 7.9, 4.21), usb_overhang=0.0, port_setback=1.0, usb_center_above_board=1.155,
    usb_legs=((-4.3, 5.65, 1.3, 1.9), (4.3, 5.65, 1.3, 1.9), (-4.3, 1.45, 1.1, 2.2), (4.3, 1.45, 1.1, 2.2)),
    connector=(0.0, -5.4), connector_size=(6.6, 5.0, 2.9), plug_bay=(10.0, 12.0), tall=3.5,
)
DAUGHTERBOARDS = {"C5": C5, "S1": S1}
# PROTO75_DAUGHTERBOARD=S1 builds and checks the case for the S1.
DAUGHTERBOARD = os.environ.get("PROTO75_DAUGHTERBOARD", "C5")
BOARD_CLEARANCE = 0.3
# Posts and ledge to the receptacle's shell-leg pads. The solder fillet stays on the pad.
LEG_CLEARANCE = 0.25
# The full-size USB-C opening starts this far behind the port face. A max-size plug's overmold stops 0.3 mm behind it.
# In front of that, the opening doesn't dip below the board, which keeps it clear of the inserts.
USB_OPENING_START = 0.2


def daughterboard():
    return DAUGHTERBOARDS[DAUGHTERBOARD]


# J1, the cable header on the PCB bottom (right angle, opening toward the back), plate frame center and size.
J1 = (146.0, 15.73)
J1_SIZE = (6.6, 4.5, 1.4)
# The controller's parts sit in this box under the spacebar (x0, y0, x1, y1, plate frame).
CONTROLLER_ZONE = (96.0, 3.0, 166.0, 18.0)
# The USB-C opening's top stays this far below the hook line. The bottom case's back step sits
# ShellClearance under the hook line, so this leaves 1.5 mm of wall over the chamfered opening.
USB_BELOW_HOOK = 2.5
# Hooks are centered at these fractions of the case width, none at the center (the USB-C port).
HOOK_FRACTIONS = (0.125, 0.375, 0.625, 0.875)
# The hook line sits this far above the front height. Everything on the top case's front skirt is
# below it, so the top case can swing closed around the hooks.
HOOK_MARGIN = 1.0
# The back band is the drape behind this plate y: the back face and the back corners' rounds. There
# the top case's shell stops at the hook line instead of reaching the desk.
BACK_BAND_Y = AREA_DEPTH + 2.0
# The top case's side shells end at BACK_BAND_Y, and the bottom case's full-width back block starts
# ShellClearance behind them. The block's corner at the inset side wall gets this plan view radius (the
# CNC minimum), and the shell's end corner the same radius less ShellClearance, so the gap stays even.
JUNCTION_RADIUS = 1.5
BAR_CLEARANCE = 0.3

# VarSet parameters: name -> (start value, kind, group, description). Each one drives the model.
PARAMETERS = {
    "TypingAngle": (7.0, "Angle", "Case", "Plate and top surface angle"),
    "FrontHeight": (16.6, "Length", "Case", "Height of the top front edge"),
    "TopAbovePlate": (3.5, "Length", "Case", "Top surface above the plate top"),
    "CornerRadius": (3.5, "Length", "Case", "Outside corner radius, perpendicular to the plate"),
    "EdgeChamfer": (1.0, "Length", "Case", "Chamfer on the top edges"),
    "WallThickness": (1.85, "Length", "Case", "Bottom case wall outside the pad pockets"),
    "BackWallExtra": (1.5, "Length", "Case", "Extra back wall, for the hook grooves"),
    "ShellThickness": (1.6, "Length", "Case", "Top case shell around the bottom case"),
    "ShellClearance": (0.3, "Length", "Case", "Top case shell to bottom case (room to swing it closed)"),
    "FloorMin": (2.5, "Length", "Case", "Thinnest floor or skin under anything"),
    "PlateThickness": (1.6, "Length", "Plate", "FR4 1.6, PC 1.5"),
    "PlateClearance": (0.5, "Length", "Plate", "Plate and tabs to the case"),
    "PadThickness": (2.4, "Length", "Gasket", "PORON sheet, uncompressed"),
    "PadSqueeze": (0.25, "Float", "Gasket", "Pad compression at rest, as a fraction"),
    "PadPocketDepth": (0.6, "Length", "Gasket", "Pad pocket depth, top and bottom"),
    "PadClearance": (0.3, "Length", "Gasket", "Pad to pocket wall, per side"),
    "DividerClearance": (0.6, "Length", "Keys", "Keycap to divider, per side"),
    "PcbTop": (5.0, "Length", "Stack", "Plate top to PCB top (MX)"),
    "PcbThickness": (1.6, "Length", "Stack", "PCB thickness"),
    "SocketHeight": (1.85, "Length", "Stack", "Hotswap sockets below the PCB"),
    "AirGap": (1.2, "Length", "Stack", "Sockets to the case foam"),
    "FoamThickness": (2.0, "Length", "Stack", "Case foam"),
    "TongueGap": (0.3, "Length", "Screws", "Tongue underside above the plate top"),
    "TongueThickness": (1.5, "Length", "Screws", "Screw tongue thickness"),
    "SpacerLength": (10.0, "Length", "Screws", "M2 spacer tube, 4 mm outside"),
    "ScrewLength": (14.0, "Length", "Screws", "M2 low head screws"),
    "ScrewClearance": (2.4, "Length", "Screws", "M2 clearance hole"),
    "BossDiameter": (6.2, "Length", "Screws", "Boss under each spacer"),
    "InsertHole": (3.2, "Length", "Screws", "M2 x 3 heat-set insert hole"),
    "InsertDepth": (4.0, "Length", "Screws", "M2 insert hole depth"),
    "HookWidth": (16.0, "Length", "Hooks", "Hook tooth width"),
    "HookDepth": (1.0, "Length", "Hooks", "How far a tooth reaches into its groove"),
    "HookHeight": (1.5, "Length", "Hooks", "Tooth height"),
    "HookClearance": (0.3, "Length", "Hooks", "Groove around the tooth, per side"),
    "BoardPostHeight": (1.0, "Length", "Board", "Posts under the daughterboard (the floor pocket's depth)"),
    "UsbWall": (2.0, "Length", "Board", "Back wall at the USB-C port"),
    "UsbOpeningWidth": (13.0, "Length", "Board", "USB-C opening (plug overmold max 12.35)"),
    "UsbOpeningHeight": (7.2, "Length", "Board", "USB-C opening (plug overmold max 6.5)"),
    "BarLength": (300.0, "Length", "Weight", "Steel flat bar length"),
    "BarWidth": (30.0, "Length", "Weight", "Steel flat bar width"),
    "BarThickness": (8.0, "Length", "Weight", "Steel flat bar thickness"),
    "M3InsertHole": (4.0, "Length", "Screws", "M3 x 5 x 4 heat-set insert hole (lap joint)"),
    "M3InsertDepth": (4.5, "Length", "Screws", "M3 insert hole depth"),
    "M3Clearance": (3.4, "Length", "Screws", "M3 clearance hole"),
    "CounterboreDiameter": (6.2, "Length", "Screws", "Counterbore for the 5.5 mm ISO 14580 M3 head"),
    "ScrewHeadHeight": (2.4, "Length", "Screws", "ISO 14580 M3 head height"),
    "SeamOffset": (54.0, "Length", "Seams", "Bottom seam sits this far left of center"),
    "LapSplitDepth": (20.75, "Length", "Seams", "Bottom lap joint split plane below the plate top"),
    "LapScrewLength": (10.0, "Length", "Seams", "M3 lap joint screws"),
}
DEFAULTS = {name: spec[0] for name, spec in PARAMETERS.items()}

_SIN, _COS, _TAN = "sin(Params.TypingAngle)", "cos(Params.TypingAngle)", "tan(Params.TypingAngle)"
# Derived VarSet values: name -> (FreeCAD expression, description). derive() mirrors them.
DERIVED = {
    "Compressed": ("Params.PadThickness * (1 - Params.PadSqueeze)", "Pad thickness at rest"),
    "LedgeDepth": ("Params.PlateThickness + Params.Compressed - Params.PadPocketDepth", "Parting plane and gasket ledge below the plate top"),
    "ClampHeight": ("Params.Compressed - Params.PadPocketDepth", "Top case clamp face above the plate top"),
    "SocketDepth": ("Params.PcbTop + Params.PcbThickness + Params.SocketHeight", "Socket bottoms below the plate top"),
    "FloorDepth": ("Params.SocketDepth + Params.AirGap + Params.FoamThickness", "Floor top below the plate top"),
    "SideReach": (
        "%g mm + Params.PlateClearance + Params.WallThickness + Params.ShellThickness + Params.ShellClearance" % (PLATE_MARGIN + TAB_DEPTH),
        "Key area edge to the outside face",
    ),
    "CaseWidth": ("%g mm + 2 * Params.SideReach" % AREA_WIDTH, "Outside width"),
    "FrontFace": ("-Params.SideReach", "Front face, plate frame y"),
    "BackFace": ("%g mm + Params.SideReach + Params.BackWallExtra" % AREA_DEPTH, "Back face, plate frame y"),
    "PlateX0": ("Params.SideReach", "Plate frame origin X"),
    "PlateY0": ("Params.TopAbovePlate * %s + Params.SideReach * %s" % (_SIN, _COS), "Plate frame origin Y"),
    "PlateZ0": ("Params.FrontHeight + Params.SideReach * %s - Params.TopAbovePlate * %s" % (_SIN, _COS), "Plate frame origin Z"),
    "HookZ": ("Params.FrontHeight + %g mm" % HOOK_MARGIN, "Hook line height"),
    "HookW": ("(Params.HookZ - Params.PlateZ0 - Params.BackFace * %s) / %s" % (_SIN, _COS), "Hook line, plate height at the back face"),
    "UsbCenterZ": ("Params.HookZ - %g mm - Params.UsbOpeningHeight / 2" % USB_BELOW_HOOK, "USB-C port center height"),
    "BoardTopZ": ("Params.UsbCenterZ - %g mm" % daughterboard().usb_center_above_board, "Daughterboard top"),
    "BoardFloorZ": ("Params.BoardTopZ - %g mm - Params.BoardPostHeight" % daughterboard().thickness, "Daughterboard pocket floor"),
    "UsbW": ("(Params.UsbCenterZ - Params.PlateZ0 - Params.BackFace * %s) / %s" % (_SIN, _COS), "Plate height of the back face at the port"),
    "UsbPortY": (
        "Params.PlateY0 + Params.BackFace * %s - Params.UsbW * %s - Params.UsbWall" % (_COS, _SIN),
        "USB-C receptacle face, case Y",
    ),
    "BoardStepY": (
        "(Params.UsbPortY - %g mm - Params.PlateY0) / %s + (Params.HookW - Params.ShellClearance) * %s"
        % (daughterboard().port_to_center(), _COS, _TAN),
        "Daughterboard center line at the back step's plane, plate y",
    ),
    "BarTopZ": ("Params.FloorMin + Params.BarThickness + %g mm" % BAR_CLEARANCE, "Weight bar pocket top"),
    "BarFrontY": (
        "Params.PlateY0 + (Params.BarTopZ - Params.PlateZ0 + Params.FloorDepth * %s) / %s + Params.FloorDepth * %s" % (_COS, _TAN, _SIN),
        "Weight bar pocket front, case Y (where the floor reaches the bar's top)",
    ),
    "BossTopW": ("Params.TongueGap - Params.SpacerLength", "Boss tops, plate height"),
    "BottomSeamX": ("Params.CaseWidth / 2 - Params.SeamOffset", "Bottom seam, case X"),
    "TopSeamX": ("Params.CaseWidth / 2", "Top seam, case X"),
}


def derive(values):
    """The DERIVED values, computed in Python."""
    angle = math.radians(values["TypingAngle"])
    sin, cos, tan = math.sin(angle), math.cos(angle), math.tan(angle)
    derived = {}
    derived["Compressed"] = values["PadThickness"] * (1 - values["PadSqueeze"])
    derived["LedgeDepth"] = values["PlateThickness"] + derived["Compressed"] - values["PadPocketDepth"]
    derived["ClampHeight"] = derived["Compressed"] - values["PadPocketDepth"]
    derived["SocketDepth"] = values["PcbTop"] + values["PcbThickness"] + values["SocketHeight"]
    derived["FloorDepth"] = derived["SocketDepth"] + values["AirGap"] + values["FoamThickness"]
    derived["SideReach"] = PLATE_MARGIN + TAB_DEPTH + values["PlateClearance"] + values["WallThickness"] + values["ShellThickness"] + values["ShellClearance"]
    derived["CaseWidth"] = AREA_WIDTH + 2 * derived["SideReach"]
    derived["FrontFace"] = -derived["SideReach"]
    derived["BackFace"] = AREA_DEPTH + derived["SideReach"] + values["BackWallExtra"]
    derived["PlateX0"] = derived["SideReach"]
    derived["PlateY0"] = values["TopAbovePlate"] * sin + derived["SideReach"] * cos
    derived["PlateZ0"] = values["FrontHeight"] + derived["SideReach"] * sin - values["TopAbovePlate"] * cos
    derived["HookZ"] = values["FrontHeight"] + HOOK_MARGIN
    derived["HookW"] = (derived["HookZ"] - derived["PlateZ0"] - derived["BackFace"] * sin) / cos
    derived["UsbCenterZ"] = derived["HookZ"] - USB_BELOW_HOOK - values["UsbOpeningHeight"] / 2
    board = daughterboard()
    derived["BoardTopZ"] = derived["UsbCenterZ"] - board.usb_center_above_board
    derived["BoardFloorZ"] = derived["BoardTopZ"] - board.thickness - values["BoardPostHeight"]
    derived["UsbW"] = (derived["UsbCenterZ"] - derived["PlateZ0"] - derived["BackFace"] * sin) / cos
    # The back skirt stops above the port, so the bottom case's back face is the outside there.
    derived["UsbPortY"] = derived["PlateY0"] + derived["BackFace"] * cos - derived["UsbW"] * sin - values["UsbWall"]
    # The board's pocket is vertical, so its center line meets the step's plane (plate height HookW - ShellClearance) here.
    board_y = derived["UsbPortY"] - board.port_to_center()
    derived["BoardStepY"] = (board_y - derived["PlateY0"]) / cos + (derived["HookW"] - values["ShellClearance"]) * tan
    derived["BarTopZ"] = values["FloorMin"] + values["BarThickness"] + BAR_CLEARANCE
    floor = derived["FloorDepth"]
    derived["BarFrontY"] = derived["PlateY0"] + (derived["BarTopZ"] - derived["PlateZ0"] + floor * cos) / tan + floor * sin
    derived["BossTopW"] = values["TongueGap"] - values["SpacerLength"]
    derived["BottomSeamX"] = derived["CaseWidth"] / 2 - values["SeamOffset"]
    derived["TopSeamX"] = derived["CaseWidth"] / 2
    return derived


def to_case(values, x, y, w):
    """Case (X, Y, Z) of the plate frame point (x, y, w)."""
    derived = derive(values)
    angle = math.radians(values["TypingAngle"])
    sin, cos = math.sin(angle), math.cos(angle)
    return (derived["PlateX0"] + x, derived["PlateY0"] + y * cos - w * sin, derived["PlateZ0"] + y * sin + w * cos)


def floor_z(values, case_y):
    """Case Z of the floor top (the plate-parallel plane at -FloorDepth) at case Y."""
    derived = derive(values)
    _, y0, z0 = to_case(values, 0, 0, -derived["FloorDepth"])
    return z0 + (case_y - y0) * math.tan(math.radians(values["TypingAngle"]))


def board_center(values):
    """Case (X, Y) of the daughterboard's center. It sits off center so the port lands on the case's center."""
    derived = derive(values)
    board = daughterboard()
    return (derived["CaseWidth"] / 2 - board.usb_offset, derived["UsbPortY"] - board.port_to_center())


def hook_xs(values):
    """Plate frame x of each hook's center."""
    derived = derive(values)
    return [fraction * derived["CaseWidth"] - derived["PlateX0"] for fraction in HOOK_FRACTIONS]


def tongue_strip(screw):
    """A screw's tongue: the pad radius around the head, and the point in solid top case its strip runs out to."""
    key = screw_key(screw)
    radius = screw.head / 2 + TONGUE_MARGIN
    if screw.name.startswith("Space"):
        # The front bezel, in front of the spacebar.
        anchor = (screw.x, key.bottom - 1.0)
    elif screw.name == "Right Shift":
        # The divider right of Right Shift.
        anchor = (key.left + key.units * UNIT + 2.4, screw.y)
    else:
        # The left wall.
        anchor = (-PLATE_MARGIN, screw.y)
    return anchor, radius


def tongue(screw):
    """A screw's tongue footprint: a pad around the head and a strip out to solid top case."""
    anchor, radius = tongue_strip(screw)
    strip = LineString([(screw.x, screw.y), anchor]).buffer(radius, cap_style="flat")
    return unary_union([Point(screw.x, screw.y).buffer(radius, quad_segs=16), strip])


def keycaps():
    return [key.keycap() for key in KEYS]


def key_openings(values):
    """Top case openings: keycaps plus DividerClearance, merged into the key groups. The 1 mm gaps
    between caps merge and the wider gaps stay as dividers."""
    return unary_union([cap.buffer(values["DividerClearance"], join_style="mitre") for cap in keycaps()])


def hook_tooth(values):
    """A hook tooth's cross-section in the plate frame (y0, w0, y1, w1): on the back skirt's inside at
    its bottom edge, reaching HookDepth into the bottom case's back wall."""
    derived = derive(values)
    skirt_inside = derived["BackFace"] - values["ShellThickness"]
    wall = skirt_inside - values["ShellClearance"]
    return (wall - values["HookDepth"], derived["HookW"], skirt_inside, derived["HookW"] + values["HookHeight"])


def hook_groove(values):
    """The groove in the bottom case's back wall around a tooth (y0, w0, y1, w1). It opens at the wall
    face and starts at the step below the skirt (ShellClearance under the skirt's bottom edge)."""
    derived = derive(values)
    tooth_front, _, _, tooth_top = hook_tooth(values)
    wall = derived["BackFace"] - values["ShellThickness"] - values["ShellClearance"]
    return (tooth_front - values["HookClearance"], derived["HookW"] - values["ShellClearance"], wall, tooth_top + values["HookClearance"])


def bar_pocket_profile(values):
    """The weight bar pocket's cross-section (case Y, Z), cut along X. It opens up through the floor top."""
    derived = derive(values)
    front = derived["BarFrontY"]
    back = front + values["BarWidth"] + 2 * BAR_CLEARANCE
    return box(front, values["FloorMin"], back, floor_z(values, back) + 1.0)


# Printed bottom halves join with a lap joint across the seam, in this plate frame y band (behind the
# weight bar, ahead of the daughterboard pocket). Two M3 screws go down from the floor top into inserts.
LAP_HALF_LENGTH = 8.0
LAP_Y = (102.0, 112.0)
LAP_SCREW_Y = 107.0
LAP_SCREW_OFFSET = 4.0
LAP_SIDE_CLEARANCE = 0.1
LAP_TIP_CLEARANCE = 0.2


def lap_band_case_y(values):
    """Case Y range the lap band covers, from the floor top down to the desk."""
    derived = derive(values)
    angle = math.radians(values["TypingAngle"])
    front = to_case(values, 0, LAP_Y[0], -derived["FloorDepth"])[1]
    # The band's back plane meets the desk at this plate height.
    desk_w = -(derived["PlateZ0"] + LAP_Y[1] * math.sin(angle)) / math.cos(angle)
    back = to_case(values, 0, LAP_Y[1], desk_w)[1]
    return front, back


PRINTED_BODIES = ("BottomLeft", "BottomRight", "TopLeft", "TopRight")
TEST_BODIES = ("PadTestBottom", "PadTestTop", "TongueTestBottom", "TongueTestTop", "HookTestBottom", "HookTestTop", "BoardTest")
REFERENCE_BODIES = ("Plate", "Pcb", "WeightBar", "Daughterboard")
