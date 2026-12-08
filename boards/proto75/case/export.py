"""Exports the printed and test bodies, the knob, its coupons, the light pipes, the bar filler, and (inlay style) the icon
plugs as STEP and STL. Run from the repo root with freecadcmd:

    "C:/Program Files/FreeCAD 26.3/bin/freecadcmd.exe" boards/proto75/case/export.py
"""

import math
import os
import sys

import FreeCAD
import MeshPart

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import knob  # noqa: E402
import layout  # noqa: E402

EXPORTS = os.path.join(HERE, "exports")


def export(label, shape):
    path = os.path.join(EXPORTS, "proto75-case-%s" % label)
    shape.exportStep(path + ".step")
    # Matches the mesh density of FreeCAD's GUI export.
    MeshPart.meshFromShape(Shape=shape, LinearDeflection=0.1, AngularDeflection=math.radians(15), Relative=False).write(path + ".stl")
    print("exported", label)


doc = FreeCAD.openDocument(os.path.join(HERE, "proto75-case.FCStd"))
doc.recompute()
os.makedirs(EXPORTS, exist_ok=True)
for label in layout.PRINTED_BODIES + layout.TEST_BODIES:
    export(label, doc.getObject(label).Shape)
# The knob, the coupons, the light pipes, the bar filler, and the plugs are built in their print orientation, apart from
# the model.
for label, shape in knob.parts(layout.param_values(doc.getObject("Params"))).items():
    export(label, shape)
sys.stdout.flush()
os._exit(0)
