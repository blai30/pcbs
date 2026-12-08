"""Checks pcb/proto75.kicad_pcb against layout.py and the fab rules. Works before and after routing.

    "C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/scripts/check_pcb.py [--board PATH]
"""

import argparse
import sys
from pathlib import Path

import pcbnew
from shapely import Point, Polygon, unary_union

BOARD_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BOARD_DIR))
import layout  # noqa: E402

PCB_FILE = BOARD_DIR / "pcb" / "proto75.kicad_pcb"
# Parts allowed below the socket height (they get a case foam opening).
TALL_PARTS = {"J1"}
SOCKET_HEIGHT = layout.DEFAULTS["SocketHeight"]
# Material thinner than this is a fab problem. Opening the board by it drops corner slivers under the area limit.
MIN_MATERIAL = 1.0
MAX_SLIVER_AREA = 0.05
# Bottom-side SMD parts that need no Height field: the sockets set the height, the rest are flat.
FLAT_PREFIXES = ("R", "C", "D", "LED", "FID", "SW", "TP")
# J1 may sit this far from layout.J1, which places the case foam opening and cable slot.
J1_TOLERANCE = 0.05
# The corner parts pcb.py names: the encoder (on top) and the Caps, Num, and Scroll Lock indicators, in
# layout.INDICATOR_YS order.
ENCODER = "SW83"
INDICATORS = ("LED83", "LED84", "LED85")
# The only top-side parts: the encoder and the boot and reset buttons.
TOP_PARTS = {ENCODER, *layout.BOOT_BUTTONS}
POSITION_TOLERANCE = 0.01
WINDOW_TOLERANCE = 0.2
FAILURES = []


def fail(message):
    FAILURES.append(message)
    print("FAIL", message)


def plate_xy(position):
    """KiCad position to the plate frame."""
    return pcbnew.ToMM(position.x) - layout.KICAD_ORIGIN[0], layout.KICAD_ORIGIN[1] - pcbnew.ToMM(position.y)


def edge_shapes(board):
    """The board outline and every inner cutout, as plate frame polygons."""
    outlines = pcbnew.SHAPE_POLY_SET()
    board.GetBoardPolygonOutlines(outlines, False)
    outline = outlines.Outline(0)
    exterior = [plate_xy(outline.CPoint(i)) for i in range(outline.PointCount())]
    holes = []
    for index in range(outlines.HoleCount(0)):
        hole = outlines.Hole(0, index)
        holes.append(Polygon([plate_xy(hole.CPoint(i)) for i in range(hole.PointCount())]))
    return Polygon(exterior), holes


def check_outline(outline):
    expected = layout.pcb_outline()
    difference = outline.symmetric_difference(expected).area
    if difference > 0.5:
        fail(f"Outline differs from layout.pcb_outline() by {difference:.2f} mm2")


def check_cuts(outline, cutouts):
    """Every flex cut in layout.pcb_cuts() is on the board, and every cutout keeps the fab rules to the edge
    and to each other."""
    for cut in layout.pcb_cuts():
        if not any(cutout.symmetric_difference(cut).area < 0.2 for cutout in cutouts):
            fail(f"Flex cut at {cut.centroid.coords[0]} is missing or moved")
    for cutout in cutouts:
        gap = cutout.distance(outline.exterior)
        if gap < layout.MIN_SLOT_WEB - 0.01:
            fail(f"Cutout at {cutout.centroid.coords[0]} is {gap:.2f} mm from the board edge (JLC wants {layout.MIN_SLOT_WEB})")
    for index, cutout in enumerate(cutouts):
        for other in cutouts[index + 1:]:
            gap = cutout.distance(other)
            if gap < layout.MIN_SLOT_WEB - 0.01:
                fail(f"Cutouts at {cutout.centroid.coords[0]} and {other.centroid.coords[0]} are {gap:.2f} mm apart (JLC wants {layout.MIN_SLOT_WEB})")


def check_holes(board, outline, cutouts):
    """Drilled holes stay inside the board, keep MIN_HOLE_WEB to edges and cutouts, and the screw holes
    match layout.screws()."""
    edges = unary_union([outline.exterior] + [cutout.exterior for cutout in cutouts])
    screws = {(round(screw.x, 2), round(screw.y, 2)) for screw in layout.screws()}
    found = set()
    for footprint in board.GetFootprints():
        for pad in footprint.Pads():
            radius = pcbnew.ToMM(pad.GetDrillSizeX()) / 2
            if radius == 0:
                continue
            x, y = plate_xy(pad.GetPosition())
            hole = Point(x, y).buffer(radius)
            if not outline.contains(hole) or any(cutout.intersects(hole) for cutout in cutouts):
                fail(f"{footprint.GetReference()} hole at ({x:.2f}, {y:.2f}) crosses an edge or cut")
            elif pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH and footprint.GetReference().startswith("H"):
                found.add((round(x, 2), round(y, 2)))
                if hole.distance(edges) < layout.MIN_HOLE_WEB - 0.01:
                    fail(f"{footprint.GetReference()} leaves {hole.distance(edges):.2f} mm of board")
    if found != screws:
        fail(f"Screw holes {sorted(found)} don't match layout.screws() {sorted(screws)}")


def check_min_web(outline, cutouts):
    """No board material is thinner than 1 mm: opening the board by 0.5 mm must not remove any real area."""
    board = outline.difference(unary_union(cutouts))
    removed = board.difference(board.buffer(-MIN_MATERIAL / 2).buffer(MIN_MATERIAL / 2))
    for piece in getattr(removed, "geoms", [removed]):
        if piece.area > MAX_SLIVER_AREA:
            fail(f"Board material near ({piece.centroid.x:.2f}, {piece.centroid.y:.2f}) is thinner than {MIN_MATERIAL} mm ({piece.area:.2f} mm2)")


def check_edges(board):
    """Every part's SMD pads stay PART_EDGE_CLEARANCE from the front and back edges. Pads, not footprint
    bounds, because the switch footprint's body outline is bigger than the parts JLCPCB places."""
    _, front, _, back = layout.pcb_outline().bounds
    for footprint in board.GetFootprints():
        reference = footprint.GetReference()
        pads = [pad for pad in footprint.Pads() if pad.GetAttribute() == pcbnew.PAD_ATTRIB_SMD]
        if reference.startswith(("H", "FID")) or not pads:
            continue
        ys = [plate_xy(corner)[1] for pad in pads for corner in (pad.GetBoundingBox().GetOrigin(), pad.GetBoundingBox().GetEnd())]
        if min(ys) - front < layout.PART_EDGE_CLEARANCE - 0.01 or back - max(ys) < layout.PART_EDGE_CLEARANCE - 0.01:
            fail(f"{reference} is within {layout.PART_EDGE_CLEARANCE} mm of the front or back edge")


def check_stabilizers(board):
    """Each stabilizer footprint sits on its key, turned 180 degrees when layout.py flips it."""
    footprints = {footprint.GetReference(): footprint for footprint in board.GetFootprints()}
    for stabilizer in layout.STABILIZERS:
        reference = f"ST{layout.KEYS.index(stabilizer.key) + 1}"
        footprint = footprints.get(reference)
        if footprint is None:
            fail(f"{reference} is missing")
            continue
        x, y = plate_xy(footprint.GetPosition())
        angle = footprint.GetOrientationDegrees() % 360
        if abs(x - stabilizer.key.x) > 0.01 or abs(y - stabilizer.key.y) > 0.01:
            fail(f"{reference} is at ({x:.2f}, {y:.2f}), layout.py wants ({stabilizer.key.x:.2f}, {stabilizer.key.y:.2f})")
        if abs(angle - (180 if stabilizer.flipped else 0)) > 0.01:
            fail(f"{reference} is rotated {angle:g} degrees, layout.py wants {180 if stabilizer.flipped else 0}")


def check_sides(board):
    """Every part is on the bottom, except TOP_PARTS: the encoder (through-hole) and the boot and reset buttons. The
    stabilizers, screw holes, and fiducials (three per side) don't count."""
    for footprint in board.GetFootprints():
        reference = footprint.GetReference()
        if reference.startswith(("ST", "H", "FID")):
            continue
        if reference in TOP_PARTS and footprint.IsFlipped():
            fail(f"{reference} is on the bottom")
        elif reference not in TOP_PARTS and not footprint.IsFlipped():
            fail(f"{reference} is on the top")


def check_buttons(board):
    """The boot and reset buttons sit on their layout.BOOT_BUTTONS spots, under the plate's button window (check_sides
    checks they're on the top). Each one's top silkscreen label sits on its layout.button_label_spots() spot."""
    labels = {(text.GetText(), *plate_xy(text.GetPosition())) for text in board.GetDrawings()
              if isinstance(text, pcbnew.PCB_TEXT) and text.GetLayer() == pcbnew.F_SilkS}
    for reference, (x, y) in layout.button_label_spots().items():
        name = layout.BUTTON_LABELS[reference]
        if not any(text == name and abs(text_x - x) < POSITION_TOLERANCE and abs(text_y - y) < POSITION_TOLERANCE for text, text_x, text_y in labels):
            fail(f"No {name} label on the top silkscreen at ({x:.2f}, {y:.2f})")
    for reference, (x, y) in layout.BOOT_BUTTONS.items():
        footprint = board.FindFootprintByReference(reference)
        if footprint is None:
            fail(f"{reference} is missing")
            continue
        actual_x, actual_y = plate_xy(footprint.GetPosition())
        if abs(actual_x - x) > POSITION_TOLERANCE or abs(actual_y - y) > POSITION_TOLERANCE:
            fail(f"{reference} is at ({actual_x:.2f}, {actual_y:.2f}), layout.py wants ({x}, {y})")


def check_corner(board, cutouts):
    """The encoder's shaft (midway between its mounting pins) sits on layout.KNOB, turned 180 degrees, and it's
    in the BOM and the placement file (check_sides checks it's on the top). Each indicator sits on its
    layout.py position, with its window cut."""
    encoder = board.FindFootprintByReference(ENCODER)
    if encoder is None:
        fail(f"{ENCODER} is missing")
    else:
        lugs = [plate_xy(pad.GetPosition()) for pad in encoder.Pads() if pad.GetNumber() == "MP"]
        x, y = (lugs[0][0] + lugs[1][0]) / 2, (lugs[0][1] + lugs[1][1]) / 2
        if abs(x - layout.KNOB[0]) > POSITION_TOLERANCE or abs(y - layout.KNOB[1]) > POSITION_TOLERANCE:
            fail(f"{ENCODER}'s shaft is at ({x:.2f}, {y:.2f}), layout.py wants {layout.KNOB}")
        if abs(encoder.GetOrientationDegrees() % 360 - 180) > POSITION_TOLERANCE:
            fail(f"{ENCODER} is rotated {encoder.GetOrientationDegrees():g} degrees, not 180")
        if encoder.IsExcludedFromBOM() or encoder.IsExcludedFromPosFiles():
            fail(f"{ENCODER} is out of the BOM or the placement file (JLCPCB assembles it)")
    for reference, indicator_y, window in zip(INDICATORS, layout.INDICATOR_YS, layout.indicator_windows()):
        footprint = board.FindFootprintByReference(reference)
        if footprint is None:
            fail(f"{reference} is missing")
            continue
        x, y = plate_xy(footprint.GetPosition())
        if abs(x - layout.INDICATOR_X) > POSITION_TOLERANCE or abs(y - indicator_y) > POSITION_TOLERANCE:
            fail(f"{reference} is at ({x:.2f}, {y:.2f}), layout.py wants ({layout.INDICATOR_X}, {indicator_y})")
        # The footprint draws the window a little bigger than LED_WINDOW (rounded corners and its line width).
        if not any(cutout.hausdorff_distance(window) < WINDOW_TOLERANCE for cutout in cutouts):
            fail(f"{reference}'s window at {window.centroid.coords[0]} is missing or moved")


def check_j1(board):
    """J1 sits at layout.J1, where the case foam leaves its opening and cable slot."""
    footprint = board.FindFootprintByReference("J1")
    if footprint is None:
        fail("J1 is missing")
        return
    x, y = plate_xy(footprint.GetPosition())
    if abs(x - layout.J1[0]) > J1_TOLERANCE or abs(y - layout.J1[1]) > J1_TOLERANCE:
        fail(f"J1 is at ({x:.2f}, {y:.2f}), layout.py wants {layout.J1}")


def check_heights(board):
    """No part is taller than the sockets, from each footprint's 'Height' field. Parts in TALL_PARTS are
    allowed. A bottom-side SMD part with no Height field fails, except the flat ones in FLAT_PREFIXES."""
    for footprint in board.GetFootprints():
        reference = footprint.GetReference()
        if reference in TALL_PARTS:
            continue
        if not footprint.HasField("Height"):
            smd = any(pad.GetAttribute() == pcbnew.PAD_ATTRIB_SMD for pad in footprint.Pads())
            if smd and footprint.IsFlipped() and not reference.startswith(FLAT_PREFIXES):
                fail(f"{reference} has no Height field")
            continue
        height = float(footprint.GetFieldText("Height"))
        if height > SOCKET_HEIGHT + 1e-6:
            fail(f"{reference} is {height} mm tall, more than the {SOCKET_HEIGHT} mm sockets")


def check_screw_parts(board):
    """Every bottom courtyard (bottom-side parts, and the stabilizers' screw heads) keeps SCREW_PART_CLEARANCE from each
    screw's center, so the bosses fit under the PCB. Prints the closest one."""
    closest = (float("inf"), None, None)
    for footprint in board.GetFootprints():
        footprint.BuildCourtyardCaches()
        courtyard = footprint.GetCourtyard(pcbnew.B_CrtYd)
        for index in range(courtyard.OutlineCount()):
            ring = courtyard.Outline(index)
            shape = Polygon([plate_xy(ring.CPoint(i)) for i in range(ring.PointCount())])
            for screw in layout.screws():
                distance = shape.distance(Point(screw.x, screw.y))
                closest = min(closest, (distance, footprint.GetReference(), screw.name))
    distance, reference, screw = closest
    print(f"closest bottom courtyard to a screw: {reference} at {distance:.2f} mm from {screw}")
    if distance < layout.SCREW_PART_CLEARANCE:
        fail(f"{reference}'s courtyard is {distance:.2f} mm from {screw}, less than SCREW_PART_CLEARANCE")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--board", type=Path, default=PCB_FILE, help="board to check (default: pcb/proto75.kicad_pcb)")
    board = pcbnew.LoadBoard(str(parser.parse_args().board))
    outline, cutouts = edge_shapes(board)
    check_outline(outline)
    check_cuts(outline, cutouts)
    check_holes(board, outline, cutouts)
    check_min_web(outline, cutouts)
    check_edges(board)
    check_stabilizers(board)
    check_sides(board)
    check_corner(board, cutouts)
    check_buttons(board)
    check_j1(board)
    check_heights(board)
    check_screw_parts(board)
    if FAILURES:
        sys.exit(f"{len(FAILURES)} failures")
    print("check_pcb: ok")


if __name__ == "__main__":
    main()
