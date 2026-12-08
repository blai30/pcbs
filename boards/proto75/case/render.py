"""Renders the case, the knob, its coupons, and the light pipes to images/. Run from the repo root with the GUI:

    "C:/Program Files/FreeCAD 26.3/bin/freecad.exe" boards/proto75/case/render.py

Changes visibility and placements in memory only. The document is closed without saving.
"""

import os
import sys
import traceback

import FreeCAD
import FreeCADGui
import Part
from FreeCAD import Placement, Rotation, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import knob  # noqa: E402
import layout  # noqa: E402

IMAGES = os.path.join(HERE, "images")
WIDTH, HEIGHT = 1600, 1000
TOPS = ("TopLeft", "TopRight")
# The corner renders reach this far left of the indicators, right of the knob, and in front of it.
CORNER_REACH = 22.0
EVERYTHING = layout.PRINTED_BODIES + layout.TEST_BODIES + layout.REFERENCE_BODIES + ("Bottom", "Top", "Case")


def show(doc, names):
    for label in EVERYTHING:
        obj = doc.getObject(label)
        if obj:
            obj.Visibility = label in names
            # Hidden bodies were saved with their tip features hidden too.
            if obj.TypeId == "PartDesign::Body" and obj.Tip:
                obj.Tip.Visibility = label in names


def lift(doc, names, height):
    for label in names:
        doc.getObject(label).Placement = Placement(Vector(0, 0, height), doc.getObject(label).Placement.Rotation)


def save(view, name, orient):
    orient()
    FreeCADGui.updateGui()
    view.fitAll()
    FreeCADGui.updateGui()
    view.saveImage(os.path.join(IMAGES, name), WIDTH, HEIGHT, "White")
    print("rendered", name)


def save_section(doc, view, name, orient, labels, slab, see_through=()):
    """The bodies' slices in slab, in flat colors so the parts stand apart. The see_through ones are half transparent."""
    show(doc, ())
    # One color per part, by label prefix, the same in every section.
    colors = {"Bottom": (0.55, 0.6, 0.7), "Top": (0.85, 0.55, 0.35), "Plate": (0.5, 0.75, 0.5), "LightPipes": (0.95, 0.85, 0.3)}
    pieces = []
    for index, label in enumerate(labels):
        piece = doc.addObject("Part::Feature", "Section%d" % index)
        piece.Shape = doc.getObject(label).Shape.common(slab)
        piece.ViewObject.DisplayMode = "Flat Lines"
        piece.ViewObject.ShapeColor = next(color for prefix, color in colors.items() if label.startswith(prefix))
        if label in see_through:
            piece.ViewObject.Transparency = 50
        pieces.append(piece)
    save(view, name, orient)
    for piece in pieces:
        doc.removeObject(piece.Name)


def render(doc):
    view = FreeCADGui.getDocument(doc.Name).ActiveView
    # View changes animate by default, which would leave the saved image mid-turn.
    view.setAnimationEnabled(False)
    base = {label: doc.getObject(label).Placement for label in layout.PRINTED_BODIES + layout.REFERENCE_BODIES}

    show(doc, layout.PRINTED_BODIES + ("Plate",))
    save(view, "assembled.png", view.viewIsometric)

    show(doc, layout.PRINTED_BODIES + layout.REFERENCE_BODIES)
    lift(doc, TOPS, 40)
    lift(doc, ("Plate", "Pcb"), 20)
    save(view, "exploded.png", view.viewIsometric)
    for label, placement in base.items():
        doc.getObject(label).Placement = placement

    show(doc, layout.PRINTED_BODIES + ("Plate",))
    save(view, "back.png", view.viewRear)

    # A thin slice through the Right Shift screw's case X, seen from the right.
    values = layout.DEFAULTS
    screw = next(item for item in layout.SCREWS if item.name == "Right Shift")
    screw_x = layout.to_case(values, screw.x, screw.y, 0)[0]
    save_section(doc, view, "section.png", view.viewRight, layout.PRINTED_BODIES + ("Plate",), Part.makeBox(0.2, 1000, 1000, Vector(screw_x - 0.1, -500, -500)))

    # The left side's seam at case Y 100, seen from the front: the top case's shell over the bottom case's ledge.
    save_section(doc, view, "seam-section.png", view.viewFront, ("Bottom", "Top"), Part.makeBox(14, 0.2, 24, Vector(-2, 99.9, -2)))

    show(doc, ("Bottom",))
    save(view, "bottom-top-view.png", view.viewTop)

    # The knob and indicator corner from above, the top case see-through so the icons and light pipes under it show.
    derived = layout.derive(values)
    frame = Placement(Vector(derived["PlateX0"], derived["PlateY0"], derived["PlateZ0"]), Rotation(Vector(1, 0, 0), values["TypingAngle"]))
    # From left of the F13 opening to past the right face, and from in front of the knob to past the back face.
    x0, x1 = layout.INDICATOR_X - CORNER_REACH, layout.KNOB[0] + CORNER_REACH
    y0, y1 = layout.KNOB[1] - CORNER_REACH, derived["BackFace"] + 2
    corner = Part.makeBox(x1 - x0, y1 - y0, 30, Vector(x0, y0, -15))
    corner.Placement = frame
    # The light pipes in their light holes, for the corner renders only.
    pipes = doc.addObject("Part::Feature", "LightPipes")
    pipes.Shape = Part.makeCompound(knob.light_pipes(values))
    pipes.Placement = frame
    pipes.Visibility = False
    save_section(doc, view, "corner.png", view.viewTop, ("Top", "Plate", "LightPipes"), corner, see_through=("Top",))
    # A slice through the icons, their chambers, and the light pipes at INDICATOR_X, seen from the right.
    corner = Part.makeBox(0.2, y1 - y0, 30, Vector(layout.INDICATOR_X - 0.1, y0, -15))
    corner.Placement = frame
    save_section(doc, view, "indicator-section.png", view.viewRight, ("Bottom", "Top", "Plate", "LightPipes"), corner)
    doc.removeObject(pipes.Name)


def render_knob(values):
    """The knob and its coupons in a row, as printed, in a scratch document."""
    doc = FreeCAD.newDocument("proto75_knob")
    try:
        x = 0
        for label, shape in knob.parts(values).items():
            shape.translate(Vector(x - shape.BoundBox.XMin, -shape.BoundBox.Center.y, 0))
            doc.addObject("Part::Feature", label).Shape = shape
            x = shape.BoundBox.XMax + 8
        doc.recompute()
        view = FreeCADGui.getDocument(doc.Name).ActiveView
        view.setAnimationEnabled(False)
        save(view, "knob.png", view.viewIsometric)
    finally:
        FreeCAD.closeDocument(doc.Name)


def main():
    os.makedirs(IMAGES, exist_ok=True)
    doc = FreeCAD.openDocument(os.path.join(HERE, "proto75-case.FCStd"))
    try:
        FreeCADGui.updateGui()
        render(doc)
        render_knob(layout.param_values(doc.getObject("Params")))
    except Exception:
        traceback.print_exc()
        sys.stderr.flush()
    finally:
        sys.stdout.flush()
        FreeCAD.closeDocument(doc.Name)
        FreeCADGui.getMainWindow().close()


main()
