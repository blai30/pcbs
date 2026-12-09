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
from collections.abc import Callable
from dataclasses import dataclass

from shapely import LineString, MultiPoint, Point, Polygon, box, unary_union
from shapely.affinity import scale, translate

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
# Plate cutout per housing, standard orientation: width (about 0.5 mm per side around the 6.6 mm housing), then front
# and back edges from the key's y.
STAB_CUTOUT = (7.6, -9.0, 7.0)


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
# A counterbore in each boss top locates the spacer tube's end. The boss rises by its depth, so the counterbore's floor
# (the spacer seat) stays at BossTopW.
SPACER_SEAT_DIAMETER = 4.4
SPACER_SEAT_DEPTH = 0.5
# Bottom courtyards stay at least this far from each screw's center (5.58 at the closest, D70 by the Right Shift screw, on
# the ordered board, measured by check_pcb.py), so the bosses fit under the PCB.
SCREW_PART_CLEARANCE = 5.5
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


# The EC11 encoder's shaft, on the nav column in the F-row (no key there).
KNOB = (KEY["Insert"].x, KEY["Esc"].y)
# The Bourns PEC11R body is 12.5 x 13.4, centered on the shaft. Its plate cutout, x by y, is square: the longer side
# plus 0.5 mm per side, so it fits either way round.
ENCODER_BODY_SIDE = 13.4
ENCODER_BODY = (ENCODER_BODY_SIDE + 1.0, ENCODER_BODY_SIDE + 1.0)
# Caps, Num, and Scroll Lock indicators from the back, 1/3 u apart (5 mm breaks the 3 mm web between windows).
# Caps keeps its pads PART_EDGE_CLEARANCE (plus about 0.3 mm) from the back edge.
INDICATOR_X = 290.3
INDICATOR_YS = (119.2, 112.85, 106.5)
# The case fits the common aluminum EC11 knob (press fit on the 18-tooth knurled shaft) or the printed one (case/knob.py).
KNOB_DIAMETER = 14.4
KNOB_HEIGHT = 17.0
# Knob to the case's knob opening, per side.
KNOB_GAP = 1.5
# The printed knob's press-fit bore. Print the KnobFitTest coupon and set this to the bore that grips without splitting.
KNOB_BORE = 5.9
# The knob's bottom clears the case top by at least this with the plate at its lowest.
KNOB_CLEARANCE = 1.0
# The printed knob's bushing recess clears the bushing by this all around and on top.
RECESS_CLEARANCE = 0.5
# Bourns PEC11R-4215K-S0024, heights above the PCB top (PEC11R datasheet: the PEC11R-4xxxF-Sxxxx drawing and the
# knurled shaft with switch table). A 6.5 mm body, then the shaft, L = 15 from the mounting surface, its first LB = 5
# the M7 x 0.75 bushing.
ENCODER_MOUNTING = 6.5
ENCODER_SHAFT_TIP = ENCODER_MOUNTING + 15.0
ENCODER_BUSHING_TOP = ENCODER_MOUNTING + 5.0
ENCODER_BUSHING_DIAMETER = 7.0
KNOB_RECESS = ENCODER_BUSHING_DIAMETER + 2 * RECESS_CLEARANCE
# The body stands ENCODER_MOUNTING - PcbTop over the plate top, above the top case's clamp face, and its corners reach
# past the knob opening. A round relief in the top case's underside clears it by this on top.
ENCODER_CLEARANCE = 0.5
# Lock indicator icons: A (Caps), 1 (Num), and a down arrow (Scroll), ICON_HEIGHT tall with strokes at least ICON_STROKE.
ICON_HEIGHT = 4.5
ICON_STROKE = 0.6
ICONS = ("caps", "num", "scroll")
# Each icon's outline in fractions of ICON_HEIGHT, drawn like a bold sans: its outer ring, then any holes (the A's counter).
ICON_OUTLINES = {
    "caps": (
        ((-0.5, -0.5), (-0.3, -0.5), (-0.222, -0.3), (0.222, -0.3), (0.3, -0.5), (0.5, -0.5), (0.11, 0.5), (-0.11, 0.5)),
        ((-0.1596, -0.14), (0.1596, -0.14), (0.0, 0.269)),
    ),
    "num": (((-0.08, -0.5), (0.12, -0.5), (0.12, 0.5), (-0.02, 0.5), (-0.3, 0.25), (-0.3, 0.05), (-0.08, 0.25)),),
    "scroll": (((-0.12, 0.5), (-0.12, -0.02), (-0.42, -0.02), (0.0, -0.5), (0.42, -0.02), (0.12, -0.02), (0.12, 0.5)),),
}
# In the skin style, the case left over each icon, pocketed from below.
ICON_SKIN = 0.4
# Each icon's light chamber: walls between chambers, the gap from their bottoms down to the plate top (the plate rises
# only TongueGap toward them), and how far each chamber reaches past its icon and light hole, so none of its walls lines
# up with an icon's edge.
CHAMBER_WALL = 1.2
CHAMBER_FLOOR_GAP = 0.5
CHAMBER_MARGIN = 0.25
# A translucent printed light pipe per indicator: a stem PIPE_FIT bigger than the plate's light hole all around (negative,
# a slip fit held with a dab of glue), from PIPE_GAP over the PCB up to the plate top, and a head on the plate up to
# PIPE_TOP. The head spans the hole front to back, so none of its faces points at a neighbor's chamber past the stem, and
# reaches PIPE_LIP past it on the left and right, where it rests on the plate. Its chamber keeps PIPE_CLEARANCE around
# it. The walls overlap the head in height, which reduces bleed under them.
PIPE_FIT = -0.1
PIPE_GAP = 0.3
PIPE_TOP = 0.6
PIPE_LIP = 0.35
PIPE_CLEARANCE = 0.4


def encoder_cutout():
    half_width, half_depth = ENCODER_BODY[0] / 2, ENCODER_BODY[1] / 2
    return rounded_box(KNOB[0] - half_width, KNOB[1] - half_depth, KNOB[0] + half_width, KNOB[1] + half_depth)


def encoder_body():
    """The encoder body's footprint either way round: an ENCODER_BODY_SIDE square on KNOB."""
    half = ENCODER_BODY_SIDE / 2
    return box(KNOB[0] - half, KNOB[1] - half, KNOB[0] + half, KNOB[1] + half)


# The encoder's pads from the shaft, plus at least 0.35 mm: along x the pin rows, along y the mounting lugs. Both reach
# past the body. Its leads and lugs reach ENCODER_LEADS under the PCB, past the socket bottoms.
ENCODER_PAD_REACH = (9.0, 7.1)
ENCODER_LEADS = 2.0


def encoder_pads():
    reach_x, reach_y = ENCODER_PAD_REACH
    return box(KNOB[0] - reach_x, KNOB[1] - reach_y, KNOB[0] + reach_x, KNOB[1] + reach_y)


def icon_shape(name):
    """An indicator icon's outline, read from above with y toward the back, ICON_HEIGHT tall. Centered across by its area
    centroid (so the 1's stem lines up with the others) and up and down by its bounding box."""
    outer, *holes = ICON_OUTLINES[name]
    shape = scale(Polygon(outer, holes), ICON_HEIGHT, ICON_HEIGHT, origin=(0, 0))
    _, y0, _, y1 = shape.bounds
    return translate(shape, -shape.centroid.x, -(y0 + y1) / 2)


def pipe_head(window):
    """A light pipe's head over its light hole: the hole's depth front to back, PIPE_LIP wider on the left and right."""
    x0, y0, x1, y1 = window.bounds
    return box(x0 - PIPE_LIP, y0, x1 + PIPE_LIP, y1)


def chambers():
    """Each icon's light chamber, Caps to Scroll: a box around the icon, its light hole, and its pipe head (that one
    PIPE_CLEARANCE in from the walls), CHAMBER_MARGIN larger."""
    rooms = []
    for name, y, window in zip(ICONS, INDICATOR_YS, indicator_windows()):
        icon = translate(icon_shape(name), INDICATOR_X, y)
        head = pipe_head(window).buffer(PIPE_CLEARANCE - CHAMBER_MARGIN, join_style="mitre")
        rooms.append(box(*unary_union([icon, window, head]).bounds).buffer(CHAMBER_MARGIN, join_style="mitre"))
    return rooms


def light_pipes():
    """Each indicator's light pipe in plan, Caps to Scroll, as (stem, head). The stem's corners clear a routed hole's."""
    pipes = []
    for window in indicator_windows():
        x0, y0, x1, y1 = window.bounds
        stem = rounded_box(x0 - PIPE_FIT, y0 - PIPE_FIT, x1 + PIPE_FIT, y1 + PIPE_FIT)
        pipes.append((stem, pipe_head(window)))
    return pipes


def encoder_relief_radius():
    """The top case's encoder relief around KNOB: out to the plate cutout's corners, so the body clears it either way round."""
    return max(Point(KNOB).distance(Point(corner)) for corner in encoder_cutout().exterior.coords)


# The BOOT (SW100) and RESET (SW101) tactile switches, on the PCB top under the spacebar, left of its switch. Pull the
# spacebar keycap and press them through one plate window with a toothpick.
BOOT_BUTTONS = {"SW100": (108.0, 15.0), "SW101": (116.0, 15.0)}
# TS-1187A: a square body, and its height above the PCB.
BUTTON_BODY = 5.1
BUTTON_HEIGHT = 1.5
# The window clears each body by this.
BUTTON_WINDOW_MARGIN = 1.0
# Top silkscreen labels in front of each body, inside the window. The window's front edge reaches this much further
# for them. JLCPCB's smallest silkscreen text: 1.0 mm tall, 0.15 mm stroke.
BUTTON_LABELS = {"SW100": "BOOT", "SW101": "RESET"}
BUTTON_LABEL_ROOM = 1.5
BUTTON_LABEL_HEIGHT = 1.0
BUTTON_LABEL_STROKE = 0.15


def button_label_spots():
    """Each label's center: centered on its button, midway between the body's front and the window's front edge."""
    offset = BUTTON_BODY / 2 + (BUTTON_WINDOW_MARGIN + BUTTON_LABEL_ROOM) / 2
    return {reference: (x, y - offset) for reference, (x, y) in BOOT_BUTTONS.items()}


def button_window():
    """The plate window over both buttons: one rounded rectangle, BUTTON_WINDOW_MARGIN past their bodies, and
    BUTTON_LABEL_ROOM more at the front for the labels."""
    half = BUTTON_BODY / 2 + BUTTON_WINDOW_MARGIN
    xs = [x for x, _ in BOOT_BUTTONS.values()]
    ys = [y for _, y in BOOT_BUTTONS.values()]
    return rounded_box(min(xs) - half, min(ys) - half - BUTTON_LABEL_ROOM, max(xs) + half, max(ys) + half)


def plate_cutouts():
    """Every routed plate cutout: switches, stabilizers, the encoder body, a light hole over each indicator, and the
    window over the boot and reset buttons."""
    return key_cutouts() + [encoder_cutout()] + indicator_windows() + [button_window()]


def plate_holes():
    """The routed cutouts plus the screw holes."""
    return plate_cutouts() + [screw.hole() for screw in screws()]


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
# Default cuts: along the F-row gap, and down the gap left of the nav column (above the up arrow). The F-row cut
# stops MIN_SLOT_WEB left of F13's cutout, so F13, the indicators, and the knob sit on solid board.
F_ROW_GAP_Y = KEY["Esc"].bottom - (KEY["Esc"].bottom - (KEY["1"].bottom + UNIT)) / 2
NAV_GAP_X = (KEY["Backspace"].left + KEY["Backspace"].units * UNIT + KEY["Insert"].left) / 2
F_ROW_CUT = (F_ROW_GAP_Y, 5.0, KEY["F13"].x - SWITCH_CUTOUT / 2 - MIN_SLOT_WEB, (78.0, 157.0, 236.0))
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
    keep_out = unary_union(plate_holes()).buffer(ROW_CUT_CLEARANCE + radius + 0.02, quad_segs=16)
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


def _window(x, y):
    half_width, half_height = LED_WINDOW[0] / 2, LED_WINDOW[1] / 2
    return box(x - half_width, y - half_height, x + half_width, y + half_height)


def indicator_windows():
    """The indicators' PCB windows, Caps to Scroll. The plate's light holes are the same."""
    return [_window(INDICATOR_X, y) for y in INDICATOR_YS]


def led_windows():
    """Every key's LED window, then the indicators'."""
    return [_window(key.x, key.y + LED_OFFSET) for key in KEYS] + indicator_windows()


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
    """Every board-drawn PCB cutout: the plate's default cuts plus the row cuts. The LED footprints draw the
    LED windows, the indicators' included."""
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

    def room(self):
        """The pocket (the outline plus BOARD_CLEARANCE) and its plug bay (from the pocket's front wall forward), around
        the board's center."""
        room = self.outline().buffer(BOARD_CLEARANCE)
        if self.plug_bay != (0, 0):
            width, length = self.plug_bay
            x, front = self.connector[0], -self.depth / 2 - BOARD_CLEARANCE
            room = room.union(box(x - width / 2, front - length, x + width / 2, front))
        return room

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
def _option(variable, choices):
    """The environment variable's value, the first choice by default."""
    value = os.environ.get(variable, choices[0])
    if value not in choices:
        raise ValueError("%s must be one of %s, not %r" % (variable, choices, value))
    return value


DAUGHTERBOARDS = {"C5": C5, "S1": S1}
# PROTO75_DAUGHTERBOARD=S1 builds and checks the case for the S1.
DAUGHTERBOARD = _option("PROTO75_DAUGHTERBOARD", tuple(DAUGHTERBOARDS))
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
# The case foam's opening for J1: the header plus 1 mm, and J1_PLUG behind it for the cable plug.
J1_PLUG = 8.0
# Each hotswap socket's bottom courtyard from its switch's center (x0, y0, x1, y1), north of the switch (the
# CPG151101S11 footprint on the ordered board). The case foam's own openings keep SOCKET_MARGIN to them.
SOCKET_COURTYARD = (-8.71, 0.84, 7.44, 6.78)
SOCKET_MARGIN = 0.5
# The cable from the daughterboard to J1 has about CABLE_SLACK more than its path needs (the 170 mm cables). It lies
# flat in a U loop, single layer, in a bay in the case foam: a band left of J1's plug opening between the bottom row's
# sockets and the Shift row's, SLACK_BAY_LENGTH long. CABLE_THICKNESS is a twisted 4-wire cable. The floor under the
# bay is recessed SLACK_BAY_DEPTH, so the cable keeps its room at the ledge stop with thicker pads too.
CABLE_SLACK = 60.0
CABLE_THICKNESS = 1.6
SLACK_BAY_LENGTH = 38.0
SLACK_BAY_DEPTH = 0.6


def j1_opening():
    half_width, half_depth = J1_SIZE[0] / 2 + 1, J1_SIZE[1] / 2 + 1
    return box(J1[0] - half_width, J1[1] - half_depth, J1[0] + half_width, J1[1] + J1_SIZE[1] / 2 + J1_PLUG)


def sockets():
    """Every key's hotswap socket courtyard, in KEYS order."""
    x0, y0, x1, y1 = SOCKET_COURTYARD
    return [box(key.x + x0, key.y + y0, key.x + x1, key.y + y1) for key in KEYS]


def slack_bay():
    front = KEY["Space"].y + SOCKET_COURTYARD[3] + SOCKET_MARGIN
    back = KEY["Shift"].y + SOCKET_COURTYARD[1] - SOCKET_MARGIN
    return box(J1[0] - SLACK_BAY_LENGTH, front, J1[0], back)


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
# PROTO75_CASE_FORM=straight builds the case with straight walls to the desk. The default tucks the base in below
# the band edge, along a straight chamfer TUCK_ANGLE from vertical, to a smaller footprint on the desk.
CASE_FORMS = ("tucked", "straight")
CASE_FORM = _option("PROTO75_CASE_FORM", CASE_FORMS)
# The default inlay style cuts the icons through the top case, for glued-in translucent plugs. PROTO75_INDICATOR_STYLE=skin
# leaves ICON_SKIN over each icon instead.
INDICATOR_STYLES = ("inlay", "skin")
INDICATOR_STYLE = _option("PROTO75_INDICATOR_STYLE", INDICATOR_STYLES)
# PROTO75_KNOB_STYLE=smooth prints the knob without its fine vertical ribs.
KNOB_STYLES = ("ribbed", "smooth")
KNOB_STYLE = _option("PROTO75_KNOB_STYLE", KNOB_STYLES)
TUCK_ANGLE = 40.0
# The side band edge leaves the desk this far behind the front face, then rises to TUCK_CORNER_HEIGHT at the back corners.
TUCK_START = 25.0
TUCK_CORNER_HEIGHT = 16.0
# The back band edge at the center. It keeps UsbWall under the USB opening.
TUCK_BACK_HEIGHT = 5.5
# Sample spacing on the straight runs, and the steps per corner.
TUCK_STEP = 2.0
TUCK_CORNER_STEPS = 18
# Each ruling runs on past its foot to this far below the desk (less on the back, see tuck_pieces), so solids built
# from the rulings reach through the desk plane.
TUCK_BELOW = 2.0
# The tucked case splits this far over the band edge: the top case's shell ends there, flat and parallel to the plate,
# over a ledge on the bottom case ShellClearance below it. Off the crease, both keep CNC_WALL there. The bottom case's
# wall inside the shell is the lip.
TUCK_SEAM_RISE = 1.0
# The seam's lowest height: the ledge under it keeps CNC_WALL over the desk, with ShellClearance (0.3) above it.
SEAM_FLOOR = 1.8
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
    "FrontBevel": (4.2, "Length", "Case", "Front bevel depth back along the top surface (front_bevel_wall limits it)"),
    "FrontBevelAngle": (40.0, "Angle", "Case", "Front bevel angle from the desk"),
    "WallThickness": (1.85, "Length", "Case", "Bottom case wall outside the pad pockets"),
    "BackWallExtra": (1.5, "Length", "Case", "Extra back wall, for the hook grooves"),
    "ShellThickness": (1.6, "Length", "Case", "Top case shell around the bottom case"),
    "ShellClearance": (0.3, "Length", "Case", "Top case shell to bottom case (room to swing it closed)"),
    "FloorMin": (2.5, "Length", "Case", "Thinnest floor or skin under anything"),
    "PlateThickness": (1.6, "Length", "Plate", "FR4 1.6, PC 1.5"),
    "PlateClearance": (0.5, "Length", "Plate", "Plate to the case"),
    "TabClearance": (0.2, "Length", "Plate", "Plate tabs to their pockets in the top case (locates the plate)"),
    "PadThickness": (2.4, "Length", "Gasket", "PORON sheet, uncompressed"),
    "PadSqueeze": (0.25, "Float", "Gasket", "Pad compression at rest, as a fraction"),
    "PadPocketDepth": (0.6, "Length", "Gasket", "Pad pocket depth, top and bottom"),
    "PadClearance": (0.3, "Length", "Gasket", "Pad to pocket wall, per side"),
    "DividerClearance": (0.6, "Length", "Keys", "Keycap to divider, per side"),
    "PcbTop": (5.0, "Length", "Stack", "Plate top to PCB top (MX)"),
    "PcbThickness": (1.6, "Length", "Stack", "PCB thickness"),
    "SocketHeight": (1.85, "Length", "Stack", "Hotswap sockets below the PCB"),
    "FoamThickness": (3.2, "Length", "Stack", "Case foam (1/8 in), uncompressed"),
    "FoamPreload": (0.0, "Length", "Stack", "Case foam squeezed by the socket bottoms at rest"),
    "TongueGap": (0.3, "Length", "Screws", "Tongue underside above the plate top"),
    "TongueThickness": (1.5, "Length", "Screws", "Screw tongue thickness"),
    "SpacerLength": (10.0, "Length", "Screws", "M2 spacer tube, 4 mm outside"),
    "ScrewLength": (14.0, "Length", "Screws", "M2 low head screws"),
    "ScrewClearance": (2.4, "Length", "Screws", "M2 clearance hole"),
    "BossDiameter": (7.4, "Length", "Screws", "Boss under each spacer"),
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


def param_values(params):
    """Every PARAMETERS value of a FreeCAD Params VarSet as a plain number. Float properties have no Value."""
    return {name: getattr(getattr(params, name), "Value", getattr(params, name)) for name in PARAMETERS}


_SIN, _COS, _TAN = "sin(Params.TypingAngle)", "cos(Params.TypingAngle)", "tan(Params.TypingAngle)"
# Derived VarSet values: name -> (FreeCAD expression, description). derive() mirrors them.
DERIVED = {
    "Compressed": ("Params.PadThickness * (1 - Params.PadSqueeze)", "Pad thickness at rest"),
    "LedgeDepth": ("Params.PlateThickness + Params.Compressed - Params.PadPocketDepth", "Parting plane and gasket ledge below the plate top"),
    "ClampHeight": ("Params.Compressed - Params.PadPocketDepth", "Top case clamp face above the plate top"),
    "SocketDepth": ("Params.PcbTop + Params.PcbThickness + Params.SocketHeight", "Socket bottoms below the plate top"),
    "FloorDepth": ("Params.SocketDepth + Params.FoamThickness - Params.FoamPreload", "Floor top below the plate top"),
    "SideReach": (
        "%g mm + Params.PlateClearance + Params.WallThickness + Params.ShellThickness + Params.ShellClearance" % (PLATE_MARGIN + TAB_DEPTH),
        "Key area edge to the outside face",
    ),
    "CaseWidth": ("%g mm + 2 * Params.SideReach" % AREA_WIDTH, "Outside width"),
    "FrontFace": ("-Params.SideReach", "Front face, plate frame y"),
    "FrontBevelDrop": ("Params.FrontBevel * tan(Params.FrontBevelAngle - Params.TypingAngle)", "Front bevel depth down the front face"),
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
    "BossTopW": ("Params.TongueGap - Params.SpacerLength", "Spacer seats (the boss counterbores' floors), plate height"),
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
    derived["FloorDepth"] = derived["SocketDepth"] + values["FoamThickness"] - values["FoamPreload"]
    derived["SideReach"] = PLATE_MARGIN + TAB_DEPTH + values["PlateClearance"] + values["WallThickness"] + values["ShellThickness"] + values["ShellClearance"]
    derived["CaseWidth"] = AREA_WIDTH + 2 * derived["SideReach"]
    derived["FrontFace"] = -derived["SideReach"]
    # The top surface leans TypingAngle up toward the back, so in the plate frame the bevel is that much flatter.
    derived["FrontBevelDrop"] = values["FrontBevel"] * math.tan(math.radians(values["FrontBevelAngle"] - values["TypingAngle"]))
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


def front_bevel_wall(values):
    """The top case between the front bevel and the front pad pockets. The bevel is a plane along plate x, so the
    thinnest wall is in the plate frame section, at the pockets' top front edge."""
    derived = derive(values)
    run, drop = values["FrontBevel"], derived["FrontBevelDrop"]
    front = min(pad.bounds[1] for (side, _), pad in zip(tabs(), pads()) if side == "front") - values["PadClearance"]
    ceiling = derived["ClampHeight"] + values["PadPocketDepth"]
    # Distance into the case from the bevel line, which runs from (FrontFace, TopAbovePlate - drop) to (FrontFace + run, TopAbovePlate).
    return ((front - derived["FrontFace"]) * drop - (ceiling - values["TopAbovePlate"] + drop) * run) / math.hypot(run, drop)


def knob_travel(values):
    """How far the plate, the encoder, and the knob can move down: until the tabs land on the gasket ledge (ClampHeight),
    before the bottom pads are squeezed flat (Compressed)."""
    return derive(values)["ClampHeight"]


@dataclass(frozen=True)
class KnobFit:
    # The knob's bottom above the case top at rest, pushed fully home (the shaft tip on the bore's floor).
    seat: float
    bore_depth: float
    recess_depth: float
    # The knob's bottom above the case top with the plate at its lowest.
    clearance: float


def knob_fit(values):
    """The printed knob's bore and bushing recess. The knob bottoms out on the shaft tip where, with the plate at its
    lowest, its bottom clears the case top by KNOB_CLEARANCE."""
    case_top = values["PcbTop"] + values["TopAbovePlate"]
    tip, bushing = ENCODER_SHAFT_TIP - case_top, ENCODER_BUSHING_TOP - case_top
    travel = knob_travel(values)
    seat = KNOB_CLEARANCE + travel
    # Zero if the bushing stays more than RECESS_CLEARANCE below the knob.
    recess_depth = max(0.0, bushing + RECESS_CLEARANCE - seat)
    return KnobFit(seat, tip - seat, recess_depth, seat - travel)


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


def face_y(values, plate_y, z):
    """Case Y where the face square to the plate at plate y (the front or back face) reaches case height z."""
    derived = derive(values)
    angle = math.radians(values["TypingAngle"])
    sin, cos = math.sin(angle), math.cos(angle)
    depth = (z - derived["PlateZ0"] - plate_y * sin) / cos
    return derived["PlateY0"] + plate_y * cos - depth * sin


def band_corner(values):
    """Case Y where the back corners start at the band edge: the back face at TUCK_CORNER_HEIGHT, less the corner radius."""
    return face_y(values, derive(values)["BackFace"], TUCK_CORNER_HEIGHT) - values["CornerRadius"]


def side_band_height(values, case_y):
    """Band edge height on the sides: 0 until TUCK_START behind the front face, then a parabola up to
    TUCK_CORNER_HEIGHT where the back corner starts."""
    start = face_y(values, derive(values)["FrontFace"], 0) + TUCK_START
    if case_y <= start:
        return 0.0
    fraction = min(1.0, (case_y - start) / (band_corner(values) - start))
    return TUCK_CORNER_HEIGHT * fraction * fraction


def back_band_height(values, case_x):
    """Band edge height on the back: TUCK_BACK_HEIGHT at the center, a parabola up to TUCK_CORNER_HEIGHT where the
    corners start."""
    half = derive(values)["CaseWidth"] / 2
    fraction = min(1.0, abs(case_x - half) / (half - values["CornerRadius"]))
    return TUCK_BACK_HEIGHT + (TUCK_CORNER_HEIGHT - TUCK_BACK_HEIGHT) * fraction * fraction


@dataclass(frozen=True)
class TuckPoint:
    # The band edge point on the outline, and the chamfer's foot on the desk (the same point where it isn't tucked).
    band: tuple
    foot: tuple
    # The outline's outward normal (x, y).
    normal: tuple
    # From the band point down its ruling, past the foot, to below the desk. Where the case isn't tucked, it leans
    # out at TUCK_ANGLE instead, so it stays clear of the leaning front face.
    ruling: tuple


@dataclass(frozen=True)
class TuckPiece:
    # "line", "arc", or "quadratic": the band edge, the feet, and the ruling ends below the desk are each that kind
    # of curve, with matching points at matching run coordinates.
    kind: str
    # Run coordinates at the ends: case Y on the sides, case X on the back and front, degrees on the corners.
    along: tuple
    # The TuckPoint at a run coordinate.
    point: Callable[[float], TuckPoint]

    def samples(self):
        """The TuckPoints at the ends, and in the middle for arcs and quadratics. They pin down the piece's curves."""
        start, end = self.along
        middle = [] if self.kind == "line" else [(start + end) / 2]
        return [self.point(along) for along in [start, *middle, end]]


def tuck_pieces(values):
    """The tuck's ruled pieces, counterclockwise from above, from the front of the right side.

    The front and the sides ahead of TUCK_START aren't tucked: there band and foot are the same desk point. Behind it
    the sides rule in and forward at TUCK_ANGLE, so the foot moves forward by its inset. The back corners' foot is the
    corner arc moved in by the corner inset on both axes, and the back's feet move toward the center so its ends meet
    the corners'. Each ruling runs TUCK_BELOW under the desk, except on the back, where a fixed share of each ruling
    keeps its ends on an exact curve (TUCK_BELOW under the desk at the corners, less toward the center)."""
    derived = derive(values)
    tan = math.tan(math.radians(TUCK_ANGLE))
    width, radius = derived["CaseWidth"], values["CornerRadius"]
    half = width / 2
    front = face_y(values, derived["FrontFace"], 0)
    start, corner_y = front + TUCK_START, band_corner(values)
    inset = TUCK_CORNER_HEIGHT * tan

    def ruled(band, foot, normal, run_x, run_y):
        # The ruling rises out by (run_x, run_y) per unit of height.
        reach = band[2] + TUCK_BELOW
        return TuckPoint(band, foot, normal, (-run_x * reach, -run_y * reach, -reach))

    def side(x):
        sign = 1.0 if x > half else -1.0

        def point(y):
            height = side_band_height(values, y)
            # Ahead of TUCK_START, the ruling's forward lean grows from 0 at the front corner to the tuck's.
            run_y = tan * min(1.0, (y - front - radius) / (start - front - radius))
            return ruled((x, y, height), (x - sign * height * tan, y - height * tan, 0.0), (sign, 0.0), sign * tan, run_y)

        return point

    def corner(center_x, center_y, height):
        sign = 1.0 if center_x > half else -1.0

        def point(angle):
            normal = (math.cos(math.radians(angle)), math.sin(math.radians(angle)))
            x, y = center_x + radius * normal[0], center_y + radius * normal[1]
            if height == 0:
                return ruled((x, y, 0.0), (x, y, 0.0), normal, normal[0] * tan, normal[1] * tan)
            return ruled((x, y, height), (x - sign * inset, y - inset, 0.0), normal, sign * tan, tan)

        return point

    def back(x):
        height = back_band_height(values, x)
        y = face_y(values, derived["BackFace"], height)
        foot_x = half + (x - half) * (half - radius - inset) / (half - radius)
        share = (TUCK_CORNER_HEIGHT + TUCK_BELOW) / TUCK_CORNER_HEIGHT
        ruling = ((foot_x - x) * share, -height * tan * share, -height * share)
        return TuckPoint((x, y, height), (foot_x, y - height * tan, 0.0), (0.0, 1.0), ruling)

    def front_point(x):
        return ruled((x, front, 0.0), (x, front, 0.0), (0.0, -1.0), 0.0, -tan)

    return [
        TuckPiece("line", (front + radius, start), side(width)),
        TuckPiece("quadratic", (start, corner_y), side(width)),
        TuckPiece("arc", (0, 90), corner(width - radius, corner_y, TUCK_CORNER_HEIGHT)),
        TuckPiece("quadratic", (width - radius, radius), back),
        TuckPiece("arc", (90, 180), corner(radius, corner_y, TUCK_CORNER_HEIGHT)),
        TuckPiece("quadratic", (corner_y, start), side(0)),
        TuckPiece("line", (start, front + radius), side(0)),
        TuckPiece("arc", (180, 270), corner(radius, front + radius, 0)),
        TuckPiece("line", (radius, width - radius), front_point),
        TuckPiece("arc", (270, 360), corner(width - radius, front + radius, 0)),
    ]


def tuck_sections(values):
    """Matched (band, foot, normal) points sampled around tuck_pieces: about TUCK_STEP apart on each straight run (a
    side's untucked line and its tuck are one run), and TUCK_CORNER_STEPS steps per corner, without duplicates."""
    pieces = tuck_pieces(values)
    # Runs of pieces: each arc alone, and the straight pieces between them together.
    runs = []
    for piece in pieces:
        if runs and piece.kind != "arc" and runs[-1][-1].kind != "arc":
            runs[-1].append(piece)
        else:
            runs.append([piece])
    sections = []
    for run in runs:
        start, end = run[0].along[0], run[-1].along[1]
        count = TUCK_CORNER_STEPS if run[0].kind == "arc" else max(1, math.ceil(abs(end - start) / TUCK_STEP))
        for i in range(count):
            along = start + (end - start) * i / count
            piece = next(piece for piece in run if min(piece.along) <= along <= max(piece.along))
            point = piece.point(along)
            sections.append((point.band, point.foot, point.normal))
    return sections


def tuck_seam(values, point):
    """The top case's shell end over a TuckPoint, as (seam, inward). The seam is on the outline, TUCK_SEAM_RISE over the
    band edge and at least SEAM_FLOOR over the desk. Inward is the unit vector in the normal's vertical plane, parallel to
    the plate, that the flat end runs along. Toward the back the seam blends up to the hook line, so where the back
    corners meet the back, the end is the back skirt's end."""
    derived = derive(values)
    tan = math.tan(math.radians(values["TypingAngle"]))
    x, y, z = point.band
    normal_x, normal_y = point.normal
    back = max(normal_y, 0.0)
    seam_z = (1 - back) * max(z + TUCK_SEAM_RISE, SEAM_FLOOR) + back * derived["HookZ"]
    length = math.hypot(1.0, normal_y * tan)
    inward = (-normal_x / length, -normal_y / length, -normal_y * tan / length)
    # The outline leans with the plate, so it moves back as it goes down.
    return (x, y - (seam_z - z) * tan, seam_z), inward


def tuck_seam_point(values, point, distance):
    """The point on the shell's flat end distance in from the seam (out, if negative)."""
    seam, inward = tuck_seam(values, point)
    return tuple(seam[i] + inward[i] * distance for i in range(3))


def seam_pieces(values):
    """tuck_pieces split where SEAM_FLOOR takes over from the band edge, so the seam over each piece is exactly the
    piece's kind of curve (a straight floored run becomes a line)."""
    pieces = []
    for piece in tuck_pieces(values):
        start, end = piece.along

        def height(along, piece=piece):
            return tuck_seam(values, piece.point(along))[0][2] - SEAM_FLOOR

        if piece.kind != "quadratic" or piece.point(start).normal[1] != 0 or (height(start) > 0) == (height(end) > 0):
            pieces.append(piece)
            continue
        # The band edge is a parabola here, flat where it leaves the desk: bisect for where it clears the floor.
        low, high = (start, end) if height(start) <= 0 else (end, start)
        for _ in range(100):
            middle = (low + high) / 2
            low, high = (middle, high) if height(middle) <= 0 else (low, middle)
        split = (low + high) / 2
        first, second = ("line", "quadratic") if height(start) <= 0 else ("quadratic", "line")
        pieces += [TuckPiece(first, (start, split), piece.point), TuckPiece(second, (split, end), piece.point)]
    return pieces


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


# The pocket opens through the floor behind its front edge. A printed filler lies on the bar and fills that trench up to
# the floor, in BAR_FILLER_PIECES pieces end to end.
BAR_FILLER_PIECES = 2


def bar_filler_profile(values):
    """The bar filler's cross-section (case Y, Z): from the bar's top up to the floor, BAR_CLEARANCE in from the pocket's
    front and back walls."""
    derived = derive(values)
    front = derived["BarFrontY"] + BAR_CLEARANCE
    back = derived["BarFrontY"] + values["BarWidth"] + BAR_CLEARANCE
    bottom = values["FloorMin"] + values["BarThickness"]
    return Polygon([(front, bottom), (back, bottom), (back, floor_z(values, back)), (front, floor_z(values, front))])


# Finger notches for lifting the bar out: one on each of the pocket's long edges at plate x BAR_NOTCH_X, BAR_NOTCH_WIDTH
# wide, reaching BAR_NOTCH_REACH out into the floor and as far into the filler, down to BAR_NOTCH_DEPTH under the bar's
# top. BAR_NOTCH_X is the one spot along the back edge where neither notch takes floor or filler from under a socket.
BAR_NOTCH_X = 285.15
BAR_NOTCH_WIDTH = 18.0
BAR_NOTCH_REACH = 3.0
BAR_NOTCH_DEPTH = 2.0
BAR_NOTCH_RADIUS = 2.5


def bar_notches(values):
    """The finger notches in plan (case X and Y), on the pocket's front edge, then its back edge."""
    derived = derive(values)
    x = BAR_NOTCH_X + derived["PlateX0"]
    front = derived["BarFrontY"]
    back = front + values["BarWidth"] + 2 * BAR_CLEARANCE
    half = BAR_NOTCH_WIDTH / 2
    return [rounded_box(x - half, edge - BAR_NOTCH_REACH, x + half, edge + BAR_NOTCH_REACH, BAR_NOTCH_RADIUS) for edge in (front, back)]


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
