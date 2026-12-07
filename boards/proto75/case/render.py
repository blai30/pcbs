"""Renders the case to images/. Run from the repo root with the GUI:

    "C:/Program Files/FreeCAD 26.3/bin/freecad.exe" boards/proto75/case/render.py

Changes visibility and placements in memory only. The document is closed without saving.
"""

import os
import sys
import traceback

import FreeCAD
import FreeCADGui
import Part
from FreeCAD import Placement, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import layout  # noqa: E402

IMAGES = os.path.join(HERE, "images")
WIDTH, HEIGHT = 1600, 1000
TOPS = ("TopLeft", "TopRight")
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


def save_section(doc, view, name, orient, labels, slab):
    """The bodies' slices in slab, in flat colors so the parts stand apart."""
    show(doc, ())
    # One color per part, by label prefix, the same in every section.
    colors = {"Bottom": (0.55, 0.6, 0.7), "Top": (0.85, 0.55, 0.35), "Plate": (0.5, 0.75, 0.5)}
    pieces = []
    for index, label in enumerate(labels):
        piece = doc.addObject("Part::Feature", "Section%d" % index)
        piece.Shape = doc.getObject(label).Shape.common(slab)
        piece.ViewObject.DisplayMode = "Flat Lines"
        piece.ViewObject.ShapeColor = next(color for prefix, color in colors.items() if label.startswith(prefix))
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


def main():
    os.makedirs(IMAGES, exist_ok=True)
    doc = FreeCAD.openDocument(os.path.join(HERE, "proto75-case.FCStd"))
    try:
        FreeCADGui.updateGui()
        render(doc)
    except Exception:
        traceback.print_exc()
        sys.stderr.flush()
    finally:
        sys.stdout.flush()
        FreeCAD.closeDocument(doc.Name)
        FreeCADGui.getMainWindow().close()


main()
