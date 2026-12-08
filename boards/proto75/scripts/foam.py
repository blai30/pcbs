"""Writes the plate foam and case foam cut files to build/foam/ as DXF (closed outlines, mm). The case foam is for the
daughterboard in PROTO75_DAUGHTERBOARD (C5 by default), and its file name says which. check.py builds the case foam
with case_foam() too.

    "C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/scripts/foam.py
"""

import math
import sys
from pathlib import Path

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
INDICATOR_HOLE_CLEARANCE = 0.5
# The case foam's cable slot from the daughterboard to J1 (the cable is layout.CABLE_THICKNESS across).
CABLE_SLOT_WIDTH = 3.0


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
    holes.append(layout.encoder_pads())
    holes += [window.buffer(INDICATOR_HOLE_CLEARANCE, join_style="mitre") for window in layout.indicator_windows()]
    holes.append(layout.button_window())
    return merge_close(outline.difference(unary_union(holes)))


def case_foam(values):
    """On the floor, up to the socket bottoms: the cavity, minus the screw bosses, the daughterboard pocket, J1 and its
    plug, the cable slot between them, the cable's slack bay, and the encoder's leads. Case foam lies in the plate
    frame's plan view (it's thin, the tilt doesn't matter for cutting)."""
    derived = layout.derive(values)
    outline = box(*layout.cavity_bounds()).buffer(values["PlateClearance"] - 0.3, join_style="mitre")
    holes = [Point(screw.x, screw.y).buffer(values["BossDiameter"] / 2 + 0.5) for screw in layout.screws()]
    board = layout.daughterboard()
    case_x, case_y = layout.board_center(values)
    # Case Y to plate y on the floor plane (plate height -FloorDepth).
    angle = math.radians(values["TypingAngle"])
    floor_y = (case_y - derived["PlateY0"] - derived["FloorDepth"] * math.sin(angle)) / math.cos(angle)
    center = (case_x - derived["PlateX0"], floor_y)
    pocket = translate(board.room().buffer(0.5), *center)
    holes.append(pocket)
    connector = (center[0] + board.connector[0], center[1] + board.connector[1])
    plug = layout.j1_opening()
    holes += [plug, layout.slack_bay(), layout.encoder_pads()]
    holes.append(LineString([connector, (layout.J1[0], plug.bounds[3])]).buffer(CABLE_SLOT_WIDTH / 2))
    return merge_close(outline.difference(unary_union(holes)))


def write(shape, path):
    # Imported here: FreeCAD's Python (check.py) has no ezdxf, and only writing needs it.
    import ezdxf

    document = ezdxf.new(units=ezdxf.units.MM)
    space = document.modelspace()
    for part in getattr(shape, "geoms", [shape]):
        for ring in [part.exterior, *part.interiors]:
            space.add_lwpolyline(list(ring.coords), close=True)
    document.saveas(path)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    plate = plate_foam()
    case = case_foam(layout.DEFAULTS)
    for shape, label in ((plate, "plate"), (case, "case")):
        if shape.is_empty or not shape.is_valid:
            sys.exit(f"The {label} foam came out empty or invalid")
        if shape.geom_type != "Polygon":
            sys.exit(f"The {label} foam fell into {len(shape.geoms)} pieces")
    write(plate, OUT / "proto75-plate-foam.dxf")
    write(case, OUT / f"proto75-case-foam-{layout.DAUGHTERBOARD.lower()}.dxf")
    print(f"Wrote {OUT}: plate foam {plate.area:.0f} mm2, case foam {case.area:.0f} mm2")


if __name__ == "__main__":
    main()
