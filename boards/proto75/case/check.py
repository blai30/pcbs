"""Checks proto75-case.FCStd against the spec. Run from the repo root with freecadcmd:

    "C:/Program Files/FreeCAD 26.3/bin/freecadcmd.exe" boards/proto75/case/check.py

Prints each failure and exits with 1 if there are any.
"""

import math
import os
import sys
import traceback

import FreeCAD
import Import
import MeshPart
import Part
from FreeCAD import BoundBox, Placement, Rotation, Vector
from shapely import Point, Polygon, box, unary_union
from shapely.affinity import translate

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import foam  # noqa: E402
import knob  # noqa: E402
import layout  # noqa: E402
import tucking  # noqa: E402

BED = 256.0
# Changed one at a time to check that the model rebuilds.
REBUILD = {"FoamPreload": 0.2, "PadSqueeze": 0.3, "PadThickness": 3.2, "FoamThickness": 3.5, "TabClearance": 0.25, "SeamOffset": 52.0, "LapSplitDepth": 20.25, "ShellClearance": 0.35, "PlateThickness": 1.5, "BarThickness": 6.0, "BarWidth": 32.0, "TongueThickness": 1.4, "HookClearance": 0.4, "FrontBevel": 3.5}
# Checks that only run under the REBUILD changes that can affect them (and on the unchanged model). The
# closing sweep depends on the clearances and on where the parting plane (the rim) sits. The halves are
# only rebuilt and checked when the seams or the lap move, the plate's play only when the tab pockets change, and the
# test slices only on the unchanged model.
REBUILD_ONLY = {
    "check_closing": ("ShellClearance", "HookClearance", "PadThickness", "PadSqueeze", "PlateThickness"),
    "check_halves": ("SeamOffset", "LapSplitDepth"),
    "check_play": ("TabClearance",),
    # Like the CNC check: the pad values thin the wall over the front pad pockets on purpose.
    "check_front_bevel": ("FrontBevel",),
}
# Bodies the model must have.
BODIES = ("Case", "Bottom", "Top") + layout.REFERENCE_BODIES
PARTS = layout.PRINTED_BODIES + layout.TEST_BODIES
# ISO 14580 M3 head diameter.
M3_HEAD = 5.5
# The CNC check samples each face's wall thickness on a grid this fine (mm).
CNC_GRID = 5.0
# A wire switch puller's tine tip: thickness (from the switch's clip out) and width across the clip (mm).
PULLER_TINE = (1.0, 4.5)
# Every socket keeps at least this much case foam with floor or the bar filler under it, but for the sockets the cable
# slot or the daughterboard pocket crosses.
FOAM_COVERAGE = 0.9
FOAM_EXEMPT = {"C5": {"F7", "F8", "8", "U", "J", "N"}, "S1": {"F6", "7", "H", "N"}}
# The README has the top case hooked in at the back with its front lifted this much or less (mm). Past about 27 mm
# (10.9 degrees) the back skirt's bottom edge lands on the bottom case's back step.
CLOSING_LIFT = 25.0
# A keycap skirt's outside corner radius (MX keycaps run about 1 mm). With the plate shifted diagonally, a sharp
# corner would reach into the openings' CNC_RADIUS corners.
KEYCAP_CORNER = 0.5
failures = []


def fail(message):
    failures.append(message)
    # Key names like the arrows don't fit the Windows console's code page.
    print("FAIL", message.encode("ascii", "backslashreplace").decode())


def face(polygon, height):
    """A flat face of a shapely polygon (holes included) at the given height."""
    wires = [Part.makePolygon([Vector(x, y, height) for x, y in ring.coords]) for ring in [polygon.exterior, *polygon.interiors]]
    return Part.makeFace(wires, "Part::FaceMakerBullseye")


def slab(polygon, top, bottom, frame):
    """A plate-frame polygon (or multipolygon) extruded between plate heights bottom and top, placed in the case."""
    parts = getattr(polygon, "geoms", [polygon])
    solid = Part.makeCompound([face(part, bottom).extrude(Vector(0, 0, top - bottom)) for part in parts]) if len(parts) > 1 else face(polygon, bottom).extrude(Vector(0, 0, top - bottom))
    solid.Placement = frame
    return solid


def prism(polygon, bottom, top):
    """A case (X, Y) polygon extruded between case heights bottom and top."""
    return face(polygon, bottom).extrude(Vector(0, 0, top - bottom))


def overlap(first, second):
    # An empty intersection comes back as a null shape.
    common = first.common(second)
    return 0 if common.isNull() else common.Volume


def case_box(x0, y0, z0, x1, y1, z1):
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, Vector(x0, y0, z0))


def check_derived(params, values):
    derived = layout.derive(values)
    for name in layout.DERIVED:
        actual = getattr(params, name).Value
        if abs(actual - derived[name]) > 1e-6:
            fail("Params.%s is %.4f, layout.derive says %.4f" % (name, actual, derived[name]))
    # The chamber walls hang from the clamp face down to CHAMBER_FLOOR_GAP, so the clamp face has to be higher.
    if derived["ClampHeight"] <= layout.CHAMBER_FLOOR_GAP:
        fail("ClampHeight %.2f isn't over CHAMBER_FLOOR_GAP %.2f, so the chamber walls can't be built" % (derived["ClampHeight"], layout.CHAMBER_FLOOR_GAP))


def broken_features(doc):
    return [obj.Label for obj in doc.Objects if "Invalid" in obj.State or "Error" in obj.State]


def check_solid(label, body, prefix="", validate=True):
    if (validate and not body.Shape.isValid()) or len(body.Shape.Solids) != 1:
        fail("%s%s isn't one valid solid" % (prefix, label))
    # A bad boolean can leave an invalid solid that later features happen to repair.
    for feature in body.Group:
        if feature.TypeId != "PartDesign::Pocket" or feature.BaseFeature is None:
            continue
        if not feature.Shape.isValid():
            fail("%s%s %s isn't a valid solid" % (prefix, label, feature.Label))
        elif feature.Shape.Volume > feature.BaseFeature.Shape.Volume + 1:
            fail("%s%s %s adds material" % (prefix, label, feature.Label))


def check_bodies(doc, prefix="", parts=PARTS):
    # Under a REBUILD change (prefix), the reference bodies skip the slow validity check (check_reference
    # compares them), and only the parts that were rebuilt are checked.
    for label in BODIES:
        body = doc.getObject(label)
        if body is not None:
            check_solid(label, body, prefix, not prefix or label not in layout.REFERENCE_BODIES)
    for label in parts:
        body = doc.getObject(label)
        if body is not None:
            check_solid(label, body, prefix)


def check_features(doc):
    broken = broken_features(doc)
    if broken:
        fail("broken features: %s" % broken)
    for obj in doc.Objects:
        if obj.TypeId == "Sketcher::SketchObject" and not obj.FullyConstrained:
            fail("%s isn't fully constrained" % obj.Label)
    for label in BODIES + PARTS:
        if doc.getObject(label) is None:
            fail("missing body %s" % label)
    check_bodies(doc)


def along(frame, x, y, w, length, radius):
    """A cylinder along the plate normal, from plate frame point (x, y, w) for length (negative goes down)."""
    normal = frame.Rotation.multVec(Vector(0, 0, 1))
    start = frame.multVec(Vector(x, y, w if length > 0 else w + length))
    return Part.makeCylinder(radius, abs(length), start, normal)


def plate_placement(values, derived):
    """Maps plate frame (x, y, w) to case (X, Y, Z)."""
    return Placement(Vector(derived["PlateX0"], derived["PlateY0"], derived["PlateZ0"]), Rotation(Vector(1, 0, 0), values["TypingAngle"]))


def top_height(doc, y):
    """Z of the top case's highest point at case Y, on the center line."""
    shape = doc.getObject("Top").Shape
    center = doc.getObject("Params").CaseWidth.Value / 2
    line = Part.makeLine(Vector(center, y, -5), Vector(center, y, 80))
    return max(point.z for point in (vertex.Point for vertex in shape.common(line).Vertexes))


def normal_span(shape, frame, x, y):
    """Lowest and highest plate height of the shape on the plate normal through plate frame (x, y)."""
    line = Part.makeLine(frame.multVec(Vector(x, y, -60)), frame.multVec(Vector(x, y, 20)))
    heights = [frame.inverse().multVec(vertex.Point).z for vertex in shape.common(line).Vertexes]
    return min(heights), max(heights)


def check_back_skirt(bottom, top, frame, values, derived):
    # Between the hooks, the back skirt ends at the hook line, and the bottom case's step sits ShellClearance below it.
    x = 0.25 * derived["CaseWidth"] - derived["PlateX0"]
    y = derived["BackFace"] - values["ShellThickness"] / 2
    for name, actual, expected in (("back skirt bottom", normal_span(top, frame, x, y)[0], derived["HookW"]), ("bottom case back step", normal_span(bottom, frame, x, y)[1], derived["HookW"] - values["ShellClearance"])):
        if abs(actual - expected) > 0.01:
            fail("%s is at plate height %.2f, expected %.2f" % (name, actual, expected))


def check_junction(bottom, top, frame, values, derived):
    # Where each side shell ends, the halves keep ShellClearance apart, and the bottom case's inside corner
    # along the plate normal is a JUNCTION_RADIUS round, not a sharp edge.
    normal = frame.Rotation.multVec(Vector(0, 0, 1))
    to_plate = frame.inverse()
    band = values["ShellThickness"] + values["ShellClearance"]
    front = layout.BACK_BAND_Y + values["ShellClearance"]
    radius = layout.JUNCTION_RADIUS
    # Below the parting plane, where the halves touch.
    high = min(derived["HookW"] + 3, -derived["LedgeDepth"] - 1)
    for side, face_x, inward in (("left", -derived["PlateX0"], 1), ("right", derived["CaseWidth"] - derived["PlateX0"], -1)):
        x0, x1 = sorted((face_x - inward * 2, face_x + inward * (band + 4)))
        region = slab(box(x0, layout.BACK_BAND_Y - 5, x1, layout.BACK_BAND_Y + 5), high, -60, frame)
        gap = bottom.common(region).distToShape(top.common(region))[0]
        if gap < values["ShellClearance"] - 0.02:
            fail("%s shell end is %.3f mm from the bottom case, needs %.2f" % (side, gap, values["ShellClearance"]))
        corner_x = face_x + inward * band
        for edge in bottom.Edges:
            if not isinstance(edge.Curve, Part.Line) or abs(edge.Curve.Direction.dot(normal)) < 0.999:
                continue
            middle = to_plate.multVec(edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2))
            if abs(middle.x - corner_x) < 0.05 and layout.BACK_BAND_Y - 0.05 < middle.y < front + 0.05:
                fail("%s junction has a sharp edge along the plate normal" % side)
        center_x, center_y = corner_x - inward * radius, front - radius
        rounds = []
        for face in bottom.Faces:
            surface = face.Surface
            if not isinstance(surface, Part.Cylinder) or surface.Radius < radius - 1e-6 or abs(surface.Axis.dot(normal)) < 0.999:
                continue
            center = to_plate.multVec(surface.Center)
            if abs(center.x - center_x) < 0.05 and abs(center.y - center_y) < 0.05:
                rounds.append(face)
        if not rounds:
            fail("%s junction has no %.1f mm round in the bottom case" % (side, radius))


def check_seam(bottom, top, values):
    # Tucked, the side shells don't end at a junction. All around but the back, the shell ends flat TUCK_SEAM_RISE over
    # the band edge (layout.tuck_seam), ShellClearance over the bottom case's ledge. It never comes nearer the desk than
    # SEAM_FLOOR, and it lifts straight off the ledge along the plate normal, the way the shell's faces run (the back
    # skirt's hooks aside).
    angle = math.radians(values["TypingAngle"])
    normal = Vector(0, -math.sin(angle), math.cos(angle))
    lowest = top.optimalBoundingBox(False, False).ZMin
    if lowest < layout.SEAM_FLOOR - 0.01:
        fail("Top comes down to %.2f mm over the desk, needs %.2f" % (lowest, layout.SEAM_FLOOR))
    probes = {}
    for piece in layout.seam_pieces(values):
        start, end = piece.along
        ends = (piece.point(start), piece.point(end))
        # The back piece between the corners faces straight back all along. There the back skirt ends at the hook line.
        if piece.kind != "arc" and all(point.normal[1] > 1 - 1e-9 for point in ends):
            continue
        # Both ends and the middle: the ends are the floor's hand-off to the rising parabola and the corners' meeting
        # with the hook line. Pieces share their ends, so each spot is probed once.
        for point in (ends[0], piece.point((start + end) / 2), ends[1]):
            probes[tuple(round(value, 3) for value in point.band)] = point
    for point in probes.values():
        (x, y, z), inward = layout.tuck_seam(values, point)
        where = "seam at case (%.1f, %.1f, %.1f)" % (x, y, z)
        region = case_box(x - 3, y - 3, z - 3, x + 3, y + 3, z + 3)
        near_bottom, near_top = bottom.common(region), top.common(region)
        if near_bottom.isNull() or near_top.isNull() or not near_bottom.Solids or not near_top.Solids:
            fail("%s doesn't have both cases around it" % where)
            continue
        # The shell's end tilts with the plate: across the shell, its lowest spot over each step in follows the inward
        # direction from the seam.
        for step in range(1, int(values["ShellThickness"] / 0.25)):
            distance = step * 0.25
            column = Vector(x + inward[0] * distance, y + inward[1] * distance, 0)
            expected = z + inward[2] * distance
            hits = near_top.common(Part.makeLine(column + Vector(0, 0, z - 3), column + Vector(0, 0, z + 3)))
            lowest_hit = min((vertex.Z for vertex in hits.Vertexes), default=None)
            if lowest_hit is None or abs(lowest_hit - expected) > 0.05:
                fail("%s: Top's end %.2f mm in is at %s, expected %.2f" % (where, distance, "%.2f" % lowest_hit if lowest_hit is not None else "nothing", expected))
                break
        gap = near_bottom.distToShape(near_top)[0]
        if gap < values["ShellClearance"] - 0.02:
            fail("%s has the cases %.3f mm apart, needs %.2f" % (where, gap, values["ShellClearance"]))
        for lift in (0.5, 2.0, 5.0):
            moved = near_top.copy()
            moved.translate(normal * lift)
            volume = overlap(moved, bottom.common(case_box(x - 3, y - 4 - lift, z - 3, x + 3, y + 3, z + 3 + lift)))
            if volume > 0.01:
                fail("%s: Top lifted %.1f mm overlaps Bottom (%.2f mm3)" % (where, lift, volume))


def plate_solid(values, derived, push):
    """The plate with its cutouts and holes, moved along the plate normal by push."""
    plate = layout.plate_outline().difference(unary_union(layout.plate_holes()))
    return slab(plate, push, push - values["PlateThickness"], plate_placement(values, derived))


def pcb_solid(values, derived, push):
    """The PCB, and its parts' envelope under it down to the socket bottoms (SCREW_PART_CLEARANCE clear of each screw), moved
    along the plate normal by push."""
    frame = plate_placement(values, derived)
    bottom = push - values["PcbTop"] - values["PcbThickness"]
    clear = unary_union([Point(screw.x, screw.y).buffer(layout.SCREW_PART_CLEARANCE) for screw in layout.screws()])
    board = slab(layout.pcb_outline(), push - values["PcbTop"], bottom, frame)
    return Part.makeCompound([board, slab(layout.pcb_outline().difference(clear), bottom, push - derived["SocketDepth"], frame)])


def board_outline(values):
    """The daughterboard outline in place, case X and Y."""
    return translate(layout.daughterboard().outline(), *layout.board_center(values))


def board_room(values):
    """The daughterboard pocket and its plug bay (from the pocket's front wall forward), case X and Y."""
    return translate(layout.daughterboard().room(), *layout.board_center(values))


def board_solid(values, derived):
    """The daughterboard on its posts, with the USB-C receptacle and the cable connector."""
    board = layout.daughterboard()
    x, y = layout.board_center(values)
    top = derived["BoardTopZ"]
    solid = prism(board_outline(values), top - board.thickness, top)
    width, depth, height = board.usb_size
    usb_x, port_y, usb_z = x + board.usb_offset, derived["UsbPortY"] - board.port_setback, top + board.usb_center_above_board
    receptacle = case_box(usb_x - width / 2, port_y - depth, usb_z - height / 2, usb_x + width / 2, port_y, usb_z + height / 2)
    (connector_x, connector_y), (width, depth, height) = board.connector, board.connector_size
    connector_x, connector_y = x + connector_x, y + connector_y
    connector = case_box(connector_x - width / 2, connector_y - depth / 2, top, connector_x + width / 2, connector_y + depth / 2, top + height)
    return solid.fuse([receptacle, connector])


def chamber_block():
    """The light chambers and their walls in plan, plate frame."""
    return box(*unary_union(layout.chambers()).bounds).buffer(layout.CHAMBER_WALL, join_style="mitre")


def encoder_solid(values, frame, push=0):
    """The encoder on the PCB under frame (its body either way round, the bushing, and the knurled shaft), moved along the
    plate normal by push."""
    pcb = push - values["PcbTop"]
    body = slab(layout.encoder_body(), pcb + layout.ENCODER_MOUNTING, pcb, frame)
    bushing = along(frame, *layout.KNOB, pcb, layout.ENCODER_BUSHING_TOP, layout.ENCODER_BUSHING_DIAMETER / 2)
    shaft = along(frame, *layout.KNOB, pcb, layout.ENCODER_SHAFT_TIP, 3.0)
    return body.fuse([bushing, shaft])


def knob_solid(values, frame, push=0):
    """The printed knob pushed home on the shaft under frame, moved along the plate normal by push."""
    return along(frame, *layout.KNOB, values["TopAbovePlate"] + layout.knob_fit(values).seat + push, layout.KNOB_HEIGHT, layout.KNOB_DIAMETER / 2)


def pipe_solids(values, frame, push=0):
    """The light pipes in the plate under frame, moved along the plate normal by push."""
    pipes = Part.makeCompound(knob.light_pipes(values))
    pipes.Placement = frame.multiply(Placement(Vector(0, 0, push), Rotation()))
    return pipes


def usb_plug(values, derived):
    """A USB-C plug's overmold at the spec maximum (12.35 x 6.5 mm) with 1 mm corners, 20 mm long, pushed into the port."""
    radius = 1.0
    center, z = derived["CaseWidth"] / 2, derived["UsbCenterZ"]
    outline = box(center - 12.35 / 2 + radius, z - 6.5 / 2 + radius, center + 12.35 / 2 - radius, z + 6.5 / 2 - radius).buffer(radius, 32)
    wire = Part.makePolygon([Vector(x, derived["UsbPortY"] + 0.3, height) for x, height in outline.exterior.coords])
    return Part.Face(wire).extrude(Vector(0, 20, 0))


def check_float(bottom, top, values, derived):
    # The plate probes leave out the switch cutouts and screw holes: a solid plate is quicker and
    # stricter, and no part of either case reaches into a hole at the plate's height.
    frame = plate_placement(values, derived)

    def plate(outline, push):
        return slab(outline, push, push - values["PlateThickness"], frame)

    # Pressed down to the ledge stop, only the tabs may reach the bottom case (they land on the ledges first). The plate's
    # main rectangle touches nothing.
    travel = layout.knob_travel(values)
    for push, outline in ((0, layout.plate_outline()), (0.05 - travel, layout.plate_main())):
        volume = overlap(plate(outline, push), bottom)
        if volume > 0.01:
            fail("plate %s touches Bottom (%.2f mm3)" % ("pressed down %.2f mm outside its tabs" % -push if push else "at rest", volume))
    # Pushed up, the plate touches nothing in the top case (the top pads sit in their pockets) until it
    # reaches the screw tongues, TongueGap above it. Outside the tongues it clears a full pad release. The light chambers'
    # walls, CHAMBER_FLOOR_GAP over it, are a stop there like the tongues.
    stops = unary_union([layout.tongue(screw).buffer(layout.CNC_RADIUS) for screw in layout.screws()] + [chamber_block().buffer(layout.CNC_RADIUS)])
    release = values["PadThickness"] - derived["Compressed"]
    for push, state, outline in (
        (0, "at rest", layout.plate_outline()),
        (values["TongueGap"] - 0.05, "pushed up %.2f mm" % (values["TongueGap"] - 0.05), layout.plate_outline()),
        (release, "pushed up a full release (%.2f mm) outside the tongues and chamber walls" % release, layout.plate_outline().difference(stops)),
    ):
        volume = overlap(plate(outline, push), top)
        if volume > 0.01:
            fail("plate %s touches Top (%.2f mm3)" % (state, volume))
    # The PCB touches nothing at rest, or pressed down as far as it goes: until the tabs reach the ledges.
    for push in (0, 0.05 - travel):
        state = "pressed down %.2f mm" % -push if push else "at rest"
        part = pcb_solid(values, derived, push)
        for label, shape in (("Bottom", bottom), ("Top", top)):
            volume = overlap(part, shape)
            if volume > 0.01:
                fail("PCB touches %s %s (%.2f mm3)" % (label, state, volume))


def foam_face():
    """The case foam's outline from foam.py's DXF for this daughterboard, as a face on the XY plane, or None if there's none."""
    path = os.path.join(os.path.dirname(HERE), "build", "foam", "proto75-case-foam-%s.dxf" % layout.DAUGHTERBOARD.lower())
    if not os.path.isfile(path):
        return None
    doc = FreeCAD.newDocument("foam")
    try:
        Import.readDXF(path, doc.Name)
        return Part.makeFace([wire for obj in doc.Objects if obj.TypeId == "Part::Feature" for wire in obj.Shape.Wires], "Part::FaceMakerBullseye")
    finally:
        FreeCAD.closeDocument(doc.Name)


def check_foam_file(values):
    # foam.py's DXF for this daughterboard is the case foam check_foam checks.
    dxf = foam_face()
    if dxf is None:
        fail("no case foam DXF for %s in build/foam: run foam.py" % layout.DAUGHTERBOARD)
        return
    outline = face(foam.case_foam(values), 0)
    if abs(dxf.Area - outline.Area) > 1 or abs(dxf.common(outline).Area - outline.Area) > 1:
        fail("the case foam DXF is stale (%.0f mm2, foam.py makes %.0f mm2): run foam.py" % (dxf.Area, outline.Area))


def check_foam(bottom, frame, values, derived):
    # The case foam (foam.case_foam) lies on the floor up to FoamPreload over the socket bottoms, and fits the bottom case.
    # It's open over the daughterboard pocket, J1 and its plug, the encoder's leads, and the cable's slack bay.
    outline = foam.case_foam(values)
    floor, travel = -derived["FloorDepth"], layout.knob_travel(values)
    foam_solid = slab(outline, floor + values["FoamThickness"], floor, frame)
    volume = overlap(foam_solid, bottom)
    if volume > 0.01:
        fail("case foam doesn't fit Bottom (%.2f mm3)" % volume)
    pcb_bottom = -values["PcbTop"] - values["PcbThickness"]
    leads = layout.encoder_pads().buffer(-0.01)
    openings = (
        ("the daughterboard pocket", prism(board_room(values), -1, 60)),
        ("J1 and its plug", slab(layout.j1_opening().buffer(-0.01), pcb_bottom, floor - 1, frame)),
        ("the encoder's leads", slab(leads, pcb_bottom, floor - 1, frame)),
        ("the cable's slack bay", slab(layout.slack_bay().buffer(-0.01), pcb_bottom, floor - 1, frame)),
    )
    for name, room in openings:
        volume = overlap(foam_solid, room)
        if volume > 0.01:
            fail("case foam covers %s (%.2f mm3)" % (name, volume))
    # At the ledge stop, the encoder's leads clear the floor, and the cable has CABLE_THICKNESS of room over the slack
    # bay's floor recess, under the PCB's parts.
    volume = overlap(slab(leads, pcb_bottom - travel, pcb_bottom - travel - layout.ENCODER_LEADS, frame), bottom)
    if volume > 0.01:
        fail("encoder's leads touch Bottom at the ledge stop (%.2f mm3)" % volume)
    recess = floor - layout.SLACK_BAY_DEPTH
    cable = slab(layout.slack_bay().buffer(-layout.CNC_RADIUS), recess + layout.CABLE_THICKNESS, recess + 0.01, frame)
    for label, shape in (("Bottom", bottom), ("the PCB at the ledge stop", pcb_solid(values, derived, -travel))):
        volume = overlap(cable, shape)
        if volume > 0.01:
            fail("the cable in the slack bay touches %s (%.2f mm3)" % (label, volume))
    # Every socket keeps FOAM_COVERAGE of foam under it with floor or the bar filler under that (a thin layer just under
    # the floor plane), except the ones the cable slot or the daughterboard pocket crosses.
    layer = slab(box(*layout.cavity_bounds()), floor - 0.05, floor - 0.15, frame)
    support = Part.makeCompound([bottom.common(layer), knob.bar_filler(values).common(layer)])
    exempt = FOAM_EXEMPT[layout.DAUGHTERBOARD]
    bare = []
    for key, socket in zip(layout.KEYS, layout.sockets()):
        backed = socket.intersection(outline)
        covered = overlap(slab(backed, floor - 0.05, floor - 0.15, frame), support) / (0.1 * socket.area) if not backed.is_empty else 0
        if covered < FOAM_COVERAGE:
            bare.append("%s %.0f%%" % (key.name, 100 * covered))
            if key.name not in exempt:
                fail("%s socket has %.0f%% backed case foam under it, needs %.0f%%" % (key.name.encode("ascii", "backslashreplace").decode(), 100 * covered, 100 * FOAM_COVERAGE))
    print("case foam: sockets under %.0f%% (exempt: %s): %s" % (100 * FOAM_COVERAGE, ", ".join(sorted(exempt)), ", ".join(bare).encode("ascii", "backslashreplace").decode() or "none"))


def check_pads(bottom, frame, values, derived):
    # Each bottom pad pocket is PadPocketDepth deep under the ledge. A pad's inner edge may hang past
    # the ledge into the cavity, so only the part over the ledge needs a floor.
    floor = -derived["LedgeDepth"] - values["PadPocketDepth"]
    cavity = box(*layout.cavity_bounds()).buffer(values["PlateClearance"], join_style="mitre")
    # The probes all sit in this slab, so a local piece of the case answers them exactly (and quicker).
    bottom = bottom.common(slab(unary_union(layout.pads()).buffer(1), floor + 1, floor - 1, frame))
    for pad in layout.pads():
        where = "pad pocket at plate (%.1f, %.1f)" % (pad.centroid.x, pad.centroid.y)
        volume = overlap(slab(pad, floor + 0.15, floor + 0.05, frame), bottom)
        if volume > 0.01:
            fail("%s is shallower than PadPocketDepth (%.2f mm3)" % (where, volume))
        seat = slab(pad.difference(cavity), floor - 0.05, floor - 0.15, frame)
        missing = seat.Volume - overlap(seat, bottom)
        if missing > 0.01:
            fail("%s has no floor at PadPocketDepth (%.2f mm3 missing)" % (where, missing))


def check_weight_bar(doc, bottom, values, derived):
    bar = doc.getObject("WeightBar")
    if bar is None:
        return
    volume = overlap(bar.Shape, bottom)
    if volume > 0.01:
        fail("WeightBar touches Bottom (%.2f mm3)" % volume)
    filler = knob.bar_filler(values)
    for label, shape in (("Bottom", bottom), ("WeightBar", bar.Shape)):
        volume = overlap(filler, shape)
        if volume > 0.01:
            fail("bar filler touches %s (%.2f mm3)" % (label, volume))
    # The finger notches are open from BAR_NOTCH_DEPTH under the bar's top up through the floor and the filler, with
    # CNC_WALL of solid case under them outside the pocket.
    notch_bottom = values["FloorMin"] + values["BarThickness"] - layout.BAR_NOTCH_DEPTH
    front = derived["BarFrontY"]
    pocket = box(0, front, derived["CaseWidth"], front + values["BarWidth"] + 2 * layout.BAR_CLEARANCE)
    for notch in layout.bar_notches(values):
        room = prism(notch.buffer(-0.05), notch_bottom + 0.05, 60)
        for label, shape in (("Bottom", bottom), ("the bar filler", filler)):
            volume = overlap(room, shape)
            if volume > 0.01:
                fail("bar notch at case Y %.1f isn't open through %s (%.2f mm3)" % (notch.centroid.y, label, volume))
        under = prism(notch.difference(pocket).buffer(-0.05), notch_bottom - layout.CNC_WALL, notch_bottom - 0.05)
        missing = under.Volume - overlap(under, bottom)
        if missing > 0.01:
            fail("bar notch at case Y %.1f has less than CNC_WALL under it (%.2f mm3 missing)" % (notch.centroid.y, missing))
    # The pocket's front edge is where the floor meets it. The bar's top sits BAR_CLEARANCE under it.
    x, y = derived["CaseWidth"] / 2 + 50, derived["BarFrontY"] - 0.01
    heights = [vertex.Point.z for vertex in bottom.common(Part.makeLine(Vector(x, y, -1), Vector(x, y, 80))).Vertexes]
    if not heights:
        fail("Bottom has no floor in front of the weight bar pocket at case (%.1f, %.1f)" % (x, y))
        return
    edge = max(heights)
    clearance = edge - bar.Shape.BoundBox.ZMax
    if abs(clearance - layout.BAR_CLEARANCE) > 0.01:
        fail("WeightBar top is %.2f under the pocket's front edge, expected %.2f" % (clearance, layout.BAR_CLEARANCE))


def check_reference(doc, label, solid):
    # A reference body matches the check's own solid: same volume and bounding box.
    body = doc.getObject(label)
    if body is None:
        return
    shape = body.Shape
    corners = (shape.BoundBox.getPoint(i) - solid.BoundBox.getPoint(i) for i in (0, 6))
    if abs(shape.Volume - solid.Volume) > 0.01 or max(corner.Length for corner in corners) > 0.01:
        fail("%s reference body doesn't match the checked one (%.2f vs %.2f mm3)" % (label, shape.Volume, solid.Volume))


def check_board(doc, bottom, top, values, derived):
    board = layout.daughterboard()
    solid = board_solid(values, derived)
    check_reference(doc, "Daughterboard", solid)
    volume = overlap(solid, bottom)
    if volume > 0.01:
        fail("daughterboard touches Bottom (%.2f mm3)" % volume)
    gap = solid.distToShape(pcb_solid(values, derived, -layout.knob_travel(values)))[0]
    if gap < 0.5:
        fail("daughterboard is %.2f mm from the PCB at the ledge stop, needs 0.5" % gap)
    volume = overlap(usb_plug(values, derived), bottom)
    if volume > 0.01:
        fail("USB-C plug touches Bottom (%.2f mm3)" % volume)
    # The board rests only on its posts and the ledge along the pocket's back wall (layout's back_ledge). Everywhere
    # else under it, it has BoardPostHeight of room: the pocket less the post disks and the ledge, with its inside
    # corners rounded by CNC_RADIUS (pulled in 0.01 mm for the model's exact rounds).
    radius, clearance = layout.CNC_RADIUS, layout.BOARD_CLEARANCE
    half, back = board.width / 2 + clearance, board.depth / 2 + clearance
    ledge = box(-half, back - board.back_ledge(), half, back)
    supports = unary_union([Point(hole).buffer(board.post_diameter / 2) for hole in board.holes] + [ledge])
    floor = board.outline().buffer(clearance).difference(supports).buffer(-radius).buffer(radius)
    under = floor.intersection(board.outline()).buffer(-0.01)
    board_bottom = derived["BoardTopZ"] - board.thickness
    center_x, center_y = layout.board_center(values)
    room = prism(translate(under, center_x, center_y), board_bottom - values["BoardPostHeight"] + 0.01, board_bottom - 0.01)
    volume = overlap(room, bottom)
    if volume > 0.01:
        fail("Bottom is in the BoardPostHeight of room under the daughterboard between its posts (%.2f mm3)" % volume)
    # The receptacle's shell legs and their solder stick out under the board. Each pad, grown by LEG_CLEARANCE, has
    # BoardPostHeight of room under it.
    for (leg_x, leg_y, _, _), pad in zip(board.usb_legs, board.leg_pads()):
        volume = overlap(prism(translate(pad, center_x, center_y), board_bottom - values["BoardPostHeight"] + 0.01, board_bottom - 0.01), bottom)
        if volume > 0.01:
            fail("Bottom is under the daughterboard's USB-C shell leg at board (%g, %g) (%.2f mm3)" % (leg_x, leg_y, volume))
    # Each screw hole is open, with MIN_POST_WALL of solid all around it down its whole depth.
    for hole_x, hole_y in board.holes:
        base = Vector(center_x + hole_x, center_y + hole_y, board_bottom - board.screw_depth)
        hole = Part.makeCylinder(board.screw_hole / 2, board.screw_depth, base)
        volume = overlap(hole, bottom)
        if volume > 0.01:
            fail("daughterboard screw hole at board (%g, %g) isn't open (%.2f mm3)" % (hole_x, hole_y, volume))
        ring = Part.makeCylinder(board.screw_hole / 2 + layout.MIN_POST_WALL - 0.02, board.screw_depth, base).cut(Part.makeCylinder(board.screw_hole / 2 + 0.02, board.screw_depth, base))
        missing = ring.cut(bottom)
        if not missing.isNull() and missing.Volume > 0.01:
            wall = hole.distToShape(missing)[0]
            fail("daughterboard screw hole at board (%g, %g) has a %.2f mm wall, needs %.1f" % (hole_x, hole_y, wall, layout.MIN_POST_WALL))
    # Nothing on the top case reaches into the daughterboard pocket and plug bay, the room for its cable plug, or the USB-C plug.
    room = prism(board_room(values), derived["BoardFloorZ"], derived["BoardTopZ"] + board.tall)
    for label, shape in (("daughterboard pocket", room), ("USB-C plug", usb_plug(values, derived))):
        volume = overlap(shape, top)
        if volume > 0.01:
            fail("%s touches Top (%.2f mm3)" % (label, volume))


def check_board_back(bottom, frame, values, derived):
    # Above the back step, the daughterboard pocket opens back through the wall (under the back skirt), with
    # no sliver left behind it. Below the step, the back wall stays whole above the USB-C opening.
    x = layout.board_center(values)[0] - derived["PlateX0"]
    half = layout.daughterboard().width / 2 + layout.BOARD_CLEARANCE - 0.01
    step = derived["HookW"] - values["ShellClearance"]
    behind = slab(box(x - half, derived["BoardStepY"], x + half, derived["BackFace"] + 5), 0, step + 0.01, frame)
    volume = overlap(behind, bottom)
    if volume > 0.01:
        fail("Bottom has %.2f mm3 left behind the daughterboard pocket above the back step" % volume)
    wall = slab(box(x - half, derived["BackFace"] - values["ShellThickness"] - values["ShellClearance"] + 0.01, x + half, derived["BackFace"] - 0.01), step - 0.01, step - 1.5, frame)
    missing = wall.Volume - overlap(wall, bottom)
    if missing > 0.01:
        fail("Bottom's back wall under the step behind the daughterboard is cut (%.2f mm3 missing)" % missing)


def check_bosses(bottom, frame, values, derived):
    # Each insert hole is open, with solid boss (or floor) all around it. Over it, the spacer seat is open, with the boss's
    # rim all around it.
    top, depth = derived["BossTopW"], -values["InsertDepth"]
    seat, rim = layout.SPACER_SEAT_DEPTH, layout.SPACER_SEAT_DIAMETER / 2
    for screw in layout.screws():
        volume = overlap(along(frame, screw.x, screw.y, top, seat, rim - 0.02), bottom)
        if volume > 0.01:
            fail("%s spacer seat isn't open (%.2f mm3)" % (screw.name, volume))
        wall = ring(frame, screw.x, screw.y, top, seat, rim + 0.02, values["BossDiameter"] / 2 - 0.02)
        missing = wall.Volume - overlap(wall, bottom)
        if missing > 0.01:
            fail("%s boss rim isn't solid around the spacer seat (%.2f mm3 missing)" % (screw.name, missing))
        volume = overlap(along(frame, screw.x, screw.y, top, depth, values["InsertHole"] / 2), bottom)
        if volume > 0.01:
            fail("%s insert hole isn't open (%.2f mm3)" % (screw.name, volume))
        wall = ring(frame, screw.x, screw.y, top, depth, values["InsertHole"] / 2 + 0.2, values["BossDiameter"] / 2 - 0.2)
        missing = wall.Volume - overlap(wall, bottom)
        if missing > 0.01:
            fail("%s boss isn't solid around its insert (%.2f mm3 missing)" % (screw.name, missing))


def crossings(shape, frame, start, end):
    """Plate frame points where the line from start to end (plate frame points) enters or leaves the shape."""
    line = Part.makeLine(frame.multVec(Vector(*start)), frame.multVec(Vector(*end)))
    return [frame.inverse().multVec(vertex.Point) for vertex in shape.common(line).Vertexes]


def keycap_solids(frame):
    """Each keycap's skirt footprint (KEYCAP_CORNER corners) from its bottom edge up 8 mm, bottomed out, on the plate at
    frame."""
    bottom = layout.KEYCAP_BOTTOM_OUT
    return [slab(cap.buffer(-KEYCAP_CORNER).buffer(KEYCAP_CORNER), bottom + 8, bottom, frame) for cap in layout.keycaps()]


def screw_solids(values, derived):
    """Each screw with its head (head x head_height) seated on its tongue."""
    frame = plate_placement(values, derived)
    seat = values["TongueGap"] + values["TongueThickness"]
    return [(screw, along(frame, screw.x, screw.y, seat, screw.head_height, screw.head / 2)) for screw in layout.screws()]


def check_keycaps(top, frame, values, derived):
    # Pressed keycaps clear the top case. Their skirt walls clear every screw head, and so do a multi-stem
    # spacebar's spare stems (by 1 mm).
    caps = keycap_solids(frame)
    volume = overlap(Part.makeCompound(caps), top)
    if volume > 0.01:
        names = [key.name for key, cap in zip(layout.KEYS, caps) if overlap(cap, top) > 0.01]
        fail("%d pressed keycaps touch Top (%.2f mm3): %s" % (len(names), volume, ", ".join(names)))
    bottom = layout.KEYCAP_BOTTOM_OUT
    walls = Part.makeCompound([slab(key.keycap().difference(key.inside_skirt()), bottom + 8, bottom, frame) for key in layout.KEYS])
    space = layout.KEY["Space"]
    stems = [slab(box(x - 2, space.y - 2, x + 2, space.y + 2), bottom + 8, bottom, frame) for units in (1, 2) for x in (space.x - layout.UNIT * units, space.x + layout.UNIT * units)]
    for screw, head in screw_solids(values, derived):
        volume = overlap(head, walls)
        if volume > 0.01:
            fail("%s head touches a pressed keycap's skirt wall (%.2f mm3)" % (screw.name, volume))
        gap = min(head.distToShape(stem)[0] for stem in stems)
        if gap < 1:
            fail("%s head is %.2f mm from a pressed spare spacebar stem, needs 1" % (screw.name, gap))


def check_housings(top, frame):
    # Above the plate, the switch top housings and the stabilizer housings (in their cutouts) stay clear
    # of the top case up to the pressed keycaps.
    half = layout.SWITCH_HOUSING / 2
    housings = [box(key.x - half, key.y - half, key.x + half, key.y + half) for key in layout.KEYS]
    housings += [cutout for stabilizer in layout.STABILIZERS for cutout in stabilizer.cutouts()]
    shape = unary_union(housings).buffer(layout.HOUSING_MARGIN, join_style="mitre")
    volume = overlap(slab(shape, layout.KEYCAP_BOTTOM_OUT, 0, frame), top)
    if volume > 0.01:
        fail("switch or stabilizer housings touch Top (%.2f mm3)" % volume)


def check_screws(bottom, top, frame, values, derived):
    seat = values["TongueGap"] + values["TongueThickness"]
    # Every probe stays within 5 mm of a screw's axis, from below the boss tops to the driver's end, so
    # local pieces of the cases, plate, and PCB answer them exactly (and quicker).
    near = unary_union([Point(screw.x, screw.y).buffer(5) for screw in layout.screws()])
    region = slab(near, seat + 70, derived["BossTopW"] - 1, frame)
    bottom, top = bottom.common(region), top.common(region)
    screw_holes = unary_union([screw.hole() for screw in layout.screws()])
    plate = near.intersection(layout.plate_outline()).difference(screw_holes)
    pcb = near.intersection(layout.pcb_outline()).difference(screw_holes)
    holes = {"plate": slab(plate, 0, -values["PlateThickness"], frame), "PCB": slab(pcb, -values["PcbTop"], -values["PcbTop"] - values["PcbThickness"], frame)}
    for screw, head in screw_solids(values, derived):
        name = screw.name
        # The tongue is TongueThickness thick, TongueGap above the plate, and the head sits on it.
        ring = (screw.head / 2 + values["ScrewClearance"] / 2) / 2
        low, high = normal_span(top, frame, screw.x + ring, screw.y)
        if abs(low - values["TongueGap"]) > 0.01 or abs(high - seat) > 0.01:
            fail("%s tongue spans plate heights %.2f to %.2f, expected %.2f to %.2f" % (name, low, high, values["TongueGap"], seat))
        if seat + screw.head_height > layout.KEYCAP_INNER - 1:
            fail("%s head top is at plate height %.2f, over KEYCAP_INNER - 1" % (name, seat + screw.head_height))
        # Room for the head (it sits on the tongue) and the screw's clearance hole down through the tongue.
        room = along(frame, screw.x, screw.y, seat, screw.head_height + 0.1, screw.head / 2 + 0.2)
        room = room.fuse(along(frame, screw.x, screw.y, seat, -values["TongueThickness"] - 0.1, values["ScrewClearance"] / 2 - 0.02))
        volume = overlap(room, top)
        if volume > 0.01:
            fail("%s head or screw hole isn't clear in Top (%.2f mm3)" % (name, volume))
        # A 2 mm driver reaches the head from straight above.
        driver = along(frame, screw.x, screw.y, seat + screw.head_height, 60, 1.0)
        for label, shape in (("Top", top), ("Bottom", bottom)):
            volume = overlap(driver, shape)
            if volume > 0.01:
                fail("%s driver path is blocked by %s (%.2f mm3)" % (name, label, volume))
        # The spacer spans the boss top to the tongue's underside exactly, and passes the plate and PCB holes.
        # The spacer stands on the seat, between the insert hole and the rim.
        boss_top = normal_span(bottom, frame, screw.x + (values["InsertHole"] + layout.SPACER_SEAT_DIAMETER) / 4, screw.y)[1]
        if abs(low - boss_top - values["SpacerLength"]) > 0.01:
            fail("%s boss top to tongue is %.2f, SpacerLength is %.2f" % (name, low - boss_top, values["SpacerLength"]))
        spacer = along(frame, screw.x, screw.y, derived["BossTopW"], values["SpacerLength"], screw.spacer / 2)
        for label, shape in (("Top", top), ("Bottom", bottom)):
            volume = overlap(spacer, shape)
            if volume > 0.01:
                fail("%s spacer touches %s (%.2f mm3)" % (name, label, volume))
        sweep = along(frame, screw.x, screw.y, derived["BossTopW"], values["SpacerLength"], screw.spacer / 2 + layout.SPACER_CLEARANCE - 0.05)
        for label, shape in holes.items():
            volume = overlap(sweep, shape)
            if volume > 0.01:
                fail("%s spacer doesn't clear the %s hole by %.2f (%.2f mm3)" % (name, label, layout.SPACER_CLEARANCE - 0.05, volume))


def check_top_pads(top, frame, values, derived):
    # Each top pad pocket is PadPocketDepth deep above the clamp face.
    ceiling = derived["ClampHeight"] + values["PadPocketDepth"]
    # The probes all sit in this slab, so a local piece of the case answers them exactly (and quicker).
    top = top.common(slab(unary_union(layout.pads()).buffer(1), ceiling + 1, ceiling - 1, frame))
    for pad in layout.pads():
        where = "top pad pocket at plate (%.1f, %.1f)" % (pad.centroid.x, pad.centroid.y)
        volume = overlap(slab(pad, ceiling - 0.05, ceiling - 0.15, frame), top)
        if volume > 0.01:
            fail("%s is shallower than PadPocketDepth (%.2f mm3)" % (where, volume))
        roof = slab(pad, ceiling + 0.15, ceiling + 0.05, frame)
        missing = roof.Volume - overlap(roof, top)
        if missing > 0.01:
            fail("%s has no ceiling at PadPocketDepth (%.2f mm3 missing)" % (where, missing))


def check_front_bevel(top, frame, values, derived):
    # The front bevel is a flat face FrontBevelAngle from the desk, from FrontBevel back along the top to FrontBevelDrop
    # down the front face, across the whole case.
    angle = math.radians(values["FrontBevelAngle"])
    normal = Vector(0, -math.sin(angle), math.cos(angle))
    faces = [face for face in top.Faces if face.Surface.isPlanar() and face.normalAt(0, 0).isEqual(normal, 1e-6)]
    if len(faces) != 1:
        fail("the top case has %d front bevel faces, expected 1" % len(faces))
        return
    bevel = faces[0]
    to_plate = frame.inverse()
    points = [to_plate.multVec(vertex.Point) for vertex in bevel.Vertexes]
    run = max(point.y for point in points) - derived["FrontFace"]
    drop = values["TopAbovePlate"] - min(point.z for point in points)
    if abs(run - values["FrontBevel"]) > 0.01 or abs(drop - derived["FrontBevelDrop"]) > 0.01:
        fail("the front bevel runs %.2f back and %.2f down, expected %.2f and %.2f" % (run, drop, values["FrontBevel"], derived["FrontBevelDrop"]))
    if bevel.BoundBox.XLength < derived["CaseWidth"] - 2 * values["CornerRadius"]:
        fail("the front bevel is %.1f mm wide, it should run across the case" % bevel.BoundBox.XLength)
    # The wall between the bevel and each front pad pocket keeps CNC_WALL (layout.front_bevel_wall).
    ceiling = derived["ClampHeight"] + values["PadPocketDepth"]
    walls = []
    for (side, _), pad in zip(layout.tabs(), layout.pads()):
        if side != "front":
            continue
        pocket = slab(pad.buffer(values["PadClearance"]), ceiling, derived["ClampHeight"], frame)
        wall = pocket.distToShape(bevel)[0]
        walls.append(wall)
        if wall < layout.CNC_WALL - 0.01:
            fail("the front bevel leaves %.2f mm over the top pad pocket at plate (%.1f, %.1f), needs %.1f" % (wall, pad.centroid.x, pad.centroid.y, layout.CNC_WALL))
    print("front bevel: %d front pad pockets, thinnest wall %.3f" % (len(walls), min(walls)))


def face_prism(outline, bottom, top, frame):
    """A plate frame Part face extruded between plate heights bottom and top, placed in the case."""
    solid = outline.copy()
    solid.translate(Vector(0, 0, bottom))
    solid = solid.extrude(Vector(0, 0, top - bottom))
    solid.Placement = frame.multiply(solid.Placement)
    return solid


def runs(shape, frame, start, end):
    """The lengths of the shape's solid runs along the line from start to end (plate frame points), in order."""
    line = Part.makeLine(frame.multVec(Vector(*start)), frame.multVec(Vector(*end)))
    origin = frame.multVec(Vector(*start))
    edges = sorted(shape.common(line).Edges, key=lambda edge: min((vertex.Point - origin).Length for vertex in edge.Vertexes))
    return [edge.Length for edge in edges]


def check_knob(bottom, top, frame, values, derived):
    # The knob opening is a round hole along the plate normal, concentric with KNOB, KNOB_GAP from the knob all around.
    to_plate = frame.inverse()
    normal = frame.Rotation.multVec(Vector(0, 0, 1))
    radius = layout.KNOB_DIAMETER / 2 + layout.KNOB_GAP
    walls = [
        wall for wall in top.Faces
        if isinstance(wall.Surface, Part.Cylinder) and abs(wall.Surface.Radius - radius) < 0.01 and abs(wall.Surface.Axis.dot(normal)) > 0.9999
    ]
    if not walls:
        fail("Top has no %.2f mm knob opening" % (2 * radius))
    for wall in walls:
        center = to_plate.multVec(wall.Surface.Center)
        offset = math.hypot(center.x - layout.KNOB[0], center.y - layout.KNOB[1])
        if offset > 0.05:
            fail("knob opening is %.3f mm off KNOB" % offset)
    clamp, surface = derived["ClampHeight"], values["TopAbovePlate"]
    near = top.common(slab(Point(*layout.KNOB).buffer(20), surface + 30, clamp - 1, frame))
    volume = overlap(along(frame, *layout.KNOB, clamp - 0.5, surface - clamp + 1, radius - 0.02), near)
    if volume > 0.01:
        fail("knob opening isn't clear all the way through (%.2f mm3)" % volume)
    # The plate stops when the tabs land on the gasket ledge, after knob_travel. They meet solid ledge, not only their pads.
    travel = layout.knob_travel(values)
    for side, tab in layout.tabs():
        pressed = slab(tab, -travel - 0.05, -travel - 0.05 - values["PlateThickness"], frame)
        # 3 mm2 of ledge under the 0.05 mm probe.
        if overlap(pressed, bottom) < 0.15:
            fail("%s tab at plate (%.1f, %.1f) doesn't reach solid ledge after %.2f mm" % (side, tab.centroid.x, tab.centroid.y, travel))
    # Then the printed knob, pushed home on the shaft, stays KNOB_CLEARANCE from the top case.
    gap = knob_solid(values, frame, -travel).distToShape(near)[0]
    print("knob: %.2f mm from the top case at the ledge stop" % gap)
    if gap < layout.KNOB_CLEARANCE - 0.01:
        fail("knob is %.2f mm from the top case at the ledge stop, needs %.1f" % (gap, layout.KNOB_CLEARANCE))
    # The encoder (body, bushing, and knurled shaft) clears the top case at rest and with the plate pushed up to the tongues.
    for push in (0, values["TongueGap"] - 0.05):
        volume = overlap(encoder_solid(values, frame, push), near)
        if volume > 0.01:
            fail("encoder touches Top %s (%.2f mm3)" % ("pushed up %.2f mm" % push if push else "at rest", volume))


def check_indicators(top, frame, values, derived):
    # Each icon sits over its LED, ICON_SKIN under the top (or through it, inlay), in its own light chamber. The chamber's
    # walls hang from the clamp face to CHAMBER_FLOOR_GAP over the plate, and the case over the chamber is solid but for
    # the icon, so light leaves only through it.
    inlay = layout.INDICATOR_STYLE == "inlay"
    clamp, floor, surface = derived["ClampHeight"], layout.CHAMBER_FLOOR_GAP, values["TopAbovePlate"]
    icons = knob.placed_icons()
    rooms = layout.chambers()
    block = chamber_block()
    near = top.common(slab(block.buffer(5), surface + 1, floor - 1, frame))
    to_plate = frame.inverse()
    middle = (clamp + floor) / 2
    x0, y0, x1, y1 = block.bounds
    for name, icon, room, window, y in zip(layout.ICONS, icons, rooms, layout.indicator_windows(), layout.INDICATOR_YS):
        where = "%s icon" % name
        # Centered: the pocket's area centroid across and its bounding box's middle up and down, as layout.icon_shape.
        pocket = slab(room, (clamp + surface) / 2 + 0.05, (clamp + surface) / 2 - 0.05, frame).cut(near)
        pocket.transformShape(to_plate.toMatrix())
        volume = sum(solid.Volume for solid in pocket.Solids)
        if volume < 0.01:
            fail("%s has no pocket" % where)
            continue
        center_x = sum(solid.CenterOfMass.x * solid.Volume for solid in pocket.Solids) / volume
        center_y = pocket.BoundBox.Center.y
        offset = math.hypot(center_x - layout.INDICATOR_X, center_y - y)
        if offset > 0.05:
            fail("%s is %.3f mm off its indicator position" % (where, offset))
        if abs(volume / 0.1 - icon.Area) > 0.02 * icon.Area:
            fail("%s pocket is %.2f mm2 across, the icon %.2f" % (where, volume / 0.1, icon.Area))
        # The skin over a point well inside a stroke (or none, inlay).
        inside = icon.makeOffset2D(-0.25).Vertexes[0].Point
        spans = runs(near, frame, (inside.x, inside.y, clamp + 0.01), (inside.x, inside.y, surface + 1))
        skin = spans[-1] if spans else 0.0
        if abs(skin - (0 if inlay else layout.ICON_SKIN)) > 0.01:
            fail("%s skin is %.2f mm, expected %.2f" % (where, skin, 0 if inlay else layout.ICON_SKIN))
        if len(spans) > 1:
            fail("%s pocket doesn't reach the clamp face" % where)
        # The chamber and the light hole under it are open from the plate pocket up to the clamp face.
        volume = overlap(slab(room.buffer(-0.02), clamp - 0.01, floor + 0.01, frame), near) + overlap(slab(window, clamp - 0.01, 0, frame), near)
        if volume > 0.01:
            fail("%s chamber or light hole isn't open (%.2f mm3)" % (where, volume))
        # Its two side walls along plate x.
        sides = runs(near, frame, (x0 - 2, y, middle), (x1 + 2, y, middle))
        if len(sides) != 2 or min(sides) < layout.CHAMBER_WALL - 0.01:
            fail("%s chamber's side walls are %s mm, need 2 of at least %.1f" % (where, ", ".join("%.2f" % wall for wall in sides), layout.CHAMBER_WALL))
        if inlay:
            plug = face_prism(knob.plug_face(name).translated(Vector(layout.INDICATOR_X, y, 0)), clamp, surface, frame)
            volume = overlap(plug, near)
            if volume > 0.01:
                fail("%s plug doesn't fit its hole (%.2f mm3)" % (where, volume))
    # The walls along plate y: in front, between the chambers, and behind.
    walls = runs(near, frame, (layout.INDICATOR_X, y0 - 2, middle), (layout.INDICATOR_X, y1 + 2, middle))
    print("indicators: chamber walls %s mm" % ", ".join("%.2f" % wall for wall in walls))
    if len(walls) != len(rooms) + 1 or min(walls) < layout.CHAMBER_WALL - 0.01:
        fail("chamber walls along the indicators are %s mm, need %d of at least %.1f" % (", ".join("%.2f" % wall for wall in walls), len(rooms) + 1, layout.CHAMBER_WALL))
    # They stop CHAMBER_FLOOR_GAP over the plate, and nothing of the top case comes nearer it around them.
    hanging = near.common(slab(block.buffer(1), clamp, -1, frame)).Vertexes
    lowest = min((to_plate.multVec(vertex.Point).z for vertex in hanging), default=clamp)
    if abs(lowest - floor) > 0.01:
        fail("chamber walls stop %.2f mm over the plate, expected %.2f" % (lowest, floor))
    # The case over the chambers and their walls is solid all the way up, but for the icons: no light reaches the key
    # or knob openings, the encoder relief, or the other chambers.
    holes = Part.makeCompound([face_prism(icon.makeOffset2D(0.05), clamp, surface + 1, frame) for icon in icons])
    deck = slab(block.buffer(-0.02), surface - 0.05, clamp + 0.01, frame).cut(holes)
    missing = deck.Volume - overlap(deck, near)
    if missing > 0.01:
        fail("the case over the light chambers isn't solid but for the icons (%.2f mm3 missing)" % missing)
    # The light pipes clear the top case at rest and with the plate pushed up to the chamber walls (they're the stop by
    # the indicators).
    for push, state in ((0, "at rest"), (layout.CHAMBER_FLOOR_GAP - 0.05, "pushed up to the chamber walls")):
        volume = overlap(pipe_solids(values, frame, push), near)
        if volume > 0.01:
            fail("light pipes touch Top %s (%.2f mm3)" % (state, volume))


def check_strip(top, frame, values, derived):
    # The case between F13's opening and the knob opening, along each indicator's y and KNOB's y, at the top surface
    # (between the chamfers) and at mid-deck (beside the icon pockets). The runs that meet the openings are the strip's
    # edges. The ones between them are inside the icons.
    f13 = layout.KEY["F13"]
    narrowest = math.inf
    for height in (values["TopAbovePlate"] - 0.01, (derived["ClampHeight"] + values["TopAbovePlate"]) / 2):
        for y in layout.INDICATOR_YS + (layout.KNOB[1],):
            strips = runs(top, frame, (f13.x, y, height), (layout.KNOB[0], y, height))
            edges = min(strips[0], strips[-1]) if strips else 0.0
            narrowest = min(narrowest, edges)
            if edges < layout.CNC_WALL - 0.01:
                listed = ", ".join("%.2f" % strip for strip in strips)
                fail("the case between F13's opening and the knob opening at plate y %.2f, height %.2f is %s mm, needs %.1f" % (y, height, listed, layout.CNC_WALL))
    print("corner: %.2f mm between F13's opening and the knob opening at the narrowest" % narrowest)


def hook_solids(values, derived):
    """Each hook tooth: the hook_tooth cross-section, HookWidth long."""
    y0, w0, y1, w1 = layout.hook_tooth(values)
    half = values["HookWidth"] / 2
    frame = plate_placement(values, derived)
    return [(x, slab(box(x - half, y0, x + half, y1), w1, w0, frame)) for x in layout.hook_xs(values)]


def check_hooks(bottom, top, frame, values, derived):
    # Each tooth is part of the top case and reaches HookDepth past the bottom case's back wall face, into
    # its groove, with clearance all around.
    y0, w0, _, w1 = layout.hook_tooth(values)
    middle = (w0 + w1) / 2
    clearance = min(values["HookClearance"], values["ShellClearance"])
    for x, tooth in hook_solids(values, derived):
        where = "hook at plate x %.1f" % x
        missing = tooth.Volume - overlap(tooth, top)
        if missing > 0.01:
            fail("%s tooth isn't all in Top (%.2f mm3 missing)" % (where, missing))
        front = min(point.y for point in crossings(top, frame, (x, layout.BACK_BAND_Y, middle), (x, derived["BackFace"] + 1, middle)))
        beside = x + values["HookWidth"] / 2 + values["HookClearance"] + 2
        wall = max(point.y for point in crossings(bottom, frame, (beside, layout.BACK_BAND_Y, middle), (beside, derived["BackFace"] + 1, middle)))
        if abs(wall - front - values["HookDepth"]) > 0.01:
            fail("%s tooth reaches %.2f past the back wall face, expected HookDepth %.2f" % (where, wall - front, values["HookDepth"]))
        region = slab(box(x - values["HookWidth"], y0 - 5, x + values["HookWidth"], derived["BackFace"] + 1), w1 + 5, w0 - 5, frame)
        near = bottom.common(region)
        gap = tooth.distToShape(near)[0] if not near.isNull() and near.Solids else 99
        if gap < clearance - 0.02:
            fail("%s tooth is %.3f mm from Bottom, needs %.2f" % (where, gap, clearance))


TUCK_MAX_OVERHANG = 52.0
# The footprint keeps the center of mass at least this far inside it.
TUCK_STABILITY_MARGIN = 20.0


def check_tuck(doc, bottom, top):
    """The tucked base: no outside face overhangs more than TUCK_MAX_OVERHANG from vertical, and the assembled
    board's center of mass sits well inside the footprint."""
    if layout.CASE_FORM != "tucked":
        return
    limit = math.sin(math.radians(TUCK_MAX_OVERHANG))
    # Outside the assembled case: the top case's underside rests on the bottom case and isn't an overhang.
    rays = Rays(Part.makeCompound([bottom, top]))
    for label, shape in (("Bottom", bottom), ("Top", top)):
        worst = 0.0
        for face in shape.Faces:
            for point, normal in face_grid(face, CNC_GRID):
                # Downward-facing outside points above the desk: nothing in the way along the normal.
                if point.z < 0.1 or normal.z > -0.05 or rays.hits(point + normal * 0.02, normal):
                    continue
                worst = max(worst, -normal.z)
                if -normal.z > limit + 1e-6:
                    fail("%s overhangs %.1f degrees at case (%.1f, %.1f, %.1f)" % (label, math.degrees(math.asin(-normal.z)), point.x, point.y, point.z))
                    break
        print("tuck %s: steepest overhang %.1f degrees" % (label, math.degrees(math.asin(worst))))
    footprint = Polygon([foot[:2] for _, foot, _ in layout.tuck_sections(layout.param_values(doc.getObject("Params")))])
    # Printed PLA and the steel bar (densities in g/cm3); the plate and PCB count as FR4.
    materials = ((bottom, 1.24), (top, 1.24), (doc.getObject("Plate").Shape, 1.85), (doc.getObject("Pcb").Shape, 1.85), (doc.getObject("WeightBar").Shape, 7.85))
    # Compounds have no center of mass, so each solid counts on its own.
    solids = [(solid, density) for shape, density in materials for solid in shape.Solids]
    mass = sum(solid.Volume * density for solid, density in solids)
    center = sum((solid.CenterOfMass * (solid.Volume * density) for solid, density in solids), Vector()) * (1 / mass)
    margin = footprint.exterior.distance(Point(center.x, center.y))
    print("tuck: center of mass (%.1f, %.1f), %.1f mm inside the footprint" % (center.x, center.y, margin))
    if not footprint.contains(Point(center.x, center.y)) or margin < TUCK_STABILITY_MARGIN:
        fail("The center of mass is only %.1f mm inside the footprint" % margin)


def check_closing(doc, values, derived):
    # Hooked in at the back with each tooth up against its groove's ceiling, the top case swings closed about the teeth's
    # top inner edges, from its front lifted CLOSING_LIFT, without running into the bottom case or the encoder (the knob
    # comes off first). With the top case off, the bottom pads are uncompressed and the plate and encoder sit higher.
    bottom, top = doc.getObject("Bottom").Shape, doc.getObject("Top").Shape
    frame = plate_placement(values, derived)
    y0, _, _, w1 = layout.hook_tooth(values)
    lift = frame.Rotation.multVec(Vector(0, 0, values["HookClearance"]))
    pivot = frame.multVec(Vector(0, y0, w1)) + lift
    widest = math.degrees(math.asin(CLOSING_LIFT / (y0 - derived["FrontFace"])))
    encoder = encoder_solid(values, frame, values["PadThickness"] - derived["Compressed"])
    for angle in [0.5, 1] + list(range(2, int(widest), 2)) + [widest]:
        moved = top.copy()
        moved.translate(lift)
        # A negative turn about +X lifts the front.
        moved.rotate(pivot, Vector(1, 0, 0), -angle)
        for label, shape in (("Bottom", bottom), ("the encoder", encoder)):
            volume = overlap(moved, shape)
            if volume > 0.01:
                fail("Top swung open %.1f degrees about the hooks overlaps %s (%.2f mm3)" % (angle, label, volume))


def check_play(top, frame, values, derived):
    # The tab pockets locate the plate: shifted TabClearance less 0.05 along x or y, its tabs touch nothing in the top case,
    # and 0.05 more they meet a pocket wall.
    play = values["TabClearance"]
    tabs = unary_union([tab for _, tab in layout.tabs()])
    near = top.common(slab(tabs.buffer(2), derived["ClampHeight"], -derived["LedgeDepth"], frame))
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        for amount, located in ((play - 0.05, False), (play + 0.05, True)):
            volume = overlap(slab(translate(tabs, dx * amount, dy * amount), 0, -values["PlateThickness"], frame), near)
            if (volume > 0.01) != located:
                state = "doesn't meet a tab pocket wall" if located else "touches Top"
                fail("plate shifted %.2f mm along plate (%d, %d) %s (%.2f mm3)" % (amount, dx, dy, state, volume))
    # Shifted that far both ways, the pressed keycaps clear the top case, the knob its opening (at rest and at the ledge
    # stop), the encoder its relief (at rest and pushed up), and the light pipes their chambers (at rest and pushed up to
    # the chamber walls).
    travel, push, pipe_push = layout.knob_travel(values), values["TongueGap"] - 0.05, layout.CHAMBER_FLOOR_GAP - 0.05
    corner = Point(*layout.KNOB).buffer(20).union(chamber_block().buffer(5))
    near = top.common(slab(corner, values["TopAbovePlate"] + 30, -values["PcbTop"] - 1, frame))
    for dx, dy in ((play, play), (play, -play), (-play, play), (-play, -play)):
        moved = frame.multiply(Placement(Vector(dx, dy, 0), Rotation()))
        where = "with the plate shifted (%.2f, %.2f)" % (dx, dy)
        volume = overlap(Part.makeCompound(keycap_solids(moved)), top)
        if volume > 0.01:
            fail("pressed keycaps touch Top %s (%.2f mm3)" % (where, volume))
        for label, shape in (
            ("knob at rest", knob_solid(values, moved)),
            ("knob at the ledge stop", knob_solid(values, moved, -travel)),
            ("encoder at rest", encoder_solid(values, moved)),
            ("encoder pushed up", encoder_solid(values, moved, push)),
            ("light pipes at rest", pipe_solids(values, moved)),
            ("light pipes pushed up", pipe_solids(values, moved, pipe_push)),
        ):
            volume = overlap(shape, near)
            if volume > 0.01:
                fail("%s touches Top %s (%.2f mm3)" % (label, where, volume))


def check_swap(top, frame, values):
    # Switches go in and come out with the case closed and the keycaps off. With the plate shifted TabClearance either way
    # (the tab pockets locate it), each top housing passes its key opening, and so do a wire puller's tine tips at its
    # north and south clips, from the plate top up.
    half, clip = layout.SWITCH_HOUSING / 2, layout.SWITCH_CUTOUT / 2
    thick, wide = PULLER_TINE
    shift = values["TabClearance"]
    for dx, dy in ((shift, 0), (-shift, 0), (0, shift), (0, -shift)):
        probes = []
        for key in layout.KEYS:
            x, y = key.x + dx, key.y + dy
            footprint = box(x - half, y - half, x + half, y + half).union(box(x - wide / 2, y - clip - thick, x + wide / 2, y + clip + thick))
            probes.append(slab(footprint, values["TopAbovePlate"] + 1, 0, frame))
        if overlap(Part.makeCompound(probes), top) > 0.01:
            names = [key.name for key, probe in zip(layout.KEYS, probes) if overlap(probe, top) > 0.01]
            fail("switch or puller touches Top with the plate shifted (%.2f, %.2f): %s" % (dx, dy, ", ".join(names).encode("ascii", "backslashreplace").decode()))


def ring(frame, x, y, w, length, inner, outer):
    """A tube along the plate normal (see along) between radii inner and outer."""
    return along(frame, x, y, w, length, outer).cut(along(frame, x, y, w, length, inner))


def lap_holes(frame, values, derived):
    """Each lap screw's counterbore and clearance hole down through the upper layer, and its insert hole under
    the split, as (x, y, solid). The counterbore starts 1 mm over the floor top."""
    floor, split = -derived["FloorDepth"], -values["LapSplitDepth"]
    seat = floor - values["ScrewHeadHeight"] - 0.2
    seam = derived["BottomSeamX"] - derived["PlateX0"]
    result = []
    for x in (seam - layout.LAP_SCREW_OFFSET, seam + layout.LAP_SCREW_OFFSET):
        y = layout.LAP_SCREW_Y
        counterbore = along(frame, x, y, floor + 1, seat - floor - 1, values["CounterboreDiameter"] / 2)
        clearance = along(frame, x, y, seat, split - seat, values["M3Clearance"] / 2)
        insert = along(frame, x, y, split, -values["M3InsertDepth"], values["M3InsertHole"] / 2)
        result.append((x, y, counterbore.fuse([clearance, insert])))
    return result


def check_lap(left, right, frame, values, derived):
    # Each M3 screw goes down from its counterbore under the floor top, through the upper layer (BottomRight),
    # into an insert in the lower layer (BottomLeft) with solid around and under it.
    floor, split = -derived["FloorDepth"], -values["LapSplitDepth"]
    seat = floor - values["ScrewHeadHeight"] - 0.2
    clearance, insert, depth = values["M3Clearance"] / 2, values["M3InsertHole"] / 2, values["M3InsertDepth"]
    seam = derived["BottomSeamX"] - derived["PlateX0"]
    # Every probe sits in this slab, so local pieces of the halves answer them exactly (and quicker).
    region = slab(box(seam - 15, layout.LAP_Y[0] - 5, seam + 15, layout.LAP_Y[1] + 5), values["TopAbovePlate"], split - depth - 5, frame)
    pieces = {"BottomLeft": left.common(region), "BottomRight": right.common(region)}
    for x, y, _ in lap_holes(frame, values, derived):
        where = "lap screw at case X %.1f" % (x + derived["PlateX0"])
        clear = (
            ("counterbore", "BottomRight", along(frame, x, y, floor + 1, seat - floor - 1, values["CounterboreDiameter"] / 2 - 0.02)),
            ("clearance hole through the upper layer", "BottomRight", along(frame, x, y, seat, split - seat, clearance - 0.02)),
            ("insert hole", "BottomLeft", along(frame, x, y, split, -depth, insert - 0.02)),
        )
        for name, label, probe in clear:
            volume = overlap(probe, pieces[label])
            if volume > 0.01:
                fail("%s %s isn't clear in %s (%.2f mm3)" % (where, name, label, volume))
        # The insert hole stays in the lower layer: the upper layer is solid around the clearance hole.
        solid = (
            ("upper layer around the clearance hole", "BottomRight", ring(frame, x, y, seat, split - seat, clearance + 0.05, insert + 0.5)),
            ("lower layer around the insert", "BottomLeft", ring(frame, x, y, split, -depth, insert + 0.05, insert + 1.5)),
            ("1.5 mm under the insert", "BottomLeft", along(frame, x, y, split - depth - 0.02, -1.5, insert)),
        )
        for name, label, probe in solid:
            missing = probe.Volume - overlap(probe, pieces[label])
            if missing > 0.01:
                fail("%s %s isn't solid in %s (%.2f mm3 missing)" % (where, name, label, missing))
        # The screw, head on the counterbore's floor, ends 0.3 mm short of the insert hole's bottom, and a
        # driver reaches it from straight above.
        screw = along(frame, x, y, seat, values["ScrewHeadHeight"], M3_HEAD / 2).fuse(along(frame, x, y, seat, -values["LapScrewLength"] - 0.3, 1.5))
        driver = along(frame, x, y, seat + values["ScrewHeadHeight"], 40, M3_HEAD / 2)
        for label, piece in pieces.items():
            for name, probe in (("screw", screw), ("driver path", driver)):
                volume = overlap(probe, piece)
                if volume > 0.01:
                    fail("%s %s touches %s (%.2f mm3)" % (where, name, label, volume))


def check_halves(doc, values, derived, frame):
    halves = {label: doc.getObject(label) for label in layout.PRINTED_BODIES}
    if None in halves.values():
        return
    halves = {label: body.Shape for label, body in halves.items()}
    # Each half fits the bed, with 2 mm to spare along its longest side, and ends at its seam.
    seams = {
        "BottomLeft": ("XMax", derived["BottomSeamX"] + layout.LAP_HALF_LENGTH),
        "BottomRight": ("XMin", derived["BottomSeamX"] - layout.LAP_HALF_LENGTH),
        "TopLeft": ("XMax", derived["TopSeamX"]),
        "TopRight": ("XMin", derived["TopSeamX"]),
    }
    for label, shape in halves.items():
        bounds = shape.optimalBoundingBox()
        sides = sorted((bounds.XLength, bounds.YLength, bounds.ZLength))
        if sides[1] > BED or sides[2] > BED - 2:
            fail("%s is %.1f x %.1f x %.1f mm, over the bed" % (label, sides[2], sides[1], sides[0]))
        side, expected = seams[label]
        if abs(getattr(bounds, side) - expected) > 0.01:
            fail("%s ends at case X %.2f, expected %.2f" % (label, getattr(bounds, side), expected))
    # The halves of each case don't overlap, and together they're the whole case less the lap screws'
    # holes and inserts (the lap's clearances are well within the 1%).
    holes = Part.makeCompound([solid for _, _, solid in lap_holes(frame, values, derived)])
    removed = overlap(holes, doc.getObject("Bottom").Shape)
    for whole, first, second, less in (("Bottom", "BottomLeft", "BottomRight", removed), ("Top", "TopLeft", "TopRight", 0)):
        volume = overlap(halves[first], halves[second])
        if volume > 0.01:
            fail("%s and %s overlap (%.2f mm3)" % (first, second, volume))
        expected = doc.getObject(whole).Shape.Volume - less
        total = halves[first].Volume + halves[second].Volume
        if abs(total - expected) > 0.01 * expected:
            fail("%s and %s add up to %.1f cm3, %s less the lap holes is %.1f cm3" % (first, second, total / 1000, whole, expected / 1000))
    check_lap(halves["BottomLeft"], halves["BottomRight"], frame, values, derived)


def footprint(solid):
    """A tall case box over the solid's bounding box."""
    bounds = solid.BoundBox
    return case_box(bounds.XMin, bounds.YMin, -1, bounds.XMax, bounds.YMax, 80)


def check_tests(doc, values, derived, frame):
    # Each test slice holds its features whole: over each feature's footprint (a tall box in case X and
    # Y), it has the same material as the body it's cut from.
    bodies = {label: doc.getObject(label) for label in layout.TEST_BODIES}
    if None in bodies.values():
        return
    bottom, top = doc.getObject("Bottom").Shape, doc.getObject("Top").Shape
    # The front tab at FRONT_TABS[2], with its tab pocket and both pad pockets.
    tab = [tab for side, tab in layout.tabs() if side == "front"][2]
    pad_top, pad_bottom = derived["ClampHeight"] + values["PadPocketDepth"] + 0.5, -derived["LedgeDepth"] - values["PadPocketDepth"] - 0.5
    pad = footprint(slab(tab.buffer(values["PlateClearance"] + 0.5), pad_top, pad_bottom, frame))
    screw = next(screw for screw in layout.screws() if screw.name == "Right Shift")
    boss = footprint(slab(Point(screw.x, screw.y).buffer(values["BossDiameter"] / 2 + 0.5), derived["BossTopW"], -derived["FloorDepth"], frame))
    seat = values["TongueGap"] + values["TongueThickness"]
    tongue = footprint(slab(layout.tongue(screw).buffer(layout.CNC_RADIUS + 0.5), seat, values["TongueGap"], frame))
    # The groove holds the tooth.
    x = layout.hook_xs(values)[1]
    y0, w0, _, w1 = layout.hook_groove(values)
    half = values["HookWidth"] / 2 + values["HookClearance"] + 0.5
    hook = footprint(slab(box(x - half, y0 - 0.5, x + half, derived["BackFace"] + 0.5), w1 + 0.5, w0 - 0.5, frame))
    # The daughterboard pocket, posts, and plug bay, the opening behind it, and the USB-C opening, out to the back face.
    x0, y0, x1, _ = board_room(values).buffer(0.5).bounds
    # The tucked body's plain bounding box is loose (its keeper's surface poles are untrimmed).
    board = case_box(x0, y0, -1, x1, bottom.optimalBoundingBox(False, False).YMax + 1, 80)
    for label, base, name, region in (
        ("PadTestBottom", bottom, "front tab's pad pocket and ledge", pad),
        ("PadTestTop", top, "front tab's tab and pad pockets", pad),
        ("TongueTestBottom", bottom, "Right Shift boss", boss),
        ("TongueTestTop", top, "Right Shift tongue", tongue),
        ("HookTestBottom", bottom, "hook groove", hook),
        ("HookTestTop", top, "hook tooth", hook),
        ("BoardTest", bottom, "daughterboard pocket, posts, plug bay, and USB-C opening", board),
    ):
        expected, actual = overlap(region, base), overlap(region, bodies[label].Shape)
        if expected < 1 or abs(actual - expected) > 0.01 + 1e-6 * expected:
            fail("%s doesn't hold the whole %s (%.2f of %.2f mm3)" % (label, name, actual, expected))


def bar_pocket_region(values, derived, frame):
    """The weight bar pocket, in case X, Y, and Z."""
    y0, z0, y1, z1 = layout.bar_pocket_profile(values).bounds
    center, half = derived["CaseWidth"] / 2, values["BarLength"] / 2 + layout.BAR_CLEARANCE
    return [(Placement(), BoundBox(center - half, y0, z0, center + half, y1, z1))]


def hook_groove_regions(values, derived, frame):
    """Each hook groove, from its floor (the back step) to its ceiling, out to the back face, in the plate frame."""
    y0, w0, _, w1 = layout.hook_groove(values)
    half = values["HookWidth"] / 2 + values["HookClearance"]
    return [(frame, BoundBox(x - half, y0, w0, x + half, derived["BackFace"], w1)) for x in layout.hook_xs(values)]


def hook_tooth_regions(values, derived, frame):
    """Each hook tooth, up to the back skirt's inside face, in the plate frame."""
    y0, w0, y1, w1 = layout.hook_tooth(values)
    half = values["HookWidth"] / 2
    return [(frame, BoundBox(x - half, y0, w0, x + half, y1, w1)) for x in layout.hook_xs(values)]


def board_post_regions(values, derived, frame):
    """Each daughterboard post with its screw hole, in case X, Y, and Z."""
    board = layout.daughterboard()
    center_x, center_y = layout.board_center(values)
    board_bottom = derived["BoardTopZ"] - board.thickness
    radius = board.post_diameter / 2
    return [
        (Placement(), BoundBox(center_x + x - radius, center_y + y - radius, board_bottom - board.screw_depth, center_x + x + radius, center_y + y + radius, board_bottom))
        for x, y in board.holes
    ]


def indicator_regions(values, derived, frame):
    """The light chambers and their walls, from their bottoms up through the top, in the plate frame."""
    x0, y0, x1, y1 = chamber_block().bounds
    return [(frame, BoundBox(x0, y0, layout.CHAMBER_FLOOR_GAP, x1, y1, values["TopAbovePlate"]))]


# Known CNC exceptions: (body, feature, checks, regions, reason). Each covers only its feature's own region, so a
# sharp corner or thin wall anywhere else still fails.
CNC_EXEMPTIONS = (
    ("Bottom", "weight bar pocket", ("corner", "wall"), bar_pocket_region, "printed case only: the CNC case is solid aluminum, with no bar"),
    (
        "Bottom", "hook grooves", ("corner",), hook_groove_regions,
        "cut from the back, with four inside corners in a groove only ShellClearance + HookHeight + HookClearance (2.1 mm) tall: "
        "it takes a 2 mm cutter, whose R1 corners clear the tooth's corners (up to R1.02 fits the 0.3 mm clearance)",
    ),
    (
        "Bottom", "daughterboard posts", ("wall",), board_post_regions,
        "tapped or self-tapped screw bosses: check_board holds their walls to MIN_POST_WALL instead",
    ),
    ("Top", "hook teeth", ("corner",), hook_tooth_regions, "the tooth's top face is an undercut and its ends meet the skirt sharp: hooks need a T-slot cutter or a separate tooth part"),
    (
        "Top", "lock indicators", ("corner", "wall"), indicator_regions,
        "printed case only: the icons' skin, their sharp corners, and the chamber walls are under the CNC minimums. A CNC case "
        "lights its icons another way (microperforation or a resin fill)",
    ),
)


def cut_directions(frame):
    """Where a cutter comes from: the top or the bottom (along the plate normal, or case Z for the level features),
    or the back (case Y, or plate y for the plate frame features)."""
    normal, back = frame.Rotation.multVec(Vector(0, 0, 1)), frame.Rotation.multVec(Vector(0, 1, 0))
    return [normal, -normal, Vector(0, 0, 1), Vector(0, 0, -1), Vector(0, 1, 0), back]


def exempt(regions, point):
    """The name of the exemption whose region holds the point, or None."""
    for name, boxes in regions:
        for to_region, bounds in boxes:
            if bounds.isInside(to_region.multVec(point)):
                return name
    return None


def face_grid(face, step):
    """Points on the face, with its outward normals there, about step apart: the centers of a parameter grid."""
    u0, u1, v0, v1 = face.ParameterRange
    middle_u, middle_v = (u0 + u1) / 2, (v0 + v1) / 2
    # Each direction's step count, from its middle iso line's length (16 chords).
    counts = []
    for line in ([face.valueAt(u0 + (u1 - u0) * i / 16, middle_v) for i in range(17)], [face.valueAt(middle_u, v0 + (v1 - v0) * i / 16) for i in range(17)]):
        counts.append(max(1, math.ceil(sum((end - start).Length for start, end in zip(line, line[1:])) / step)))
    for i in range(counts[0]):
        for j in range(counts[1]):
            u, v = u0 + (u1 - u0) * (i + 0.5) / counts[0], v0 + (v1 - v0) * (j + 0.5) / counts[1]
            point = face.valueAt(u, v)
            if face.isInside(point, 1e-6, True):
                yield point, face.normalAt(u, v)


class Rays:
    """Ray tests on a fine mesh of a shape: its planar faces are exact, its curved ones within 0.005 mm."""

    def __init__(self, shape):
        self.mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=0.005, AngularDeflection=0.1, Relative=False)
        points, self.facets = self.mesh.Topology
        self.points = [Vector(point) for point in points]

    def hits(self, start, direction, exits_only=False):
        """Distances from start along direction to the faces the ray crosses (with exits_only, only those it leaves through)."""
        candidates = self.mesh.foraminate(tuple(start), tuple(direction), math.pi / 2 - 0.01 if exits_only else math.pi)
        distances = []
        # The mesh finds candidates in single precision, and its sliver facets give false hits, so each one is
        # checked again here (Moller-Trumbore).
        for index in candidates:
            first, second, third = (self.points[i] for i in self.facets[index])
            edge, other = second - first, third - first
            cross = direction.cross(other)
            determinant = edge.dot(cross)
            if abs(determinant) < 1e-12:
                continue
            offset = start - first
            u = offset.dot(cross) / determinant
            turn = offset.cross(edge)
            v = direction.dot(turn) / determinant
            distance = other.dot(turn) / determinant
            if u > -1e-6 and v > -1e-6 and u + v < 1 + 1e-6 and distance > 1e-6:
                distances.append(distance)
        return distances

    def thickness(self, point, normal):
        """How far the solid goes in from a point on its surface, along the inward normal."""
        # Starting a little inside keeps clear of the mesh's chords on curved faces.
        start = point - normal * 0.02
        return min(self.hits(start, -normal, exits_only=True), default=math.inf) + 0.02


def in_face(face, point, along, normal):
    """The direction from an edge point into the face, square to the edge, or None if the face is too narrow to tell."""
    across = normal.cross(along)
    for distance in (0.05, 0.005):
        for sign in (1, -1):
            if face.isInside(point + across * (sign * distance), 1e-4, True):
                return across * sign
    return None


def sharp_corners(shape, rays, directions):
    """Midpoints of the inside corners a cutter can't leave: sharp concave line edges, except a floor's edge (a floor
    facing a cutter direction that reaches it, against a wall along that direction), and concave rounds under
    CNC_RADIUS along a cutter direction."""
    faces = {}
    for face in shape.Faces:
        for edge in face.Edges:
            faces.setdefault(edge.hashCode(), (edge, []))[1].append(face)
    corners = []
    for edge, pair in faces.values():
        if not isinstance(edge.Curve, Part.Line) or len(pair) != 2 or pair[0].isSame(pair[1]):
            continue
        middle = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
        along = Vector(edge.Curve.Direction).normalize()
        normals = [face.normalAt(*face.Surface.parameter(middle)) for face in pair]
        # Tangent faces meet smoothly.
        if normals[0].dot(normals[1]) > math.cos(math.radians(1)):
            continue
        inward = [in_face(face, middle, along, normal) for face, normal in zip(pair, normals)]
        if None in inward:
            corners.append(middle)
            continue
        # Concave: the second face rises off the first one's outside.
        if normals[0].dot(inward[1]) <= 0:
            continue

        def floor_edge(direction):
            if abs(direction.dot(along)) > 0.02:
                return False
            for floor, wall in ((0, 1), (1, 0)):
                start = middle + inward[floor] * 0.2 + direction * 0.02
                if normals[floor].dot(direction) > 0.9998 and normals[wall].dot(direction) > -0.02 and not rays.hits(start, direction):
                    return True
            return False

        if not any(floor_edge(direction) for direction in directions):
            corners.append(middle)
    for face in shape.Faces:
        surface = face.Surface
        if not isinstance(surface, Part.Cylinder) or surface.Radius > layout.CNC_RADIUS - 1e-6:
            continue
        u0, u1, v0, v1 = face.ParameterRange
        # A whole round hole is drilled.
        if u1 - u0 > 2 * math.pi - 1e-3 or not any(abs(surface.Axis.dot(direction)) > 0.9998 for direction in directions):
            continue
        u, v = (u0 + u1) / 2, (v0 + v1) / 2
        point = face.valueAt(u, v)
        axis_point = surface.Center + surface.Axis * (point - surface.Center).dot(surface.Axis)
        if face.normalAt(u, v).dot(axis_point - point) > 0:
            corners.append(point)
    return corners


def check_cnc(doc, values):
    # The one-piece cases follow the CNC rules: no wall thinner than CNC_WALL, and no inside corner sharper than
    # CNC_RADIUS where a cutter makes it. The printed halves' seam and lap faces are print-only.
    derived = layout.derive(values)
    frame = plate_placement(values, derived)
    directions = cut_directions(frame)
    for label in ("Bottom", "Top"):
        shape = doc.getObject(label).Shape
        rays = Rays(shape)
        regions = {}
        for check in ("corner", "wall"):
            regions[check] = [(name, [(placement.inverse(), bounds) for placement, bounds in region(values, derived, frame)]) for body, name, checks, region, _ in CNC_EXEMPTIONS if body == label and check in checks]
            for _, boxes in regions[check]:
                for _, bounds in boxes:
                    bounds.enlarge(0.05)
        spots = [(rays.thickness(point, normal), point) for face in shape.Faces for point, normal in face_grid(face, CNC_GRID) if not exempt(regions["wall"], point)]
        spots.sort(key=lambda spot: spot[0])
        worst = ", ".join("%.2f at (%.1f, %.1f, %.1f)" % (wall, point.x, point.y, point.z) for wall, point in spots[:3])
        print("CNC %s: %d wall samples, thinnest %s" % (label, len(spots), worst))
        thin = [spot for spot in spots if spot[0] < layout.CNC_WALL - 0.01]
        if thin:
            fail("%s has %d spots thinner than %.1f mm, thinnest %s" % (label, len(thin), layout.CNC_WALL, worst))
        for point in sharp_corners(shape, rays, directions):
            if not exempt(regions["corner"], point):
                fail("%s has a sharp inside corner at case (%.2f, %.2f, %.2f)" % (label, point.x, point.y, point.z))


def check_fit(doc, values, changed=None):
    """The clearance checks. changed is the REBUILD parameter that was changed, if any."""
    derived = layout.derive(values)
    frame = plate_placement(values, derived)
    bottom, top = doc.getObject("Bottom").Shape, doc.getObject("Top").Shape
    # The top case rests on the bottom case's rim. They touch but never overlap.
    if overlap(bottom, top) > 0.01:
        fail("Top and Bottom overlap by %.3f mm3" % overlap(bottom, top))
    check_back_skirt(bottom, top, frame, values, derived)
    if layout.CASE_FORM == "tucked":
        check_seam(bottom, top, values)
    else:
        check_junction(bottom, top, frame, values, derived)
    check_float(bottom, top, values, derived)
    check_reference(doc, "Plate", plate_solid(values, derived, 0))
    check_foam(bottom, frame, values, derived)
    if changed is None:
        check_foam_file(values)
    check_pads(bottom, frame, values, derived)
    check_weight_bar(doc, bottom, values, derived)
    check_board(doc, bottom, top, values, derived)
    check_board_back(bottom, frame, values, derived)
    check_bosses(bottom, frame, values, derived)
    check_keycaps(top, frame, values, derived)
    check_housings(top, frame)
    if changed is None or changed in REBUILD_ONLY["check_play"]:
        check_swap(top, frame, values)
    check_screws(bottom, top, frame, values, derived)
    check_top_pads(top, frame, values, derived)
    if changed is None or changed in REBUILD_ONLY["check_front_bevel"]:
        check_front_bevel(top, frame, values, derived)
    check_knob(bottom, top, frame, values, derived)
    check_indicators(top, frame, values, derived)
    check_strip(top, frame, values, derived)
    check_hooks(bottom, top, frame, values, derived)
    if changed is None or changed in REBUILD_ONLY["check_play"]:
        check_play(top, frame, values, derived)
    if changed is None or changed in REBUILD_ONLY["check_closing"]:
        check_closing(doc, values, derived)
    if changed is None or changed in REBUILD_ONLY["check_halves"]:
        check_halves(doc, values, derived, frame)
    if changed is None:
        check_tests(doc, values, derived, frame)
        check_tuck(doc, bottom, top)
    # The plain bounding box is padded around curved faces.
    bounds = doc.getObject("Case").Shape.optimalBoundingBox()
    # The top surface runs back up from the top front edge (FrontHeight at case Y 0), so behind the front bevel it's
    # that much higher.
    probe = values["FrontBevel"] + 1
    front_height = top_height(doc, probe) - probe * math.tan(math.radians(values["TypingAngle"]))
    for name, actual, expected, tolerance in (("width", bounds.XLength, derived["CaseWidth"], 0.05), ("front height", front_height, values["FrontHeight"], 0.05)):
        if abs(actual - expected) > tolerance:
            fail("Case %s is %.2f, expected %.2f" % (name, actual, expected))


def check_rebuild(doc, params):
    for name, value in REBUILD.items():
        # Only what the checks under this change need is rebuilt: the halves just when the seams or the lap move.
        parts = layout.PRINTED_BODIES if name in REBUILD_ONLY["check_halves"] else ()
        rebuilt = [body for body in (doc.getObject(label) for label in BODIES + parts) if body is not None]
        original = layout.param_values(params)[name]
        setattr(params, name, value)
        # The tucked form's tool shapes are plain shapes, so they don't follow Params on their own.
        tucking.update_shapes(doc, layout.param_values(params))
        doc.recompute(rebuilt)
        prefix = "%s = %g: " % (name, value)
        broken = broken_features(doc)
        if broken:
            fail(prefix + "broken features: %s" % broken)
        check_bodies(doc, prefix, parts)
        # The clearance checks under each change, with the failures listed under this line.
        print("rebuild check: " + prefix)
        check_fit(doc, layout.param_values(params), name)
        setattr(params, name, original)
        tucking.update_shapes(doc, layout.param_values(params))
        doc.recompute(rebuilt)


def main():
    doc = FreeCAD.openDocument(os.path.join(HERE, "proto75-case.FCStd"))
    doc.recompute()
    params = doc.getObject("Params")
    values = layout.param_values(params)
    check_derived(params, values)
    check_features(doc)
    check_fit(doc, values)
    # Only the unchanged model is CNC checked. The REBUILD values probe the rebuild and the clearances, and some
    # go under CNC_WALL on purpose (TongueThickness 1.4, and PadThickness 3.2 leaves 1.1 mm over the top pad
    # pockets). test_layout checks the walls the parameters set.
    check_cnc(doc, values)
    check_rebuild(doc, params)
    print("%d failures" % len(failures))
    sys.stdout.flush()
    os._exit(1 if failures else 0)


# A crash must not look like a pass.
try:
    main()
except Exception:
    print("FAIL")
    traceback.print_exc()
    sys.stdout.flush()
    os._exit(1)
