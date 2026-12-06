"""Checks layout.py. Run from the repo root with KiCad's Python (it has shapely):

    "C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/test_layout.py
"""

import math
import os
import re
import sys

from shapely import LineString, Point, unary_union

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import layout  # noqa: E402

VALUES = layout.DEFAULTS
DERIVED = layout.derive(VALUES)


def close(actual, expected, tolerance=0.01):
    assert abs(actual - expected) <= tolerance, "%.4f != %.4f" % (actual, expected)


def test_keys():
    assert len(layout.KEYS) == 82
    close(layout.AREA_WIDTH, 314.325)
    close(layout.AREA_DEPTH, 123.825)
    for name, x, y, units in (("Esc", 9.525, 114.3, 1), ("Space", 130.969, 14.288, 6.25), ("Right Shift", 250.031, 33.338, 1.75), ("Caps Lock", 11.906, 52.388, 1.75), ("\u2191", 280.988, 28.575, 1)):
        key = layout.KEY[name]
        close(key.x, x)
        close(key.y, y)
        assert key.units == units, (name, key.units)


def test_stabilizers():
    assert {stabilizer.key.name for stabilizer in layout.STABILIZERS} == {"Backspace", "Enter", "Shift", "Space"}
    for stabilizer in layout.STABILIZERS:
        assert stabilizer.flipped == (stabilizer.key.name == "Space")
        big = [y for _, y, diameter in stabilizer.holes() if diameter > 3.5]
        # The big holes (and the wire) sit behind the switch only on the flipped spacebar.
        assert all((y > stabilizer.key.y) == stabilizer.flipped for y in big)


def test_screws_hidden():
    keepouts = layout.housing_keepouts()
    for screw in layout.SCREWS:
        key = layout.screw_key(screw)
        assert key.inside_skirt().contains(screw.head_disk()), screw.name
        assert screw.head_disk().distance(keepouts) >= 0.5, screw.name


def test_screw_holes():
    cutouts = unary_union(layout.key_cutouts())
    edge = layout.plate_outline().exterior
    for screw in layout.SCREWS:
        assert screw.hole().distance(cutouts) >= layout.MIN_HOLE_WEB - 1e-6, screw.name
        assert screw.hole().distance(edge) >= layout.MIN_HOLE_WEB, screw.name


def test_spacebar_screws():
    left, right = (next(screw for screw in layout.SCREWS if screw.name == name) for name in ("Space left", "Space right"))
    space = layout.KEY["Space"]
    close(space.x - left.x, right.x - space.x)
    assert right.x - left.x > 80
    # In front of the switch line, away from the wire behind it.
    assert left.y < space.y


def test_tab_screw_is_optional():
    assert [screw.name for screw in layout.screws()] == ["Space left", "Space right", "Right Shift"]


def test_plate_one_piece():
    outline = layout.plate_outline()
    assert outline.is_valid and outline.geom_type == "Polygon"
    for cuts in (layout.default_cuts(), layout.default_cuts() + layout.row_cuts()):
        plate = outline.difference(unary_union(layout.plate_holes() + cuts))
        assert plate.geom_type == "Polygon", plate.geom_type
        assert all(outline.contains(hole) for hole in layout.plate_holes() + cuts)


def test_default_cuts_meet_jlc():
    holes = unary_union(layout.plate_holes())
    edge = layout.plate_outline().exterior
    for cut in layout.default_cuts():
        assert cut.distance(holes) >= layout.MIN_SLOT_WEB, cut.centroid
        assert cut.distance(edge) >= layout.MIN_SLOT_WEB, cut.centroid


def test_row_cuts():
    holes = unary_union(layout.plate_holes())
    cuts = layout.row_cuts()
    assert len(cuts) > 10
    for cut in cuts:
        assert cut.distance(holes) >= layout.ROW_CUT_CLEARANCE - 1e-6, cut.centroid


def test_tabs_and_pads():
    tabs = layout.tabs()
    assert len(tabs) == 13
    pcb = layout.pcb_outline()
    for (_, tab), pad in zip(tabs, layout.pads()):
        assert pad.difference(tab).area < 1e-6
        # Front pads may overhang the PCB edge slightly because they sit on the ledge above it.
        assert pad.intersection(pcb).area <= 0.05 * pad.area
        assert pad.distance(layout.plate_main()) >= 0
    # The pad pockets' corners (pad corner plus PadClearance) are CNC-cuttable.
    assert layout.PAD_CORNER + VALUES["PadClearance"] >= 1.5


def test_pcb_outline():
    outline = layout.pcb_outline()
    x0, y0, x1, y1 = outline.bounds
    close(x0, -layout.PCB_SIDE_MARGIN)
    close(x1, layout.AREA_WIDTH + layout.PCB_SIDE_MARGIN)
    # Every bottom-side part keeps 5 mm to the front and back edges.
    close(min(key.y for key in layout.KEYS) - layout.PART_REACH_SOUTH - y0, layout.PART_EDGE_CLEARANCE)
    close(y1 - max(key.y for key in layout.KEYS) - layout.PART_REACH_NORTH, layout.PART_EDGE_CLEARANCE)
    close(y0, -2.075)
    close(y1, 125.63)


def test_cavity():
    x0, y0, x1, y1 = layout.cavity_bounds()
    for outline in (layout.plate_main(), layout.pcb_outline()):
        ox0, oy0, ox1, oy1 = outline.bounds
        assert x0 <= ox0 and y0 <= oy0 and x1 >= ox1 and y1 >= oy1
    close(y0, layout.pcb_outline().bounds[1])
    close(x0, layout.plate_main().bounds[0])


def test_stack():
    close(DERIVED["Compressed"], 1.8)
    close(DERIVED["LedgeDepth"], 2.8)
    close(DERIVED["ClampHeight"], 1.2)
    close(DERIVED["SocketDepth"], 8.45)
    close(DERIVED["FloorDepth"], 11.65)


def test_pad_squeeze_both_plates():
    # The bottom pad fills the pocket floor to the plate bottom. PC is 0.1 mm thinner than the FR4 the case is sized for.
    pocket_floor = DERIVED["LedgeDepth"] + VALUES["PadPocketDepth"]
    for thickness in (1.5, 1.6):
        squeeze = 1 - (pocket_floor - thickness) / VALUES["PadThickness"]
        assert 0.2 <= squeeze <= 0.3, (thickness, squeeze)


def test_top_material_over_pads():
    assert VALUES["TopAbovePlate"] - DERIVED["ClampHeight"] - VALUES["PadPocketDepth"] >= 1.5


def test_case_size():
    close(DERIVED["CaseWidth"], 335.825)
    # The top front edge is FrontHeight at case Y 0.
    _, y, z = layout.to_case(VALUES, 0, DERIVED["FrontFace"], VALUES["TopAbovePlate"])
    close(y, 0)
    close(z, VALUES["FrontHeight"])
    # The floor at the PCB cavity's front edge keeps FloorMin.
    _, _, z = layout.to_case(VALUES, 0, layout.cavity_bounds()[1] - VALUES["PlateClearance"], -DERIVED["FloorDepth"])
    assert z >= VALUES["FloorMin"], z


def test_hooks():
    assert DERIVED["HookZ"] > VALUES["FrontHeight"]
    assert DERIVED["UsbCenterZ"] + VALUES["UsbOpeningHeight"] / 2 <= DERIVED["HookZ"] - 1.0 + 1e-9
    xs = layout.hook_xs(VALUES)
    center = layout.AREA_WIDTH / 2
    assert len(xs) == 4 and min(abs(x - center) for x in xs) > 30
    # The back band starts on the straight sides, in front of the back corners' rounds.
    assert layout.AREA_DEPTH < layout.BACK_BAND_Y < DERIVED["BackFace"] - VALUES["CornerRadius"]
    # The junction round fits in the drape band, and the shell's matching round stays a real radius.
    assert VALUES["ShellClearance"] < layout.JUNCTION_RADIUS < VALUES["ShellThickness"] + VALUES["ShellClearance"]


def test_daughterboard():
    assert layout.DAUGHTERBOARD in layout.DAUGHTERBOARDS
    for name, board in layout.DAUGHTERBOARDS.items():
        x0, y0, x1, y1 = board.outline().bounds
        close(x1 - x0, board.width)
        close(y1 - y0, board.depth)
    c5 = layout.DAUGHTERBOARDS["C5"]
    close(c5.width, 18.0)
    close(c5.depth, 16.5)
    assert sorted(c5.holes) == [(-7.0, -6.25), (-7.0, 6.25), (7.0, -6.25), (7.0, 6.25)]
    # test_both_daughterboards switches the board at runtime, so derive here instead of using DERIVED.
    derived = layout.derive(VALUES)
    board = layout.daughterboard()
    x, y = layout.board_center(VALUES)
    close(x + board.usb_offset, derived["CaseWidth"] / 2)
    front = y - board.depth / 2
    # It sits below the floor, clear of the PCB.
    assert derived["BoardTopZ"] + board.tall <= layout.floor_z(VALUES, front)
    assert derived["BoardFloorZ"] >= VALUES["FloorMin"]
    assert derived["BoardFloorZ"] - board.screw_depth + VALUES["BoardPostHeight"] >= 1.5
    # BoardStepY is the board's center line where it meets the back step's plane.
    close(layout.to_case(VALUES, 0, derived["BoardStepY"], derived["HookW"] - VALUES["ShellClearance"])[1], y, 1e-6)
    # The pocket's back wall stays in front of the back wall's inner face (ShellThickness + ShellClearance in from
    # the back face) down to 1.5 mm under the back step, so the wall above the USB-C opening stays whole.
    step = derived["HookW"] - VALUES["ShellClearance"]
    inner = derived["BackFace"] - VALUES["ShellThickness"] - VALUES["ShellClearance"]
    assert y + board.depth / 2 + layout.BOARD_CLEARANCE <= layout.to_case(VALUES, 0, inner, step - 1.5)[1] - 0.1, board.name
    # The pocket opens up through the back wall, so every back pad pocket keeps a 1.5 mm wall to it.
    pocket_left = x - derived["PlateX0"] - board.width / 2 - layout.BOARD_CLEARANCE
    pocket_right = pocket_left + board.width + 2 * layout.BOARD_CLEARANCE
    half = layout.PAD_SIZE[0] / 2 + VALUES["PadClearance"] + 1.5
    assert all(tab_x + half <= pocket_left or tab_x - half >= pocket_right for tab_x in layout.BACK_TABS)


def test_j1_and_controller_zone():
    x0, y0, x1, y1 = layout.CONTROLLER_ZONE
    x, y = layout.J1
    assert x0 < x < x1 and y0 < y < y1
    # Inside the bottom row strip, below the shift row cut.
    assert y + layout.J1_SIZE[1] / 2 < layout.ROW_CUT_YS[-1] - layout.PCB_CUT_OFFSET - layout.CUT_WIDTH
    # Between the spacebar screws, clear of their holes.
    left, right = layout.screws()[:2]
    assert left.x + 2.75 < x0 and x1 < right.x - 2.75
    # 5 mm from the front edge.
    assert y0 - layout.pcb_outline().bounds[1] >= layout.PART_EDGE_CLEARANCE


def test_weight_bar():
    _, board_y = layout.board_center(VALUES)
    back = DERIVED["BarFrontY"] + VALUES["BarWidth"] + 2 * layout.BAR_CLEARANCE
    assert back < board_y - layout.daughterboard().depth / 2 - 2
    # The floor reaches the bar's top at its front edge.
    close(layout.floor_z(VALUES, DERIVED["BarFrontY"]), DERIVED["BarTopZ"])
    inside = layout.AREA_WIDTH + 2 * layout.PLATE_MARGIN
    assert VALUES["BarLength"] + 2 * layout.BAR_CLEARANCE < inside


def test_screw_stack():
    # Boss tops stay clear of the PCB pushed down by the air gap.
    assert DERIVED["BossTopW"] <= -(VALUES["PcbTop"] + VALUES["PcbThickness"]) - VALUES["AirGap"] - 0.3
    engagement = VALUES["ScrewLength"] - VALUES["TongueThickness"] - VALUES["SpacerLength"]
    assert 2.0 <= engagement <= VALUES["InsertDepth"] - 0.3, engagement
    for screw in layout.screws():
        _, _, z = layout.to_case(VALUES, screw.x, screw.y, DERIVED["BossTopW"])
        assert z - VALUES["InsertDepth"] >= 1.5, (screw.name, z)


def test_tongues_under_keycaps():
    top = VALUES["TongueGap"] + VALUES["TongueThickness"]
    assert top <= layout.KEYCAP_BOTTOM_OUT - 0.5
    for screw in layout.screws():
        assert top + screw.head_height <= layout.KEYCAP_INNER - 1.0
        tongue = layout.tongue(screw)
        # Each tongue reaches solid top case (outside the key openings).
        assert not layout.key_openings(VALUES).contains(tongue), screw.name


def test_usb_wall():
    # The receptacle face sits UsbWall inside the bottom case's back face at the port height.
    _, back_y, _ = layout.to_case(VALUES, 0, DERIVED["BackFace"], DERIVED["UsbW"])
    close(back_y - DERIVED["UsbPortY"], VALUES["UsbWall"])
    # Over the opening, the wall up to the back step (ShellClearance under the hook line, on the plate
    # tilt) stays 1.5 mm at the chamfered rim and at the inset face.
    angle = math.radians(VALUES["TypingAngle"])
    lip = layout.USB_BELOW_HOOK - VALUES["ShellClearance"] * math.cos(angle)
    assert lip - layout.SOFT_CHAMFER >= 1.5, lip
    assert lip - (VALUES["ShellThickness"] + VALUES["ShellClearance"]) * math.sin(angle) >= 1.5, lip


def test_hook_groove():
    tooth = layout.hook_tooth(VALUES)
    groove = layout.hook_groove(VALUES)
    close(tooth[3] - tooth[1], VALUES["HookHeight"])
    # The groove clears the tooth's inner face and top, and opens at the wall face.
    close(tooth[0] - groove[0], VALUES["HookClearance"])
    close(groove[3] - tooth[3], VALUES["HookClearance"])
    close(groove[2], DERIVED["BackFace"] - VALUES["ShellThickness"] - VALUES["ShellClearance"])
    # The groove is in solid floor (below the floor top) and leaves CNC-thick wall to the cavity.
    assert groove[3] <= -DERIVED["FloorDepth"], groove
    assert groove[0] - (layout.cavity_bounds()[3] + VALUES["PlateClearance"]) >= 1.5


def test_cnc_walls():
    # The walls the parameters set stay CNC_WALL thick: the tongues, around the boss and daughterboard
    # inserts, and from each top pad pocket to the key openings.
    assert VALUES["TongueThickness"] >= layout.CNC_WALL
    assert VALUES["BossDiameter"] - VALUES["InsertHole"] >= 2 * layout.CNC_WALL
    for board in layout.DAUGHTERBOARDS.values():
        assert board.post_diameter - board.screw_hole >= 2 * layout.MIN_POST_WALL - 1e-9, board.name
        # The posts keep LEG_CLEARANCE to the receptacle's shell-leg pads.
        posts = unary_union([Point(hole).buffer(board.post_diameter / 2) for hole in board.holes])
        assert not posts.intersects(unary_union(board.leg_pads())), board.name
    openings = layout.key_openings(VALUES)
    for pad in layout.pads():
        assert pad.buffer(VALUES["PadClearance"]).distance(openings) >= layout.CNC_WALL, pad.centroid


def test_bar_pocket():
    pocket = layout.bar_pocket_profile(VALUES)
    y0, z0, y1, _ = pocket.bounds
    close(y0, DERIVED["BarFrontY"])
    close(z0, VALUES["FloorMin"])
    assert z0 + VALUES["BarThickness"] <= layout.floor_z(VALUES, y0) + 1e-6


def test_seams():
    close(DERIVED["TopSeamX"] - DERIVED["BottomSeamX"], VALUES["SeamOffset"])
    for seam in (DERIVED["BottomSeamX"], DERIVED["TopSeamX"]):
        assert DERIVED["CaseWidth"] - seam <= 256 and seam <= 256
    # The bottom seam stays clear of the screw bosses and daughterboard posts.
    board = layout.daughterboard()
    board_x, _ = layout.board_center(VALUES)
    xs = [DERIVED["PlateX0"] + screw.x for screw in layout.screws()] + [board_x + x for x, _ in board.holes]
    assert min(abs(x - DERIVED["BottomSeamX"]) for x in xs) > layout.LAP_HALF_LENGTH + 5
    # Each seam keeps 1.5 mm to the hook grooves. The bottom seam stays clear of the daughterboard pocket
    # and the USB-C opening.
    hooks = [DERIVED["PlateX0"] + x for x in layout.hook_xs(VALUES)]
    groove = VALUES["HookWidth"] / 2 + VALUES["HookClearance"]
    for seam in (DERIVED["BottomSeamX"], DERIVED["TopSeamX"]):
        assert min(abs(x - seam) for x in hooks) - groove >= 1.5, seam
    pocket = board_x - board.width / 2 - layout.BOARD_CLEARANCE
    assert pocket - DERIVED["BottomSeamX"] >= 1.5
    assert DERIVED["CaseWidth"] / 2 - VALUES["UsbOpeningWidth"] / 2 - DERIVED["BottomSeamX"] >= 1.5
    # The top seam keeps 1.5 mm to the tongues and bosses, and to every key opening's side (no thin deck
    # left along it).
    seam = LineString([(DERIVED["TopSeamX"] - DERIVED["PlateX0"], -50), (DERIVED["TopSeamX"] - DERIVED["PlateX0"], 200)])
    for screw in layout.screws():
        assert seam.distance(layout.tongue(screw).buffer(layout.CNC_RADIUS)) >= 1.5, screw.name
        assert seam.distance(Point(screw.x, screw.y).buffer(VALUES["BossDiameter"] / 2)) >= 1.5, screw.name
    openings = layout.key_openings(VALUES)
    sides = [x for polygon in openings.geoms for x, _ in polygon.exterior.coords]
    assert min(abs(x - seam.coords[0][0]) for x in sides) >= 1.5


def test_lap_joint():
    front, back = layout.lap_band_case_y(VALUES)
    bar_back = DERIVED["BarFrontY"] + VALUES["BarWidth"] + 2 * layout.BAR_CLEARANCE
    _, board_y = layout.board_center(VALUES)
    assert front >= bar_back + 2, (front, bar_back)
    assert back <= board_y - layout.daughterboard().depth / 2 - layout.BOARD_CLEARANCE - 2, back
    # Screw head 0.2 mm under the floor top, then through the upper layer into the insert.
    upper = VALUES["LapSplitDepth"] - DERIVED["FloorDepth"]
    through = upper - VALUES["ScrewHeadHeight"] - 0.2
    engagement = VALUES["LapScrewLength"] - through
    assert 2.5 <= engagement <= VALUES["M3InsertDepth"] - 0.3, engagement
    # Skin under the insert at the band's front (where the split plane is lowest).
    _, _, z = layout.to_case(VALUES, 0, layout.LAP_Y[0], -VALUES["LapSplitDepth"])
    assert z - VALUES["M3InsertDepth"] >= 1.5, z


def test_screw_tongues_clear_housings():
    space = layout.KEY["Space"]
    stabilizer = next(item for item in layout.STABILIZERS if item.key is space)
    housings = unary_union(stabilizer.housing_boxes())
    for screw in layout.screws()[:2]:
        pad = Point(screw.x, screw.y).buffer(screw.head / 2 + layout.TONGUE_MARGIN)
        close(pad.distance(housings), layout.TONGUE_HOUSING_CLEARANCE)
    left, right = layout.screws()[:2]
    close(left.x, 90.163)
    close(right.x, 171.775)


def test_housing_boxes():
    for stabilizer in layout.STABILIZERS:
        boxes = stabilizer.housing_boxes()
        assert len(boxes) == 2
        for shape, x in zip(boxes, stabilizer.housings()):
            close(shape.centroid.x, x)
            close(shape.bounds[2] - shape.bounds[0], 2 * layout.STAB_HOUSING_HALF)


def test_led_window_matches_footprint():
    """LED_WINDOW is the drawn Edge.Cuts window of the LED footprint, centered on its origin (pcb.py places
    that origin LED_OFFSET from the switch)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib", "proto75.pretty", "LED_MX_6028R.kicad_mod")
    text = open(path, encoding="utf-8").read()
    points = []
    for shape in re.findall(r"\(fp_(?:line|arc|rect)(?:(?!\(fp_).)*?\(layer \"Edge\.Cuts\"\)", text, re.S):
        points += [(float(x), float(y)) for x, y in re.findall(r"\((?:start|mid|end) (\S+) (\S+)\)", shape)]
    xs, ys = [x for x, _ in points], [y for _, y in points]
    close(max(xs) - min(xs), layout.LED_WINDOW[0])
    close(max(ys) - min(ys), layout.LED_WINDOW[1])
    close((max(xs) + min(xs)) / 2, 0)
    close((max(ys) + min(ys)) / 2, 0)
    window = layout.led_windows()[0]
    close(window.centroid.y - layout.KEYS[0].y, layout.LED_OFFSET)


def test_pcb_cuts_meet_jlc():
    outline = layout.pcb_outline()
    cuts = layout.pcb_cuts()
    windows = unary_union(layout.led_windows())
    housings = unary_union([shape for stabilizer in layout.STABILIZERS for shape in stabilizer.housing_boxes()])
    holes = unary_union([screw.hole() for screw in layout.screws()])
    for cut in cuts:
        assert outline.contains(cut), cut.centroid
        assert cut.distance(outline.exterior) >= layout.MIN_SLOT_WEB, cut.centroid
        assert cut.distance(windows) >= layout.MIN_SLOT_WEB - 1e-6, cut.centroid
        assert cut.distance(holes) >= layout.MIN_HOLE_WEB - 1e-6, cut.centroid
    for cut in layout.pcb_row_cuts():
        assert cut.distance(housings) >= layout.HOUSING_CUT_CLEARANCE - 1e-6, cut.centroid
    for i, cut in enumerate(cuts):
        for other in cuts[i + 1:]:
            assert cut.distance(other) >= layout.MIN_SLOT_WEB, (cut.centroid, other.centroid)


def test_pcb_row_cuts_are_long():
    by_row = {}
    for cut in layout.pcb_row_cuts():
        x0, y0, x1, y1 = cut.bounds
        assert x1 - x0 >= layout.MIN_CUT_LENGTH, cut.centroid
        by_row.setdefault(round((y0 + y1) / 2, 2), []).append(x1 - x0)
    rows = sorted(by_row)
    assert len(rows) == 4
    # The number row, Tab, and Caps Lock cuts run as one piece from the left end to Enter or Backspace.
    for row in rows[1:]:
        assert max(by_row[row]) >= 200, (row, by_row[row])
    # The shift row cut is broken only by the spacebar's housings.
    assert len(by_row[rows[0]]) == 3, by_row[rows[0]]


def test_pcb_one_piece():
    outline = layout.pcb_outline()
    board = outline.difference(unary_union(layout.pcb_cuts() + [screw.hole() for screw in layout.screws()]))
    assert board.geom_type == "Polygon", board.geom_type


def test_both_daughterboards():
    try:
        for name in layout.DAUGHTERBOARDS:
            layout.DAUGHTERBOARD = name
            for test in (test_daughterboard, test_weight_bar, test_seams, test_lap_joint):
                test()
    finally:
        layout.DAUGHTERBOARD = os.environ.get("PROTO75_DAUGHTERBOARD", "C5")


for name, test in sorted(globals().items()):
    if name.startswith("test_"):
        test()
        print("ok", name)
