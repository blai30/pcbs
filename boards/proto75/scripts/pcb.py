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
import uuid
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
# Fiducials in the plate frame, clear of the key parts. The third sits under the encoder, 3 mm from any copper.
FIDUCIALS = ((4.0, 2.0), (230.0, 2.0), (308.0, 116.2))
# Top fiducials (FID4 to FID6) for the encoder and the boot and reset buttons, spread corner to corner. Each sits
# under solid plate, 4 mm or more from any top copper.
TOP_FIDUCIALS = ((18.75, 96.0), (306.75, 19.25), (265.0, 117.25))
EDGE_WIDTH = 0.05
# MPN and LCSC fields for the sheet symbols, by footprint name (sockets by prefix). The order and the
# BOM read them from the schematic.
SHEET_PARTS = {
    "C_0402_1005Metric": ("CL05B104KO5NNNC", "C1525"),
    "D_SOD-123": ("1N4148W", "C81598"),
    "LED_MX_6028R": ("SK6812MINI-E", "C5149201"),
    "SW_MX_HS_CPG151101S11_": ("CPG151101S11", "C2803348"),
}
# The corner parts past the key grid: the encoder's push switch (matrix.json's "Knob") with its diode, and
# the Caps, Num, and Scroll Lock indicators with their caps, chained between LED14 (F13) and LED15 (Insert).
# The encoder is one two-unit symbol: unit A (A, B, C, mounting pins) on the controller sheet, unit B (the
# switch) on the key matrix sheet.
ENCODER = "SW83"
ENCODER_DIODE = "D83"
INDICATORS = (("LED83", "C83"), ("LED84", "C84"), ("LED85", "C85"))
ENCODER_SYMBOL = "RotaryEncoder_Switch_MP"
ENCODER_FOOTPRINT = "RotaryEncoder_Alps_EC11E-Switch_Vertical_H20mm"
# An EC11 with a 15 mm knurled 18-tooth shaft and a push switch. JLCPCB assembles it on the top (THT).
ENCODER_MPN = "PEC11R-4215K-S0024"
ENCODER_LCSC = "C7275025"
# The switch diode's x from the knob and its angle. It sits midway between the Num and Scroll windows.
ENCODER_DIODE_X = -10.5
ENCODER_DIODE_ANGLE = 0
# Each cap from its indicator, as x, y, angle in the plate frame.
INDICATOR_CAP_OFFSET = (-4.5, 0.0, -90)
# Labels on the chain wires into the first indicator and out of the last.
INDICATOR_LABELS = ("IND_DIN", "IND_DOUT")
SYMBOL_LIBRARY = BOARD_DIR / "lib" / "proto75.kicad_sym"


def check_board_untouched():
    if not PCB_FILE.exists():
        return
    text = PCB_FILE.read_text(encoding="utf-8")
    made = {f"{prefix}{number}" for prefix in ("SW", "D", "LED", "C") for number in range(1, KEY_COUNT + 1)}
    made |= {ENCODER, ENCODER_DIODE, *(reference for pair in INDICATORS for reference in pair)}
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


def sheet_block(root, name):
    """The uuid and sheet name of the root's sheet block for proto75-<name>.kicad_sch. Both sit just before
    its Sheetfile property."""
    block = re.search(r'\(uuid "([^"]+)"\)\s*\(property "Sheetname" "([^"]+)"(?:(?!\(property)[\s\S])*\(property "Sheetfile" "proto75-%s\.kicad_sch"' % name, root)
    return block.group(1), block.group(2)


def root_uuid(root):
    return re.search(r'\(kicad_sch[\s\S]*?\(uuid "([^"]+)"\)', root).group(1)


def stable_uuid(*names):
    """The corner parts' uuids, the same on every build so the board keeps its links to the sheets."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "proto75/" + "/".join(names)))


def at(x, y, angle=0):
    return f"(at {round(x, 4):g} {round(y, 4):g} {angle})"


def sch_property(name, value, x, y, hide=True):
    hidden = " (hide yes)" if hide else ""
    return f'(property "{name}" "{value}" {at(x, y)} (effects (font (size 1.27 1.27)){hidden}))'


def sch_symbol(lib_id, reference, value, footprint, x, y, pins, sheet_path, angle=0, unit=1, fields=()):
    """A placed symbol. fields are extra hidden (name, value) properties."""
    properties = [sch_property("Reference", reference, x, y - 5.08, hide=False), sch_property("Value", value, x, y + 5.08)]
    properties += [sch_property(name, text, x, y) for name, text in (("Footprint", footprint), *fields)]
    pin_list = " ".join(f'(pin "{pin}" (uuid "{stable_uuid(reference, str(unit), pin)}"))' for pin in pins)
    instance = f'(instances (project "proto75" (path "{sheet_path}" (reference "{reference}") (unit {unit}))))'
    return (f'(symbol (lib_id "{lib_id}") {at(x, y, angle)} (unit {unit}) (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no) (uuid "{stable_uuid(reference, str(unit))}")\n  '
            + "\n  ".join(properties) + f"\n  {pin_list}\n  {instance})")


def sch_power(kind, reference, x, y, sheet_path):
    """A power symbol: kind "VCC" (named LED_5V, like the LED chain's) or "GND"."""
    value = LED_POWER if kind == "VCC" else kind
    properties = [sch_property("Reference", reference, x, y), sch_property("Value", value, x, y + (-4.0 if kind == "VCC" else 4.0), hide=False)]
    return (f'(symbol (lib_id "power:{kind}") {at(x, y)} (unit 1) (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no) (uuid "{stable_uuid(reference)}")\n  '
            + "\n  ".join(properties) + f'\n  (pin "1" (uuid "{stable_uuid(reference, "1")}"))\n  (instances (project "proto75" (path "{sheet_path}" (reference "{reference}") (unit 1)))))')


def sch_wire(start, end):
    return f'(wire (pts (xy {round(start[0], 4):g} {round(start[1], 4):g}) (xy {round(end[0], 4):g} {round(end[1], 4):g})) (stroke (width 0) (type default)) (uuid "{stable_uuid("wire", str(start), str(end))}"))'


def sch_junction(point):
    return f'(junction (at {round(point[0], 4):g} {round(point[1], 4):g}) (diameter 0) (color 0 0 0 0) (uuid "{stable_uuid("junction", str(point))}"))'


def sch_label(name, point, angle=0):
    justify = "left" if angle in (0, 90) else "right"
    return f'(label "{name}" {at(*point, angle)} (effects (font (size 1.27 1.27)) (justify {justify} bottom)) (uuid "{stable_uuid("label", name, str(point))}"))'


def part_fields(footprint):
    mpn, lcsc = next(parts for prefix, parts in SHEET_PARTS.items() if footprint.startswith(prefix))
    return ("MPN", mpn), ("LCSC", lcsc)


def library_symbol(name):
    """A symbol from lib/proto75.kicad_sym, named the way a sheet's lib_symbols cache holds it."""
    text = SYMBOL_LIBRARY.read_text(encoding="utf-8")
    start = text.index(f'\t(symbol "{name}"\n')
    end = text.index("\n\t)\n", start) + 3
    return text[start:end].replace(f'(symbol "{name}"', f'(symbol "proto75:{name}"', 1)


def append_items(text, items, library=None):
    """Adds items before the sheet's closing parenthesis, and a symbol definition to its lib_symbols."""
    if library:
        text = text.replace("(lib_symbols", f"(lib_symbols\n{library_symbol(library)}", 1)
    text = text.rstrip()
    return text[:-1].rstrip() + "\n" + "\n".join(items) + "\n)\n"


def encoder_fields():
    return ("MPN", ENCODER_MPN), ("LCSC", ENCODER_LCSC)


def encoder_switch(x, y, sheet_path):
    """The encoder's push switch (S1, S2), unit 2 of the encoder symbol. Unit 1 (A, B, C, MP) is on the controller sheet."""
    return sch_symbol(f"proto75:{ENCODER_SYMBOL}", ENCODER, "EC11", f"proto75:{ENCODER_FOOTPRINT}", x, y, ("S1", "S2"), sheet_path,
                      unit=2, fields=encoder_fields())


def knob_matrix():
    """The encoder switch's matrix row and column."""
    return json.loads((PCB_DIR / "matrix.json").read_text(encoding="utf-8"))["Knob"]


def key_matrix_corner(text, sheet_path):
    """The encoder's push switch and its diode in the matrix grid's free slot (matrix.json's "Knob"), wired to the
    row and column lines the way kbplacer wires a key."""
    row, column = knob_matrix()
    column_x = float(re.search(r'\(global_label "COL%d" \(shape \w+\) \(at ([\d.]+)' % column, text).group(1))
    row_y = float(re.search(r'\(global_label "ROW%d" \(shape \w+\) \(at [\d.]+ ([\d.]+)' % row, text).group(1))
    # kbplacer's grid: switches 3.81 right of their column line and 12.7 above their row line, rows 20.32 apart.
    switch_x, switch_y = column_x + 3.81, row_y - 12.7
    first, second = (switch_x - 2.54, switch_y - 2.54), (switch_x + 2.54, switch_y + 2.54)
    diode_x, diode_y = second[0], row_y - 3.81
    # The column line starts at the next row's key (Insert, below the knob).
    column_top = (column_x, row_y + 5.08)
    items = [
        encoder_switch(switch_x, switch_y, sheet_path),
        sch_wire(first, (column_x, first[1])),
        sch_wire((column_x, first[1]), column_top),
        sch_junction(column_top),
        sch_symbol("Device:D_Small", ENCODER_DIODE, "D", "proto75:D_SOD-123", diode_x, diode_y, ("1", "2"), sheet_path,
                   angle=90, fields=part_fields("D_SOD-123")),
        sch_wire(second, (diode_x, diode_y - 2.54)),
        sch_wire((diode_x, diode_y + 2.54), (diode_x, row_y)),
        sch_junction((diode_x, row_y)),
    ]
    return append_items(text, items, library=ENCODER_SYMBOL)


def led_chain_corner(text, sheet_path):
    """The indicators between LED14 and LED15: the wire from LED14's DOUT to LED15's DIN becomes two labels, and
    the indicators sit in their own row below the caps, each with its own cap."""
    led = re.search(r'\(symbol \(lib_id "LED:SK6812MINI-E"\) \(at ([\d.]+) ([\d.]+) 0\)[^\n]*\n\s*\(property "Reference" "LED14"', text)
    data_out = (float(led.group(1)) + 7.62, float(led.group(2)))
    for wire in re.finditer(r'\(wire \(pts\s*\(xy ([\d.]+) ([\d.]+)\)\s*\(xy ([\d.]+) ([\d.]+)\)\)[^\n]*\n?', text):
        ends = [(float(wire.group(1)), float(wire.group(2))), (float(wire.group(3)), float(wire.group(4)))]
        if any(abs(x - data_out[0]) < 1e-3 and abs(y - data_out[1]) < 1e-3 for x, y in ends):
            break
    else:
        sys.exit("No wire from LED14's DOUT in the LED chain sheet")
    data_in = next(end for end in ends if abs(end[0] - data_out[0]) > 1e-3 or abs(end[1] - data_out[1]) > 1e-3)
    text = text[:wire.start()] + text[wire.end():]
    first_label, last_label = INDICATOR_LABELS
    items = [sch_label(first_label, data_out), sch_label(last_label, data_in, 180)]
    power = max(int(number) for number in re.findall(r'"#PWR(\d+)"', text)) + 1
    # kbplacer's LED spacing, in a row below its caps.
    x0, y = 46.355, 241.3
    items.append(f'(text "Caps, Num, and Scroll Lock indicators, chained between LED14 (F13) and LED15 (Insert)" (exclude_from_sim no) {at(x0 - 7.62, y - 15.24)} (effects (font (size 1.27 1.27)) (justify left bottom)) (uuid "{stable_uuid("text", "indicators")}"))')
    for index, (led_reference, cap_reference) in enumerate(INDICATORS):
        x = x0 + 24.13 * index
        cap_y = y + 20.32
        items += [
            sch_symbol("LED:SK6812MINI-E", led_reference, "SK6812MINI-E", "proto75:LED_MX_6028R", x, y, ("1", "2", "3", "4"), sheet_path,
                       fields=part_fields("LED_MX_6028R")),
            sch_power("VCC", f"#PWR{power}", x, y - 8.89, sheet_path),
            sch_wire((x, y - 7.62), (x, y - 8.89)),
            sch_power("GND", f"#PWR{power + 1}", x, y + 8.89, sheet_path),
            sch_wire((x, y + 7.62), (x, y + 8.89)),
            sch_symbol("Device:C", cap_reference, "C", "proto75:C_0402_1005Metric", x, cap_y, ("1", "2"), sheet_path,
                       fields=part_fields("C_0402_1005Metric")),
            sch_power("VCC", f"#PWR{power + 2}", x, cap_y - 5.08, sheet_path),
            sch_wire((x, cap_y - 3.81), (x, cap_y - 5.08)),
            sch_power("GND", f"#PWR{power + 3}", x, cap_y + 5.08, sheet_path),
            sch_wire((x, cap_y + 3.81), (x, cap_y + 5.08)),
        ]
        power += 4
        if index:
            items.append(sch_wire((x - 24.13 + 7.62, y), (x - 7.62, y)))
    items += [sch_label(first_label, (x0 - 7.62, y), 180), sch_label(last_label, (x0 + 24.13 * (len(INDICATORS) - 1) + 7.62, y))]
    return append_items(text, items)


def install_sheets(folder):
    """Copies kbplacer's two generated sheets into pcb/ under the proto75- names, with their symbol
    instance paths pointed at our root sheet's sheet blocks, and adds the corner parts."""
    root = ROOT_SHEET.read_text(encoding="utf-8")
    corners = {"key-matrix": key_matrix_corner, "led-chain": led_chain_corner}
    for name in GENERATED_SHEETS:
        source = next(folder.glob(f"*{name}.kicad_sch"))
        text = source.read_text(encoding="utf-8")
        sheet_path = f"/{root_uuid(root)}/{sheet_block(root, name)[0]}"
        text = re.sub(r'\(path "/[^"]*"', f'(path "{sheet_path}"', text)
        text = re.sub(r'\(project "[^"]*"', '(project "proto75"', text)
        text = add_part_fields(text)
        if name == "led-chain":
            # The placed power symbols (after lib_symbols) join the controller's switched LED supply.
            start = text.index("(symbol (lib_id")
            text = text[:start] + text[start:].replace(f'(property "Value" "{KBPLACER_POWER}"', f'(property "Value" "{LED_POWER}"')
        text = corners[name](text, sheet_path)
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
    """Three on each side (both sides are assembled): FID1 to FID3 on the bottom, FID4 to FID6 on the top."""
    spots = [(spot, True) for spot in FIDUCIALS] + [(spot, False) for spot in TOP_FIDUCIALS]
    for number, ((x, y), bottom) in enumerate(spots, start=1):
        footprint = pcbnew.FootprintLoad(str(LIBRARY), "Fiducial_1mm_Mask2mm")
        footprint.SetFPID(pcbnew.LIB_ID("proto75", "Fiducial_1mm_Mask2mm"))
        footprint.SetReference(f"FID{number}")
        footprint.SetBoardOnly(True)
        footprint.SetPosition(point(x, y))
        board.Add(footprint)
        if bottom:
            footprint.Flip(footprint.GetPosition(), pcbnew.FLIP_DIRECTION_TOP_BOTTOM)


def rename_led_power(board):
    """Moves the LED and cap pads from kbplacer's VCC net to LED_5V, matching the installed LED sheet."""
    power = pcbnew.NETINFO_ITEM(board, LED_POWER)
    board.Add(power)
    for pad in board.GetPads():
        if pad.GetNetname() == KBPLACER_POWER:
            pad.SetNet(power)
    board.Remove(board.FindNet(KBPLACER_POWER))


def board_net(board, name):
    net = board.FindNet(name)
    if net is None:
        net = pcbnew.NETINFO_ITEM(board, name)
        board.Add(net)
    return net


def connect(footprint, pad_number, net):
    for pad in footprint.Pads():
        if pad.GetNumber() == pad_number:
            pad.SetNet(net)


def add_corner_parts(board):
    """The corner parts on the board: the encoder on top with its shaft on layout.KNOB, turned 180 degrees so
    A, B, and C face the right edge, its switch diode, and each indicator centered on its window, facing like
    the key LEDs, with its cap. Pads get the generated sheets' nets. The encoder's A, B, C, and mounting pins
    join the controller's nets when the controller is added."""
    root = ROOT_SHEET.read_text(encoding="utf-8")
    matrix_block, matrix_name = sheet_block(root, "key-matrix")
    chain_block, chain_name = sheet_block(root, "led-chain")

    def add(name, reference, value, block, sheet_name, sheet_file, unit, x, y, angle, bottom=True):
        footprint = pcbnew.FootprintLoad(str(LIBRARY), name)
        footprint.SetFPID(pcbnew.LIB_ID("proto75", name))
        footprint.SetReference(reference)
        footprint.SetValue(value)
        footprint.SetPath(pcbnew.KIID_PATH(f"/{block}/{stable_uuid(reference, str(unit))}"))
        footprint.SetSheetname(sheet_name)
        footprint.SetSheetfile(sheet_file)
        footprint.SetPosition(point(x, y))
        board.Add(footprint)
        if bottom:
            footprint.Flip(footprint.GetPosition(), pcbnew.FLIP_DIRECTION_TOP_BOTTOM)
        footprint.SetOrientationDegrees(angle)
        return footprint

    matrix = (matrix_block, matrix_name, "proto75-key-matrix.kicad_sch")
    chain = (chain_block, chain_name, "proto75-led-chain.kicad_sch")
    knob_x, knob_y = layout.KNOB
    encoder = add(ENCODER_FOOTPRINT, ENCODER, "EC11", *matrix, 2, knob_x, knob_y, 180, bottom=False)
    for name, value in encoder_fields():
        encoder.SetField(name, value)
        encoder.GetField(name).SetVisible(False)
    # The footprint's origin is pin A. The shaft is midway between the mounting pins.
    lugs = [pad.GetPosition() for pad in encoder.Pads() if pad.GetNumber() == "MP"]
    encoder.Move(point(knob_x, knob_y) - pcbnew.VECTOR2I((lugs[0].x + lugs[1].x) // 2, (lugs[0].y + lugs[1].y) // 2))
    diode_y = (layout.INDICATOR_YS[1] + layout.INDICATOR_YS[2]) / 2
    diode = add("D_SOD-123", ENCODER_DIODE, "D", *matrix, 1, knob_x + ENCODER_DIODE_X, diode_y, ENCODER_DIODE_ANGLE)
    row, column = knob_matrix()
    connect(encoder, "S1", board_net(board, f"COL{column}"))
    connect(encoder, "S2", board_net(board, f"Net-({ENCODER_DIODE}-A)"))
    connect(diode, "2", board_net(board, f"Net-({ENCODER_DIODE}-A)"))
    connect(diode, "1", board_net(board, f"ROW{row}"))

    footprints = {footprint.GetReference(): footprint for footprint in board.GetFootprints()}
    # The chain into the first indicator and out of the last. Pads: 1 GND, 2 DIN, 3 VDD, 4 DOUT.
    first_label, last_label = INDICATOR_LABELS
    outputs = [f"Net-({led_reference}-DOUT)" for led_reference, _ in INDICATORS[:-1]] + [f"/{chain_name}/{last_label}"]
    data = board_net(board, f"/{chain_name}/{first_label}")
    connect(footprints["LED14"], "4", data)
    x, y, angle = INDICATOR_CAP_OFFSET
    for (led_reference, cap_reference), indicator_y, output in zip(INDICATORS, layout.INDICATOR_YS, outputs):
        led = add("LED_MX_6028R", led_reference, "SK6812MINI-E", *chain, 1, layout.INDICATOR_X, indicator_y, footprints["LED14"].GetOrientationDegrees())
        cap = add("C_0402_1005Metric", cap_reference, "C", *chain, 1, layout.INDICATOR_X + x, indicator_y + y, angle)
        connect(led, "2", data)
        data = board_net(board, output)
        connect(led, "4", data)
        for part, power_pad, ground_pad in ((led, "3", "1"), (cap, "1", "2")):
            connect(part, power_pad, board_net(board, LED_POWER))
            connect(part, ground_pad, board_net(board, "GND"))
    connect(footprints["LED15"], "2", data)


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
    add_corner_parts(board)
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
