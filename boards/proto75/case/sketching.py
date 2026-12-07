"""Sketch helpers for case.py: a SketchBuilder that fills and constrains a sketch in one go, and sketch,
pocket, and pad features on PartDesign bodies."""

import math

import Part
import Sketcher
from FreeCAD import Vector
from shapely import MultiPolygon, box

import layout

# Covers the whole case from any sketch plane.
HUGE = box(-300, -300, 700, 500)


class SketchBuilder:
    """Collects geometry and constraints so each sketch is filled (and solved) once."""

    def __init__(self):
        self.geometry = []
        self.constraints = []
        self.expressions = []

    def add(self, geometry):
        start = len(self.geometry)
        self.geometry += geometry
        return list(range(start, len(self.geometry)))

    def constrain(self, constraint, expression=None):
        if expression:
            self.expressions.append((len(self.constraints), expression))
        self.constraints.append(constraint)

    def fixed(self, geometry):
        """Lines and arcs, each fixed in place with a Block constraint."""
        for index in self.add(geometry):
            self.constrain(Sketcher.Constraint("Block", index))

    def polygon(self, points):
        """A closed loop of lines, each fixed in place with a Block constraint."""
        self.fixed([Part.LineSegment(Vector(*points[i], 0), Vector(*points[(i + 1) % len(points)], 0)) for i in range(len(points))])

    def shape(self, shape):
        """A shapely Polygon or MultiPolygon, holes included."""
        for polygon in shape.geoms if isinstance(shape, MultiPolygon) else [shape]:
            for ring in [polygon.exterior, *polygon.interiors]:
                self.polygon(list(ring.coords)[:-1])

    def place_point(self, geometry, position, point, expressions=(None, None)):
        for axis, (value, expression) in enumerate(zip(point, expressions)):
            if expression is None and abs(value) < 1e-9:
                # A zero distance is degenerate. Put the point on the axis instead.
                self.constrain(Sketcher.Constraint("PointOnObject", geometry, position, -1 if axis else -2))
            else:
                self.constrain(Sketcher.Constraint("DistanceX" if axis == 0 else "DistanceY", -1, 1, geometry, position, value), expression)

    def circle(self, center, diameter, diameter_expr=None):
        geometry = self.add([Part.Circle(Vector(*center, 0), Vector(0, 0, 1), diameter / 2)])[0]
        self.place_point(geometry, 3, center)
        self.constrain(Sketcher.Constraint("Diameter", geometry, diameter), diameter_expr)

    def rounded_rectangle(self, center, width, height, radius, width_expr=None, height_expr=None, radius_expr=None, center_exprs=(None, None)):
        """A fully constrained rounded rectangle centered on a point."""
        x, y = center
        half_width, half_height = width / 2, height / 2
        inner_x, inner_y = half_width - radius, half_height - radius

        def vector(px, py):
            return Vector(px, py, 0)

        def arc(center_x, center_y, start):
            return Part.ArcOfCircle(Part.Circle(vector(center_x, center_y), Vector(0, 0, 1), radius), math.radians(start), math.radians(start + 90))

        ids = self.add([
            Part.LineSegment(vector(x - inner_x, y - half_height), vector(x + inner_x, y - half_height)),
            arc(x + inner_x, y - inner_y, -90),
            Part.LineSegment(vector(x + half_width, y - inner_y), vector(x + half_width, y + inner_y)),
            arc(x + inner_x, y + inner_y, 0),
            Part.LineSegment(vector(x + inner_x, y + half_height), vector(x - inner_x, y + half_height)),
            arc(x - inner_x, y + inner_y, 90),
            Part.LineSegment(vector(x - half_width, y + inner_y), vector(x - half_width, y - inner_y)),
            arc(x - inner_x, y - inner_y, 180),
            Part.Point(vector(x, y)),
        ])
        bottom, bottom_right, right, top_right, top, top_left, left, bottom_left, middle = ids
        for i in range(7):
            self.constrain(Sketcher.Constraint("Tangent", ids[i], 2, ids[i + 1], 1))
        self.constrain(Sketcher.Constraint("Tangent", bottom_left, 2, bottom, 1))
        for line in (bottom, top):
            self.constrain(Sketcher.Constraint("Horizontal", line))
        for line in (left, right):
            self.constrain(Sketcher.Constraint("Vertical", line))
        for corner in (top_right, top_left, bottom_left):
            self.constrain(Sketcher.Constraint("Equal", bottom_right, corner))
        self.constrain(Sketcher.Constraint("Radius", bottom_right, radius), radius_expr)
        self.constrain(Sketcher.Constraint("Symmetric", bottom_left, 3, top_right, 3, middle, 1))
        self.constrain(Sketcher.Constraint("DistanceX", left, 1, right, 1, width), width_expr)
        self.constrain(Sketcher.Constraint("DistanceY", bottom, 1, top, 1, height), height_expr)
        self.place_point(middle, 1, center, center_exprs)

    def rectangle(self, bottom, width, height, bottom_expr, width_expr, height_expr):
        """A rectangle with its left edge on the sketch's y axis, its bottom edge at y = bottom, all following the expressions."""
        corners = [(0, bottom), (width, bottom), (width, bottom + height), (0, bottom + height)]
        ids = self.add([Part.LineSegment(Vector(*corners[i], 0), Vector(*corners[(i + 1) % 4], 0)) for i in range(4)])
        low, right, high, left = ids
        for first, second in zip(ids, ids[1:] + ids[:1]):
            self.constrain(Sketcher.Constraint("Coincident", first, 2, second, 1))
        for line in (low, high):
            self.constrain(Sketcher.Constraint("Horizontal", line))
        for line in (right, left):
            self.constrain(Sketcher.Constraint("Vertical", line))
        self.constrain(Sketcher.Constraint("PointOnObject", low, 1, -2))
        self.constrain(Sketcher.Constraint("DistanceY", -1, 1, low, 1, bottom), bottom_expr)
        self.constrain(Sketcher.Constraint("DistanceX", low, 1, low, 2, width), width_expr)
        self.constrain(Sketcher.Constraint("DistanceY", right, 1, right, 2, height), height_expr)

    def box(self, center, width, height, center_exprs, width_expr, height_expr):
        """A fully constrained rectangle centered on a point."""
        x, y = center
        corners = [(x - width / 2, y - height / 2), (x + width / 2, y - height / 2), (x + width / 2, y + height / 2), (x - width / 2, y + height / 2)]
        ids = self.add([Part.LineSegment(Vector(*corners[i], 0), Vector(*corners[(i + 1) % 4], 0)) for i in range(4)] + [Part.Point(Vector(x, y, 0))])
        low, right, high, left, middle = ids
        for first, second in zip(ids[:4], ids[1:4] + ids[:1]):
            self.constrain(Sketcher.Constraint("Coincident", first, 2, second, 1))
        for line in (low, high):
            self.constrain(Sketcher.Constraint("Horizontal", line))
        for line in (right, left):
            self.constrain(Sketcher.Constraint("Vertical", line))
        self.constrain(Sketcher.Constraint("Symmetric", low, 1, high, 1, middle, 1))
        self.constrain(Sketcher.Constraint("DistanceX", low, 1, low, 2, width), width_expr)
        self.constrain(Sketcher.Constraint("DistanceY", right, 1, right, 2, height), height_expr)
        self.place_point(middle, 1, center, center_exprs)

    def grown_rectangle(self, bounds, corner, amount, amount_expr):
        """A rounded rectangle (bounds and corner radius) grown all around by amount, which follows amount_expr."""
        x0, y0, x1, y1 = bounds
        width, height = x1 - x0, y1 - y0
        self.rounded_rectangle(
            ((x0 + x1) / 2, (y0 + y1) / 2), width + 2 * amount, height + 2 * amount, corner + amount,
            "%g mm + 2 * %s" % (width, amount_expr), "%g mm + 2 * %s" % (height, amount_expr), "%g mm + %s" % (corner, amount_expr),
        )

    def join(self, first, second, kind):
        """Joins the touching ends of two geometries with a Coincident or (end to end) Tangent constraint."""
        ends = [(self.geometry[first].StartPoint, 1), (self.geometry[first].EndPoint, 2)]
        others = [(self.geometry[second].StartPoint, 1), (self.geometry[second].EndPoint, 2)]
        first_end, second_end = next((end, other) for point, end in ends for touching, other in others if (point - touching).Length < 1e-6)
        self.constrain(Sketcher.Constraint(kind, first, first_end, second, second_end))

    def band_front(self, cut, half_width, edge, radius, junction_radius, half_width_expr, edge_expr, radius_expr):
        """The part of HUGE in front of the line y = cut and outside a centered rounded rectangle with its front
        edge at y = edge (below 0). Where the cut line meets the rectangle's sides, the corners are rounded by
        junction_radius. The sides and the front edge follow the expressions (edge_expr is the distance from
        the origin to the edge), and HUGE and the cut line stay fixed."""
        min_x, min_y, max_x, _ = HUGE.bounds
        corner_y, junction_y = edge + radius, cut - junction_radius

        def line(start, end):
            return Part.LineSegment(Vector(*start, 0), Vector(*end, 0))

        def arc(center, arc_radius, start):
            return Part.ArcOfCircle(Part.Circle(Vector(*center, 0), Vector(0, 0, 1), arc_radius), math.radians(start), math.radians(start + 90))

        ids = self.add([
            line((min_x, cut), (min_x, min_y)),
            line((min_x, min_y), (max_x, min_y)),
            line((max_x, min_y), (max_x, cut)),
            line((max_x, cut), (half_width + junction_radius, cut)),
            arc((half_width + junction_radius, junction_y), junction_radius, 90),
            line((half_width, junction_y), (half_width, corner_y)),
            arc((half_width - radius, corner_y), radius, -90),
            line((half_width - radius, edge), (radius - half_width, edge)),
            arc((radius - half_width, corner_y), radius, 180),
            line((-half_width, corner_y), (-half_width, junction_y)),
            arc((-half_width - junction_radius, junction_y), junction_radius, 0),
            line((-half_width - junction_radius, cut), (min_x, cut)),
        ])
        outer_left, outer_front, outer_right, right_cut, right_junction, right_side, right_corner, edge_line, left_corner, left_side, left_junction, left_cut = ids
        arcs = (right_junction, right_corner, left_corner, left_junction)
        for geometry in (outer_left, outer_front, outer_right):
            self.constrain(Sketcher.Constraint("Block", geometry))
        for first, second in zip(ids, ids[1:] + ids[:1]):
            self.join(first, second, "Tangent" if first in arcs or second in arcs else "Coincident")
        for geometry in (right_cut, edge_line, left_cut):
            self.constrain(Sketcher.Constraint("Horizontal", geometry))
        for geometry in (right_side, left_side):
            self.constrain(Sketcher.Constraint("Vertical", geometry))
        self.constrain(Sketcher.Constraint("Equal", right_corner, left_corner))
        self.constrain(Sketcher.Constraint("Radius", right_corner, radius), radius_expr)
        self.constrain(Sketcher.Constraint("Equal", right_junction, left_junction))
        self.constrain(Sketcher.Constraint("Radius", right_junction, junction_radius))
        self.constrain(Sketcher.Constraint("DistanceX", -1, 1, right_side, 1, half_width), half_width_expr)
        self.constrain(Sketcher.Constraint("DistanceX", left_side, 1, -1, 1, half_width), half_width_expr)
        self.constrain(Sketcher.Constraint("DistanceY", edge_line, 1, -1, 1, -edge), edge_expr)

    def open_back_surround(self, half_width, half_height, radius, half_width_expr, half_height_expr, radius_expr):
        """The part of HUGE outside a centered rounded rectangle, less the strip behind the rectangle's straight back
        edge (between its back corners). The rectangle follows the expressions, and HUGE stays fixed."""
        min_x, min_y, max_x, max_y = HUGE.bounds
        inner_x, inner_y = half_width - radius, half_height - radius

        def line(start, end):
            return Part.LineSegment(Vector(*start, 0), Vector(*end, 0))

        def arc(center, start):
            return Part.ArcOfCircle(Part.Circle(Vector(*center, 0), Vector(0, 0, 1), radius), math.radians(start), math.radians(start + 90))

        ids = self.add([
            line((min_x, max_y), (min_x, min_y)),
            line((min_x, min_y), (max_x, min_y)),
            line((max_x, min_y), (max_x, max_y)),
            line((max_x, max_y), (inner_x, max_y)),
            line((inner_x, max_y), (inner_x, half_height)),
            arc((inner_x, inner_y), 0),
            line((half_width, inner_y), (half_width, -inner_y)),
            arc((inner_x, -inner_y), -90),
            line((inner_x, -half_height), (-inner_x, -half_height)),
            arc((-inner_x, -inner_y), 180),
            line((-half_width, -inner_y), (-half_width, inner_y)),
            arc((-inner_x, inner_y), 90),
            line((-inner_x, half_height), (-inner_x, max_y)),
            line((-inner_x, max_y), (min_x, max_y)),
        ])
        outer_left, outer_front, outer_right, right_top, right_strip, right_back, right_side, right_front, front, left_front, left_side, left_back, left_strip, left_top = ids
        arcs = (right_back, right_front, left_front, left_back)
        strips = (right_strip, left_strip)
        for geometry in (outer_left, outer_front, outer_right):
            self.constrain(Sketcher.Constraint("Block", geometry))
        for first, second in zip(ids, ids[1:] + ids[:1]):
            # The strip's sides meet the back corners square, at the corners' tops.
            tangent = (first in arcs or second in arcs) and first not in strips and second not in strips
            self.join(first, second, "Tangent" if tangent else "Coincident")
        for geometry in (right_top, front, left_top):
            self.constrain(Sketcher.Constraint("Horizontal", geometry))
        for geometry in (right_strip, right_side, left_side, left_strip):
            self.constrain(Sketcher.Constraint("Vertical", geometry))
        for strip, corner in ((right_strip, right_back), (left_strip, left_back)):
            self.constrain(Sketcher.Constraint("PointOnObject", corner, 3, strip))
        for corner in (right_front, left_front, left_back):
            self.constrain(Sketcher.Constraint("Equal", right_back, corner))
        self.constrain(Sketcher.Constraint("Radius", right_back, radius), radius_expr)
        self.constrain(Sketcher.Constraint("DistanceX", -1, 1, right_side, 1, half_width), half_width_expr)
        self.constrain(Sketcher.Constraint("DistanceX", left_side, 1, -1, 1, half_width), half_width_expr)
        self.constrain(Sketcher.Constraint("DistanceY", front, 1, -1, 1, half_height), half_height_expr)
        self.constrain(Sketcher.Constraint("DistanceY", -1, 1, right_back, 2, half_height), half_height_expr)
        self.constrain(Sketcher.Constraint("DistanceY", -1, 1, left_back, 1, half_height), half_height_expr)

    def shell_end_rounds(self, half_width, cut, radius, half_width_expr, radius_expr):
        """Rounds off the inside corners of shells that lie outside x = +-half_width and end at y = cut. Each
        profile runs on into the air inside the shell and behind its end, so no face lands on an existing one."""
        for sign in (1, -1):
            corner_x = sign * half_width
            center = Vector(corner_x + sign * radius, cut - radius, 0)
            # The arc runs counterclockwise: from the end (y = cut) to the inside face on the right, the other way on the left.
            start, end_point, side_point = (90, 1, 2) if sign > 0 else (0, 2, 1)
            ids = self.add([
                Part.ArcOfCircle(Part.Circle(center, Vector(0, 0, 1), radius), math.radians(start), math.radians(start + 90)),
                Part.LineSegment(Vector(corner_x, cut - radius, 0), Vector(corner_x - sign, cut - radius, 0)),
                Part.LineSegment(Vector(corner_x - sign, cut - radius, 0), Vector(corner_x - sign, cut + 1, 0)),
                Part.LineSegment(Vector(corner_x - sign, cut + 1, 0), Vector(corner_x + sign * radius, cut + 1, 0)),
                Part.LineSegment(Vector(corner_x + sign * radius, cut + 1, 0), Vector(corner_x + sign * radius, cut, 0)),
            ])
            arc, inside, inner, behind, outer = ids
            for first, second in zip(ids, ids[1:] + ids[:1]):
                self.join(first, second, "Coincident")
            for line in (inside, behind):
                self.constrain(Sketcher.Constraint("Horizontal", line))
            for line in (inner, outer):
                self.constrain(Sketcher.Constraint("Vertical", line))
            self.constrain(Sketcher.Constraint("Radius", arc, radius), radius_expr)
            # A quarter arc: the center lines up with both ends.
            self.constrain(Sketcher.Constraint("Horizontal", arc, 3, arc, side_point))
            self.constrain(Sketcher.Constraint("Vertical", arc, 3, arc, end_point))
            if sign > 0:
                self.constrain(Sketcher.Constraint("DistanceX", -1, 1, arc, side_point, half_width), half_width_expr)
                self.constrain(Sketcher.Constraint("DistanceX", inside, 2, inside, 1, 1))
            else:
                self.constrain(Sketcher.Constraint("DistanceX", arc, side_point, -1, 1, half_width), half_width_expr)
                self.constrain(Sketcher.Constraint("DistanceX", inside, 1, inside, 2, 1))
            self.constrain(Sketcher.Constraint("DistanceY", -1, 1, arc, end_point, cut))
            self.constrain(Sketcher.Constraint("DistanceY", -1, 1, behind, 1, cut + 1))

    def build(self, sketch):
        sketch.addGeometry(self.geometry)
        sketch.addConstraint(self.constraints)
        for index, expression in self.expressions:
            sketch.setExpression("Constraints[%d]" % index, expression)


def origin_feature(body, role):
    return next(feature for feature in body.Origin.OriginFeatures if feature.Role == role)


def add_sketch(body, label, support, **offsets):
    """A sketch on a plane or frame. Offsets are expressions for AttachmentOffset.Base x, y, z."""
    sketch = body.newObject("Sketcher::SketchObject", label)
    # FreeCAD 26.3 can turn on internal faces for new sketches (the Sketcher MakeInternals preference). Keep them off
    # so the build doesn't depend on the preference.
    sketch.MakeInternals = False
    sketch.AttachmentSupport = [(support, "")]
    sketch.MapMode = "ObjectXY"
    for axis, expression in offsets.items():
        sketch.setExpression("AttachmentOffset.Base." + axis, expression)
    return sketch


def shape_sketch(body, label, support, shapes, **offsets):
    sketch = add_sketch(body, label, support, **offsets)
    builder = SketchBuilder()
    for shape in shapes:
        builder.shape(shape)
    builder.build(sketch)
    return sketch


def circle_sketch(body, label, support, centers, diameter, **offsets):
    """Circles sized by a Params diameter (given by name) or a fixed one (in mm)."""
    sketch = add_sketch(body, label, support, **offsets)
    builder = SketchBuilder()
    for center in centers:
        if isinstance(diameter, str):
            builder.circle(center, layout.DEFAULTS[diameter], "Params." + diameter)
        else:
            builder.circle(center, diameter)
    builder.build(sketch)
    return sketch


def set_length(feature, length):
    if isinstance(length, str):
        feature.setExpression("Length", length)
    else:
        feature.Length = length


def add_pocket(body, label, sketch, length=None, reversed=False, symmetric=False):
    """A pocket into the sketch's back side (Reversed cuts toward its normal). No length cuts through all."""
    pocket = body.newObject("PartDesign::Pocket", label)
    pocket.Profile = sketch
    if length is None:
        pocket.Type = "ThroughAll"
    else:
        pocket.Type = "Length"
        set_length(pocket, length)
    if symmetric:
        pocket.SideType = "Symmetric"
    pocket.Reversed = reversed
    sketch.Visibility = False
    return pocket


def add_pad(body, label, sketch, length, reversed=False):
    """A pad toward the sketch's normal (Reversed pads toward its back side)."""
    pad = body.newObject("PartDesign::Pad", label)
    pad.Profile = sketch
    pad.Type = "Length"
    set_length(pad, length)
    pad.Reversed = reversed
    sketch.Visibility = False
    return pad


def add_counterbored_holes(body, prefix, centers, plane, **offsets):
    """Screw holes cut down from a plane, with counterbores for the heads. Offsets are the plane's AttachmentOffset expressions."""
    sketch = circle_sketch(body, prefix + "CounterboresSketch", plane, centers, "CounterboreDiameter", **offsets)
    add_pocket(body, prefix + "Counterbores", sketch, "1 mm + Params.ScrewHeadHeight + 0.2 mm")
    sketch = circle_sketch(body, prefix + "HolesSketch", plane, centers, "M3Clearance", **offsets)
    add_pocket(body, prefix + "Holes", sketch)
