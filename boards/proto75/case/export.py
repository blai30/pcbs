"""Exports the printed and test bodies as STEP and STL. Run from the repo root with freecadcmd:

    "C:/Program Files/FreeCAD 26.3/bin/freecadcmd.exe" boards/proto75/case/export.py
"""

import math
import os
import sys

import FreeCAD
import MeshPart

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import layout  # noqa: E402

EXPORTS = os.path.join(HERE, "exports")

doc = FreeCAD.openDocument(os.path.join(HERE, "proto75-case.FCStd"))
doc.recompute()
os.makedirs(EXPORTS, exist_ok=True)
for label in layout.PRINTED_BODIES + layout.TEST_BODIES:
    shape = doc.getObject(label).Shape
    path = os.path.join(EXPORTS, "proto75-case-%s" % label)
    shape.exportStep(path + ".step")
    # Matches the mesh density of FreeCAD's GUI export.
    MeshPart.meshFromShape(Shape=shape, LinearDeflection=0.1, AngularDeflection=math.radians(15), Relative=False).write(path + ".stl")
    print("exported", label)
sys.stdout.flush()
os._exit(0)
