"""The printed knob, its fit coupon, the skin coupon, and the inlay plugs as Part solids, and the indicator icons the
case shares.

export.py exports the parts and render.py renders them. Each part is built in its print orientation: the knob, the
fit coupon, and the plugs top face down, the skin coupon skin down.
"""

import math

import Part
from FreeCAD import Vector
from shapely import box

import layout

# The ribbed knob's fine vertical ribs: round grooves centered on the knob's surface.
RIB_COUNT = 36
RIB_RADIUS = 0.35
# The fit coupon: three stubs this far apart, their bores this much apart, joined by a bridge along their top faces.
# Each top face is FIT_TOP thick over the bore.
FIT_STEP = 0.1
FIT_PITCH = 16.0
FIT_TOP = 1.5
FIT_BRIDGE_WIDTH = 6.0
# Raised dots that tell the coupons' samples apart: 1, 2, and 3 dots, smallest first.
DOT_DIAMETER = 1.0
DOT_HEIGHT = 0.4
DOT_PITCH = 1.6
# The skin coupon: the A at these skins, then the 1 and the arrow at ICON_SKIN, in a row on a flat tile.
SKIN_TEST_SKINS = (0.2, 0.4, 0.6)
SKIN_TEST_PITCH = 7.0
SKIN_TEST_DEPTH = 11.0
SKIN_TEST_THICKNESS = 2.0
# The icons sit this far behind the tile's center, the A's dots this far in front of it.
SKIN_TEST_ICON_Y = 1.0
SKIN_TEST_DOT_Y = -3.5
# Caps, Num, and Scroll, in INDICATOR_YS order. The letters come from ICON_FONT.
ICONS = ("caps", "num", "scroll")
ICON_LETTERS = {"caps": "A", "num": "1"}
# The inlay plugs are this much smaller than their holes all around, for the glue.
INLAY_CLEARANCE = 0.05
# The plugs print in a row, this far apart.
PLUG_PITCH = 7.0
# Each light chamber reaches this far past its icon and light hole, so none of its walls lines up with an icon's edge.
CHAMBER_MARGIN = 0.25
# The down arrow, as fractions of ICON_HEIGHT: its shaft width, head width, and head height.
ARROW_SHAFT = 0.24
ARROW_HEAD_WIDTH = 0.84
ARROW_HEAD_HEIGHT = 0.48


def arrow_face():
    """The down arrow, ICON_HEIGHT tall, centered on the origin."""
    half = layout.ICON_HEIGHT / 2
    shaft, head = ARROW_SHAFT * layout.ICON_HEIGHT / 2, ARROW_HEAD_WIDTH * layout.ICON_HEIGHT / 2
    neck = -half + ARROW_HEAD_HEIGHT * layout.ICON_HEIGHT
    points = [(-shaft, half), (shaft, half), (shaft, neck), (head, neck), (0, -half), (-head, neck), (-shaft, neck), (-shaft, half)]
    return Part.Face(Part.makePolygon([Vector(x, y, 0) for x, y in points]))


def icon_center(face):
    """Where an icon is centered: its area centroid across (so the 1's stem lines up with the others), its bounding
    box's middle up and down."""
    return Vector(face.CenterOfMass.x, face.BoundBox.Center.y, 0)


def icon_face(name):
    """An indicator icon's outline on the XY plane, read from above (+Z) with y toward the back. It's ICON_HEIGHT tall,
    with its icon_center on the origin."""
    if name == "scroll":
        face = arrow_face()
    else:
        wires = Part.makeWireString(ICON_LETTERS[name], layout.ICON_FONT, 10.0, 0)
        face = Part.Face([wire for character in wires for wire in character], "Part::FaceMakerBullseye")
        face.scale(layout.ICON_HEIGHT / face.BoundBox.YLength)
    face.translate(-icon_center(face))
    return face


def inlay_face(name):
    """An icon's outline with its counters filled in. The inlay style cuts it through the top case, where the A's
    counter would be left loose, so the plug carries it."""
    return Part.Face(icon_face(name).OuterWire)


def placed_icons():
    """Each indicator's icon as the case cuts it (inlay_face in the inlay style), on the plate frame over its LED, Caps
    to Scroll."""
    shape = inlay_face if layout.INDICATOR_STYLE == "inlay" else icon_face
    faces = []
    for name, y in zip(ICONS, layout.INDICATOR_YS):
        face = shape(name)
        face.translate(Vector(layout.INDICATOR_X, y, 0))
        faces.append(face)
    return faces


def chambers(faces):
    """Each icon's light chamber outline (shapely, plate frame): a box around the icon and its light hole, CHAMBER_MARGIN
    larger."""
    result = []
    for face, window in zip(faces, layout.indicator_windows()):
        bounds = face.BoundBox
        x0, y0, x1, y1 = window.bounds
        outline = box(min(bounds.XMin, x0), min(bounds.YMin, y0), max(bounds.XMax, x1), max(bounds.YMax, y1))
        result.append(outline.buffer(CHAMBER_MARGIN, join_style="mitre"))
    return result


def knob_body(height):
    """A KNOB_DIAMETER cylinder, top face down on z = 0, ribbed per KNOB_STYLE."""
    radius = layout.KNOB_DIAMETER / 2
    body = Part.makeCylinder(radius, height)
    if layout.KNOB_STYLE == "ribbed":
        grooves = []
        for i in range(RIB_COUNT):
            angle = 2 * math.pi * i / RIB_COUNT
            grooves.append(Part.makeCylinder(RIB_RADIUS, height, Vector(radius * math.cos(angle), radius * math.sin(angle), 0)))
        body = body.cut(Part.makeCompound(grooves))
    return body


def hollowed(body, height, bore, bore_depth, recess_depth=0.0):
    """The body with a bore and a bushing recess up from its bottom face at z = height."""
    tools = [Part.makeCylinder(bore / 2, bore_depth, Vector(0, 0, height - bore_depth))]
    if recess_depth > 0:
        tools.append(Part.makeCylinder(layout.KNOB_RECESS / 2, recess_depth, Vector(0, 0, height - recess_depth)))
    return body.cut(Part.makeCompound(tools))


def dots(count, center, z):
    """count raised dots in a row along x, centered on center (x, y), standing on z."""
    return [
        Part.makeCylinder(DOT_DIAMETER / 2, DOT_HEIGHT, Vector(center[0] + (i - (count - 1) / 2) * DOT_PITCH, center[1], z))
        for i in range(count)
    ]


def fused(shapes):
    """One solid from touching or overlapping shapes, with coplanar faces merged."""
    return shapes[0].fuse(shapes[1:]).removeSplitter()


def knob(values):
    """The printed knob: a press-fit bore for the knurled shaft and a recess over the bushing (layout.knob_fit)."""
    fit = layout.knob_fit(values)
    return hollowed(knob_body(layout.KNOB_HEIGHT), layout.KNOB_HEIGHT, layout.KNOB_BORE, fit.bore_depth, fit.recess_depth)


def fit_coupon(values):
    """Three short knob stubs with bores KNOB_BORE - FIT_STEP, KNOB_BORE, and KNOB_BORE + FIT_STEP, with 1, 2, and 3 dots on
    their bottom faces. Each bore grips the shaft as far as the knob's does: its bore below the bushing recess."""
    fit = layout.knob_fit(values)
    grip = fit.bore_depth - fit.recess_depth
    height = grip + FIT_TOP
    shapes = [Part.makeBox(2 * FIT_PITCH, FIT_BRIDGE_WIDTH, FIT_TOP, Vector(-FIT_PITCH, -FIT_BRIDGE_WIDTH / 2, 0))]
    for i in range(3):
        bore = layout.KNOB_BORE + (i - 1) * FIT_STEP
        stub = hollowed(knob_body(height), height, bore, grip)
        # Between the bore and the ribs.
        stub = fused([stub] + dots(i + 1, (0, layout.KNOB_DIAMETER / 2 - 2.2), height))
        stub.translate(Vector((i - 1) * FIT_PITCH, 0, 0))
        shapes.append(stub)
    return fused(shapes)


def skin_coupon():
    """A flat tile, skin down: the A at each SKIN_TEST_SKINS skin (1, 2, and 3 dots on the back), then the 1 and the arrow
    at ICON_SKIN. The icons are mirrored so they read right from the skin side."""
    names = ["caps"] * len(SKIN_TEST_SKINS) + ["num", "scroll"]
    skins = list(SKIN_TEST_SKINS) + [layout.ICON_SKIN] * 2
    length = len(names) * SKIN_TEST_PITCH
    tile = Part.makeBox(length, SKIN_TEST_DEPTH, SKIN_TEST_THICKNESS, Vector(-length / 2, -SKIN_TEST_DEPTH / 2, 0))
    pockets, marks = [], []
    for i, (name, skin) in enumerate(zip(names, skins)):
        x = (i - (len(names) - 1) / 2) * SKIN_TEST_PITCH
        face = icon_face(name).mirror(Vector(), Vector(1, 0, 0))
        face.translate(Vector(x, SKIN_TEST_ICON_Y, skin))
        pockets.append(face.extrude(Vector(0, 0, SKIN_TEST_THICKNESS - skin)))
        if i < len(SKIN_TEST_SKINS):
            marks += dots(i + 1, (x, SKIN_TEST_DOT_Y), SKIN_TEST_THICKNESS)
    return fused([tile.cut(Part.makeCompound(pockets))] + marks)


def plug_face(name):
    """An inlay plug's outline: its hole, INLAY_CLEARANCE smaller all around."""
    return inlay_face(name).makeOffset2D(-INLAY_CLEARANCE)


def plugs(values):
    """The inlay plugs in a row, Caps to Scroll, top face down and mirrored to suit. Each fills its icon from the top case's
    underside over the plate (ClampHeight) up to its top surface."""
    thickness = values["TopAbovePlate"] - layout.derive(values)["ClampHeight"]
    solids = []
    for i, name in enumerate(ICONS):
        face = plug_face(name).mirror(Vector(), Vector(1, 0, 0))
        face.translate(Vector((i - 1) * PLUG_PITCH, 0, 0))
        solids.append(face.extrude(Vector(0, 0, thickness)))
    return Part.makeCompound(solids)


def parts(values):
    """Every part by export label. The plugs only in the inlay style."""
    result = {"Knob": knob(values), "KnobFitTest": fit_coupon(values), "SkinTest": skin_coupon()}
    if layout.INDICATOR_STYLE == "inlay":
        result["IconPlugs"] = plugs(values)
    return result
