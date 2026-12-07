"""Writes the plate foam and case foam cut files to build/foam/ as DXF (closed outlines, mm).

    "C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/scripts/foam.py
"""

import math
import sys
from pathlib import Path

import ezdxf
from shapely import LineString, Point, box, unary_union
from shapely.affinity import translate

BOARD_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BOARD_DIR))
import layout  # noqa: E402

OUT = BOARD_DIR / "build" / "foam"
# Foam narrower than this tears, so closer holes merge.
MIN_FOAM = 1.9
SWITCH_HOLE = 15.0
STAB_HOLE_CLEARANCE = 0.75
# The encoder's pads from the shaft, plus 0.5 mm. Along x the pin rows (up to 7.5 mm either side, 2 mm pads),
# along y the mounting lugs (5.6 mm either side, 2 mm pads). Both reach past the body.
ENCODER_PAD_REACH = (9.0, 7.1)
INDICATOR_HOLE_CLEARANCE = 0.5
# The case foam's cable slot from the daughterboard to J1.
CABLE_SLOT_WIDTH = 6.0


def merge_close(foam):
    """Drops every strip of foam narrower than MIN_FOAM (a morphological opening), so holes closer than that to
    each other or the edge merge into one opening."""
    return foam.buffer(-MIN_FOAM / 2).buffer(MIN_FOAM / 2).intersection(foam)


def plate_foam():
    """Between the plate and the PCB: the PCB outline 0.5 mm in, minus switches, stabilizer housings and
    wires, the screw spacers, the encoder with its pads, the indicators' light paths, and the plate's window
    over the boot and reset buttons."""
    outline = layout.pcb_outline().buffer(-0.5, join_style="mitre")
    half = SWITCH_HOLE / 2
    holes = [box(key.x - half, key.y - half, key.x + half, key.y + half) for key in layout.KEYS]
    for stabilizer in layout.STABILIZERS:
        holes += [shape.buffer(STAB_HOLE_CLEARANCE, join_style="mitre") for shape in stabilizer.housing_boxes()]
        holes.append(stabilizer.keepout())
    holes += [screw.hole().buffer(0.5) for screw in layout.screws()]
    knob_x, knob_y = layout.KNOB
    reach_x, reach_y = ENCODER_PAD_REACH
    holes.append(box(knob_x - reach_x, knob_y - reach_y, knob_x + reach_x, knob_y + reach_y))
    holes += [window.buffer(INDICATOR_HOLE_CLEARANCE, join_style="mitre") for window in layout.indicator_windows()]
    holes.append(layout.button_window())
    return merge_close(outline.difference(unary_union(holes)))


def case_foam():
    """On the floor: the cavity, minus the screw bosses, the daughterboard pocket, J1 and its plug, and
    the cable slot between them. Case foam lies in the plate frame's plan view (it's thin, the tilt
    doesn't matter for cutting)."""
    values = layout.DEFAULTS
    derived = layout.derive(values)
    outline = box(*layout.cavity_bounds()).buffer(values["PlateClearance"] - 0.3, join_style="mitre")
    holes = [Point(screw.x, screw.y).buffer(values["BossDiameter"] / 2 + 0.5) for screw in layout.screws()]
    board = layout.daughterboard()
    case_x, case_y = layout.board_center(values)
    # Case Y to plate y on the floor plane (plate height -FloorDepth).
    angle = math.radians(values["TypingAngle"])
    floor_y = (case_y - derived["PlateY0"] - derived["FloorDepth"] * math.sin(angle)) / math.cos(angle)
    center = (case_x - derived["PlateX0"], floor_y)
    pocket = translate(board.outline().buffer(layout.BOARD_CLEARANCE + 0.5), *center)
    holes.append(pocket)
    connector = (center[0] + board.connector[0], center[1] + board.connector[1])
    j1_x, j1_y = layout.J1
    j1_half_width, j1_half_depth = layout.J1_SIZE[0] / 2, layout.J1_SIZE[1] / 2
    # J1 plus 1 mm, and 8 mm behind it for the plug.
    plug = box(j1_x - j1_half_width - 1, j1_y - j1_half_depth - 1, j1_x + j1_half_width + 1, j1_y + j1_half_depth + 8)
    holes.append(plug)
    holes.append(LineString([connector, (j1_x, j1_y + j1_half_depth + 8)]).buffer(CABLE_SLOT_WIDTH / 2))
    return merge_close(outline.difference(unary_union(holes)))


def write(shape, path):
    document = ezdxf.new(units=ezdxf.units.MM)
    space = document.modelspace()
    for part in getattr(shape, "geoms", [shape]):
        for ring in [part.exterior, *part.interiors]:
            space.add_lwpolyline(list(ring.coords), close=True)
    document.saveas(path)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    plate = plate_foam()
    case = case_foam()
    for shape, label in ((plate, "plate"), (case, "case")):
        if shape.is_empty or not shape.is_valid:
            sys.exit(f"The {label} foam came out empty or invalid")
        if shape.geom_type != "Polygon":
            sys.exit(f"The {label} foam fell into {len(shape.geoms)} pieces")
    write(plate, OUT / "proto75-plate-foam.dxf")
    write(case, OUT / "proto75-case-foam.dxf")
    print(f"Wrote {OUT}: plate foam {plate.area:.0f} mm2, case foam {case.area:.0f} mm2")


if __name__ == "__main__":
    main()
