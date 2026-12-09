"""Builds proto75-case.FCStd as a PartDesign feature tree.

Run from the repo root with the FreeCAD GUI (it leaves the model open when done):

    "C:/Program Files/FreeCAD 26.3/bin/freecad.exe" boards/proto75/case/case.py

Close the model in FreeCAD first. Rerunning overwrites any changes made in FreeCAD.
"""

import math
import os
import sys
import traceback

import FreeCAD
import FreeCADGui
import Part
import Sketcher
from FreeCAD import Placement, Rotation, Vector
from shapely import LineString, Point, box, unary_union
from shapely.geometry.polygon import orient

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import knob  # noqa: E402
import layout  # noqa: E402
import tucking  # noqa: E402
from sketching import HUGE, SketchBuilder, add_counterbored_holes, add_pad, add_pocket, add_sketch, circle_sketch, origin_feature, shape_sketch  # noqa: E402

OUTPUT = os.path.join(HERE, "proto75-case.FCStd")
# XY sketch offsets that put the sketch origin at the daughterboard's center (layout.board_center).
BOARD = layout.daughterboard()
BOARD_CENTER = {
    "x": "Params.CaseWidth / 2 - %g mm" % BOARD.usb_offset,
    "y": "Params.UsbPortY - %g mm" % BOARD.port_to_center(),
}


def check_planes(body):
    """The sketch offsets below assume these plane axes: YZ maps (x, y) to (Y, Z), XZ maps them to (X, Z)."""
    expected = {"YZ_Plane": (Vector(0, 1, 0), Vector(0, 0, 1)), "XZ_Plane": (Vector(1, 0, 0), Vector(0, 0, 1))}
    for role, (x_axis, y_axis) in expected.items():
        rotation = origin_feature(body, role).Placement.Rotation
        if (rotation.multVec(Vector(1, 0, 0)) - x_axis).Length > 1e-6 or (rotation.multVec(Vector(0, 1, 0)) - y_axis).Length > 1e-6:
            raise RuntimeError("%s axes aren't what case.py expects" % role)


def add_frame(body):
    """The plate frame: on the plate top face at the outline's front-left corner, tilted with the plate."""
    frame = body.newObject("PartDesign::CoordinateSystem", "PlateFrame")
    frame.AttachmentSupport = [(origin_feature(body, "XY_Plane"), "")]
    frame.MapMode = "ObjectXY"
    frame.AttachmentOffset = Placement(Vector(), Rotation(Vector(1, 0, 0), layout.DEFAULTS["TypingAngle"]))
    for path, expression in (("Base.x", "Params.PlateX0"), ("Base.y", "Params.PlateY0"), ("Base.z", "Params.PlateZ0"), ("Rotation.Angle", "Params.TypingAngle")):
        frame.setExpression("AttachmentOffset." + path, expression)
    frame.Visibility = False
    return frame


def drape_sketch(body, label, frame, values, names, surround=False):
    """On the parting plane: the outer outline inset all around by the sum of the named params. With
    surround, the sketch is everything outside it."""
    derived = layout.derive(values)
    amount = sum(values[name] for name in names)
    inset = "(%s)" % " + ".join("Params." + name for name in names)
    sketch = add_sketch(body, label, frame, x="Params.CaseWidth / 2 - Params.PlateX0", y="(Params.FrontFace + Params.BackFace) / 2", z="-Params.LedgeDepth")
    builder = SketchBuilder()
    if surround:
        builder.shape(HUGE)
    builder.rounded_rectangle(
        (0, 0), derived["CaseWidth"] - 2 * amount, derived["BackFace"] - derived["FrontFace"] - 2 * amount, values["CornerRadius"] - amount,
        "Params.CaseWidth - 2 * %s" % inset, "Params.BackFace - Params.FrontFace - 2 * %s" % inset, "Params.CornerRadius - %s" % inset,
    )
    builder.build(sketch)
    return sketch


def drape_front_sketch(body, label, frame, values, names):
    """On the parting plane: everything outside the outer outline inset by the sum of the named params, in
    front of the bottom case's back block (ShellClearance behind BACK_BAND_Y), with JUNCTION_RADIUS corners
    where it meets the inset sides."""
    derived = layout.derive(values)
    amount = sum(values[name] for name in names)
    inset = "(%s)" % " + ".join("Params." + name for name in names)
    # Centered on the case. Plate frame y moved back by ShellClearance, so the block's front is fixed in the sketch.
    sketch = add_sketch(body, label, frame, x="Params.CaseWidth / 2 - Params.PlateX0", y="Params.ShellClearance", z="-Params.LedgeDepth")
    builder = SketchBuilder()
    builder.band_front(
        layout.BACK_BAND_Y, derived["CaseWidth"] / 2 - amount, derived["FrontFace"] + amount - values["ShellClearance"], values["CornerRadius"] - amount,
        layout.JUNCTION_RADIUS, "Params.CaseWidth / 2 - %s" % inset, "Params.ShellClearance - Params.FrontFace - %s" % inset, "Params.CornerRadius - %s" % inset,
    )
    builder.build(sketch)
    return sketch


def open_back_drape_sketch(body, label, frame, values):
    """On the parting plane: everything outside the outer outline inset by ShellThickness + ShellClearance, except
    behind the back face between the back corners."""
    derived = layout.derive(values)
    amount = values["ShellThickness"] + values["ShellClearance"]
    inset = "(Params.ShellThickness + Params.ShellClearance)"
    sketch = add_sketch(body, label, frame, x="Params.CaseWidth / 2 - Params.PlateX0", y="(Params.FrontFace + Params.BackFace) / 2", z="-Params.LedgeDepth")
    builder = SketchBuilder()
    builder.open_back_surround(
        derived["CaseWidth"] / 2 - amount, (derived["BackFace"] - derived["FrontFace"]) / 2 - amount, values["CornerRadius"] - amount,
        "Params.CaseWidth / 2 - %s" % inset, "(Params.BackFace - Params.FrontFace) / 2 - %s" % inset, "Params.CornerRadius - %s" % inset,
    )
    builder.build(sketch)
    return sketch


def shell_end_sketch(body, label, frame, values):
    """At the hook line: the side shells' inside corners where they end at BACK_BAND_Y, rounded by
    JUNCTION_RADIUS less ShellClearance to follow the bottom case's junction round."""
    derived = layout.derive(values)
    sketch = add_sketch(body, label, frame, x="Params.CaseWidth / 2 - Params.PlateX0", z="Params.HookW")
    builder = SketchBuilder()
    builder.shell_end_rounds(
        derived["CaseWidth"] / 2 - values["ShellThickness"], layout.BACK_BAND_Y, layout.JUNCTION_RADIUS - values["ShellClearance"],
        "Params.CaseWidth / 2 - Params.ShellThickness", "%g mm - Params.ShellClearance" % layout.JUNCTION_RADIUS,
    )
    builder.build(sketch)
    return sketch


def plate_normal(values):
    angle = math.radians(values["TypingAngle"])
    return Vector(0, -math.sin(angle), math.cos(angle))


def edge_names(feature, edges):
    """Topological names of the feature's edges that match the given edges."""
    names = []
    for i, edge in enumerate(feature.Shape.Edges, 1):
        if any(edge.isSame(other) for other in edges):
            names.append("Edge%d" % i)
    return names


def top_face(feature, values):
    """The feature's flat face that faces up along the plate normal and sits highest."""
    normal = plate_normal(values)
    faces = [face for face in feature.Shape.Faces if face.Surface.isPlanar() and face.normalAt(0, 0).isEqual(normal, 1e-6)]
    return max(faces, key=lambda face: face.CenterOfMass.dot(normal))


def add_chamfer(body, label, base, edges, size):
    """A chamfer on the given edges of base, found by geometry now and kept by name."""
    chamfer = body.newObject("PartDesign::Chamfer", label)
    chamfer.Base = (base, edge_names(base, edges))
    chamfer.setExpression("Size", size)
    return chamfer


def usb_rim(feature, values):
    """The USB-C opening's edges on the outside of the back wall."""
    derived = layout.derive(values)
    width, height, radius = values["UsbOpeningWidth"], values["UsbOpeningHeight"], layout.CNC_RADIUS
    outline = box(-width / 2 + radius, -height / 2 + radius, width / 2 - radius, height / 2 - radius).buffer(radius, 64)
    edges = []
    for edge in feature.Shape.Edges:
        middle = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
        if middle.y < derived["UsbPortY"] + values["UsbWall"] / 2 or outline.exterior.distance(Point(middle.x - derived["CaseWidth"] / 2, middle.z - derived["UsbCenterZ"])) > 0.02:
            continue
        if isinstance(edge.Curve, Part.Line) and abs(edge.Curve.Direction.y) > 0.99:
            continue
        edges.append(edge)
    # Four sides and four corners.
    if len(edges) != 8:
        raise RuntimeError("Expected 8 USB-C rim edges, found %d" % len(edges))
    return edges


def grown_sketch(body, label, frame, rectangles, amount, z):
    """Rounded rectangles, given as (bounds, corner radius), grown by the Params value amount, on the plate frame at plate height z."""
    sketch = add_sketch(body, label, frame, z=z)
    builder = SketchBuilder()
    for bounds, corner in rectangles:
        builder.grown_rectangle(bounds, corner, layout.DEFAULTS[amount], "Params." + amount)
    builder.build(sketch)
    return sketch


def pad_pocket_sketch(body, label, frame, z, inward=0):
    """Every pad grown by PadClearance, on the plate frame at plate height z, and stretched inward (toward the plate's
    middle) by that much more."""
    stretches = {"front": (0, 0, 0, inward), "back": (0, -inward, 0, 0), "left": (0, 0, inward, 0), "right": (-inward, 0, 0, 0)}
    rectangles = []
    for (side, _), pad in zip(layout.tabs(), layout.pads()):
        bounds = [bound + stretch for bound, stretch in zip(pad.bounds, stretches[side])]
        rectangles.append((bounds, layout.PAD_CORNER))
    return grown_sketch(body, label, frame, rectangles, "PadClearance", z)


def arc(center, start, end, middle=None):
    """An arc from start to end around center: the short way, or through middle."""
    if middle is None:
        middle = center + ((start + end) * 0.5 - center).normalize() * (start - center).Length
    return Part.ArcOfCircle(start, middle, end)


def filleted_rings(shape, radius):
    """Lines and arcs around every ring of a shapely shape, with its convex corners rounded by radius."""
    geometry = []
    for polygon in getattr(shape, "geoms", [shape]):
        # Counterclockwise outside, clockwise holes: the shape is always on the left.
        polygon = orient(polygon.simplify(1e-6), 1.0)
        for ring in [polygon.exterior, *polygon.interiors]:
            points = [Vector(x, y, 0) for x, y in ring.coords[:-1]]
            corners = []
            for i, point in enumerate(points):
                incoming = (point - points[i - 1]).normalize()
                outgoing = (points[(i + 1) % len(points)] - point).normalize()
                if incoming.cross(outgoing).z < 1e-9:
                    corners.append((point, point, None))
                    continue
                # A left turn is a convex corner: a fillet tangent to both edges.
                reach = radius * math.tan(incoming.getAngle(outgoing) / 2)
                start, end = point - incoming * reach, point + outgoing * reach
                corners.append((start, end, arc(start + Vector(-incoming.y, incoming.x, 0) * radius, start, end)))
            for i, (_, end, curve) in enumerate(corners):
                if curve:
                    geometry.append(curve)
                following = corners[(i + 1) % len(corners)][0]
                if (following - end).Length > 1e-9:
                    if (following - end).dot(points[(i + 1) % len(points)] - points[i]) < 0:
                        raise RuntimeError("An edge near (%.2f, %.2f) is too short for %g mm fillets" % (end.x, end.y, radius))
                    geometry.append(Part.LineSegment(end, following))
    return geometry


def tongue_outline(screw, openings):
    """layout.tongue's outline as lines and arcs. Where the strip leaves the key opening, CNC_RADIUS fillets round
    its inside corners, and under the frame it widens by them, so they join solid top case."""
    (anchor_x, anchor_y), radius = layout.tongue_strip(screw)
    center = Vector(screw.x, screw.y, 0)
    along = Vector(anchor_x, anchor_y, 0) - center
    reach = along.Length
    along.normalize()
    left = Vector(-along.y, along.x, 0)
    wall = LineString([(screw.x, screw.y), (anchor_x, anchor_y)]).intersection(openings.boundary)
    fillet = layout.CNC_RADIUS
    edge = Point(screw.x, screw.y).distance(wall)
    if wall.geom_type != "Point" or edge < fillet:
        raise RuntimeError("%s tongue doesn't leave its key opening once, clear of its head" % screw.name)

    def at(s, t):
        return center + along * s + left * t

    wide = radius + fillet
    return [
        Part.LineSegment(at(reach, wide), at(edge, wide)),
        arc(at(edge - fillet, wide), at(edge, wide), at(edge - fillet, radius)),
        Part.LineSegment(at(edge - fillet, radius), at(0, radius)),
        arc(center, at(0, radius), at(0, -radius), at(-radius, 0)),
        Part.LineSegment(at(0, -radius), at(edge - fillet, -radius)),
        arc(at(edge - fillet, -wide), at(edge - fillet, -radius), at(edge, -wide)),
        Part.LineSegment(at(edge, -wide), at(reach, -wide)),
        Part.LineSegment(at(reach, -wide), at(reach, wide)),
    ]


def add_box(body, label, sizes, corner):
    """An additive box with expressions for its sizes along X, Y, and Z and for its low corner (case X, Y, Z)."""
    feature = body.newObject("PartDesign::AdditiveBox", label)
    for name, expression in zip(("Length", "Width", "Height"), sizes):
        feature.setExpression(name, expression)
    for axis, expression in zip("xyz", corner):
        feature.setExpression("Placement.Base." + axis, expression)
    return feature


def add_params(doc):
    params = doc.addObject("App::VarSet", "Params")
    for name, (_, kind, group, description) in layout.PARAMETERS.items():
        params.addProperty("App::Property" + kind, name, group, description)
        setattr(params, name, layout.DEFAULTS[name])
    for name, (expression, description) in layout.DERIVED.items():
        params.addProperty("App::PropertyDistance", name, "Derived", description)
        params.setExpression(name, expression)
    return dict(layout.DEFAULTS)


def build_case(doc, values):
    """Outer shell: a rounded rectangle on the top surface, padded down perpendicular to the plate,
    chamfered all around the top, then cut off at the desk. The front and back faces lean with the plate."""
    case = doc.addObject("PartDesign::Body", "Case")
    check_planes(case)
    frame = add_frame(case)
    sketch = add_sketch(case, "OuterSketch", frame, x="Params.CaseWidth / 2 - Params.PlateX0", y="(Params.FrontFace + Params.BackFace) / 2", z="Params.TopAbovePlate")
    derived = layout.derive(values)
    builder = SketchBuilder()
    builder.rounded_rectangle(
        (0, 0), derived["CaseWidth"], derived["BackFace"] - derived["FrontFace"], values["CornerRadius"],
        "Params.CaseWidth", "Params.BackFace - Params.FrontFace", "Params.CornerRadius",
    )
    builder.build(sketch)
    pad = add_pad(case, "OuterPad", sketch, "Params.FrontHeight + (Params.BackFace - Params.FrontFace) * tan(Params.TypingAngle) + 10 mm", reversed=True)
    doc.recompute()
    add_chamfer(case, "TopChamfer", pad, top_face(pad, values).Edges, "Params.EdgeChamfer")
    sketch = shape_sketch(case, "DeskCutSketch", origin_feature(case, "XY_Plane"), [HUGE])
    add_pocket(case, "DeskCut", sketch)
    return case


def add_tuck(doc, case, values):
    """The case cut to the tucked form, or the case itself for the straight form."""
    if layout.CASE_FORM == "straight":
        return case
    keeper = tucking.add_shape(doc, "TuckKeeper", values)
    tucked = doc.addObject("Part::Common", "TuckedCase")
    tucked.Base, tucked.Tool = case, keeper
    tucked.Refine = True
    return tucked


def add_tuck_seam(doc, tucked, values):
    """The tucked case's seam tools, all but the back (where the back skirt ends at the hook line): the band under the
    shell's end (the top case loses it), and the tucked case under the band moved ShellClearance down the plate normal
    (the bottom case gains it, as the ledge under the shell)."""
    back = tucking.add_shape(doc, "TuckSeamBack", values)
    tools = []
    for label in ("TuckSeamBand", "TuckSeamLedge"):
        loft = tucking.add_shape(doc, label + "Loft", values)
        cut = doc.addObject("Part::Cut", label)
        cut.Base, cut.Tool = loft, back
        tools.append((loft, cut))
    (_, band), (ledge_loft, ledge) = tools
    ledge_loft.setExpression("Placement.Base.y", "Params.ShellClearance * sin(Params.TypingAngle)")
    ledge_loft.setExpression("Placement.Base.z", "-Params.ShellClearance * cos(Params.TypingAngle)")
    fill = doc.addObject("Part::Common", "TuckSeamFillShape")
    fill.Base, fill.Tool = tucked, ledge
    for feature in (fill, band, ledge):
        feature.Visibility = False
    return band, fill


def add_boolean(body, label, kind, tool):
    boolean = body.newObject("PartDesign::Boolean", label)
    boolean.Type = kind
    boolean.Group = [tool]
    boolean.Refine = True
    tool.Visibility = False
    return boolean


def build_bottom(doc, case, values, fill=None):
    body = doc.addObject("PartDesign::Body", "Bottom")
    body.BaseFeature = case
    frame = add_frame(body)
    # Everything above the parting plane belongs to the top case.
    sketch = shape_sketch(body, "AbovePartingSketch", frame, [HUGE], z="-Params.LedgeDepth")
    add_pocket(body, "AboveParting", sketch, reversed=True)
    if fill is None:
        # The front and sides tuck in behind the top case's shell all the way to the desk.
        sketch = drape_front_sketch(body, "DrapeCutSketch", frame, values, ("ShellThickness", "ShellClearance"))
    else:
        # Tucked, the front, sides, and back corners tuck in behind the shell all the way down, and the seam fill
        # below puts back the band under the shell's end.
        sketch = open_back_drape_sketch(body, "DrapeCutSketch", frame, values)
    add_pocket(body, "DrapeCut", sketch)
    # In the back band the shell stops at the hook line, and below it the bottom case keeps its full outline.
    # The front and sides are already cut, so this cuts the whole band from the parting plane down to
    # ShellClearance below the hook line.
    sketch = drape_sketch(body, "BackDrapeCutSketch", frame, values, ("ShellThickness", "ShellClearance"), surround=True)
    add_pocket(body, "BackDrapeCut", sketch, "Params.ShellClearance - Params.HookW - Params.LedgeDepth")
    if fill is not None:
        add_boolean(body, "TuckSeamFill", "Fuse", fill)
    add_cavity(body, frame)
    add_bar_pocket(body, values)
    add_board_pocket(doc, body, frame, values)
    add_bosses(body, frame)
    add_hooks(body, frame, values, tooth=False)
    return body


def add_cavity(body, frame):
    """Room for the plate, PCB, and foam, down to the floor. The tabs' ledges stay, with a pad pocket on each."""
    sketch = grown_sketch(body, "CavitySketch", frame, [(layout.cavity_bounds(), layout.PLATE_CORNER)], "PlateClearance", "-Params.LedgeDepth")
    add_pocket(body, "CavityPocket", sketch, "Params.FloorDepth - Params.LedgeDepth")
    # Each pocket runs on in over the cavity, so its inner corners fall in the cavity and its sides meet the
    # cavity wall square (a corner crossing the wall would leave a knife edge).
    sketch = pad_pocket_sketch(body, "BottomPadPocketsSketch", frame, "-Params.LedgeDepth", inward=layout.CNC_RADIUS)
    add_pocket(body, "BottomPadPockets", sketch, "Params.PadPocketDepth")
    # The cable's slack lies in a shallow recess in the floor under the case foam's slack bay.
    x0, y0, x1, y1 = layout.slack_bay().bounds
    sketch = add_sketch(body, "SlackBaySketch", frame, z="-Params.FloorDepth")
    builder = SketchBuilder()
    builder.rounded_rectangle(((x0 + x1) / 2, (y0 + y1) / 2), x1 - x0, y1 - y0, layout.CNC_RADIUS)
    builder.build(sketch)
    add_pocket(body, "SlackBay", sketch, "%g mm" % layout.SLACK_BAY_DEPTH)


def add_bar_pocket(body, values):
    """The weight bar's pocket under the floor, cut along X. YZ sketches map (x, y) to case (Y, Z) and face +X.
    Like layout.bar_pocket_profile, it runs back from BarFrontY and up from FloorMin to 1 mm over the floor
    at its back edge, so it opens up through the floor."""
    clearance = 2 * layout.BAR_CLEARANCE
    width = values["BarWidth"] + clearance
    floor_rise = width * math.tan(math.radians(values["TypingAngle"]))
    sketch = add_sketch(body, "BarPocketSketch", origin_feature(body, "YZ_Plane"), x="Params.BarFrontY", z="Params.CaseWidth / 2")
    builder = SketchBuilder()
    builder.rectangle(
        values["FloorMin"], width, values["BarThickness"] + layout.BAR_CLEARANCE + floor_rise + 1,
        "Params.FloorMin", "Params.BarWidth + %g mm" % clearance,
        "Params.BarThickness + %g mm + (Params.BarWidth + %g mm) * tan(Params.TypingAngle) + 1 mm" % (layout.BAR_CLEARANCE, clearance),
    )
    builder.build(sketch)
    add_pocket(body, "BarPocket", sketch, "Params.BarLength + %g mm" % (2 * layout.BAR_CLEARANCE), symmetric=True)
    # The finger notches on the pocket's long edges, cut up from BAR_NOTCH_DEPTH under the bar's top through the floor.
    bottom = "Params.FloorMin + Params.BarThickness - %g mm" % layout.BAR_NOTCH_DEPTH
    sketch = add_sketch(body, "BarNotchesSketch", origin_feature(body, "XY_Plane"), z=bottom)
    builder = SketchBuilder()
    x = "Params.PlateX0 + %g mm" % layout.BAR_NOTCH_X
    for notch, edge in zip(layout.bar_notches(values), ("Params.BarFrontY", "Params.BarFrontY + Params.BarWidth + %g mm" % clearance)):
        x0, y0, x1, y1 = notch.bounds
        builder.rounded_rectangle(((x0 + x1) / 2, (y0 + y1) / 2), x1 - x0, y1 - y0, layout.BAR_NOTCH_RADIUS, center_exprs=(x, edge))
    builder.build(sketch)
    rise = "(Params.BarWidth + %g mm) * tan(Params.TypingAngle)" % (clearance + layout.BAR_NOTCH_REACH)
    add_pocket(body, "BarNotches", sketch, "%g mm + %s + 1 mm" % (layout.BAR_NOTCH_DEPTH + layout.BAR_CLEARANCE, rise), reversed=True)


def rounded_face(center, width, depth, radius):
    """An exact rounded rectangle face, for XY sketches. Its sides drop out where the radius takes the whole width
    or depth, so full-round ends work too."""
    x, y = width / 2 - radius, depth / 2 - radius
    corners = [(x, -y, -90), (x, y, 0), (-x, y, 90), (-x, -y, 180)]

    def at(corner, angle):
        corner_x, corner_y, start = corner
        angle = math.radians(start + angle)
        return Vector(center[0] + corner_x + radius * math.cos(angle), center[1] + corner_y + radius * math.sin(angle), 0)

    edges = []
    for i, corner in enumerate(corners):
        edges.append(Part.Arc(at(corner, 0), at(corner, 45), at(corner, 90)).toShape())
        following = at(corners[(i + 1) % 4], 0)
        if (following - at(corner, 90)).Length > 1e-9:
            edges.append(Part.makeLine(at(corner, 90), following))
    return Part.Face(Part.Wire(edges))


def disk(center, diameter):
    return Part.Face(Part.Wire(Part.makeCircle(diameter / 2, Vector(*center, 0))))


def edge_sketch(body, label, support, shape, **offsets):
    """A sketch of a Part shape's edges (lines and arcs), each fixed in place."""
    sketch = add_sketch(body, label, support, **offsets)
    geometry = []
    for edge in shape.Edges:
        start, end = edge.Vertexes[0].Point, edge.Vertexes[-1].Point
        if isinstance(edge.Curve, Part.Line):
            geometry.append(Part.LineSegment(start, end))
        else:
            geometry.append(Part.ArcOfCircle(start, edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2), end))
    builder = SketchBuilder()
    builder.fixed(geometry)
    builder.build(sketch)
    return sketch


def plug_bay():
    """The cable plug's bay in front of the board, around the board's center, or None. It reaches CNC_RADIUS into
    the pocket, so its back corners fall inside it."""
    if BOARD.plug_bay == (0, 0):
        return None
    width, length = BOARD.plug_bay
    front, radius = -BOARD.depth / 2 - layout.BOARD_CLEARANCE, layout.CNC_RADIUS
    return rounded_face((BOARD.connector[0], front + (radius - length) / 2), width, length + radius, radius)


def add_board_pocket(doc, body, frame, values):
    """The daughterboard pocket, open from above, down to the board's underside. Below that, a floor pocket
    BoardPostHeight deep leaves a post under each hole, so the board rests only on the posts. The plug bay runs
    forward from the pocket, and the USB-C opening runs from the pocket out through the back wall."""
    xy = origin_feature(body, "XY_Plane")
    board_bottom = "Params.BoardFloorZ + Params.BoardPostHeight"
    clearance, radius = layout.BOARD_CLEARANCE, layout.CNC_RADIUS
    length, depth, corner = BOARD.width + 2 * clearance, BOARD.depth + 2 * clearance, BOARD.corner + clearance
    sketch = edge_sketch(body, "BoardPocketSketch", xy, rounded_face((0, 0), length, depth, corner), z=board_bottom, **BOARD_CENTER)
    add_pocket(body, "BoardPocket", sketch, reversed=True)
    # The pocket less the posts and a ledge along its back wall (layout's back_ledge), with the inside corners
    # rounded for a cutter: the pocket shrunk by CNC_RADIUS, less the posts and ledge grown by it, then grown back.
    # The ledge keeps the floor pocket CNC_WALL away from the full USB-C opening, which dips below the board.
    shrunk = rounded_face((0, 0), length - 2 * radius, depth - 2 * radius, corner - radius)
    ledge = Part.makePlane(length, BOARD.back_ledge() + 2 * radius, Vector(-length / 2, depth / 2 - BOARD.back_ledge() - radius, 0))
    floor = shrunk.cut(Part.makeCompound([disk(hole, BOARD.post_diameter + 2 * radius) for hole in BOARD.holes] + [ledge]))
    floor = Part.makeCompound([face.makeOffset2D(radius) for face in floor.Faces])
    sketch = edge_sketch(body, "BoardFloorPocketSketch", xy, floor, z=board_bottom, **BOARD_CENTER)
    add_pocket(body, "BoardFloorPocket", sketch, "Params.BoardPostHeight")
    sketch = circle_sketch(body, "BoardScrewHolesSketch", xy, BOARD.holes, BOARD.screw_hole, z=board_bottom, **BOARD_CENTER)
    add_pocket(body, "BoardScrewHoles", sketch, "%g mm" % BOARD.screw_depth)
    bay = plug_bay()
    if bay is not None:
        sketch = edge_sketch(body, "BoardPlugBaySketch", xy, bay, z=board_bottom, **BOARD_CENTER)
        add_pocket(body, "BoardPlugBay", sketch, reversed=True)
    # Above the back step (under the back skirt), the pocket opens back out through the wall, so no sliver
    # is left behind it. The outline, swept back, is cut along the plate normal from the step's plane. The
    # vertical pocket leans back against it going up, so it always stays inside.
    sketch = add_sketch(
        body, "BoardBackOpeningSketch", frame,
        x="Params.CaseWidth / 2 - %g mm - Params.PlateX0" % BOARD.usb_offset, y="Params.BoardStepY", z="Params.HookW - Params.ShellClearance",
    )
    builder = SketchBuilder()
    builder.rounded_rectangle((0, (60 - depth / 2) / 2), length, 60 + depth / 2, corner)
    builder.build(sketch)
    add_pocket(body, "BoardBackOpening", sketch, reversed=True)
    # Level, out through the back wall from the pocket's back wall: the full opening's width and top, down to the
    # board's underside but not below it (so it stays clear of the inserts). XZ sketches face -Y, so their offset
    # along the normal is minus the case Y.
    xz = origin_feature(body, "XZ_Plane")
    start = BOARD.usb_overhang + BOARD.port_setback - layout.BOARD_CLEARANCE
    # The board's underside, below the port center.
    below = BOARD.usb_center_above_board + BOARD.thickness
    height, height_expr = values["UsbOpeningHeight"] / 2 + below, "Params.UsbOpeningHeight / 2 + %g mm" % below
    sketch = add_sketch(body, "UsbReceptacleOpeningSketch", xz, x="Params.CaseWidth / 2", y="Params.UsbCenterZ", z="%g mm - Params.UsbPortY" % start)
    builder = SketchBuilder()
    builder.rounded_rectangle(
        (0, (values["UsbOpeningHeight"] / 2 - below) / 2), values["UsbOpeningWidth"], height, layout.CNC_RADIUS, "Params.UsbOpeningWidth", height_expr,
        center_exprs=(None, "(Params.UsbOpeningHeight / 2 - %g mm) / 2" % below),
    )
    builder.build(sketch)
    add_pocket(body, "UsbReceptacleOpening", sketch)
    # The full opening, around the plug's overmold, from USB_OPENING_START behind the port face out through the wall.
    sketch = add_sketch(body, "UsbOpeningSketch", xz, x="Params.CaseWidth / 2", y="Params.UsbCenterZ", z="-%g mm - Params.UsbPortY" % layout.USB_OPENING_START)
    builder = SketchBuilder()
    builder.rounded_rectangle((0, 0), values["UsbOpeningWidth"], values["UsbOpeningHeight"], layout.CNC_RADIUS, "Params.UsbOpeningWidth", "Params.UsbOpeningHeight")
    builder.build(sketch)
    opening = add_pocket(body, "UsbOpening", sketch)
    doc.recompute()
    add_chamfer(body, "UsbOpeningChamfer", opening, usb_rim(opening, values), "%g mm" % layout.SOFT_CHAMFER)


def add_bosses(body, frame):
    """A boss under each screw from the floor up past BossTopW by SPACER_SEAT_DEPTH, perpendicular to the plate, with a
    counterbore down to BossTopW that locates the spacer, and its insert hole."""
    centers = [(screw.x, screw.y) for screw in layout.screws()]
    sketch = circle_sketch(body, "BossesSketch", frame, centers, "BossDiameter", z="-Params.FloorDepth")
    add_pad(body, "Bosses", sketch, "Params.BossTopW + Params.FloorDepth + %g mm" % layout.SPACER_SEAT_DEPTH)
    sketch = circle_sketch(body, "SpacerSeatsSketch", frame, centers, layout.SPACER_SEAT_DIAMETER, z="Params.BossTopW + %g mm" % layout.SPACER_SEAT_DEPTH)
    add_pocket(body, "SpacerSeats", sketch, "%g mm" % layout.SPACER_SEAT_DEPTH)
    sketch = circle_sketch(body, "InsertsSketch", frame, centers, "InsertHole", z="Params.BossTopW")
    add_pocket(body, "Inserts", sketch, "Params.InsertDepth")


def build_top(doc, case, values, seam=None):
    body = doc.addObject("PartDesign::Body", "Top")
    body.BaseFeature = case
    frame = add_frame(body)
    # Below the parting plane, only the shell all around stays.
    sketch = drape_sketch(body, "BelowPartingSketch", frame, values, ("ShellThickness",))
    add_pocket(body, "BelowParting", sketch)
    # The back skirt ends at the hook line.
    min_x, _, max_x, max_y = HUGE.bounds
    if seam is None:
        sketch = shape_sketch(body, "BackSkirtCutSketch", frame, [box(min_x, layout.BACK_BAND_Y, max_x, max_y)], z="Params.HookW")
    else:
        # Tucked, the shell ends flat over the band edge on the front, sides, and back corners.
        add_boolean(body, "TuckSeamCut", "Cut", seam)
        # The back corners end at the seam, which meets the hook line where they meet the back, so the cut stops
        # CornerRadius in from each side.
        derived, radius = layout.derive(values), values["CornerRadius"]
        depth = max_y - layout.BACK_BAND_Y
        center = (derived["CaseWidth"] / 2 - derived["PlateX0"], layout.BACK_BAND_Y + depth / 2)
        center_exprs = ("Params.CaseWidth / 2 - Params.PlateX0", "%g mm" % center[1])
        sketch = add_sketch(body, "BackSkirtCutSketch", frame, z="Params.HookW")
        builder = SketchBuilder()
        builder.box(center, derived["CaseWidth"] - 2 * radius, depth, center_exprs, "Params.CaseWidth - 2 * Params.CornerRadius", "%g mm" % depth)
        builder.build(sketch)
    add_pocket(body, "BackSkirtCut", sketch)
    if seam is None:
        # Below the hook line, each side shell's end follows the bottom case's junction round.
        sketch = shell_end_sketch(body, "ShellEndRoundSketch", frame, values)
        add_pocket(body, "ShellEndRound", sketch)
    add_front_bevel(body, frame, values)
    add_plate_pocket(body, frame)
    add_key_openings(doc, body, frame, values)
    add_indicators(body, frame)
    add_tongues(body, frame, values)
    add_hooks(body, frame, values, tooth=True)
    return body


def add_front_bevel(body, frame, values):
    """A flat bevel along the whole top front edge, FrontBevelAngle from the desk, FrontBevel back along the top and
    FrontBevelDrop down the front face. It takes the front edge's chamfer with it and wraps around the plan corners.
    The sketch stands in the plate frame's y-w plane with its origin on the top front edge, and the pocket runs
    across the whole case."""
    derived = layout.derive(values)
    run, drop = values["FrontBevel"], derived["FrontBevelDrop"]
    sketch = add_sketch(body, "FrontBevelSketch", frame, x="Params.CaseWidth / 2 - Params.PlateX0", y="Params.FrontFace", z="Params.TopAbovePlate")
    # Sketch x, y, and normal are plate y, w, and x.
    sketch.AttachmentOffset = Placement(sketch.AttachmentOffset.Base, Rotation(Vector(1, 1, 1), 120))
    # A triangle over the edge: the bevel line, run on past the front face and the top, closed in the air beyond.
    reach = 10.0
    corner, back, low = Vector(-reach, reach, 0), Vector(run + reach * run / drop, reach, 0), Vector(-reach, -drop - reach * drop / run, 0)
    builder = SketchBuilder()
    over, bevel, front = builder.add([Part.LineSegment(corner, back), Part.LineSegment(low, back), Part.LineSegment(low, corner)])
    on_front, on_top = builder.add([Part.Point(Vector(0, -drop, 0)), Part.Point(Vector(run, 0, 0))])
    builder.join(over, bevel, "Coincident")
    builder.join(bevel, front, "Coincident")
    builder.join(front, over, "Coincident")
    builder.constrain(Sketcher.Constraint("Horizontal", over))
    builder.constrain(Sketcher.Constraint("Vertical", front))
    builder.constrain(Sketcher.Constraint("DistanceX", over, 1, -1, 1, reach))
    builder.constrain(Sketcher.Constraint("DistanceY", -1, 1, over, 1, reach))
    # The bevel line passes through the front face FrontBevelDrop down and the top FrontBevel back.
    builder.constrain(Sketcher.Constraint("PointOnObject", on_front, 1, -2))
    builder.constrain(Sketcher.Constraint("DistanceY", on_front, 1, -1, 1, drop), "Params.FrontBevelDrop")
    builder.constrain(Sketcher.Constraint("PointOnObject", on_front, 1, bevel))
    builder.constrain(Sketcher.Constraint("PointOnObject", on_top, 1, -1))
    builder.constrain(Sketcher.Constraint("DistanceX", -1, 1, on_top, 1, run), "Params.FrontBevel")
    builder.constrain(Sketcher.Constraint("PointOnObject", on_top, 1, bevel))
    builder.build(sketch)
    add_pocket(body, "FrontBevel", sketch, "Params.CaseWidth + 20 mm", symmetric=True)


def add_plate_pocket(body, frame):
    """Room for the plate from the parting plane up to the clamp face, with a pad pocket over each tab. The tabs
    overlap the plate's rectangle, so they get their own pockets, TabClearance around them, which locate the plate."""
    main = [(layout.plate_main().bounds, layout.PLATE_CORNER)]
    tabs = [(tab.bounds, layout.TAB_RADIUS) for _, tab in layout.tabs()]
    for label, rectangles, clearance in (("PlatePocket", main, "PlateClearance"), ("TabPockets", tabs, "TabClearance")):
        sketch = grown_sketch(body, label + "Sketch", frame, rectangles, clearance, "-Params.LedgeDepth")
        add_pocket(body, label, sketch, "Params.LedgeDepth + Params.ClampHeight", reversed=True)
    sketch = pad_pocket_sketch(body, "TopPadPocketsSketch", frame, "Params.ClampHeight")
    add_pocket(body, "TopPadPockets", sketch, "Params.PadPocketDepth", reversed=True)


def add_key_openings(doc, body, frame, values):
    """The key openings and the knob opening through the deck from the clamp face up, with soft top edges. The key
    openings' inside corners get the radius a cutter leaves."""
    sketch = add_sketch(body, "KeyOpeningsSketch", frame, z="Params.ClampHeight")
    builder = SketchBuilder()
    builder.fixed(filleted_rings(layout.key_openings(values), layout.CNC_RADIUS))
    builder.build(sketch)
    add_pocket(body, "KeyOpenings", sketch, reversed=True)
    sketch = circle_sketch(body, "KnobOpeningSketch", frame, [layout.KNOB], layout.KNOB_DIAMETER + 2 * layout.KNOB_GAP, z="Params.ClampHeight")
    openings = add_pocket(body, "KnobOpening", sketch, reversed=True)
    doc.recompute()
    face = top_face(openings, values)
    rims = [edge for wire in face.Wires if not wire.isSame(face.OuterWire) for edge in wire.Edges]
    add_chamfer(body, "OpeningChamfer", openings, rims, "%g mm" % layout.SOFT_CHAMFER)


def add_indicators(body, frame):
    """The knob corner's underside: a relief over the encoder body, then each icon's light chamber, walled down to
    CHAMBER_FLOOR_GAP over the plate, and each icon up from the clamp face, to ICON_SKIN under the top or (inlay) through it."""
    sketch = circle_sketch(body, "EncoderReliefSketch", frame, [layout.KNOB], 2 * layout.encoder_relief_radius(), z="Params.ClampHeight")
    relief = "%g mm - Params.PcbTop - Params.ClampHeight" % (layout.ENCODER_MOUNTING + layout.ENCODER_CLEARANCE)
    add_pocket(body, "EncoderRelief", sketch, relief, reversed=True)
    icons = knob.placed_icons()
    rooms = unary_union(layout.chambers())
    walls = box(*rooms.bounds).buffer(layout.CHAMBER_WALL, join_style="mitre").difference(rooms)
    sketch = shape_sketch(body, "ChamberWallsSketch", frame, [walls], z="Params.ClampHeight")
    add_pad(body, "ChamberWalls", sketch, "Params.ClampHeight - %g mm" % layout.CHAMBER_FLOOR_GAP, reversed=True)
    sketch = add_sketch(body, "IconsSketch", frame, z="Params.ClampHeight")
    builder = SketchBuilder()
    builder.fixed([edge.Curve.trim(edge.FirstParameter, edge.LastParameter) for face in icons for edge in face.Edges])
    builder.build(sketch)
    depth = None if layout.INDICATOR_STYLE == "inlay" else "Params.TopAbovePlate - Params.ClampHeight - %g mm" % layout.ICON_SKIN
    add_pocket(body, "Icons", sketch, depth, reversed=True)


def add_tongues(body, frame, values):
    """Each screw's tongue, TongueThickness thick and TongueGap above the plate, with its clearance hole. The head
    sits on the tongue, inside the key opening, so it needs no counterbore."""
    openings = layout.key_openings(values)
    sketch = add_sketch(body, "TonguesSketch", frame, z="Params.TongueGap")
    builder = SketchBuilder()
    for screw in layout.screws():
        builder.fixed(tongue_outline(screw, openings))
    builder.build(sketch)
    add_pad(body, "Tongues", sketch, "Params.TongueThickness")
    centers = [(screw.x, screw.y) for screw in layout.screws()]
    sketch = circle_sketch(body, "ScrewHolesSketch", frame, centers, "ScrewClearance", z="Params.TongueGap + Params.TongueThickness")
    add_pocket(body, "ScrewHoles", sketch)


def add_hooks(body, frame, values, tooth):
    """The hook teeth on the back skirt's inside (top case), or their grooves in the back wall (bottom case), drawn
    in plan view on the plate frame. Each tooth runs half the skirt's thickness into it, so it joins it. Each
    groove runs out behind the wall face."""
    derived = layout.derive(values)
    # A groove is the tooth grown by HookClearance, from ShellClearance under it. A tooth's back runs on past
    # the wall face by ShellClearance (into the skirt), a groove's by HookClearance (into the air).
    if tooth:
        label, z, grow, grow_expr = "HookTeeth", "Params.HookW", 0, "0 mm"
        back, back_expr = values["ShellClearance"], "Params.ShellClearance"
    else:
        label, z, grow, grow_expr = "HookGrooves", "Params.HookW - Params.ShellClearance", values["HookClearance"], "Params.HookClearance"
        back, back_expr = values["HookClearance"], "Params.HookClearance"
    front = derived["BackFace"] - values["ShellThickness"] - values["ShellClearance"] - values["HookDepth"] - grow
    front_expr = "Params.BackFace - Params.ShellThickness - Params.ShellClearance - Params.HookDepth - %s" % grow_expr
    depth = values["HookDepth"] + grow + back + values["ShellThickness"] / 2
    depth_expr = "Params.HookDepth + %s + %s + Params.ShellThickness / 2" % (grow_expr, back_expr)
    sketch = add_sketch(body, label + "Sketch", frame, z=z)
    builder = SketchBuilder()
    for fraction, x in zip(layout.HOOK_FRACTIONS, layout.hook_xs(values)):
        center_exprs = ("%g * Params.CaseWidth - Params.PlateX0" % fraction, "%s + (%s) / 2" % (front_expr, depth_expr))
        builder.box((x, front + depth / 2), values["HookWidth"] + 2 * grow, depth, center_exprs, "Params.HookWidth + 2 * %s" % grow_expr, depth_expr)
    builder.build(sketch)
    if tooth:
        add_pad(body, label, sketch, "Params.HookHeight")
    else:
        add_pocket(body, label, sketch, "Params.ShellClearance + Params.HookHeight + Params.HookClearance", reversed=True)


def finish(doc, bases, parts):
    doc.recompute()
    problems = [obj.Label for obj in doc.Objects if "Invalid" in obj.State or "Error" in obj.State]
    if problems:
        raise ValueError("Features failed: %s" % problems)
    for obj in doc.Objects:
        if obj.TypeId == "Sketcher::SketchObject" and (obj.ConflictingConstraints or obj.RedundantConstraints or obj.MalformedConstraints):
            raise ValueError("%s has conflicting, redundant, or malformed constraints" % obj.Label)
    for body in parts:
        if len(body.Shape.Solids) != 1:
            raise ValueError("%s has %d solids" % (body.Label, len(body.Shape.Solids)))
    # Show the printed halves (or, before they exist, the other parts) and the references at their last
    # feature. Everything else stays hidden.
    references = [body for body in parts if body.Label in layout.REFERENCE_BODIES]
    printed = [body for body in parts if body.Label in layout.PRINTED_BODIES]
    shown = (printed or [body for body in parts if body not in references]) + references
    for body in bases + parts:
        body.Visibility = body in shown
        # TuckedCase is a Part feature, not a body, so it has no Group.
        for feature in getattr(body, "Group", []):
            feature.Visibility = body in shown and feature is body.Tip
    view = FreeCADGui.getDocument(doc.Name).ActiveView
    view.viewIsometric()
    view.fitAll()
    doc.saveAs(OUTPUT)
    for body in bases + parts:
        # Shape.BoundBox can include untrimmed surface poles, so it reads loose on the tucked case. The GUI's display
        # mesh would loosen the optimal box too.
        bounds = body.Shape.optimalBoundingBox(False, False)
        print("%s: %.1f x %.1f x %.1f mm, %.1f cm3" % (body.Label, bounds.XLength, bounds.YLength, bounds.ZLength, body.Shape.Volume / 1000))


def trim(doc, label, base, cuts):
    """A body that starts from base and pockets away cuts given as (label, shape, on_frame, offsets,
    length, reversed). Frame cuts are in plate coordinates, the rest on the XY plane. A length of None
    cuts through everything."""
    body = doc.addObject("PartDesign::Body", label)
    body.BaseFeature = base
    xy = origin_feature(body, "XY_Plane")
    frame = add_frame(body)
    for cut_label, shape, on_frame, offsets, length, reversed in cuts:
        sketch = shape_sketch(body, cut_label + "Sketch", frame if on_frame else xy, [shape], **offsets)
        add_pocket(body, cut_label, sketch, length, reversed)
    return body, frame


def build_halves(doc, bottom, top):
    """The printed halves. The bottom halves join with a lap joint across the seam, held by two M3 screws down
    from the floor top into inserts. The top halves are cut straight at the center and glued."""
    half = layout.LAP_HALF_LENGTH
    front, back = layout.LAP_Y
    side, tip = layout.LAP_SIDE_CLEARANCE, layout.LAP_TIP_CLEARANCE
    left_tongue = box(0, front + side, half, back - side)
    right_tongue = box(-half, front + side, 0, back - side)
    # Seam cuts start below the whole case and cut up through it, perpendicular to the plate.
    below = {"x": "Params.BottomSeamX - Params.PlateX0", "z": "-60 mm"}
    split = {"x": "Params.BottomSeamX - Params.PlateX0", "z": "-Params.LapSplitDepth"}
    # Bottom left keeps the lap's lower layer on both sides of the seam, bottom right the upper layer.
    bottom_left, left_frame = trim(doc, "BottomLeft", bottom, [
        ("RightSideCut", box(0, -50, 600, 300).difference(left_tongue), True, below, None, True),
        ("LapUpperCut", box(-half - tip, front, half, back), True, split, None, True),
    ])
    screws = [(-layout.LAP_SCREW_OFFSET, layout.LAP_SCREW_Y), (layout.LAP_SCREW_OFFSET, layout.LAP_SCREW_Y)]
    sketch = circle_sketch(bottom_left, "LapInsertsSketch", left_frame, screws, "M3InsertHole", **split)
    add_pocket(bottom_left, "LapInserts", sketch, "Params.M3InsertDepth")
    bottom_right, right_frame = trim(doc, "BottomRight", bottom, [
        ("LeftSideCut", box(-600, -50, 0, 300).difference(right_tongue), True, below, None, True),
        ("LapLowerCut", box(-half, front, half + tip, back), True, split, None, False),
    ])
    # Lap screws go down from the floor top, heads in counterbores.
    add_counterbored_holes(bottom_right, "Lap", screws, right_frame, x="Params.BottomSeamX - Params.PlateX0", z="1 mm - Params.FloorDepth")
    seam = {"x": "Params.TopSeamX - Params.PlateX0", "z": "-60 mm"}
    top_left, _ = trim(doc, "TopLeft", top, [("RightSideCut", box(0, -50, 600, 300), True, seam, None, True)])
    top_right, _ = trim(doc, "TopRight", top, [("LeftSideCut", box(-600, -50, 0, 300), True, seam, None, True)])
    return [bottom_left, bottom_right, top_left, top_right]


def build_tests(doc, bottom, top, values):
    """Small slices to print before the full case. Each keeps one box (case X and Y) of a full body."""
    derived = layout.derive(values)
    back = HUGE.bounds[3]

    def keep(label, base, x0, y0, x1, y1):
        return trim(doc, label, base, [("OutsideCut", HUGE.difference(box(x0, y0, x1, y1)), False, {"z": "-1 mm"}, None, True)])[0]

    # One front tab with its tab and pad pockets.
    tab_x = derived["PlateX0"] + layout.FRONT_TABS[2]
    # The Right Shift screw's boss and tongue.
    screw = next(screw for screw in layout.screws() if screw.name == "Right Shift")
    screw_x, screw_y, _ = layout.to_case(values, screw.x, screw.y, 0)
    # One hook's tooth and groove, from 16 mm in front of the back face (at the hook line) to the back.
    hook_x = derived["PlateX0"] + layout.hook_xs(values)[1]
    hook_half = values["HookWidth"] / 2 + 6
    hook_y = layout.to_case(values, 0, derived["BackFace"], derived["HookW"])[1] - 16
    # The daughterboard pocket, posts, plug bay, and USB-C opening, out to the back face.
    board_x, board_y = layout.board_center(values)
    x0, y0, x1, _ = BOARD.outline().bounds
    bay = plug_bay()
    if bay is not None:
        x0, y0, x1 = min(x0, bay.BoundBox.XMin), min(y0, bay.BoundBox.YMin), max(x1, bay.BoundBox.XMax)
    x0, y0, x1 = x0 - 6, y0 - 6, x1 + 6
    return [
        keep("PadTestBottom", bottom, tab_x - 15, 0, tab_x + 15, 20),
        keep("PadTestTop", top, tab_x - 15, 0, tab_x + 15, 20),
        keep("TongueTestBottom", bottom, screw_x - 14, screw_y - 14, screw_x + 14, screw_y + 14),
        keep("TongueTestTop", top, screw_x - 14, screw_y - 14, screw_x + 14, screw_y + 14),
        keep("HookTestBottom", bottom, hook_x - hook_half, hook_y, hook_x + hook_half, back),
        keep("HookTestTop", top, hook_x - hook_half, hook_y, hook_x + hook_half, back),
        keep("BoardTest", bottom, board_x + x0, board_y + y0, board_x + x1, back),
    ]


def build_references(doc):
    """The plate, PCB, weight bar, and daughterboard in place, for renders and checks. They aren't printed or exported."""
    plate = doc.addObject("PartDesign::Body", "Plate")
    outline = layout.plate_outline().difference(unary_union(layout.plate_holes()))
    sketch = shape_sketch(plate, "PlateSketch", add_frame(plate), [outline])
    add_pad(plate, "PlatePad", sketch, "Params.PlateThickness", reversed=True)
    pcb = doc.addObject("PartDesign::Body", "Pcb")
    sketch = shape_sketch(pcb, "PcbSketch", add_frame(pcb), [layout.pcb_outline()], z="-Params.PcbTop")
    add_pad(pcb, "PcbPad", sketch, "Params.PcbThickness", reversed=True)
    bar = doc.addObject("PartDesign::Body", "WeightBar")
    add_box(
        bar, "WeightBarBox", ("Params.BarLength", "Params.BarWidth", "Params.BarThickness"),
        ("(Params.CaseWidth - Params.BarLength) / 2", "Params.BarFrontY + %g mm" % layout.BAR_CLEARANCE, "Params.FloorMin"),
    )
    board = doc.addObject("PartDesign::Body", "Daughterboard")
    sketch = shape_sketch(board, "BoardSketch", origin_feature(board, "XY_Plane"), [BOARD.outline()], z="Params.BoardTopZ - %g mm" % BOARD.thickness, **BOARD_CENTER)
    add_pad(board, "Board", sketch, "%g mm" % BOARD.thickness)
    # The receptacle is centered on the case, with its face port_setback in front of UsbPortY and its center
    # usb_center_above_board up.
    width, depth, height = BOARD.usb_size
    add_box(
        board, "BoardReceptacle", ("%g mm" % width, "%g mm" % depth, "%g mm" % height),
        ("Params.CaseWidth / 2 - %g mm" % (width / 2), "Params.UsbPortY - %g mm" % (BOARD.port_setback + depth), "Params.BoardTopZ - %g mm" % (height / 2 - BOARD.usb_center_above_board)),
    )
    # The cable connector sits on the board's top.
    (x, y), (width, depth, height) = BOARD.connector, BOARD.connector_size
    add_box(
        board, "BoardConnector", ("%g mm" % width, "%g mm" % depth, "%g mm" % height),
        (
            "Params.CaseWidth / 2 - %g mm" % (BOARD.usb_offset - x + width / 2),
            "Params.UsbPortY - %g mm" % (BOARD.port_to_center() - y + depth / 2), "Params.BoardTopZ",
        ),
    )
    return [plate, pcb, bar, board]


def main():
    # Only the GUI saves view settings (GuiDocument.xml). Without them FreeCAD opens the file with
    # every object hidden.
    if not FreeCAD.GuiUp:
        raise RuntimeError("Run this with freecad.exe, not freecadcmd.exe")
    doc = FreeCAD.newDocument("proto75_case")
    try:
        values = add_params(doc)
        case = build_case(doc, values)
        base = add_tuck(doc, case, values)
        seam, fill = (None, None) if base is case else add_tuck_seam(doc, base, values)
        bottom = build_bottom(doc, base, values, fill)
        top = build_top(doc, base, values, seam)
        bases = [case, bottom, top] if base is case else [case, base, bottom, top]
        finish(doc, bases, build_halves(doc, bottom, top) + build_tests(doc, bottom, top, values) + build_references(doc))
    except Exception:
        # The window closes below, so a scripted build would otherwise fail silently.
        if os.environ.get("PROTO75_QUIT"):
            traceback.print_exc()
            sys.stderr.flush()
            sys.stdout.flush()
        raise
    finally:
        # Lets scripts run the build without leaving the window open, even when it fails.
        if os.environ.get("PROTO75_QUIT"):
            # Closing the document first skips the save prompt (the GUI marks it modified after saveAs).
            FreeCAD.closeDocument(doc.Name)
            FreeCADGui.getMainWindow().close()


main()
