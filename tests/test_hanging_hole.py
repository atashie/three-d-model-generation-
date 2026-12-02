"""tdmg.hanging_hole (docs/plans/2026-12-01-traced-outline-and-hole.md, Task 9)."""
import math

import numpy as np
import pytest
import shapely
from shapely.geometry import Polygon

from tdmg.color_geometry import snap_move_mm, storage_grid_mm
from tdmg.flat import QUAD_SEGS
from tdmg.hanging_hole import (
    HOLE_SEGMENTS,
    HoleError,
    check_hole_mm,
    floor_mm,
    hole_polygon,
    largest_fitting_diameter,
    near_intervals,
    place_hole,
)
from tdmg.rules import load_rules

RULES = load_rules()
WALL = RULES["fdm.wall.min_thickness"].default
MIN = RULES["fdm.hole.min_diameter"].default
CHORD = 1 / math.cos(math.pi / (4 * QUAD_SEGS))


def grid(s):
    return storage_grid_mm(float(max(abs(v) for v in s.bounds)))


def place(s, d):
    return place_hole(s, d, wall_mm=WALL, grid_mm=grid(s), min_diameter_mm=MIN)


def notch(half, depth, tip_dx=0.0):
    """box(0, 0, 40, 50) with a V notch down from the top edge, its tip (a reflex vertex)
    at (20 + tip_dx, 50 - depth), its mouth from 20 - half to 20 + half."""
    return Polygon([(0, 0), (40, 0), (40, 50), (20 + half, 50), (20 + tip_dx, 50 - depth),
                    (20 - half, 50), (0, 50)])


def test_a_rectangle_puts_the_hole_at_the_top_on_the_centre_line():
    s = shapely.box(0, 0, 40, 60)
    h = place(s, 5.0)
    assert h.balance_mm == pytest.approx((20, 30))
    assert h.centre_mm[0] == pytest.approx(20, abs=1e-12)
    assert 60 - h.needed_mm * CHORD - 1e-9 <= h.centre_mm[1] <= 60 - h.needed_mm + 1e-9
    assert h.clearance_mm >= WALL
    assert h.polygon.contains(shapely.Point(h.centre_mm).buffer(2.5, quad_segs=64))
    assert len(h.polygon.exterior.coords) == HOLE_SEGMENTS + 1


def test_on_a_box_the_centre_is_exactly_needed_below_the_top():
    s = shapely.box(0, 0, 40, 60)
    h = place(s, 5.0)
    assert h.centre_mm[1] == 60 - h.needed_mm


def test_a_neck_too_narrow_above_moves_the_hole_down_into_the_wide_part():
    # A wide body (0..40 x 0..50) with a 4 mm wide stem up to y = 70 on the centre line.
    s = shapely.union_all([shapely.box(0, 0, 40, 50), shapely.box(18, 50, 22, 70)])
    h = place(s, 5.0)
    assert h.centre_mm[1] < 50 and h.centre_mm[1] > h.balance_mm[1]


def test_the_balance_point_may_lie_outside_the_model():
    # A ring: its centroid is in the hole; the vertical crosses the ring's top.
    s = shapely.Point(0, 0).buffer(30, quad_segs=32).difference(
        shapely.Point(0, 0).buffer(20, quad_segs=32))
    h = place(s, 5.0)
    assert not s.contains(shapely.Point(h.balance_mm))
    assert 20 < h.centre_mm[1] < 30


def test_no_fit_names_the_largest_diameter_that_fits():
    s = shapely.box(0, 0, 4, 60)          # 4 mm wide: d + 2 wall <= 4 -> about 2.2 mm
    with pytest.raises(HoleError, match="largest that fits there is 2.1") as e:
        place(s, 5.0)
    big = e.value.largest_mm
    place(s, big)
    with pytest.raises(HoleError):
        place(s, big + 0.02)
    assert big == pytest.approx(largest_fitting_diameter(s, wall_mm=WALL, grid_mm=grid(s)))


def test_the_largest_named_is_rounded_down():
    # 3.9866 mm wide: the largest is 2 (cos(pi/32) (w/2 - wall - 2 snap) - snap) = 2.1761 mm,
    # which rounds to 2.18 but fits only as 2.17.
    s = shapely.box(0, 0, 3.9866, 60)
    with pytest.raises(HoleError, match=r"largest that fits there is 2\.17 mm") as e:
        place(s, 5.0)
    assert 2.175 < e.value.largest_mm < 2.18
    assert floor_mm(2.176) == "2.17" and floor_mm(2.17) == "2.17" and floor_mm(2.0) == "2.00"


def test_a_hole_that_fits_only_below_the_balance_point_is_refused():
    # An upside-down T: a thin tall stem over a wide heavy foot.
    # The plan's stem went up to y = 80. That puts the balance point at y = 16.67 mm, but a
    # 5 mm hole fits in the foot up to y = 20 - sqrt(needed^2 - 2^2) = 17.235 mm (2 mm from
    # the stem's corners), above it, so that shape places the hole. A stem up to y = 120
    # raises the balance point to y = 25 mm, above every 5 mm fit in the foot.
    s = shapely.union_all([shapely.box(0, 0, 60, 20), shapely.box(28, 20, 32, 120)])
    assert s.centroid.y == pytest.approx(25)
    with pytest.raises(HoleError, match="not above the balance point") as e:
        place(s, 5.0)
    # The number named is one that fits above the balance point (in the 4 mm stem).
    small = e.value.largest_mm
    assert 2.0 < small < 2.2
    assert f"the largest that fits above it is {floor_mm(small)} mm" in str(e.value)
    assert place(s, small).centre_mm[1] > 25


def test_the_plans_t_places_the_hole_in_the_foot_above_the_balance_point():
    s = shapely.union_all([shapely.box(0, 0, 60, 20), shapely.box(28, 20, 32, 80)])
    h = place(s, 5.0)
    assert h.centre_mm[1] == pytest.approx(20 - math.sqrt(h.needed_mm ** 2 - 4), abs=1e-12)
    assert h.centre_mm[1] > h.balance_mm[1] == pytest.approx(50 / 3)


def test_below_the_balance_point_with_nothing_usable_above_says_so():
    # The T with a 2.5 mm stem: above the balance point only holes below 2 mm fit.
    s = shapely.union_all([shapely.box(0, 0, 60, 20), shapely.box(28.75, 20, 31.25, 200)])
    with pytest.raises(HoleError, match=r"no hole of at least 2 mm \(fdm\.hole\.min_diameter"
                                        r"\) fits above it") as e:
        place(s, 5.0)
    assert 0 < e.value.largest_mm < MIN


def test_the_sizes_add_the_grid_snap_and_the_wall():
    s = shapely.box(0, 0, 40, 60)
    snap = snap_move_mm(grid(s))
    h = place(s, 5.0)
    assert h.apothem_mm > 2.5 + snap
    assert h.circumradius_mm == pytest.approx(h.apothem_mm / math.cos(math.pi / HOLE_SEGMENTS))
    assert h.needed_mm > h.circumradius_mm + WALL + 2 * snap
    assert h.clearance_mm >= WALL + 2 * snap


def test_the_largest_diameter_matches_the_closed_form_on_a_strip():
    # 4 mm wide: a centre fits while needed <= 2, that is
    # d <= 2 (cos(pi/32) (2 - wall - 2 snap - vd) - snap - vd) = 2.1702 mm (vd is about
    # 5e-14 mm here; the bisection's own step is about 2^-60 x 240 mm).
    s = shapely.box(0, 0, 4, 60)
    snap = snap_move_mm(grid(s))
    c = math.cos(math.pi / HOLE_SEGMENTS)
    closed = 2 * (c * (2 - WALL - 2 * snap) - snap)
    big = largest_fitting_diameter(s, wall_mm=WALL, grid_mm=grid(s))
    assert big == pytest.approx(closed, abs=1e-9)


def test_a_model_too_small_for_any_hole_says_so():
    s = shapely.box(0, 0, 1.5, 60)   # narrower than two walls
    with pytest.raises(HoleError, match=r"no hole of at least 2 mm \(fdm\.hole\.min_diameter"
                                        r"\) fits there") as e:
        place(s, 2.0)
    assert e.value.largest_mm == 0.0


def test_a_largest_below_the_rule_is_recorded_but_not_named():
    s = shapely.box(0, 0, 3.5, 60)   # the largest is about 1.67 mm, below 2 mm
    with pytest.raises(HoleError, match="no hole of at least 2 mm") as e:
        place(s, 5.0)
    assert 1.6 < e.value.largest_mm < MIN
    assert "1.6" not in str(e.value)


def test_a_diameter_below_the_rule_is_refused():
    with pytest.raises(HoleError, match="fdm.hole.min_diameter"):
        place(shapely.box(0, 0, 40, 60), 1.5)


def test_a_vertical_that_misses_the_model_is_refused():
    s = shapely.union_all([shapely.box(0, 0, 10, 10), shapely.box(30, 0, 40, 10)])
    with pytest.raises(HoleError, match="does not cross the model"):
        place(s, 3.0)


def test_a_multipolygon_puts_the_hole_in_the_part_that_holds_it():
    # A small 10 mm part above a big body: the hole goes in the small part, at its top.
    s = shapely.MultiPolygon([shapely.box(0, 0, 40, 40), shapely.box(15, 50, 25, 60)])
    h = place(s, 5.0)
    assert h.centre_mm[1] == 60 - h.needed_mm
    assert s.geoms[1].contains(h.polygon)
    # A 4 mm part cannot hold it: the hole goes in the body below.
    s = shapely.MultiPolygon([shapely.box(0, 0, 40, 40), shapely.box(18, 50, 22, 60)])
    h = place(s, 5.0)
    assert h.centre_mm[1] == 40 - h.needed_mm
    assert s.geoms[0].contains(h.polygon)


def test_a_reflex_vertex_right_above_the_centre_is_kept_at_needed():
    # The Task 9 review's case: a 1 mm wide, 10 mm deep notch at x = 20. The negative
    # buffer came within 3.411004 mm of the tip, against 3.412102 mm needed.
    s = notch(0.5, 10)
    h = place(s, 5.0)
    tip = shapely.Point(20, 40)
    assert h.centre_mm[1] == pytest.approx(40 - h.needed_mm, abs=1e-12)
    assert tip.distance(shapely.Point(h.centre_mm)) >= h.needed_mm - 1e-12
    assert h.clearance_mm >= WALL + 2 * snap_move_mm(grid(s))


@pytest.mark.parametrize("depth", [4, 6, 8, 10, 15])
def test_notches_place_or_refuse_cleanly(depth):
    for half in np.linspace(0.1, 3, 30):
        for tip_dx in (0.0, -0.7, 1.3):
            s = notch(float(half), depth, tip_dx)
            try:
                h = place(s, 5.0)
            except HoleError:
                continue
            centre = shapely.Point(h.centre_mm)
            assert s.boundary.distance(centre) >= h.needed_mm - 1e-12
            assert h.clearance_mm >= WALL + 2 * snap_move_mm(grid(s))
            # The band tdmg.color_slicing._check_hole holds a hole block to: the centre is
            # at exactly needed from the nearest edge, so the clearance is at most
            # needed - apothem.
            assert s.boundary.distance(centre) == pytest.approx(h.needed_mm, abs=1e-9)
            assert h.clearance_mm <= h.needed_mm - h.apothem_mm + 1e-9


def test_a_shallow_edge_keeps_the_full_height():
    # A sloping top edge from (40, 30) to (0, 70), at 45 degrees to the vertical: the
    # highest centre is needed x sqrt(2) below the edge, exactly. The buffer method lost
    # needed x (CHORD - 1) x sqrt(2) of height here.
    s = Polygon([(0, 0), (40, 0), (40, 30), (0, 70)])
    h = place(s, 5.0)
    bx = h.balance_mm[0]
    edge_y = 70 - bx
    assert h.centre_mm[1] == pytest.approx(edge_y - h.needed_mm * math.sqrt(2), abs=1e-12)
    assert edge_y - h.centre_mm[1] < h.needed_mm * CHORD * math.sqrt(2)


def _near_cases():
    """Segments (x0, y0, x1, y1) against the line x = 0 with r = 3.4 (the Task 9 review's
    probe5.py): fixed cases, then random ones from a fixed seed, a quarter each made
    vertical, horizontal or zero-length."""
    r = 3.4
    cases = [
        [0, 0, 0, 5],              # on the line
        [3, 0, 3, 5],              # vertical, |w| < r
        [r, 0, r, 9],              # vertical, |w| = r exactly: tangent to the line
        [-r, 9, -r, 0],            # the same, the other side and direction
        [r + 1e-6, 0, r + 1e-6, 9],   # vertical, |w| just above r: no interval
        [-1, 2, 4, 2],             # horizontal, crossing the line
        [1, 2, 7, 2],              # horizontal, not reaching x = 0 by its length
        [1, 1, 1, 1],              # zero-length, within r
        [r, 1, r, 1],              # zero-length at |w| = r
        [5, 1, 5, 1],              # zero-length, out of reach
        [-3, -3, 3, 3],            # diagonal through the line
        [r, -4, r + 2, 6],         # starts on the circle of reach, leans away
    ]
    rng = np.random.default_rng(2)
    for _ in range(400):
        c = rng.uniform(-6, 6, 4)
        m = rng.integers(0, 4)
        if m == 0:
            c[2] = c[0]
        if m == 1:
            c[3] = c[1]
        if m == 2:
            c[2:] = c[:2]
        cases.append([float(v) for v in c])
    return r, cases


def test_near_intervals_match_the_true_distance():
    # Each point (0, y) of a fine sample is compared with its true distance to the segment:
    # a point nearer than r must be inside the returned open interval, one farther than r
    # outside it. Points within 1e-9 of r may fall either way (the sampled distance is a
    # float). The points at exactly r are valid centres, so a segment that only touches
    # the line gives no interval (test_a_tangent_piece_forbids_nothing).
    r, cases = _near_cases()
    ys = np.linspace(-12, 12, 4001)
    pts = shapely.points(np.zeros_like(ys), ys)
    for c in cases:
        iv = near_intervals(np.array([c], float), 0.0, r)
        assert len(iv) <= 1
        a, b = (c[0], c[1]), (c[2], c[3])
        geom = shapely.LineString([a, b]) if a != b else shapely.Point(a)
        d = shapely.distance(pts, geom)
        pred = (ys > iv[0, 0]) & (ys < iv[0, 1]) if len(iv) else np.zeros_like(ys, bool)
        assert not (pred & (d > r + 1e-9)).any(), c
        assert not (~pred & (d < r - 1e-9)).any(), c
        if len(iv):   # the ends are at distance r
            ends = shapely.distance(shapely.points([0.0, 0.0], iv[0]), geom)
            assert ends == pytest.approx([r, r], abs=1e-9), c
    assert not len(near_intervals(np.array([[r + 1e-6, 0, r + 1e-6, 9]]), 0.0, r))


@pytest.mark.parametrize("segment", [
    [3.4, 0, 3.4, 9],       # vertical, |w| = r: the whole span is at exactly r
    [-3.4, 9, -3.4, 0],     # the same, the other side and direction
    [3.4, 1, 3.4, 1],       # zero-length at |w| = r: one point at exactly r
    [3.4, -4, 5.4, 6],      # starts on the circle of reach, leans away
])
def test_a_tangent_piece_forbids_nothing(segment):
    # Codex review 2026-12-01, research/reviews/2026-12-01-traced-outline-and-hole/, finding 2: the
    # forbidden set is distance < r (open), so a piece whose nearest point on the line is
    # at exactly r forbids no point.
    assert not len(near_intervals(np.array([segment], float), 0.0, 3.4))


def test_a_centre_at_exactly_needed_from_a_tangent_side_is_placed():
    # Codex review 2026-12-01, research/reviews/2026-12-01-traced-outline-and-hole/, finding 2, its
    # reproduction: the box's half width is exactly needed for 5 mm, so both vertical
    # sides are tangent to the reach of every centre on x = 0, and (0, 60 - needed) is at
    # exactly needed from the top and from both sides.
    # It was refused, naming 4.99 mm as the largest that fits.
    r = 3.412104536187356
    s = shapely.box(-r, 0, r, 60)
    g = storage_grid_mm(60)
    h = place_hole(s, 5.0, wall_mm=WALL, grid_mm=g, min_diameter_mm=MIN)
    assert h.needed_mm == r          # the half width is exactly needed (no rounding)
    assert h.centre_mm == (0.0, 60 - r)
    assert h.clearance_mm >= WALL + 2 * snap_move_mm(g)
    assert largest_fitting_diameter(s, wall_mm=WALL, grid_mm=g) >= 5.0


@pytest.mark.parametrize("bad", [1.99, 0.0, -1.0, float("nan"), float("inf"), True, "5"])
def test_check_hole_mm_refuses_below_the_rule_and_non_numbers(bad):
    with pytest.raises(HoleError, match="fdm.hole.min_diameter|number"):
        check_hole_mm(bad, RULES)


def test_check_hole_mm_accepts_the_rule_minimum_and_more():
    assert check_hole_mm(2.0, RULES) == 2.0 and check_hole_mm(5, RULES) == 5.0


def test_hole_polygon_holds_its_inscribed_circle():
    p = hole_polygon((1.0, 2.0), 2.5)
    assert p.contains(shapely.Point(1, 2).buffer(2.5 - 1e-9, quad_segs=64))
    assert p.exterior.distance(shapely.Point(1, 2)) == pytest.approx(2.5)


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan")])
def test_hole_polygon_refuses_an_apothem_not_above_zero(bad):
    with pytest.raises(HoleError, match="apothem"):
        hole_polygon((0.0, 0.0), bad)
