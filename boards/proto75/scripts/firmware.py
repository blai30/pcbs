"""Writes the Proto75 firmware's generated layouts: the RGB matrix and key layouts in firmware/keyboard.json and the
keymap in firmware/proto75-via.json. Reads layout.py, pcb/matrix.json, and the LED chain in pcb/proto75.kicad_pcb
(never saves the board). Run from the repo root with KiCad's Python:

    "C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/scripts/firmware.py
"""

import json
import math
import sys
from pathlib import Path

import pcbnew

BOARD_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BOARD_DIR))
import layout  # noqa: E402

PCB_FILE = BOARD_DIR / "pcb" / "proto75.kicad_pcb"
MATRIX_FILE = BOARD_DIR / "pcb" / "matrix.json"
KEYBOARD_JSON = BOARD_DIR / "firmware" / "keyboard.json"
VIA_JSON = BOARD_DIR / "firmware" / "proto75-via.json"

# The LED footprint's data pads.
DIN_PAD = "2"
DOUT_PAD = "4"
# An LED belongs to the key or indicator whose LED window center is this close to it.
MATCH_TOLERANCE = 0.05
# QMK's RGB matrix coordinate range.
QMK_WIDTH = 224
QMK_HEIGHT = 64
LED_FLAG_MODIFIER = 1
LED_FLAG_KEYLIGHT = 4
LED_FLAG_INDICATOR = 8
# Keys flagged as modifiers.
MODIFIERS = {"Esc", "Backspace", "Tab", "Caps Lock", "Enter", "Shift", "Right Shift", "Ctrl", "Win", "Alt", "Right Alt", "Fn", "Right Ctrl"}
# The knob's push switch in matrix.json. It sits where a key above Insert would.
KNOB = "Knob"
# Caps, Num, and Scroll Lock, in layout.INDICATOR_YS order.
INDICATOR_NAMES = ("Caps indicator", "Num indicator", "Scroll indicator")
# KLE positions snap to quarter units.
KLE_STEP = 0.25
# The VIA legend slot that holds the key name (or e0 for the encoder): the center.
VIA_CENTER_LEGEND = 9
INDENT = 4
# Containers longer than this on one line get split.
MAX_INLINE = 100


def read_matrix():
    with open(MATRIX_FILE, encoding="utf-8") as file:
        return json.load(file)


def led_chain(board):
    """Each LED's position in layout coordinates, in data order (DIN to DOUT from the LED nothing drives)."""
    leds = {footprint.GetReference(): footprint for footprint in board.GetFootprints() if footprint.GetReference().startswith("LED")}

    def net(reference, pad):
        return leds[reference].FindPadByNumber(pad).GetNetname()

    driven = {net(reference, DOUT_PAD) for reference in leds}
    by_input = {net(reference, DIN_PAD): reference for reference in leds}
    starts = [reference for reference in leds if net(reference, DIN_PAD) not in driven]
    if len(starts) != 1:
        sys.exit(f"Expected one LED chain start, found {starts}")
    chain = [starts[0]]
    while net(chain[-1], DOUT_PAD) in by_input and len(chain) <= len(leds):
        chain.append(by_input[net(chain[-1], DOUT_PAD)])
    if len(chain) != len(leds):
        sys.exit(f"The LED chain reaches {len(chain)} of {len(leds)} LEDs")
    positions = []
    for reference in chain:
        position = leds[reference].GetPosition()
        positions.append((pcbnew.ToMM(position.x) - layout.KICAD_ORIGIN[0], layout.KICAD_ORIGIN[1] - pcbnew.ToMM(position.y)))
    return positions


def led_targets():
    """Each LED window's center by what it lights: the key names, then the indicators."""
    targets = {key.name: (key.x, key.y + layout.LED_OFFSET) for key in layout.KEYS}
    for name, y in zip(INDICATOR_NAMES, layout.INDICATOR_YS):
        targets[name] = (layout.INDICATOR_X, y)
    return targets


def chain_names(positions):
    """What each LED in the chain lights, in data order."""
    names = []
    targets = led_targets()
    for x, y in positions:
        matches = [name for name, (target_x, target_y) in targets.items() if math.hypot(x - target_x, y - target_y) <= MATCH_TOLERANCE]
        if len(matches) != 1:
            sys.exit(f"The LED at ({x:.2f}, {y:.2f}) matches {matches}")
        names.append(matches[0])
    return names


def rgb_layout(names, matrix):
    """The rgb_matrix.layout entries in chain order, with x and y scaled to QMK's range (y grows toward the front)."""
    targets = led_targets()
    xs = [targets[name][0] for name in names]
    ys = [targets[name][1] for name in names]
    left, right, front, back = min(xs), max(xs), min(ys), max(ys)
    entries = []
    for name in names:
        x, y = targets[name]
        entry = {"matrix": matrix[name]} if name in matrix else {}
        entry["x"] = round((x - left) * QMK_WIDTH / (right - left))
        entry["y"] = round((back - y) * QMK_HEIGHT / (back - front))
        if name in INDICATOR_NAMES:
            entry["flags"] = LED_FLAG_INDICATOR
        elif name in MODIFIERS:
            entry["flags"] = LED_FLAG_MODIFIER
        else:
            entry["flags"] = LED_FLAG_KEYLIGHT
        entries.append(entry)
    return entries


def snap(value):
    return round(value / KLE_STEP) * KLE_STEP


def key_units(key):
    """A key's top-left corner in KLE units, with the top row at 0."""
    return snap(key.left / layout.UNIT), snap((layout.AREA_DEPTH - key.bottom) / layout.UNIT - 1)


def key_layout(matrix):
    """The LAYOUT entries in matrix order, the knob's push switch included."""
    entries = []
    for key in layout.KEYS:
        x, y = key_units(key)
        entry = {"label": key.name, "matrix": matrix[key.name], "x": x, "y": y}
        if key.units != 1:
            entry["w"] = key.units
        entries.append(entry)
    knob_x, _ = key_units(layout.KEY["Insert"])
    entries.append({"label": KNOB, "matrix": matrix[KNOB], "x": knob_x, "y": 0.0})
    return sorted(entries, key=lambda entry: entry["matrix"])


def via_keymap(keys):
    """The VIA keymap as KLE rows, one per key top edge. Each legend is "row,col" with the key name (or e0 for the
    knob, its encoder) in the center."""
    rows = {}
    for entry in keys:
        rows.setdefault(entry["y"], []).append(entry)
    keymap = []
    row_y = 0.0
    for y in sorted(rows):
        row = []
        props = {"y": y - row_y} if y != row_y else {}
        x = 0.0
        for entry in sorted(rows[y], key=lambda entry: entry["x"]):
            if entry["x"] != x:
                props["x"] = entry["x"] - x
            width = entry.get("w", 1)
            if width != 1:
                props["w"] = width
            if props:
                row.append(props)
                props = {}
            legends = ["%d,%d" % tuple(entry["matrix"])] + [""] * VIA_CENTER_LEGEND
            legends[VIA_CENTER_LEGEND] = "e0" if entry["label"] == KNOB else entry["label"]
            row.append("\n".join(legends))
            x = entry["x"] + width
        keymap.append(row)
        row_y = y + 1
    return keymap


def generate(board):
    """The generated sections: (rgb_matrix layout, LAYOUT keys, VIA keymap)."""
    matrix = read_matrix()
    keys = key_layout(matrix)
    return rgb_layout(chain_names(led_chain(board)), matrix), keys, via_keymap(keys)


def _flat(value):
    if isinstance(value, dict):
        return all(_flat(item) and not isinstance(item, dict) for item in value.values())
    if isinstance(value, list):
        return all(not isinstance(item, (dict, list)) for item in value)
    return True


def dump(value, indent=0):
    """JSON the way keyboard.json is written: containers of plain values on one line when they fit."""
    inline = json.dumps(value, ensure_ascii=False, separators=(", ", ": "))
    if not isinstance(value, (dict, list)) or (_flat(value) and len(inline) <= MAX_INLINE):
        return inline
    inner = " " * (indent + INDENT)
    if isinstance(value, dict):
        items = [f"{inner}{json.dumps(key)}: {dump(item, indent + INDENT)}" for key, item in value.items()]
        opening, closing = "{", "}"
    else:
        items = [f"{inner}{dump(item, indent + INDENT)}" for item in value]
        opening, closing = "[", "]"
    return opening + "\n" + ",\n".join(items) + "\n" + " " * indent + closing


def write(path, data):
    path.write_text(dump(data) + "\n", encoding="utf-8", newline="\n")


def write_files(board):
    rgb, keys, keymap = generate(board)
    keyboard = json.loads(KEYBOARD_JSON.read_text(encoding="utf-8"))
    keyboard["rgb_matrix"]["layout"] = rgb
    keyboard["layouts"] = {"LAYOUT": {"layout": keys}}
    write(KEYBOARD_JSON, keyboard)
    via = json.loads(VIA_JSON.read_text(encoding="utf-8"))
    via["layouts"] = {"keymap": keymap}
    write(VIA_JSON, via)


if __name__ == "__main__":
    write_files(pcbnew.LoadBoard(str(PCB_FILE)))
    print("firmware: wrote", KEYBOARD_JSON.name, "and", VIA_JSON.name)
