"""Checks scripts/firmware.py. Run from the repo root with KiCad's Python:

    "C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/test_firmware.py
"""

import json
import os
import sys

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "scripts"))
import firmware  # noqa: E402
import layout  # noqa: E402

BOARD = pcbnew.LoadBoard(str(firmware.PCB_FILE))
RGB_LAYOUT, KEY_LAYOUT, VIA_KEYMAP = firmware.generate(BOARD)
with open(firmware.MATRIX_FILE, encoding="utf-8") as file:
    MATRIX = json.load(file)


def close(actual, expected, tolerance=0.01):
    assert abs(actual - expected) <= tolerance, "%.4f != %.4f" % (actual, expected)


def test_rgb_layout():
    assert len(RGB_LAYOUT) == 85
    assert RGB_LAYOUT[0] == {"matrix": [0, 0], "x": 0, "y": RGB_LAYOUT[0]["y"], "flags": 1}
    assert RGB_LAYOUT[13]["matrix"] == [0, 13]
    for index in (14, 15, 16):
        assert RGB_LAYOUT[index]["flags"] == 8
        assert "matrix" not in RGB_LAYOUT[index]
    assert RGB_LAYOUT[17]["matrix"] == MATRIX["Insert"]
    xs = [entry["x"] for entry in RGB_LAYOUT]
    ys = [entry["y"] for entry in RGB_LAYOUT]
    assert (min(xs), max(xs), min(ys), max(ys)) == (0, 224, 0, 64)
    # Caps, Num, and Scroll from the back: Caps sits highest (smallest y).
    assert RGB_LAYOUT[14]["y"] < RGB_LAYOUT[15]["y"] < RGB_LAYOUT[16]["y"]
    lit = [tuple(entry["matrix"]) for entry in RGB_LAYOUT if "matrix" in entry]
    assert len(lit) == len(set(lit)) == 82
    assert set(lit) == {tuple(position) for name, position in MATRIX.items() if name != firmware.KNOB}
    flags = {tuple(entry["matrix"]): entry["flags"] for entry in RGB_LAYOUT if "matrix" in entry}
    assert flags[tuple(MATRIX["Space"])] == 4
    assert flags[tuple(MATRIX["Right Shift"])] == 1


def test_key_layout():
    assert len(KEY_LAYOUT) == 83
    positions = [tuple(entry["matrix"]) for entry in KEY_LAYOUT]
    assert positions == sorted(positions)
    assert set(positions) == {tuple(position) for position in MATRIX.values()}
    by_label = {entry["label"]: entry for entry in KEY_LAYOUT}
    assert by_label["Esc"] == {"label": "Esc", "matrix": [0, 0], "x": 0.0, "y": 0.0}
    assert by_label[firmware.KNOB] == {"label": firmware.KNOB, "matrix": [0, 14], "x": 15.5, "y": 0.0}
    assert by_label["Space"]["w"] == 6.25
    assert by_label["Caps Lock"]["w"] == 1.75


def test_via_keymap():
    parsed = {key.name: key for key in layout.parse_kle(VIA_KEYMAP)}
    assert len(parsed) == 83
    for key in layout.KEYS:
        close(parsed[key.name].left, key.left)
        close(parsed[key.name].bottom, key.bottom)
        assert parsed[key.name].units == key.units
    knob = parsed["e0"]
    close(knob.left, layout.KEY["Insert"].left)
    close(knob.bottom, layout.KEY["Esc"].bottom)
    legends = [item for row in VIA_KEYMAP for item in row if isinstance(item, str)]
    for legend in legends:
        lines = legend.split("\n")
        assert len(lines) == 10
        name = firmware.KNOB if lines[9] == "e0" else lines[9]
        assert lines[0] == "%d,%d" % tuple(MATRIX[name])


def test_dump():
    text = firmware.dump({"a": [1, 2], "b": {"c": {"d": True}}, "e": [{"f": "\u2191"}]})
    assert text == '{\n    "a": [1, 2],\n    "b": {\n        "c": {"d": true}\n    },\n    "e": [\n        {"f": "\u2191"}\n    ]\n}'
    # Scalars stay inline however long they are.
    long = {"a": "x" * 150}
    assert json.loads(firmware.dump(long)) == long


def test_files_current():
    with open(firmware.KEYBOARD_JSON, encoding="utf-8") as file:
        keyboard = json.load(file)
    assert keyboard["rgb_matrix"]["layout"] == RGB_LAYOUT
    assert keyboard["layouts"]["LAYOUT"]["layout"] == KEY_LAYOUT
    with open(firmware.VIA_JSON, encoding="utf-8") as file:
        assert json.load(file)["layouts"]["keymap"] == VIA_KEYMAP
    # The generator writes exactly what's committed (formatting included).
    for path in (firmware.KEYBOARD_JSON, firmware.VIA_JSON):
        with open(path, encoding="utf-8", newline="") as file:
            text = file.read()
        assert text == firmware.dump(json.loads(text)) + "\n", path


for name, test in sorted(globals().items()):
    if name.startswith("test_"):
        test()
        print("ok", name)
