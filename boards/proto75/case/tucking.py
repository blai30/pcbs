"""The tucked case's tool shapes for case.py. They're plain shapes built from the Params values, so check.py rebuilds
them (update_shapes) whenever it changes a value."""

import Part
from FreeCAD import Vector

import layout


def quadratic(start, middle, end):
    """The quadratic Bezier edge from start to end through middle at its half-way parameter."""
    curve = Part.BezierCurve()
    curve.setPoles([start, middle * 2 - (start + end) * 0.5, end])
    return curve.toShape()


def tuck_keeper(values):
    """The solid the tucked case keeps, lofted through layout.tuck_pieces: ruled between matching exact edges (lines,
    arcs, and quadratic curves) on four rings. They are a flat floor ring, the rulings' ends below the desk, the
    rulings run on above the band edge, and a flared ring above the case. Each ruling between the middle two runs
    through its foot and its band point, so the chamfer crosses the outline at the band edge."""
    # Each ruling runs on past the band edge by rise times its drop below it: 1 mm where the case isn't tucked, up to
    # 9 mm at the back corners. Then the keeper's edge isn't on the case's wall (OCC can't split a face along an
    # edge that lies on it).
    floor, rise, top, flare = -5.0, 0.5, 100.0, 30.0

    def low(point):
        return Vector(*point.band) + Vector(*point.ruling)

    def high(point):
        return Vector(*point.band) - Vector(*point.ruling) * rise

    def flared(point):
        edge = high(point)
        return Vector(edge.x + point.normal[0] * flare, edge.y + point.normal[1] * flare, top)

    rings = (lambda point: Vector(low(point).x, low(point).y, floor), low, high, flared)
    builders = {
        "line": lambda points: Part.LineSegment(*points).toShape(),
        "arc": lambda points: Part.Arc(*points).toShape(),
        "quadratic": lambda points: quadratic(*points),
    }
    pieces = [(piece.kind, piece.samples()) for piece in layout.tuck_pieces(values)]
    wires = [Part.Wire([builders[kind]([ring(point) for point in samples]) for kind, samples in pieces]) for ring in rings]
    keeper = Part.makeLoft(wires, True, True)
    if not keeper.isValid() or len(keeper.Solids) != 1:
        raise ValueError("The tuck keeper isn't one valid solid")
    # Every band point and foot from layout lies on the keeper's surface.
    for band, foot, _ in layout.tuck_sections(values):
        for point in (band, foot):
            distance = keeper.Shells[0].distToShape(Part.Vertex(Vector(*point)))[0]
            if distance > 1e-6:
                raise ValueError("The tuck keeper misses %s by %.2g mm" % (point, distance))
    return keeper


def tuck_seam_band(values):
    """The band under the top case's shell end (layout.tuck_seam) all the way around: from 5 mm out of the outline to
    3 mm in, and from under the desk up to the flat end. Ruled through rings at matching points of layout.seam_pieces."""
    outside, inside, floor = 5.0, 3.0, -5.0

    def ring(distance, low):
        def at(point):
            x, y, z = layout.tuck_seam_point(values, point, distance)
            return Vector(x, y, floor if low else z)

        return at

    def edge(kind, points):
        if kind == "line":
            return Part.LineSegment(points[0], points[-1]).toShape()
        if kind == "quadratic":
            return quadratic(*points)
        # Around the corners the end tilts with the plate and the seam rises to the hook line, so no ring is an arc.
        curve = Part.BSplineCurve()
        curve.interpolate(Points=points, Parameters=[i / (len(points) - 1) for i in range(len(points))])
        return curve.toShape()

    pieces = layout.seam_pieces(values)
    wires = []
    for at in (ring(-outside, True), ring(-outside, False), ring(inside, False), ring(inside, True)):
        edges = []
        for piece in pieces:
            start, end = piece.along
            count = {"line": 1, "quadratic": 2}.get(piece.kind, 12)
            edges.append(edge(piece.kind, [at(piece.point(start + (end - start) * i / count)) for i in range(count + 1)]))
        wires.append(Part.Wire(edges))
    band = Part.makeLoft(wires, True, True, True)
    if not band.isValid() or len(band.Solids) != 1:
        raise ValueError("The tuck seam band isn't one valid solid")
    return band


def seam_back(values):
    """Everything between the back corners, behind the sides."""
    radius = values["CornerRadius"]
    return Part.makeBox(layout.derive(values)["CaseWidth"] - 2 * radius, 100, 200, Vector(radius, layout.band_corner(values) - 10, -100))


# The tool shapes by object name.
SHAPES = {
    "TuckKeeper": tuck_keeper,
    "TuckSeamBack": seam_back,
    "TuckSeamBandLoft": tuck_seam_band,
    "TuckSeamLedgeLoft": tuck_seam_band,
}


def add_shape(doc, name, values):
    """A hidden Part::Feature holding the named tool shape."""
    feature = doc.addObject("Part::Feature", name)
    feature.Shape = SHAPES[name](values)
    feature.Visibility = False
    return feature


def update_shapes(doc, values):
    """Rebuilds the tool shapes from values, for a document with the tucked form."""
    # Both seam lofts share one band.
    built = {}
    for name, build in SHAPES.items():
        feature = doc.getObject(name)
        if feature is not None:
            if build not in built:
                built[build] = build(values)
            feature.Shape = built[build]
