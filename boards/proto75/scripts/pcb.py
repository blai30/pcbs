"""Builds the Proto75 key grid into pcb/: the key matrix and LED chain schematic sheets, the switches,
sockets, LEDs, diodes, caps, and stabilizers, the outline, flex cuts, screw holes, and fiducials. Every
position comes from layout.py.

Run from the repo root with KiCad's bundled Python (kbplacer installed there):

    "C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/scripts/pcb.py [--layers 4]

kbplacer is installed once with
"C:/Program Files/KiCad/10.0/bin/python.exe" -m pip install --user "kbplacer[schematic]==0.20"

It rebuilds the board and the two generated sheets from scratch, so it refuses to run once the board
has parts it didn't make (the controller) or any tracks. --force overwrites it anyway.
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pcbnew

BOARD_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BOARD_DIR))
import layout  # noqa: E402

PCB_DIR = BOARD_DIR / "pcb"
PCB_FILE = PCB_DIR / "proto75.kicad_pcb"
ROOT_SHEET = PCB_DIR / "proto75.kicad_sch"
LIBRARY = BOARD_DIR / "lib" / "proto75.pretty"
BOARD_THICKNESS = 1.6
COPPER_THICKNESS = 0.035
MASK_THICKNESS = 0.01
PREPREG_THICKNESS = 0.2
GENERATED_SHEETS = ("key-matrix", "led-chain")
# kbplacer powers the LEDs from VCC. The controller sheet feeds them LED_5V, through the LED power switch.
KBPLACER_POWER = "VCC"
LED_POWER = "LED_5V"
KEY_COUNT = 82
# Footprint offsets in the switch's rotated frame (negative y is south on the board), as x, y, angle.
DIODE = (-5.5, -4.0, 90)
CAP = (5.4, -3.0, 0)
# Fiducials in the plate frame, clear of the key parts.
FIDUCIALS = ((4.0, 2.0), (230.0, 2.0), (300.0, 115.0))
EDGE_WIDTH = 0.05
# MPN and LCSC fields for the sheet symbols, by footprint name (sockets by prefix). The order and the
# BOM read them from the schematic.
SHEET_PARTS = {
    "C_0402_1005Metric": ("CL05B104KO5NNNC", "C1525"),
    "D_SOD-123": ("1N4148W", "C81598"),
    "LED_MX_6028R": ("SK6812MINI-E", "C5149201"),
    "SW_MX_HS_CPG151101S11_": ("CPG151101S11", "C2803348"),
}


def check_board_untouched():
    if not PCB_FILE.exists():
        return
    text = PCB_FILE.read_text(encoding="utf-8")
    made = {f"{prefix}{number}" for prefix in ("SW", "D", "LED", "C") for number in range(1, KEY_COUNT + 1)}
    references = re.findall(r'\(property "Reference" "([^"]+)"', text)
    unexpected = [reference for reference in references if reference not in made and not re.fullmatch(r"(ST|H|FID)\d+", reference)]
    if unexpected:
        sys.exit(f"{PCB_FILE.name} has parts this script didn't make ({', '.join(unexpected[:5])}). Not overwriting it.")
    if re.search(r"\((?:segment|arc|via|zone) ", text):
        sys.exit(f"{PCB_FILE.name} has tracks or zones. Not overwriting it.")


def matrix_layout(folder):
    """layout.json with each key's 'row,col' as its first legend line, the way kbplacer reads it."""
    matrix = json.loads((PCB_DIR / "matrix.json").read_text(encoding="utf-8"))
    rows = json.loads(Path(layout.LAYOUT_JSON).read_text(encoding="utf-8"))
    names = iter(key.name for key in layout.KEYS)
    for row in rows:
        for index, item in enumerate(row):
            # Legend alignment ("a") moves the first legend line away from the slot kbplacer reads.
            if isinstance(item, dict):
                item.pop("a", None)
            else:
                row_number, column = matrix[next(names)]
                row[index] = f"{row_number},{column}\n\n\n\n\n\n\n\n\n{item.split(chr(10))[-1]}"
    path = folder / "layout.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    return path


def run_kbplacer(folder):
    """kbplacer in a scratch folder: schematic sheets and a board with every key part."""
    subprocess.run(
        [
            sys.executable, "-m", "kbplacer",
            "--layout", str(matrix_layout(folder)),
            "--pcb-file", "proto75.kicad_pcb",
            "--create-pcb-file", "--create-led-pcb-elements",
            "--create-sch-file", "--create-led-sch-file", "--bundle-strategy", "hierarchical",
            "--switch-footprint", f"{LIBRARY}:SW_MX_HS_CPG151101S11_{{:g}}u",
            "--stabilizer-footprint", f"{LIBRARY}:STAB_MX_{{:g}}u",
            "--diode-footprint", f"{LIBRARY}:D_SOD-123",
            "--led-footprint", f"{LIBRARY}:LED_MX_6028R",
            "--led-capacitor-footprint", f"{LIBRARY}:C_0402_1005Metric",
            # marbastlib draws these footprints as seen from below. On the back at 180 degrees, the switch
            # pins and socket end up north (south-facing switch).
            "--switch", "SW{} 180 BACK",
            "--diode", f"D{{}} CUSTOM {DIODE[0]} {DIODE[1]} {DIODE[2]} BACK",
            "--additional-elements",
            f"ST{{}} CUSTOM 0 0 180 FRONT;LED{{}} CUSTOM 0 {layout.LED_OFFSET} 0 BACK;C{{}} CUSTOM {CAP[0]} {CAP[1]} {CAP[2]} BACK",
            "--log-level", "ERROR",
        ],
        cwd=folder,
        check=True,
    )


def add_part_fields(text):
    """Adds hidden MPN and LCSC fields after the footprint field of every C, D, LED, and SW symbol."""
    def fields(match):
        for prefix, (mpn, lcsc) in SHEET_PARTS.items():
            if match.group(1).startswith(prefix):
                location, effects = match.group(2), "(effects (font (size 1.27 1.27)) (hide yes))"
                return f'{match.group(0)}\n\n(property "MPN" "{mpn}" {location} {effects})\n\n(property "LCSC" "{lcsc}" {location} {effects})'
        return match.group(0)

    return re.sub(r'\(property "Footprint" "proto75:([^"]+)" (\(at [^)]*\))[^\n]*', fields, text)


def install_sheets(folder):
    """Copies kbplacer's two generated sheets into pcb/ under the proto75- names, with their symbol
    instance paths pointed at our root sheet's sheet blocks."""
    root = ROOT_SHEET.read_text(encoding="utf-8")
    root_uuid = re.search(r'\(kicad_sch[\s\S]*?\(uuid "([^"]+)"\)', root).group(1)
    for name in GENERATED_SHEETS:
        source = next(folder.glob(f"*{name}.kicad_sch"))
        text = source.read_text(encoding="utf-8")
        # The sheet block in our root that points at this file: its uuid sits just before its Sheetname
        # and Sheetfile properties.
        block = re.search(r'\(uuid "([^"]+)"\)\s*\(property "Sheetname"(?:(?!\(property)[\s\S])*\(property "Sheetfile" "proto75-%s\.kicad_sch"' % name, root)
        sheet_path = f"/{root_uuid}/{block.group(1)}"
        text = re.sub(r'\(path "/[^"]*"', f'(path "{sheet_path}"', text)
        text = re.sub(r'\(project "[^"]*"', '(project "proto75"', text)
        text = add_part_fields(text)
        if name == "led-chain":
            # The placed power symbols (after lib_symbols) join the controller's switched LED supply.
            start = text.index("(symbol (lib_id")
            text = text[:start] + text[start:].replace(f'(property "Value" "{KBPLACER_POWER}"', f'(property "Value" "{LED_POWER}"')
        (PCB_DIR / f"proto75-{name}.kicad_sch").write_text(text, encoding="utf-8", newline="\n")


def point(x, y):
    return pcbnew.VECTOR2I_MM(*layout.kicad_xy(x, y))


def place_keys(board):
    """Moves every key part to its layout.py position. kbplacer numbers keys in layout.json order, the
    same order as layout.KEYS."""
    footprints = {footprint.GetReference(): footprint for footprint in board.GetFootprints()}
    for number, key in enumerate(layout.KEYS, start=1):
        switch = footprints[f"SW{number}"]
        delta = point(key.x, key.y) - switch.GetPosition()
        for prefix in ("SW", "D", "LED", "C"):
            footprints[f"{prefix}{number}"].Move(delta)
    for stabilizer in layout.STABILIZERS:
        number = layout.KEYS.index(stabilizer.key) + 1
        footprint = footprints[f"ST{number}"]
        footprint.SetPosition(point(stabilizer.key.x, stabilizer.key.y))
        if stabilizer.flipped:
            footprint.Rotate(footprint.GetPosition(), pcbnew.EDA_ANGLE(180, pcbnew.DEGREES_T))
    return footprints


def key_row(footprints, number):
    """Matrix row of key number n, read from its diode's cathode net (ROW0 to ROW5)."""
    return int(footprints[f"D{number}"].FindPadByNumber("1").GetNetname().removeprefix("ROW"))


def snake_leds(footprints):
    """LED n and C n go to the nth key in snake order: row 0 left to right, row 1 right to left, and so on.
    kbplacer chains LED1 to LED82 in matrix order, so moving the parts is enough."""
    rows = {}
    for number in range(1, KEY_COUNT + 1):
        rows.setdefault(key_row(footprints, number), []).append(number)
    order = []
    for row in sorted(rows):
        numbers = sorted(rows[row], key=lambda number: footprints[f"SW{number}"].GetPosition().x)
        order += numbers if row % 2 == 0 else numbers[::-1]
    for index, number in enumerate(order, start=1):
        target = footprints[f"SW{number}"].GetPosition()
        source = footprints[f"SW{index}"].GetPosition()
        for prefix in ("LED", "C"):
            footprint = footprints[f"{prefix}{index}"]
            footprint.SetPosition(target + footprint.GetPosition() - source)


def add_polygon(board, shape):
    chain = pcbnew.SHAPE_LINE_CHAIN()
    for x, y in shape.simplify(0.002).exterior.coords[:-1]:
        chain.Append(point(x, y))
    chain.SetClosed(True)
    outline = pcbnew.SHAPE_POLY_SET()
    outline.AddOutline(chain)
    graphic = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_POLY)
    graphic.SetPolyShape(outline)
    graphic.SetFilled(False)
    graphic.SetWidth(pcbnew.FromMM(EDGE_WIDTH))
    graphic.SetLayer(pcbnew.Edge_Cuts)
    board.Add(graphic)


def add_hole(board, reference, x, y, diameter):
    footprint = pcbnew.FOOTPRINT(board)
    footprint.SetReference(reference)
    footprint.Reference().SetVisible(False)
    footprint.Value().SetVisible(False)
    # No schematic symbol, so the board-only attribute keeps it out of the parity check and the BOM.
    footprint.SetBoardOnly(True)
    footprint.SetPosition(point(x, y))
    pad = pcbnew.PAD(footprint)
    pad.SetAttribute(pcbnew.PAD_ATTRIB_NPTH)
    pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
    size = pcbnew.FromMM(diameter)
    pad.SetSize(pcbnew.VECTOR2I(size, size))
    pad.SetDrillSize(pcbnew.VECTOR2I(size, size))
    pad.SetLayerSet(pad.UnplatedHoleMask())
    pad.SetPosition(point(x, y))
    footprint.Add(pad)
    board.Add(footprint)


def add_fiducials(board):
    for number, (x, y) in enumerate(FIDUCIALS, start=1):
        footprint = pcbnew.FootprintLoad(str(LIBRARY), "Fiducial_1mm_Mask2mm")
        footprint.SetFPID(pcbnew.LIB_ID("proto75", "Fiducial_1mm_Mask2mm"))
        footprint.SetReference(f"FID{number}")
        footprint.SetBoardOnly(True)
        footprint.SetPosition(point(x, y))
        board.Add(footprint)
        # Fiducials sit on the bottom with the parts (single-sided assembly).
        footprint.Flip(footprint.GetPosition(), pcbnew.FLIP_DIRECTION_TOP_BOTTOM)


def rename_led_power(board):
    """Moves the LED and cap pads from kbplacer's VCC net to LED_5V, matching the installed LED sheet."""
    power = pcbnew.NETINFO_ITEM(board, LED_POWER)
    board.Add(power)
    for pad in board.GetPads():
        if pad.GetNetname() == KBPLACER_POWER:
            pad.SetNet(power)
    board.Remove(board.FindNet(KBPLACER_POWER))


def hide_small_references(board):
    for footprint in board.GetFootprints():
        if not footprint.GetReference().startswith("SW"):
            footprint.Reference().SetVisible(False)


def build(layers):
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch)
        run_kbplacer(folder)
        install_sheets(folder)
        board = pcbnew.LoadBoard(str(folder / "proto75.kicad_pcb"))
    footprints = place_keys(board)
    snake_leds(footprints)
    rename_led_power(board)
    hide_small_references(board)
    add_polygon(board, layout.pcb_outline())
    for cut in layout.pcb_cuts():
        add_polygon(board, cut)
    for number, screw in enumerate(layout.screws(), start=1):
        add_hole(board, f"H{number}", screw.x, screw.y, (screw.spacer or screw.size) + 2 * layout.SPACER_CLEARANCE)
    add_fiducials(board)
    board.SetCopperLayerCount(layers)
    return board


def stackup(layers):
    """The (stackup ...) block: 1.6 mm FR4, white mask, black silkscreen, ENIG. pcbnew's Python API can't
    edit the stackup, so this goes into the saved file as text."""
    copper = [f'"{name}.Cu"' for name in ("F", *(f"In{i}" for i in range(1, layers - 1)), "B")]
    # Dielectrics fill the rest of the 1.6 mm. Four layers: prepreg, core, prepreg.
    dielectric = BOARD_THICKNESS - layers * COPPER_THICKNESS - 2 * MASK_THICKNESS
    dielectrics = [("core", dielectric)] if layers == 2 else [("prepreg", PREPREG_THICKNESS), ("core", dielectric - 2 * PREPREG_THICKNESS), ("prepreg", PREPREG_THICKNESS)]
    items = ['(layer "F.SilkS" (type "Top Silk Screen") (color "Black"))', '(layer "F.Paste" (type "Top Solder Paste"))', f'(layer "F.Mask" (type "Top Solder Mask") (color "White") (thickness {MASK_THICKNESS}))']
    for index, name in enumerate(copper):
        items.append(f'(layer {name} (type "copper") (thickness {COPPER_THICKNESS}))')
        if index < len(dielectrics):
            kind, thickness = dielectrics[index]
            items.append(f'(layer "dielectric {index + 1}" (type "{kind}") (thickness {thickness:.4g}) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))')
    items += [f'(layer "B.Mask" (type "Bottom Solder Mask") (color "White") (thickness {MASK_THICKNESS}))', '(layer "B.Paste" (type "Bottom Solder Paste"))', '(layer "B.SilkS" (type "Bottom Silk Screen") (color "Black"))']
    return "(stackup " + " ".join(items) + ' (copper_finish "ENIG") (dielectric_constraints no))'


def write_board(board, layers):
    board.Save(str(PCB_FILE))
    text = PCB_FILE.read_text(encoding="utf-8")
    text = re.sub(r"\n\t\t\(stackup\n[\s\S]*?\n\t\t\)\n", "\n", text)
    text = text.replace("\n\t(setup\n", f"\n\t(setup\n\t\t{stackup(layers)}\n", 1)
    PCB_FILE.write_text(text, encoding="utf-8", newline="\n")
    # A load and save puts the stackup in KiCad's own formatting.
    pcbnew.LoadBoard(str(PCB_FILE)).Save(str(PCB_FILE))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--layers", type=int, choices=(2, 4), default=2, help="copper layers (4 is the fallback if 2 can't be routed)")
    parser.add_argument("--force", action="store_true", help="overwrite the board even if it has parts or tracks this script didn't make")
    args = parser.parse_args()
    if not args.force:
        check_board_untouched()
    board = build(args.layers)
    write_board(board, args.layers)
    print(f"Wrote {PCB_FILE}: {len(board.GetFootprints())} footprints, {len(layout.pcb_cuts())} cuts, {args.layers} layers")


if __name__ == "__main__":
    main()
