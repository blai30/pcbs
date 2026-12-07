"""Builds plate/proto75-plate.kicad_pcb (FR4 switch plate) and plate/proto75-plate.dxf (the same plate
for laser cutting PC), both from layout.py.

The outline, switch and stabilizer cutouts, the encoder body cutout, the indicator light holes, and flex
cuts are routed (Edge.Cuts). The screw spacer holes are drilled NPTH holes. JLCPCB needs 3 mm between a
routed slot and any other cutout or edge, which the default flex cuts meet. --row-cuts adds cuts between
every key row, for fabs that allow narrower webs (or the PC DXF).

Run from the repo root with KiCad's bundled Python:

    "C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/scripts/plate.py [--row-cuts]

It needs ezdxf and shapely, installed once with
"C:/Program Files/KiCad/10.0/bin/python.exe" -m pip install --user ezdxf shapely
"""

import subprocess
import sys
import zipfile
from pathlib import Path

import ezdxf
import pcbnew
from shapely import unary_union

BOARD_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BOARD_DIR))
import layout  # noqa: E402

PLATE = BOARD_DIR / "plate" / "proto75-plate.kicad_pcb"
PLATE_DXF = BOARD_DIR / "plate" / "proto75-plate.dxf"
GERBERS = BOARD_DIR / "build" / "proto75-plate-gerbers.zip"
KICAD_CLI = "C:/Program Files/KiCad/10.0/bin/kicad-cli.exe"


def to_kicad(shape):
    """A plate frame polygon's exterior ring in KiCad coordinates."""
    return [layout.kicad_xy(x, y) for x, y in shape.simplify(0.002).exterior.coords[:-1]]


def add_edge(board, points):
    # One closed polygon per edge, so the Gerber draws each as a continuous loop.
    chain = pcbnew.SHAPE_LINE_CHAIN()
    for x, y in points:
        chain.Append(pcbnew.VECTOR2I_MM(x, y))
    chain.SetClosed(True)
    edge = pcbnew.SHAPE_POLY_SET()
    edge.AddOutline(chain)
    graphic = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_POLY)
    graphic.SetPolyShape(edge)
    graphic.SetFilled(False)
    graphic.SetWidth(pcbnew.FromMM(0.05))
    graphic.SetLayer(pcbnew.Edge_Cuts)
    board.Add(graphic)


def add_npth(board, reference, x, y, diameter):
    footprint = pcbnew.FOOTPRINT(board)
    footprint.SetReference(reference)
    footprint.Reference().SetVisible(False)
    footprint.Value().SetVisible(False)
    footprint.SetPosition(pcbnew.VECTOR2I_MM(x, y))
    pad = pcbnew.PAD(footprint)
    pad.SetAttribute(pcbnew.PAD_ATTRIB_NPTH)
    pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
    size = pcbnew.FromMM(diameter)
    pad.SetSize(pcbnew.VECTOR2I(size, size))
    pad.SetDrillSize(pcbnew.VECTOR2I(size, size))
    pad.SetLayerSet(pad.UnplatedHoleMask())
    pad.SetPosition(pcbnew.VECTOR2I_MM(x, y))
    footprint.Add(pad)
    board.Add(footprint)


def check(outline, routed, cuts, screws):
    """Exits with a message if the plate breaks a fab rule."""
    holes = routed + [screw.hole() for screw in screws]
    if not all(outline.contains(hole) for hole in holes + cuts):
        sys.exit("A cutout runs past the outline")
    plate = outline.difference(unary_union(holes + cuts))
    if plate.geom_type != "Polygon":
        sys.exit(f"The cuts split the plate into {len(plate.geoms)} pieces")
    edge = outline.exterior
    for screw in screws:
        web = min(screw.hole().distance(unary_union(routed)), screw.hole().distance(edge))
        if web < layout.MIN_HOLE_WEB - 1e-6:
            sys.exit(f"{screw.name} hole leaves {web:.2f} mm of plate")
    if "--row-cuts" not in sys.argv:
        for cut in cuts:
            web = min(cut.distance(unary_union(holes)), cut.distance(edge))
            if web < layout.MIN_SLOT_WEB:
                sys.exit(f"Cut at {cut.centroid.coords[0]} is {web:.2f} mm from a cutout or edge, under JLC's {layout.MIN_SLOT_WEB} mm")


def write_plate(outline, routed, cuts, screws):
    board = pcbnew.CreateEmptyBoard()
    add_edge(board, to_kicad(outline))
    for shape in routed + cuts:
        add_edge(board, to_kicad(shape))
    for screw in screws:
        add_npth(board, "H_" + screw.name.replace(" ", "_"), *layout.kicad_xy(screw.x, screw.y), (screw.spacer or screw.size) + 2 * layout.SPACER_CLEARANCE)
    PLATE.parent.mkdir(exist_ok=True)
    board.Save(str(PLATE))
    use_lf(PLATE)


def write_dxf(shape):
    """Each ring as a closed polyline (y up, the DXF convention)."""
    document = ezdxf.new(units=ezdxf.units.MM)
    space = document.modelspace()
    for ring in [shape.exterior, *shape.interiors]:
        space.add_lwpolyline(list(ring.coords), close=True)
    document.saveas(PLATE_DXF)
    use_lf(PLATE_DXF)


def use_lf(path):
    """KiCad and ezdxf write CRLF on Windows. The repo keeps LF."""
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))


def write_gerbers():
    """F.Cu, F.Mask, and Edge.Cuts plus the NPTH drill file, zipped (a 1-layer order)."""
    out = GERBERS.parent / "proto75-plate"
    out.mkdir(parents=True, exist_ok=True)
    subprocess.run([KICAD_CLI, "pcb", "export", "gerbers", "--layers", "F.Cu,F.Mask,Edge.Cuts", "--output", str(out), str(PLATE)], check=True)
    subprocess.run([KICAD_CLI, "pcb", "export", "drill", "--output", str(out) + "/", str(PLATE)], check=True)
    with zipfile.ZipFile(GERBERS, "w", zipfile.ZIP_DEFLATED) as archive:
        # No job file: it made JLCPCB misread an earlier plate's size.
        for path in sorted(path for path in out.iterdir() if path.suffix != ".gbrjob"):
            archive.write(path, path.name)


def main():
    outline = layout.plate_outline()
    routed = layout.plate_cutouts()
    cuts = layout.default_cuts() + (layout.row_cuts() if "--row-cuts" in sys.argv else [])
    screws = layout.screws()
    check(outline, routed, cuts, screws)
    write_plate(outline, routed, cuts, screws)
    write_dxf(outline.difference(unary_union(routed + cuts + [screw.hole() for screw in screws])))
    write_gerbers()
    print(f"Wrote {PLATE}, {PLATE_DXF}, and {GERBERS}: {len(routed)} cutouts, {len(cuts)} flex cuts, {len(screws)} screw holes")


if __name__ == "__main__":
    main()
