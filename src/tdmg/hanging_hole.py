"""Where a hanging hole goes: pure placement functions, no I/O.

docs/plans/2026-12-01-hanging-hole-design.md (the owner's choice) and
docs/plans/2026-12-01-traced-outline-and-hole.md, Task 9 and questions 9 and 11.

The hole is a round through-hole on the vertical line (image up, +y in model mm) through
the balance point, the area centroid of the model's outline S. Its centre is the highest
point on that line where the hole, after snap rounding on the storage grid, keeps
fdm.wall.min_thickness of plastic to every edge of S. The functions here only place and
measure; tdmg.colored_flat cuts the hole and records it.

- check_hole_mm: the setting colored_flat.hole_mm, finite and at least
  fdm.hole.min_diameter.
- hole_polygon: the hole as a regular HOLE_SEGMENTS-gon with a given inscribed radius.
- place_hole: the placement, or HoleError naming the largest diameter that fits.
- largest_fitting_diameter: that diameter, by bisection.

The valid centres are found exactly on the line, segment by segment (_top), not on a
negative buffer of S. The plan's buffer (question 11) is not conservative: GEOS rounds a
fillet's segment count to the nearest whole number, so one chord can span up to 1.5 x
pi / (2 QUAD_SEGS), and the buffered set came within 3.411004 mm of a notch tip where
3.412102 mm was needed (Task 9 review).
"""

from __future__ import annotations

import math
import numbers
from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal

import numpy as np
import shapely
from shapely.geometry import LineString, MultiPolygon, Point, Polygon

from tdmg.color_geometry import snap_move_mm, vertex_dist
from tdmg.flat import QUAD_SEGS

HOLE_METHOD = "balance-vertical/1"
WALL_RULE = "fdm.wall.min_thickness"
HOLE_RULE = "fdm.hole.min_diameter"
SETTING = "colored_flat.hole_mm"
# A regular polygon of HOLE_SEGMENTS sides, the circle tdmg.flat's buffers draw
# (4 x QUAD_SEGS), as tdmg.calibration_strip's label holes. An approximation setting.
HOLE_SEGMENTS = 4 * QUAD_SEGS
BISECT_STEPS = 60   # bisection steps for largest_fitting_diameter: numerical, not a threshold


class HoleError(ValueError):
    """The hole cannot be placed or the setting is invalid. largest_mm: the largest
    diameter place_hole accepts there (0.0 if none), when that is known; it is recorded
    even when it is below fdm.hole.min_diameter."""

    def __init__(self, message: str, largest_mm: float | None = None):
        super().__init__(message)
        self.largest_mm = largest_mm


@dataclass(frozen=True, eq=False)
class HolePlacement:
    """A placed hole, in model mm.

    diameter_mm: the asked diameter d. centre_mm: (bx, cy), on the vertical through the
    balance point. balance_mm: (bx, by), S's area centroid. apothem_mm: the polygon's
    inscribed radius, d/2 + snap + vertex_dist, so the gridded hole holds the circle of
    diameter d. circumradius_mm: R = apothem / cos(pi / HOLE_SEGMENTS). polygon:
    hole_polygon(centre, apothem). needed_mm: the centre-to-edge distance required,
    R + wall + 2 snap + vertex_dist. clearance_mm: measured, distance(polygon, S.boundary),
    before the grid; at least wall + 2 snap (place_hole checks it).
    """

    diameter_mm: float
    centre_mm: tuple[float, float]
    balance_mm: tuple[float, float]
    apothem_mm: float
    circumradius_mm: float
    polygon: Polygon
    needed_mm: float
    clearance_mm: float


def _number(name: str, value) -> float:
    """value as a float: a real number, not a bool, finite; otherwise HoleError."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise HoleError(f"{name} must be a number, got {value!r}")
    v = float(value)
    if not math.isfinite(v):
        raise HoleError(f"{name} must be a finite number, got {value!r}")
    return v


def _positive(name: str, value) -> float:
    v = _number(name, value)
    if not v > 0:
        raise HoleError(f"{name} must be above 0, got {value!r}")
    return v


def floor_mm(value: float) -> str:
    """value with 2 decimals, rounded down (2.176 -> "2.17"), so a message never names a
    diameter larger than the one that fits. Decimal(repr(value)): the float's shortest
    decimal form, the one a user would type back."""
    return str(Decimal(repr(float(value))).quantize(Decimal("0.01"), rounding=ROUND_FLOOR))


def check_hole_mm(value, rules: dict) -> float:
    """colored_flat.hole_mm as a float: a finite number (bool refused) of at least
    fdm.hole.min_diameter (rules[HOLE_RULE].default). HoleError otherwise, naming the
    setting and the rule."""
    v = _number(SETTING, value)
    least = float(rules[HOLE_RULE].default)
    if not v >= least:
        raise HoleError(f"{SETTING} is {v:g} mm, below the {least:g} mm of rule "
                        f"{HOLE_RULE}")
    return v


def hole_polygon(centre, apothem: float) -> Polygon:
    """A regular HOLE_SEGMENTS-gon around centre with inscribed radius apothem (its
    vertices on the circle of radius apothem / cos(pi / HOLE_SEGMENTS), the first at angle
    0), as tdmg.calibration_strip's label holes. HoleError for an apothem not above 0."""
    a = _positive("apothem", apothem)
    n = HOLE_SEGMENTS
    radius = a / math.cos(math.pi / n)
    x, y = (float(c) for c in centre)
    return Polygon([(x + radius * math.cos(2 * math.pi * i / n),
                     y + radius * math.sin(2 * math.pi * i / n)) for i in range(n)])


@dataclass(frozen=True, eq=False)
class _Frame:
    """What every fit test on one silhouette shares."""

    silhouette: Polygon | MultiPolygon
    bx: float
    by: float
    segments: np.ndarray   # (n, 4): x0, y0, x1, y1 of every ring segment of S
    chord_mm: float        # the longest piece of the vertical inside S (0.0 if none)
    wall: float
    snap: float
    vd: float


def _frame(silhouette, wall_mm, grid_mm) -> _Frame:
    if not isinstance(silhouette, (Polygon, MultiPolygon)) or silhouette.is_empty:
        raise HoleError("the silhouette must be a non-empty Polygon or MultiPolygon")
    if not silhouette.is_valid:
        raise HoleError(f"the silhouette is not valid: "
                        f"{shapely.is_valid_reason(silhouette)}")
    wall = _positive("wall_mm", wall_mm)
    grid = _positive("grid_mm", grid_mm)
    c = silhouette.centroid
    bx, by = float(c.x), float(c.y)
    _, miny, _, maxy = silhouette.bounds
    line = LineString([(bx, miny - 1), (bx, maxy + 1)])
    inside = shapely.intersection(silhouette, line)
    chord = max((float(p.length) for p in shapely.get_parts(inside)), default=0.0)
    rings = shapely.get_rings(shapely.get_parts(silhouette))
    segments = np.concatenate([np.hstack([xy[:-1], xy[1:]])
                               for xy in (shapely.get_coordinates(r) for r in rings)])
    return _Frame(silhouette, bx, by, segments, chord, wall, snap_move_mm(grid),
                  vertex_dist([silhouette]))


def _sizes(f: _Frame, d: float) -> tuple[float, float, float]:
    """(apothem, R, needed) for diameter d.

    apothem = d/2 + snap + vd: the gridded hole still holds the circle of diameter d
    (as calibration_strip._layout). needed = R + wall + 2 snap + vd: snap rounding moves
    the hole's edge out by at most snap and S's edge in by at most snap
    (calibration_strip._layout checks its walls with 2 x snap_move_mm the same way), and
    vd covers the float64 rounding of the centre's computed distance."""
    apothem = d / 2 + f.snap + f.vd
    r = apothem / math.cos(math.pi / HOLE_SEGMENTS)
    return apothem, r, r + f.wall + 2 * f.snap + f.vd


def near_intervals(segments: np.ndarray, bx: float, r: float) -> np.ndarray:
    """For each segment, the open y interval (lo, hi) of the points (bx, y) at distance
    less than r from it, as rows; segments with no such point are left out.

    The points at distance less than r from a segment form an open capsule: an open disc
    of radius r at each end and the band |cross| < r over the segment's length. It is
    convex and open, so the line meets it in one open interval, the hull of the three
    pieces' intervals, each in closed form:
    - a disc at (px, py): py -/+ sqrt(r^2 - (bx - px)^2), when |bx - px| < r;
    - the band, with u = (ux, uy) the unit direction and w = bx - x0: the projection
      w ux + (y - y0) uy in [0, L] and the offset |(y - y0) ux - w uy| < r, each linear
      in y. A vertical segment (ux = 0) reaches the line only if |w| < r; a horizontal
      one (uy = 0) gives y0 -/+ r exactly. Zero-length segments are discs only.
    The points at exactly r are not in the interval: they are valid centres (Codex
    review 2026-12-01, research/reviews/2026-12-01-traced-outline-and-hole/, finding 2). So a piece
    that only touches the line (a disc with |bx - px| = r, a vertical segment with
    |w| = r, an empty or one-point band) gives nothing."""
    x0, y0, x1, y1 = segments.T
    dx, dy = x1 - x0, y1 - y0
    length = np.hypot(dx, dy)
    lo = np.full(len(segments), np.inf)
    hi = np.full(len(segments), -np.inf)
    for px, py in ((x0, y0), (x1, y1)):
        h2 = r * r - (bx - px) ** 2
        ok = h2 > 0
        h = np.sqrt(np.where(ok, h2, 0.0))
        lo = np.where(ok, np.minimum(lo, py - h), lo)
        hi = np.where(ok, np.maximum(hi, py + h), hi)
    with np.errstate(divide="ignore", invalid="ignore"):
        ux = np.where(length > 0, dx / length, 0.0)
        uy = np.where(length > 0, dy / length, 0.0)
        w = bx - x0
        # projection: w ux + (y - y0) uy in [0, L]
        pa = y0 + (0.0 - w * ux) / uy
        pb = y0 + (length - w * ux) / uy
        p_lo = np.where(uy != 0, np.minimum(pa, pb), -np.inf)
        p_hi = np.where(uy != 0, np.maximum(pa, pb), np.inf)
        p_ok = (uy != 0) | ((w * ux >= 0) & (w * ux <= length))
        # offset: |(y - y0) ux - w uy| <= r
        oa = y0 + (w * uy - r) / ux
        ob = y0 + (w * uy + r) / ux
        o_lo = np.where(ux != 0, np.minimum(oa, ob), -np.inf)
        o_hi = np.where(ux != 0, np.maximum(oa, ob), np.inf)
        o_ok = (ux != 0) | (np.abs(w * uy) < r)
    b_lo, b_hi = np.maximum(p_lo, o_lo), np.minimum(p_hi, o_hi)
    band = (length > 0) & p_ok & o_ok & (b_lo < b_hi)
    lo = np.where(band, np.minimum(lo, b_lo), lo)
    hi = np.where(band, np.maximum(hi, b_hi), hi)
    keep = lo < hi
    return np.column_stack([lo[keep], hi[keep]])


def _top(f: _Frame, d: float) -> float | None:
    """The highest y on the vertical x = bx with distance to S's boundary at least needed
    (for diameter d) and inside S, or None.

    dist((bx, y), boundary) >= needed exactly when y is in no segment's open interval
    (near_intervals with r = needed). The rest of the line is split by those intervals
    into closed gaps; a gap holds no boundary point (a crossing is at distance 0, inside
    its own segment's interval), so it lies wholly inside or wholly outside S, and its
    midpoint (at least needed from the boundary) decides which. The gaps below the lowest
    and above the highest interval are outside S, which is bounded. The top is the upper
    end of the highest gap inside S, as computed (no nudging)."""
    _, _, needed = _sizes(f, d)
    iv = near_intervals(f.segments, f.bx, needed)
    if not len(iv):
        return None
    iv = iv[np.argsort(iv[:, 0], kind="stable")]
    merged: list[list[float]] = []
    for lo, hi in iv:
        if merged and lo < merged[-1][1]:       # open intervals: touching ones stay apart
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([float(lo), float(hi)])
    for k in range(len(merged) - 2, -1, -1):
        a, b = merged[k][1], merged[k + 1][0]
        if shapely.contains_xy(f.silhouette, f.bx, (a + b) / 2):
            return b
    return None


def _largest(f: _Frame) -> float:
    """The largest d in [0, 2 x chord] that place_hole's fit test accepts (_top(f, d)
    above f.by), by BISECT_STEPS bisection steps; 0.0 if none. Every value returned has
    passed that test. The fit is monotone in d: a larger d needs more distance, so its
    valid set lies inside the smaller d's, and its top is no higher."""

    def fits(d: float) -> bool:
        top = _top(f, d)
        return top is not None and top > f.by

    lo, hi = 0.0, 2 * f.chord_mm
    if hi <= 0 or not fits(lo):
        return 0.0
    for _ in range(BISECT_STEPS):
        mid = (lo + hi) / 2
        if fits(mid):
            lo = mid
        else:
            hi = mid
    return lo


def largest_fitting_diameter(silhouette, *, wall_mm, grid_mm) -> float:
    """The largest diameter (mm) that place_hole's fit test accepts on S: on the vertical
    through the balance point, with wall_mm to every edge after the grid, and above the
    balance point; 0.0 if none. Bisection with BISECT_STEPS steps on [0, 2 x the longest
    vertical chord of S at x = bx]. It does not apply fdm.hole.min_diameter.

    The plan (Task 9) leaves out the above-the-balance-point test here. It is kept so that
    the number a refusal names is one place_hole accepts."""
    return _largest(_frame(silhouette, wall_mm, grid_mm))


def _largest_text(largest: float, least: float, where: str) -> str:
    if largest >= least:
        return f"the largest that fits {where} is {floor_mm(largest)} mm"
    return f"no hole of at least {least:g} mm ({HOLE_RULE}) fits {where}"


def place_hole(silhouette, diameter_mm, *, wall_mm, grid_mm,
               min_diameter_mm) -> HolePlacement:
    """The hole of diameter_mm on the vertical through silhouette's balance point, as high
    as it fits with wall_mm (fdm.wall.min_thickness) to every edge after snap rounding on
    the storage grid grid_mm.

    silhouette: the model's outline S in model mm (image up is +y). min_diameter_mm: the
    value of fdm.hole.min_diameter; a smaller diameter_mm is refused, and a refusal never
    names a largest diameter below it as one that fits.

    HoleError, with largest_mm set, when the vertical does not cross S, when no point on
    it fits, or when the highest fitting point is not above the balance point (a hole
    below the centre of mass hangs upside down; plan question 9).

    The guarantee: the centre is inside S, the polygon is inside S, and clearance_mm is
    at least wall_mm + 2 snap_move_mm(grid_mm), so after snap rounding moves each edge by
    at most one snap the wall is still at least wall_mm. RuntimeError if the measured
    placement breaks it: a bug.
    """
    d = _positive("diameter_mm", diameter_mm)
    least = _positive("min_diameter_mm", min_diameter_mm)
    if d < least:
        raise HoleError(f"a {d:g} mm hole is below the {least:g} mm of rule {HOLE_RULE}")
    f = _frame(silhouette, wall_mm, grid_mm)
    where = f"the vertical through the balance point (x = {f.bx:.2f} mm)"
    if f.chord_mm <= 0:
        raise HoleError(f"{where} does not cross the model, so no hole can hang it level",
                        largest_mm=0.0)
    cy = _top(f, d)
    if cy is None:
        largest = _largest(f)
        raise HoleError(f"a {d:g} mm hole does not fit on {where} with {f.wall:g} mm "
                        f"({WALL_RULE}) to the edge; "
                        f"{_largest_text(largest, least, 'there')}", largest_mm=largest)
    if cy <= f.by:
        largest = _largest(f)
        raise HoleError(f"a {d:g} mm hole fits on {where} only as high as y = {cy:.2f} mm, "
                        f"not above the balance point (y = {f.by:.2f} mm), so the ornament "
                        f"would hang upside down; "
                        f"{_largest_text(largest, least, 'above it')}", largest_mm=largest)
    apothem, r, needed = _sizes(f, d)
    centre = (f.bx, cy)
    polygon = hole_polygon(centre, apothem)
    clearance = float(shapely.distance(polygon, f.silhouette.boundary))
    if not (f.silhouette.contains(Point(centre)) and f.silhouette.contains(polygon)
            and clearance >= f.wall + 2 * f.snap):
        raise RuntimeError(f"hanging hole: the placed {d:g} mm hole at {centre} has "
                           f"clearance {clearance:.9g} mm, inside S: "
                           f"{f.silhouette.contains(polygon)}; the method guarantees "
                           f"at least {f.wall:g} mm + 2 snaps inside S")
    return HolePlacement(d, centre, (f.bx, f.by), apothem, r, polygon, needed, clearance)
