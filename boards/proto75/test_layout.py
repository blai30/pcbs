"""Checks layout.py. Run from the repo root with KiCad's Python (it has shapely):

    "C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/test_layout.py
"""

import math
import os
import re
import sys

from shapely import LineString, Point, box, unary_union
from shapely.affinity import translate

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
        # Each cutout is 7.6 x 16, about 0.5 mm per side around a 6.6 mm housing.
        for cutout in stabilizer.cutouts():
            x0, y0, x1, y1 = cutout.bounds
            close(x1 - x0, 7.6)
            close(y1 - y0, 16.0)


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


def test_case_foam():
    """The case foam fills the floor up to the socket bottoms (FoamPreload into them at rest, nominally none) and backs
    the PCB for switch swaps."""
    close(DERIVED["FloorDepth"] - DERIVED["SocketDepth"], VALUES["FoamThickness"] - VALUES["FoamPreload"])
    assert 0 <= VALUES["FoamPreload"] <= 0.2
    # The encoder's leads and lugs reach past the foam's top, so the foam has an opening under them. At the ledge stop
    # they still clear the floor.
    leads = VALUES["PcbTop"] + VALUES["PcbThickness"] + layout.ENCODER_LEADS
    assert leads > DERIVED["SocketDepth"] - VALUES["FoamPreload"]
    assert leads + layout.knob_travel(VALUES) <= DERIVED["FloorDepth"] - 1.0
    # The opening covers SW83's pads on the ordered board, and every socket keeps its foam.
    assert layout.encoder_pads().contains(box(296.8, 107.55, 313.3, 121.05))
    assert layout.encoder_pads().distance(unary_union(layout.sockets())) >= layout.SOCKET_MARGIN - 1e-9


def test_sockets():
    # The hotswap socket's bottom courtyard, north of each switch (CPG151101S11 footprint on the ordered board).
    assert len(layout.sockets()) == len(layout.KEYS)
    x0, y0, x1, y1 = layout.sockets()[0].bounds
    key = layout.KEYS[0]
    close(x0 - key.x, -8.71)
    close(y1 - key.y, 6.78)


def test_slack_bay():
    """The cable's slack lies flat in a U loop in a bay in the case foam, clear of every socket, and clear of the
    sockets at the ledge stop."""
    bay = layout.slack_bay()
    assert bay.distance(unary_union(layout.sockets())) >= layout.SOCKET_MARGIN - 1e-9
    # The bay's floor recess keeps the room with check.py's thicker pads (more travel) too.
    for values in (VALUES, {**VALUES, "PadThickness": 3.2}):
        room = values["FoamThickness"] - values["FoamPreload"] + layout.SLACK_BAY_DEPTH - layout.knob_travel(values)
        assert room >= layout.CABLE_THICKNESS + 0.2, room
    # It opens into J1's plug opening, and keeps clear of the screw bosses.
    x0, y0, x1, y1 = bay.bounds
    close(x1, layout.J1[0])
    assert y0 < layout.j1_opening().bounds[3] < y1
    bosses = unary_union([Point(screw.x, screw.y).buffer(VALUES["BossDiameter"] / 2) for screw in layout.screws()])
    assert bay.distance(bosses) >= 5
    # The loop: out along one long side, a half turn, and back along the other, single layer.
    radius = (y1 - y0 - layout.CABLE_THICKNESS) / 2
    extra = 2 * (x1 - x0 - radius) + math.pi * radius - 2 * radius
    assert extra >= layout.CABLE_SLACK, extra


def test_pad_squeeze_both_plates():
    # The bottom pad fills the pocket floor to the plate bottom. PC is 0.1 mm thinner than the FR4 the case is sized for.
    pocket_floor = DERIVED["LedgeDepth"] + VALUES["PadPocketDepth"]
    for thickness in (1.5, 1.6):
        squeeze = 1 - (pocket_floor - thickness) / VALUES["PadThickness"]
        assert 0.2 <= squeeze <= 0.3, (thickness, squeeze)


def test_top_material_over_pads():
    assert VALUES["TopAbovePlate"] - DERIVED["ClampHeight"] - VALUES["PadPocketDepth"] >= 1.5


def test_front_bevel():
    # The bevel runs FrontBevelAngle from the desk: FrontBevel back along the top and FrontBevelDrop down the front face.
    run, drop = VALUES["FrontBevel"], DERIVED["FrontBevelDrop"]
    close(math.degrees(math.atan2(drop, run)) + VALUES["TypingAngle"], VALUES["FrontBevelAngle"])
    close(drop, 2.73)
    close(math.hypot(run, drop), 5.0, 0.05)
    # It keeps CNC_WALL to the front pad pockets, and is about as big as it can be while it does.
    assert layout.front_bevel_wall(VALUES) >= layout.CNC_WALL
    assert layout.front_bevel_wall(dict(VALUES, FrontBevel=run + 0.05)) < layout.CNC_WALL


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
    # The printed filler lies on the bar and fills the pocket's trench up to the floor, so the case foam over it has
    # support. It fits the pocket, and each piece fits the bed.
    filler = layout.bar_filler_profile(VALUES)
    front, bottom, back, _ = filler.bounds
    close(bottom, VALUES["FloorMin"] + VALUES["BarThickness"])
    for case_y in (front, back):
        top = max(z for y, z in filler.exterior.coords if abs(y - case_y) < 1e-9)
        close(top, layout.floor_z(VALUES, case_y))
    assert layout.bar_pocket_profile(VALUES).contains(filler.buffer(layout.BAR_CLEARANCE - 0.01))
    assert layout.floor_z(VALUES, front) - bottom >= 0.3
    assert VALUES["BarLength"] / layout.BAR_FILLER_PIECES <= 256


def test_bar_notches():
    # A finger notch on each of the bar pocket's long edges, at the same x: BAR_NOTCH_WIDTH wide, BAR_NOTCH_REACH out from
    # the edge (and as far into the filler), down to BAR_NOTCH_DEPTH under the bar's top.
    close(layout.BAR_NOTCH_WIDTH, 18.0)
    close(layout.BAR_NOTCH_REACH, 3.0)
    close(layout.BAR_NOTCH_DEPTH, 2.0)
    assert layout.BAR_NOTCH_RADIUS >= layout.CNC_RADIUS
    front = DERIVED["BarFrontY"]
    back = front + VALUES["BarWidth"] + 2 * layout.BAR_CLEARANCE
    notches = layout.bar_notches(VALUES)
    assert len(notches) == 2
    for notch, edge in zip(notches, (front, back)):
        x0, y0, x1, y1 = notch.bounds
        close((x0 + x1) / 2, layout.BAR_NOTCH_X + DERIVED["PlateX0"])
        close(x1 - x0, layout.BAR_NOTCH_WIDTH)
        close(y0, edge - layout.BAR_NOTCH_REACH)
        close(y1, edge + layout.BAR_NOTCH_REACH)
        # Inside the bar's length, clear of the daughterboard pocket and the bosses.
        assert x0 >= (DERIVED["CaseWidth"] - VALUES["BarLength"]) / 2 + 5
        assert x1 <= (DERIVED["CaseWidth"] + VALUES["BarLength"]) / 2 - 5
        room = translate(layout.daughterboard().room(), *layout.board_center(VALUES))
        assert notch.distance(room) >= layout.CNC_WALL
        # On the floor plane, no socket loses floor or filler under it (the plate y of a case Y on the floor).
        angle = math.radians(VALUES["TypingAngle"])
        plate_y0, plate_y1 = ((y - DERIVED["PlateY0"] - DERIVED["FloorDepth"] * math.sin(angle)) / math.cos(angle) for y in (y0, y1))
        plan = box(x0 - DERIVED["PlateX0"], plate_y0, x1 - DERIVED["PlateX0"], plate_y1)
        assert plan.distance(unary_union(layout.sockets())) >= layout.SOCKET_MARGIN
        bosses = unary_union([Point(screw.x, screw.y).buffer(VALUES["BossDiameter"] / 2) for screw in layout.screws()])
        assert plan.distance(bosses) >= layout.CNC_WALL
    # The notch floor sits BAR_NOTCH_DEPTH under the bar's top, with CNC_WALL over the pocket's floor level.
    bottom = VALUES["FloorMin"] + VALUES["BarThickness"] - layout.BAR_NOTCH_DEPTH
    assert bottom >= VALUES["FloorMin"] + layout.CNC_WALL


def test_screw_stack():
    # Boss rims stay clear of the PCB at the ledge stop. No bottom-side part reaches over a boss.
    rim = DERIVED["BossTopW"] + layout.SPACER_SEAT_DEPTH
    assert rim <= -(VALUES["PcbTop"] + VALUES["PcbThickness"]) - layout.knob_travel(VALUES) - 0.3
    assert layout.SCREW_PART_CLEARANCE >= VALUES["BossDiameter"] / 2 + 0.5
    # Each boss top has a counterbore that locates the spacer tube, with CNC_WALL of rim around it.
    assert layout.M2["spacer"] < layout.SPACER_SEAT_DIAMETER <= layout.M2["spacer"] + 0.5
    assert VALUES["BossDiameter"] - layout.SPACER_SEAT_DIAMETER >= 2 * layout.CNC_WALL - 1e-9
    close(layout.SPACER_SEAT_DEPTH, 0.5)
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


def test_corner_positions():
    close(layout.KNOB[0], 304.8)
    close(layout.KNOB[1], 114.3)
    close(layout.INDICATOR_X, 290.3)
    assert len(layout.INDICATOR_YS) == 3
    for actual, expected in zip(layout.INDICATOR_YS, (119.2, 112.85, 106.5)):
        close(actual, expected)
    # The PEC11R body's longer side (13.4) plus 0.5 mm per side, both ways.
    close(layout.ENCODER_BODY[0], 14.4)
    close(layout.ENCODER_BODY[1], 14.4)


def test_indicator_windows():
    windows = layout.indicator_windows()
    assert len(windows) == 3
    for window, y in zip(windows, layout.INDICATOR_YS):
        x0, y0, x1, y1 = window.bounds
        close(x1 - x0, layout.LED_WINDOW[0])
        close(y1 - y0, layout.LED_WINDOW[1])
        close(window.centroid.x, layout.INDICATOR_X)
        close(window.centroid.y, y)
        assert any(window.equals(other) for other in layout.led_windows())
        # The LED footprint draws the window, so the board doesn't draw it again.
        assert not any(window.equals(other) for other in layout.pcb_cuts())
    flex = unary_union(layout.pcb_cuts())
    edge = layout.pcb_outline().exterior
    for window in windows:
        assert window.distance(flex) >= layout.MIN_SLOT_WEB, window.centroid
        assert window.distance(edge) >= layout.MIN_SLOT_WEB, window.centroid
    for window, following in zip(windows, windows[1:]):
        close(window.centroid.y - following.centroid.y, 6.35)
        assert window.distance(following) >= layout.MIN_SLOT_WEB


def test_f_row_cut_end():
    """The F-row cut stops MIN_SLOT_WEB left of F13's switch cutout, so F13, the indicators, and the knob sit on
    solid board."""
    y, _, end, bridges = layout.F_ROW_CUT
    close(end, layout.KEY["F13"].x - layout.SWITCH_CUTOUT / 2 - layout.MIN_SLOT_WEB)
    assert all(bridge + layout.BRIDGE_WIDTH / 2 < end for bridge in bridges)
    f_row = [cut for cut in layout.default_cuts() if abs(cut.centroid.y - y) < 1e-6]
    close(max(cut.bounds[2] for cut in f_row), end)
    corner = unary_union(layout.indicator_windows() + [layout.encoder_cutout(), Point(layout.KNOB)])
    assert corner.bounds[0] > end


def test_plate_corner_holes():
    """An encoder body cutout around the knob and a light hole over each indicator, with 1.5 mm webs."""
    encoder = layout.encoder_cutout()
    x0, y0, x1, y1 = encoder.bounds
    close(x1 - x0, layout.ENCODER_BODY[0])
    close(y1 - y0, layout.ENCODER_BODY[1])
    close((x0 + x1) / 2, layout.KNOB[0])
    close((y0 + y1) / 2, layout.KNOB[1])
    corner = [encoder] + layout.indicator_windows()
    holes = layout.plate_holes()
    assert all(any(hole.equals(other) for other in holes) for hole in corner)
    others = unary_union(layout.key_cutouts() + [screw.hole() for screw in layout.screws()])
    cuts = unary_union(layout.default_cuts())
    edge = layout.plate_outline().exterior
    for i, hole in enumerate(corner):
        assert hole.distance(edge) >= layout.MIN_HOLE_WEB, hole.centroid
        assert hole.distance(others) >= layout.MIN_HOLE_WEB, hole.centroid
        assert hole.distance(cuts) >= layout.MIN_SLOT_WEB, hole.centroid
        for other in corner[i + 1:]:
            assert hole.distance(other) >= layout.MIN_HOLE_WEB, (hole.centroid, other.centroid)


def button_bodies():
    half = layout.BUTTON_BODY / 2
    return [box(x - half, y - half, x + half, y + half) for x, y in layout.BOOT_BUTTONS.values()]


def test_boot_buttons():
    """BOOT and RESET sit on the PCB top under the spacebar, side by side, clear of everything else under the plate."""
    assert list(layout.BOOT_BUTTONS) == ["SW100", "SW101"]
    (boot_x, boot_y), (reset_x, reset_y) = layout.BOOT_BUTTONS.values()
    close(boot_x, 108.0)
    close(reset_x, 116.0)
    close(boot_y, 15.0)
    close(reset_y, boot_y)
    # They fit under the plate, with room for the toothpick's push.
    assert layout.BUTTON_HEIGHT < VALUES["PcbTop"] - VALUES["PlateThickness"] - 1.0
    bodies = button_bodies()
    assert bodies[0].distance(bodies[1]) >= 2.5
    keepouts = layout.housing_keepouts()
    for body in bodies:
        assert body.distance(keepouts) > 0, body.centroid
        assert body.distance(unary_union(layout.led_windows() + layout.pcb_cuts())) >= layout.MIN_SLOT_WEB, body.centroid
        assert body.distance(unary_union([screw.hole() for screw in layout.screws()])) >= layout.MIN_SLOT_WEB, body.centroid
        assert layout.pcb_outline().buffer(-layout.PART_EDGE_CLEARANCE).contains(body), body.centroid


def test_button_window():
    """One plate window over both buttons, under the spacebar keycap, with JLC's slot web to every other hole and edge."""
    window = layout.button_window()
    assert any(window.equals(hole) for hole in layout.plate_cutouts())
    for body in button_bodies():
        assert window.contains(body.buffer(layout.BUTTON_WINDOW_MARGIN - 0.01)), body.centroid
    x0, y0, x1, y1 = window.bounds
    close(x1 - x0, 8.0 + layout.BUTTON_BODY + 2 * layout.BUTTON_WINDOW_MARGIN)
    close(y1 - y0, layout.BUTTON_BODY + 2 * layout.BUTTON_WINDOW_MARGIN + layout.BUTTON_LABEL_ROOM)
    # Each label (at most 1 mm per character) shows through the window, in front of its body.
    assert set(layout.BUTTON_LABELS) == set(layout.BOOT_BUTTONS)
    bodies = unary_union(button_bodies())
    for reference, (x, y) in layout.button_label_spots().items():
        half_width, half_height = len(layout.BUTTON_LABELS[reference]) / 2, layout.BUTTON_LABEL_HEIGHT / 2
        label = box(x - half_width, y - half_height, x + half_width, y + half_height)
        assert window.buffer(-0.5).contains(label), reference
        assert label.distance(bodies) >= 0.5, reference
    assert layout.BUTTON_LABEL_HEIGHT >= 1.0 and layout.BUTTON_LABEL_STROKE >= 0.15
    # The spacebar keycap hides it, inside its skirt walls.
    assert layout.KEY["Space"].inside_skirt().contains(window)
    others = [hole for hole in layout.plate_holes() if not hole.equals(window)] + layout.default_cuts()
    assert window.distance(unary_union(others)) >= layout.MIN_SLOT_WEB
    assert window.distance(layout.plate_outline().exterior) >= layout.MIN_SLOT_WEB
    # No screw tongue covers it.
    assert all(window.distance(layout.tongue(screw)) > 0 for screw in layout.screws())


def tuck_footprint():
    from shapely import Polygon
    return Polygon([foot[:2] for _, foot, _ in layout.tuck_sections(VALUES)])


def test_tuck_band_heights():
    front = layout.face_y(VALUES, DERIVED["FrontFace"], 0)
    close(layout.side_band_height(VALUES, front + layout.TUCK_START), 0)
    close(layout.side_band_height(VALUES, layout.band_corner(VALUES)), layout.TUCK_CORNER_HEIGHT)
    close(layout.back_band_height(VALUES, DERIVED["CaseWidth"] / 2), layout.TUCK_BACK_HEIGHT)
    close(layout.back_band_height(VALUES, VALUES["CornerRadius"]), layout.TUCK_CORNER_HEIGHT)
    # Both rises are parabolas, so halfway along each is a quarter of the rise.
    start = front + layout.TUCK_START
    halfway = (start + layout.band_corner(VALUES)) / 2
    close(layout.side_band_height(VALUES, halfway), layout.TUCK_CORNER_HEIGHT / 4)
    half = DERIVED["CaseWidth"] / 2
    back_halfway = half + (half - VALUES["CornerRadius"]) / 2
    close(layout.back_band_height(VALUES, back_halfway), layout.TUCK_BACK_HEIGHT + (layout.TUCK_CORNER_HEIGHT - layout.TUCK_BACK_HEIGHT) / 4)


def test_tuck_band_clearances():
    # Where the sides rise off the desk, the band edge stays 2 mm under the floor plane. Flat on the desk, the floor
    # plane is only 1.6 mm up at the very front, so there is nothing to clear.
    front = layout.face_y(VALUES, DERIVED["FrontFace"], 0)
    for i in range(101):
        case_y = front + (layout.band_corner(VALUES) - front) * i / 100
        height = layout.side_band_height(VALUES, case_y)
        assert height == 0 or height <= layout.floor_z(VALUES, case_y) - 2, case_y
    # The back corners stay under the hook line, and the back center keeps UsbWall under the USB opening.
    assert layout.TUCK_CORNER_HEIGHT <= DERIVED["HookZ"] - 1
    opening_bottom = DERIVED["UsbCenterZ"] - VALUES["UsbOpeningHeight"] / 2
    for x in (DERIVED["CaseWidth"] / 2 + offset for offset in (-VALUES["UsbOpeningWidth"] / 2, 0, VALUES["UsbOpeningWidth"] / 2)):
        assert layout.back_band_height(VALUES, x) <= opening_bottom - VALUES["UsbWall"], x


def test_tuck_sections():
    sections = layout.tuck_sections(VALUES)
    tan = math.tan(math.radians(layout.TUCK_ANGLE))
    for i, (band, foot, normal) in enumerate(sections):
        following = sections[(i + 1) % len(sections)]
        # Neighbors are close in plan all the way around, so the loop is closed and has no jumps.
        assert math.dist(band[:2], following[0][:2]) <= layout.TUCK_STEP + 0.01, (i, band, following[0])
        assert math.dist(foot, following[1]) <= layout.TUCK_STEP + 0.01, (i, foot, following[1])
        assert math.dist(band[:2], following[0][:2]) >= 0.01, (i, band)
        height = band[2]
        assert foot[2] == 0
        # On the side runs the foot also moves forward by its inset.
        if height > 0 and normal[1] == 0 and band[1] < layout.band_corner(VALUES):
            close(foot[1], band[1] - height * tan, 1e-9)
        if height == 0:
            assert foot[:2] == band[:2], i
            continue
        # The foot is TUCK_ANGLE in from the band point along the normal, or more at the corners (up to the diagonal).
        inward = (band[0] - foot[0]) * normal[0] + (band[1] - foot[1]) * normal[1]
        assert height * tan - 1e-9 <= inward <= math.sqrt(2) * height * tan + 1e-9, (i, inward, height)


def exact_curve(kind, points):
    """The line, arc, or quadratic Bezier through a piece's sample points (start, [middle,] end), at a fraction from 0 to 1."""
    start, end = points[0], points[-1]
    if kind == "line":
        return lambda fraction: tuple(first + (last - first) * fraction for first, last in zip(start, end))
    middle = points[1]
    if kind == "quadratic":
        control = tuple(2 * mid - (first + last) / 2 for first, last, mid in zip(start, end, middle))
        return lambda fraction: tuple((1 - fraction) ** 2 * first + 2 * fraction * (1 - fraction) * handle + fraction * fraction * last for first, last, handle in zip(start, end, control))
    # A level arc: its center from the perpendicular bisectors, then a constant sweep counterclockwise.
    (ax, ay, height), (bx, by, _), (cx, cy, _) = start, middle, end
    determinant = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    center_x = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / determinant
    center_y = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / determinant
    radius = math.dist((ax, ay), (center_x, center_y))
    first_angle = math.atan2(ay - center_y, ax - center_x)
    sweep = (math.atan2(cy - center_y, cx - center_x) - first_angle) % (2 * math.pi)
    return lambda fraction: (center_x + radius * math.cos(first_angle + sweep * fraction), center_y + radius * math.sin(first_angle + sweep * fraction), height)


def piece_curves(piece):
    """The piece's band, foot, and ruling-end curves through its samples."""
    samples = piece.samples()
    low = [tuple(band + ruling for band, ruling in zip(sample.band, sample.ruling)) for sample in samples]
    return [exact_curve(piece.kind, points) for points in ([sample.band for sample in samples], [sample.foot for sample in samples], low)]


def test_tuck_pieces_are_exact():
    # Between its samples, each piece's band edge, feet, and ruling ends follow the piece's kind of curve exactly.
    for i, piece in enumerate(layout.tuck_pieces(VALUES)):
        curves = piece_curves(piece)
        start, end = piece.along
        for step in range(9):
            fraction = step / 8
            point = piece.point(start + (end - start) * fraction)
            low = tuple(band + ruling for band, ruling in zip(point.band, point.ruling))
            for actual, curve in zip((point.band, point.foot, low), curves):
                assert math.dist(actual, curve(fraction)) < 1e-9, (i, piece.kind, fraction, actual, curve(fraction))
            # The ruling runs from the band point through its foot.
            if point.band != point.foot:
                share = (point.band[2] - point.foot[2]) / -point.ruling[2]
                assert math.dist(point.foot, tuple(band + ruling * share for band, ruling in zip(point.band, point.ruling))) < 1e-9, (i, fraction)
            assert point.band[2] + point.ruling[2] < 0, (i, fraction)


def test_tuck_pieces_meet():
    # Each piece ends where the next starts, with the same foot, normal, and ruling (direction and length). The band
    # edge itself can kink where it leaves the level corners, by design.
    pieces = layout.tuck_pieces(VALUES)
    for i, piece in enumerate(pieces):
        following = pieces[(i + 1) % len(pieces)]
        end, start = piece.samples()[-1], following.samples()[0]
        for field in ("band", "foot", "normal", "ruling"):
            assert math.dist(getattr(end, field), getattr(start, field)) < 1e-9, (i, field, getattr(end, field), getattr(start, field))


def test_tuck_sections_on_pieces():
    # Every section lies on its piece's exact band and foot curves.
    pieces = layout.tuck_pieces(VALUES)
    for band, foot, normal in layout.tuck_sections(VALUES):
        found = False
        for piece in pieces:
            if piece.kind == "arc":
                along = math.degrees(math.atan2(normal[1], normal[0])) % 360
                # The front right corner's run ends at 360, its start at 270.
                along = along if along >= piece.along[0] - 1e-9 else along + 360
            else:
                along = band[1] if normal[1] == 0 else band[0]
            if not min(piece.along) - 1e-9 <= along <= max(piece.along) + 1e-9:
                continue
            curves = piece_curves(piece)
            fraction = (along - piece.along[0]) / (piece.along[1] - piece.along[0])
            if math.dist(band, curves[0](fraction)) < 1e-9 and math.dist(foot, curves[1](fraction)) < 1e-9:
                found = True
                break
        assert found, (band, foot, normal)


def seam_samples():
    """(piece, point) pairs at nine run coordinates on every seam piece."""
    for piece in layout.seam_pieces(VALUES):
        start, end = piece.along
        for step in range(9):
            yield piece, piece.point(start + (end - start) * step / 8)


def dot(first, second):
    return sum(left * right for left, right in zip(first, second))


def test_tuck_seam():
    tan = math.tan(math.radians(VALUES["TypingAngle"]))
    plate = (0.0, -math.sin(math.radians(VALUES["TypingAngle"])), math.cos(math.radians(VALUES["TypingAngle"])))
    hook_y = layout.face_y(VALUES, DERIVED["BackFace"], DERIVED["HookZ"])
    # The ledge under the floored seam keeps CNC_WALL over the desk.
    assert layout.SEAM_FLOOR - VALUES["ShellClearance"] >= layout.CNC_WALL
    for _, point in seam_samples():
        seam, inward = layout.tuck_seam(VALUES, point)
        # The flat end runs in parallel to the plate, in the normal's vertical plane.
        close(dot(inward, inward), 1, 1e-12)
        close(dot(inward, plate), 0, 1e-12)
        close(inward[0] * point.normal[1] - inward[1] * point.normal[0], 0, 1e-12)
        assert dot(inward[:2], point.normal) < 0
        # On the outline, which leans with the plate, at the seam's height.
        assert seam[0] == point.band[0]
        close(seam[1], point.band[1] - (seam[2] - point.band[2]) * tan, 1e-9)
        if point.normal[1] <= 0:
            close(seam[2], max(point.band[2] + layout.TUCK_SEAM_RISE, layout.SEAM_FLOOR), 1e-9)
        if point.normal[1] == 1:
            # Where the back corners meet the back, the seam is the back skirt's end, on the hook line.
            close(seam[1], hook_y, 1e-9)
            close(seam[2], DERIVED["HookZ"], 1e-9)
        assert seam[2] >= layout.SEAM_FLOOR - 1e-9
        close(math.dist(layout.tuck_seam_point(VALUES, point, 2.0), seam), 2.0, 1e-12)
    # Near the front the band edge is on the desk, so the seam is on the floor.
    front = next(piece for piece in layout.tuck_pieces(VALUES) if piece.kind == "line" and piece.point(piece.along[0]).normal[1] == -1)
    close(layout.tuck_seam(VALUES, front.point(DERIVED["CaseWidth"] / 2))[0][2], layout.SEAM_FLOOR, 1e-12)


def test_seam_pieces():
    # The floor splits each side's tuck into a floored line and the rising parabola. The split pieces meet end to end,
    # and the seam over each is exactly its kind of curve.
    pieces = layout.seam_pieces(VALUES)
    assert len(pieces) == len(layout.tuck_pieces(VALUES)) + 2
    for i, piece in enumerate(pieces):
        following = pieces[(i + 1) % len(pieces)]
        assert math.dist(piece.samples()[-1].band, following.samples()[0].band) < 1e-9, i
        if piece.kind == "arc":
            continue
        seams = [layout.tuck_seam(VALUES, sample)[0] for sample in piece.samples()]
        curve = exact_curve(piece.kind, seams)
        first, last = piece.along
        for step in range(9):
            fraction = step / 8
            seam = layout.tuck_seam(VALUES, piece.point(first + (last - first) * fraction))[0]
            if piece.kind == "line":
                # A floored run slides along its straight side as the band edge under it rises, so check the line only.
                along = [end - start for start, end in zip(seams[0], seams[-1])]
                share = dot([value - start for value, start in zip(seam, seams[0])], along) / dot(along, along)
                assert -1e-9 <= share <= 1 + 1e-9 and math.dist(seam, curve(share)) < 1e-9, (i, fraction)
            else:
                assert math.dist(seam, curve(fraction)) < 1e-9, (i, piece.kind, fraction)


def test_tuck_footprint():
    footprint = tuck_footprint()
    assert footprint.is_valid
    # Counterclockwise from above.
    assert footprint.exterior.is_ccw
    inset = layout.TUCK_CORNER_HEIGHT * math.tan(math.radians(layout.TUCK_ANGLE))
    min_x, min_y, max_x, max_y = footprint.bounds
    close(min_x, 0)
    close(max_x, DERIVED["CaseWidth"])
    close(min_y, layout.face_y(VALUES, DERIVED["FrontFace"], 0))
    # The back of the footprint is the back center's inset in from the back face there.
    back = layout.face_y(VALUES, DERIVED["BackFace"], layout.TUCK_BACK_HEIGHT)
    close(max_y, back - layout.TUCK_BACK_HEIGHT * math.tan(math.radians(layout.TUCK_ANGLE)))
    # The back corners pull in by the corner inset.
    corner = Point(DERIVED["CaseWidth"] - inset + 0.1, layout.band_corner(VALUES) - inset + 0.1)
    assert not footprint.contains(corner)


def test_case_form():
    assert layout.CASE_FORM in layout.CASE_FORMS


def test_corner_options():
    # Inlay is the default.
    assert layout.INDICATOR_STYLES == ("inlay", "skin")
    assert layout.INDICATOR_STYLE in layout.INDICATOR_STYLES
    assert layout.KNOB_STYLES == ("ribbed", "smooth")
    assert layout.KNOB_STYLE in layout.KNOB_STYLES


def test_plate_location():
    """The tab pockets locate the plate within TabClearance, tighter than PlateClearance around its main edge. Shifted that
    far both ways, the keycaps keep 0.3 mm to the dividers and the knob 1.2 mm to its opening."""
    play = VALUES["TabClearance"]
    assert play <= 0.2 + 1e-9 and play < VALUES["PlateClearance"]
    assert VALUES["DividerClearance"] - play >= 0.3
    assert layout.KNOB_GAP - play * math.sqrt(2) >= 1.2
    # The tab pockets' corners stay CNC-cuttable.
    assert layout.TAB_RADIUS + play >= layout.CNC_RADIUS


def test_corner_constants():
    close(layout.KNOB_DIAMETER, 14.4)
    close(layout.KNOB_HEIGHT, 17.0)
    close(layout.KNOB_GAP, 1.5)
    close(layout.KNOB_BORE, 5.9)
    # PEC11R-4xxxK-S, 15 mm shaft: a 6.5 mm body, then the shaft 15 mm on from the mounting surface, its first 5 mm the M7 bushing.
    close(layout.ENCODER_SHAFT_TIP, 21.5)
    close(layout.ENCODER_BUSHING_TOP, 11.5)
    close(layout.ENCODER_BUSHING_DIAMETER, 7.0)
    # The plate cutout is the body's longer side plus 0.5 mm per side.
    close(layout.ENCODER_BODY[0], layout.ENCODER_BODY_SIDE + 1.0)
    assert layout.encoder_cutout().contains(layout.encoder_body())
    close(layout.ICON_SKIN, 0.4)
    close(layout.ICON_HEIGHT, 4.5)
    close(layout.ICON_STROKE, 0.6)
    close(layout.CHAMBER_WALL, 1.2)
    close(layout.CHAMBER_FLOOR_GAP, 0.5)
    # The chamber walls hang from the clamp face down to CHAMBER_FLOOR_GAP over the plate, which rises only TongueGap
    # toward them.
    assert DERIVED["ClampHeight"] > layout.CHAMBER_FLOOR_GAP
    assert layout.CHAMBER_FLOOR_GAP >= VALUES["TongueGap"] + 0.2
    # The encoder body stands over the clamp face. Its relief leaves CNC_WALL of top case, and it reaches past the
    # knob opening to the plate cutout's corners.
    relief = layout.ENCODER_MOUNTING + layout.ENCODER_CLEARANCE - VALUES["PcbTop"]
    assert DERIVED["ClampHeight"] < layout.ENCODER_MOUNTING - VALUES["PcbTop"] < relief
    assert VALUES["TopAbovePlate"] - relief >= layout.CNC_WALL - 1e-9
    close(layout.encoder_relief_radius(), (layout.ENCODER_BODY[0] / 2 - layout.CUTOUT_RADIUS) * math.sqrt(2) + layout.CUTOUT_RADIUS, 0.01)
    assert layout.encoder_relief_radius() > layout.KNOB_DIAMETER / 2 + layout.KNOB_GAP


def test_icons():
    """The icons are drawn polygons, ICON_HEIGHT tall, centered by area centroid across and bounding box up and down, with
    every stroke at least ICON_STROKE wide."""
    assert layout.ICONS == ("caps", "num", "scroll")
    for name in layout.ICONS:
        shape = layout.icon_shape(name)
        assert shape.is_valid and shape.geom_type == "Polygon", name
        x0, y0, x1, y1 = shape.bounds
        close(y1 - y0, layout.ICON_HEIGHT)
        close((y0 + y1) / 2, 0, 1e-9)
        close(shape.centroid.x, 0, 1e-9)
        # Eroding by half the stroke leaves one piece, and an opening by the stroke keeps nearly all of it: no stroke
        # is thinner (the corners it rounds off are a few percent).
        assert shape.buffer(-layout.ICON_STROKE / 2).geom_type == "Polygon", name
        opened = shape.buffer(-layout.ICON_STROKE / 2).buffer(layout.ICON_STROKE / 2)
        assert opened.area >= 0.95 * shape.area, (name, opened.area / shape.area)
    # The A has its counter. The inlay plug fills it.
    assert len(layout.icon_shape("caps").interiors) == 1
    assert all(not layout.icon_shape(name).interiors for name in ("num", "scroll"))


def test_light_pipes():
    """One translucent post per indicator: a slip fit in the plate's light hole, from PIPE_GAP over the PCB up into its
    chamber, with clearance to the chamber walls, which overlap it in height."""
    pipes = layout.light_pipes()
    assert len(pipes) == 3
    assert -0.1 - 1e-9 <= layout.PIPE_FIT <= -0.05 + 1e-9
    for (stem, head), window, room in zip(pipes, layout.indicator_windows(), layout.chambers()):
        x0, y0, x1, y1 = window.bounds
        sx0, sy0, sx1, sy1 = stem.bounds
        close(sx1 - sx0, x1 - x0 + 2 * layout.PIPE_FIT)
        close(sy1 - sy0, y1 - y0 + 2 * layout.PIPE_FIT)
        close(stem.centroid.x, window.centroid.x)
        close(stem.centroid.y, window.centroid.y)
        # The head spans the hole front to back (no face points at a neighbor's chamber past the stem) and rests on the
        # plate PIPE_LIP past it on the left and right.
        hx0, hy0, hx1, hy1 = head.bounds
        close(hy0, y0)
        close(hy1, y1)
        close(x0 - hx0, layout.PIPE_LIP)
        close(hx1 - x1, layout.PIPE_LIP)
        assert layout.PIPE_LIP + layout.PIPE_FIT >= 0.2
        # It keeps PIPE_CLEARANCE to the walls, more than the plate's play.
        assert room.buffer(-layout.PIPE_CLEARANCE + 1e-6, join_style="mitre").contains(head)
        assert layout.PIPE_CLEARANCE >= VALUES["TabClearance"] * math.sqrt(2) + 0.1
    close(layout.PIPE_GAP, 0.3)
    # The walls overlap the head in height at rest. Pushed up CHAMBER_FLOOR_GAP (the walls meet the plate), the head stays
    # under the clamp face.
    assert layout.PIPE_TOP - layout.CHAMBER_FLOOR_GAP >= 0.1 - 1e-9
    assert layout.PIPE_TOP + layout.CHAMBER_FLOOR_GAP < DERIVED["ClampHeight"]


def test_chambers():
    # Each chamber is a box around its icon, light hole, and pipe head, CHAMBER_MARGIN larger, apart from the others.
    rooms = layout.chambers()
    for room, window, y in zip(rooms, layout.indicator_windows(), layout.INDICATOR_YS):
        icon = translate(layout.icon_shape(layout.ICONS[layout.INDICATOR_YS.index(y)]), layout.INDICATOR_X, y)
        assert room.buffer(-layout.CHAMBER_MARGIN + 1e-6).contains(window.union(icon))
    for room, following in zip(rooms, rooms[1:]):
        assert room.distance(following) >= layout.CHAMBER_WALL - 1e-9


def test_knob_fit():
    # The tabs land on the gasket ledge after ClampHeight, before the bottom pads are squeezed flat.
    close(layout.knob_travel(VALUES), DERIVED["ClampHeight"])
    fit = layout.knob_fit(VALUES)
    close(fit.seat, 2.2)
    close(fit.bore_depth, 10.8)
    close(fit.recess_depth, 1.3)
    close(layout.KNOB_RECESS, 8.0)
    # The shaft tip and the bushing top above the case top at rest.
    case_top = VALUES["PcbTop"] + VALUES["TopAbovePlate"]
    tip, bushing = layout.ENCODER_SHAFT_TIP - case_top, layout.ENCODER_BUSHING_TOP - case_top
    # Seated, the shaft tip is on the bore's floor, and the recess clears the bushing top.
    close(fit.seat + fit.bore_depth, tip)
    close(fit.seat + fit.recess_depth, bushing + layout.RECESS_CLEARANCE)
    # At the ledge stop, the knob clears the case top.
    close(fit.clearance, fit.seat - layout.knob_travel(VALUES))
    assert fit.clearance >= layout.KNOB_CLEARANCE - 1e-9, fit.clearance
    # The knob keeps a solid top over the bore.
    assert layout.KNOB_HEIGHT - fit.bore_depth >= 3.0
    for name, value in (("PadThickness", 3.2), ("PadSqueeze", 0.3), ("PadPocketDepth", 0.4), ("TopAbovePlate", 4.0)):
        changed = layout.knob_fit(dict(VALUES, **{name: value}))
        assert changed.clearance >= layout.KNOB_CLEARANCE - 1e-9, (name, changed.clearance)
        assert changed.recess_depth >= layout.RECESS_CLEARANCE, (name, changed.recess_depth)


def test_both_daughterboards():
    try:
        for name in layout.DAUGHTERBOARDS:
            layout.DAUGHTERBOARD = name
            for test in (test_daughterboard, test_weight_bar, test_seams, test_lap_joint, test_tuck_band_clearances, test_tuck_footprint):
                test()
    finally:
        layout.DAUGHTERBOARD = os.environ.get("PROTO75_DAUGHTERBOARD", "C5")


for name, test in sorted(globals().items()):
    if name.startswith("test_"):
        test()
        print("ok", name)
