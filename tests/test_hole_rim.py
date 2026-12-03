"""tdmg.hole_rim: the colors at a hanging hole's edge
(docs/plans/2026-12-01-hanging-hole-design.md, "Addendum 2026-12-02: the colors at the
hole's edge")."""
import math

import numpy as np
import pytest
import shapely

from tdmg.color_trace import EDGE_SLACK, fine_inside, fine_inside_box
from tdmg.hanging_hole import HOLE_SEGMENTS, hole_polygon
from tdmg.hole_rim import RIM_METHOD, clean_rim

S = 4
H = W = 60
# x_mm = x_px, y_mm = H - y_px (tdmg.flat.to_model's form with scale 1).
T = {"scale_mm_per_px": 1.0, "x0_px": 0.0, "y1_px": float(H)}
BASE, LINE, RED, GAP = 0, 1, 2, 255
CENTRE = (30.0, 30.0)                   # mm; the same point in source px
R_HOLE = 8.0


def _rings(*bands):
    """A fine map: label BASE, with each (r0, r1, label) ring around CENTRE (source px)."""
    i, j = np.mgrid[0:H * S, 0:W * S]
    r = np.hypot((j + 0.5) / S - CENTRE[0], (i + 0.5) / S - (H - CENTRE[1]))
    fine = np.full((H * S, W * S), BASE, np.uint8)
    for r0, r1, label in bands:
        fine[(r >= r0) & (r < r1)] = label
    return fine, r


def _geometry():
    region = shapely.box(0.0, 0.0, float(W), float(H))
    hole = hole_polygon(CENTRE, R_HOLE)
    return region, shapely.difference(region, hole), hole


def _clean(fine, **kw):
    region, holed, hole = _geometry()
    args = {"region_mm": region, "holed_mm": holed, "hole_mm": hole, "transform": T,
            "opening_px": 2.0, "halo_opening_px": 1.5, "line_index": None, "edge_px": None,
            "fixed": (GAP,)}
    args.update(kw)
    return clean_rim(fine, S, **args)


def test_fine_inside_box_is_the_window_of_fine_inside():
    _region, holed, _ = _geometry()
    whole = fine_inside(holed, T, (H, W), S)
    box = (70, 190, 50, 230)
    assert np.array_equal(fine_inside_box(holed, T, box, S), whole[70:190, 50:230])


def test_a_thin_crescent_between_the_hole_and_the_line_goes_to_the_line():
    # Red 1 px wide (4 fine px) at the rim, then the line 3 px wide: the opening (2 px)
    # removes the red, whose nearest kept color is the line (the hole is outside).
    fine, _r = _rings((R_HOLE, R_HOLE + 1, RED), (R_HOLE + 1, R_HOLE + 4, LINE))
    rim = _clean(fine)
    _, holed, _ = _geometry()
    holed_px = fine_inside(holed, T, (H, W), S)
    assert not (rim.fine[holed_px] == RED).any()
    assert rim.cleaned_px == int(np.count_nonzero(holed_px & (fine == RED)))
    assert rim.widened_px == 0 and rim.method == RIM_METHOD
    assert not rim.fine.flags.writeable
    assert np.array_equal(rim.fine[~holed_px], fine[~holed_px])     # the hole, outside


def test_only_pixels_within_the_reach_of_the_hole_change():
    fine, r = _rings((R_HOLE, R_HOLE + 1, RED), (R_HOLE + 1, R_HOLE + 4, LINE))
    fine[5 * S:5 * S + 3, :] = RED               # a thin strip far from the hole: stays
    rim = _clean(fine)
    assert rim.reach_px == pytest.approx(2.0 * S + EDGE_SLACK)
    changed = rim.fine != fine
    assert changed.any()
    vertex = R_HOLE / math.cos(math.pi / HOLE_SEGMENTS)
    assert (r[changed] <= vertex + rim.halo_px / S + 1 / S).all()
    assert (rim.fine[5 * S:5 * S + 3] == RED).all()


def test_a_line_meeting_the_hole_is_widened_at_the_rim():
    # The line 1 px wide around the hole, then the base: widened to 3 px from the rim.
    fine, r = _rings((R_HOLE, R_HOLE + 1, LINE))
    rim = _clean(fine, line_index=LINE, edge_px=3.0, opening_px=0.5)
    _, holed, _ = _geometry()
    holed_px = fine_inside(holed, T, (H, W), S)
    apothem_ring = R_HOLE / math.cos(math.pi / HOLE_SEGMENTS)       # the polygon's vertices
    assert rim.widened_px > 0
    assert (rim.fine[holed_px & (r <= R_HOLE + 3.0)] == LINE).all()
    assert not (rim.fine[r > apothem_ring + 3.0 + 2 * EDGE_SLACK / S] == LINE).any()
    assert rim.reach_px == pytest.approx(3.0 * S + EDGE_SLACK)


def test_without_a_line_nothing_is_widened():
    fine, _ = _rings((R_HOLE, R_HOLE + 1, LINE))
    rim = _clean(fine, opening_px=0.5)
    assert rim.widened_px == 0
    assert not ((rim.fine == LINE) & (fine != LINE)).any()       # no pixel became line


def test_fixed_labels_are_never_changed_or_given():
    # A groove (GAP) 1 px wide at the rim: not opened, not filled, never given out.
    fine, _ = _rings((R_HOLE, R_HOLE + 1, GAP), (R_HOLE + 1, R_HOLE + 2, RED))
    rim = _clean(fine)
    assert np.array_equal(rim.fine == GAP, fine == GAP)


def test_bad_arguments_are_refused():
    from tdmg.color_trace import TraceError
    fine, _ = _rings()
    with pytest.raises(TraceError):
        _clean(fine, opening_px=0.0)
    with pytest.raises(TraceError):
        _clean(fine, line_index=LINE, edge_px=-1.0)
    with pytest.raises(TraceError):
        _clean(fine.astype(np.float32))



# --- review fixes (research/reviews/2026-12-01-traced-outline-and-hole/
# codex-review-edge-and-rim.txt, Medium 1; Claude's review, Important 1) -------------------

WHOLE = 10 ** 6       # a first margin that makes the window the whole map


def _stripes(left_mm, right_mm):
    """Codex's reproduction: a 20 x 20 mm square at 0.1 mm per source px, supersample 4,
    alternating 0.5 mm vertical stripes (labels 0 and 1), solid label 2 at x < left_mm and
    label 3 at x >= right_mm; a 5 mm hole centred at x = 10 mm, about 0.9 mm below the
    top; the rim opened at 0.55 mm, the halo at 0.4 mm."""
    mmpx, s = 0.1, 4
    n = 200
    t = {"scale_mm_per_px": mmpx, "x0_px": 0.0, "y1_px": float(n)}
    x_mm = (np.arange(n * s) + 0.5) / s * mmpx
    row = (np.floor(x_mm / 0.5) % 2).astype(np.uint8)
    row[x_mm < left_mm] = 2
    row[x_mm >= right_mm] = 3
    fine = np.repeat(row[None], n * s, axis=0)
    region = shapely.box(0.0, 0.0, n * mmpx, n * mmpx)
    hole = hole_polygon((10.0, 20.0 - 0.9 - 2.6), 2.5)
    kw = {"region_mm": region, "holed_mm": shapely.difference(region, hole), "hole_mm": hole,
          "transform": t, "opening_px": 0.55 / mmpx, "halo_opening_px": 0.4 / mmpx,
          "fixed": (GAP,)}
    return fine, s, kw


@pytest.mark.parametrize(("left", "right"), [(5.0, 13.0), (4.0, 16.0)])
def test_the_rim_does_not_depend_on_the_window(left, right):
    # Codex Medium 1: the nearest kept color can lie outside a fixed window. With solid
    # colors at x < 5 and x >= 13 mm the window held only the farther one; at 4 and 16 mm
    # it held none, and nothing was cleaned. The result must be the whole map's.
    # 0.5 mm stripes through the hole are an adversarial map: the cleanup leaves pieces too
    # thin to print, and the postcondition refuses it (Codex's second review of the
    # fixes). The window and the whole map must refuse alike, at the same pixel.
    from tdmg.hole_rim import RimCheckError
    fine, s, kw = _stripes(left, right)
    with pytest.raises(RimCheckError) as got:
        clean_rim(fine, s, **kw)
    with pytest.raises(RimCheckError) as whole:
        clean_rim(fine, s, **kw, _min_margin=WHOLE)
    assert got.value.at_px == whole.value.at_px and str(got.value) == str(whole.value)


def _keep_band():
    """Claude's review, Important 1 (keepband.py): a 0.5 mm band (label 1) along the top
    edge of a 16 x 10 mm model at 0.1 mm per source px, a 5 mm hole 0.9 mm below the edge;
    the rim opened at 0.55 mm removes the band's lower part near the hole and leaves a
    thinner remnant above it."""
    mmpx, s, h, w = 0.1, 4, 100, 160
    t = {"scale_mm_per_px": mmpx, "x0_px": 0.0, "y1_px": float(h)}
    region = shapely.box(0, 0, w * mmpx, h * mmpx)
    hole = hole_polygon((8.0, h * mmpx - 0.9 - 2.5), 2.5)
    fine = np.zeros((h * s, w * s), np.uint8)
    fine[:20, :] = 1
    kw = {"region_mm": region, "holed_mm": shapely.difference(region, hole), "hole_mm": hole,
          "transform": t, "opening_px": 0.55 / mmpx, "halo_opening_px": 0.4 / mmpx,
          "fixed": (GAP,)}
    return fine, s, kw


def _thin_run(fine, s):
    """The longest run of columns where the band (label 1) is there but thinner than 0.4 mm
    (16 fine rows), in fine columns."""
    count = (fine[:40] == 1).sum(axis=0)
    thin = (count > 0) & (count < 0.4 / 0.1 * s)
    best = run = 0
    for v in thin:
        run = run + 1 if v else 0
        best = max(best, run)
    return best


def test_no_piece_thinner_than_the_opening_is_left_beside_the_rim():
    fine, s, kw = _keep_band()
    # The review's reproduction left the band 0.30 mm thick along the hole: the rim's
    # opening removed the band's side within the rim, although the band does not touch the
    # hole (the base lies between). Now only pieces that touch the hole are removed: the
    # band stays at least 0.5 mm everywhere, and the base strip between it and the hole
    # (0.4 mm, too thin at the rim) is given to the band.
    rim = clean_rim(fine, s, **kw)
    assert int((rim.fine[:40] == 1).sum(axis=0).min()) == 20
    assert _thin_run(rim.fine, s) == 0
    assert rim.cleaned_px > 0
    from scipy import ndimage
    holed = fine_inside(kw["holed_mm"], kw["transform"], (100, 160), s)
    hole = fine_inside(kw["region_mm"], kw["transform"], (100, 160), s) & ~holed
    d_hole = ndimage.distance_transform_edt(~hole)
    changed = rim.fine != fine
    assert changed.any() and (d_hole[changed] <= rim.halo_px).all()     # bounded
    # No cascade: the 0.5 mm band away from the hole is untouched.
    assert (rim.fine[:20, :100] == 1).all() and (rim.fine[:20, -100:] == 1).all()
    whole = clean_rim(fine, s, **kw, _min_margin=WHOLE)
    assert np.array_equal(rim.fine, whole.fine)


def test_the_halo_reach_is_recorded():
    fine, _ = _rings()
    rim = _clean(fine)
    assert rim.halo_px == pytest.approx(rim.reach_px + 1.5 * S + EDGE_SLACK)


def test_the_widening_never_takes_a_fixed_label():
    # A groove (GAP) just beyond a line that meets the hole: within the widening's reach,
    # but a groove holds no plastic and is never changed.
    # The line widens over the base between it and the groove, and not past the groove
    # (there it would be an island of line; the postcondition found that).
    fine, r = _rings((R_HOLE, R_HOLE + 0.5, LINE), (R_HOLE + 1, R_HOLE + 2, GAP))
    rim = _clean(fine, line_index=LINE, edge_px=3.0, opening_px=0.5)
    assert rim.widened_px > 0
    assert np.array_equal(rim.fine == GAP, fine == GAP)
    assert not (rim.fine[r > R_HOLE + 2] == LINE).any()


# --- Codex's review of the fixes (codex-review-edge-and-rim-fixes.txt, Medium) ----------

def _codex_neck():
    """Codex's reproduction: a 400 x 400 fine map at supersample 4, 0.1 mm per source px;
    a 0.5 mm line (label 1) down to a wedge that widens towards a 5 mm hole, cleaned first
    as trace_line cleans (open_mask at 16 fine px, 0.4 mm, then nearest_kept); the rim at
    0.55 mm with the line widened, the halo at 0.4 mm."""
    from tdmg.color import open_mask
    from tdmg.color_trace import nearest_kept
    fine = np.zeros((400, 400), np.uint8)
    fine[40:300, 67:87] = 1
    yy, xx = np.mgrid[0:400, 0:400]
    fine[(xx >= 67) & (xx < 127) & (np.abs(yy - 120) < 0.6 * (xx - 67) + 10)] = 1
    kept = np.zeros(fine.shape, bool)
    for c in (0, 1):
        kept |= open_mask(fine == c, 16)
    fine = nearest_kept(fine, kept, ~kept)
    region = shapely.box(0, 0, 10, 10)
    hole = hole_polygon((5, 6.5), 2.5)
    kw = {"region_mm": region, "holed_mm": shapely.difference(region, hole), "hole_mm": hole,
          "transform": {"scale_mm_per_px": 0.1, "x0_px": 0.0, "y1_px": 100.0},
          "opening_px": 5.5, "halo_opening_px": 4, "line_index": 1, "edge_px": 5.5,
          "fixed": (GAP,)}
    return fine, kw


def test_the_rim_leaves_no_neck_in_a_line_beside_it():
    # Before: the line, 20 fine px (0.50 mm) at row 175, became 14 after the rim pass
    # and 8 (0.20 mm) after the halo pass, and opened at 0.4 mm it fell in two.
    from scipy import ndimage

    from tdmg.color import open_mask
    fine, kw = _codex_neck()
    assert int((fine[175] == 1).sum()) == 20
    assert ndimage.label(open_mask(fine == 1, 16))[1] == 1
    rim = clean_rim(fine, 4, **kw)
    assert int((rim.fine[175] == 1).sum()) >= 20
    assert ndimage.label(open_mask(rim.fine == 1, 16))[1] == 1
    whole = clean_rim(fine, 4, **kw, _min_margin=WHOLE)
    assert np.array_equal(rim.fine, whole.fine)


def test_a_thin_piece_that_does_not_touch_the_hole_is_left():
    # A 0.5 mm red ring (thinner than the rim's 0.55 mm opening) 0.1 mm from the hole,
    # with the base between: the base strip at the rim is cleaned, the ring is not cut.
    fine, r = _rings((R_HOLE + 0.4, R_HOLE + 2.4, RED))
    rim = _clean(fine, opening_px=2.2, halo_opening_px=1.6)
    vertex = R_HOLE / math.cos(math.pi / HOLE_SEGMENTS)
    beyond = r > vertex + 0.4 + 2 / S
    assert np.array_equal(rim.fine[beyond] == RED, fine[beyond] == RED)


def test_the_window_grows_until_the_nearest_candidate_is_certain():
    # Every pixel near the hole is a thin ring (removed) or a groove (fixed, never a
    # candidate); the only candidates are a solid color far beyond the first window.
    n, s = 200, 4
    t = {"scale_mm_per_px": 0.1, "x0_px": 0.0, "y1_px": float(n)}
    fine = np.full((n * s, n * s), GAP, np.uint8)
    yy, xx = np.mgrid[0:n * s, 0:n * s]
    r = np.hypot((xx + 0.5) / s * 0.1 - 10.0, (n * s - yy - 0.5) / s * 0.1 - 10.0)
    fine[(r >= 2.5) & (r < 3.0)] = 1          # a 0.5 mm ring at the hole: removed
    fine[xx < 20] = 2                         # solid, far away
    region = shapely.box(0.0, 0.0, 20.0, 20.0)
    hole = hole_polygon((10.0, 10.0), 2.5)
    kw = {"region_mm": region, "holed_mm": shapely.difference(region, hole), "hole_mm": hole,
          "transform": t, "opening_px": 5.5, "halo_opening_px": 4.0, "fixed": (GAP,)}
    got = clean_rim(fine, s, **kw)
    whole = clean_rim(fine, s, **kw, _min_margin=WHOLE)
    assert got.window[2] == 0                 # it grew to the solid color
    assert np.array_equal(got.fine, whole.fine)
    assert set(np.unique(got.fine[(r >= 2.6) & (r < 2.9)])) == {2}


# --- the postcondition (Codex's second review of the fixes,
# codex-review-edge-and-rim-fixes2.txt, Medium; the controller's decision 2026-12-03) ------

def _codex_square(fine):
    region = shapely.box(0, 0, 10, 10)
    hole = hole_polygon((5, 5), 2.5)
    kw = {"region_mm": region, "holed_mm": shapely.difference(region, hole), "hole_mm": hole,
          "transform": {"scale_mm_per_px": 0.1, "x0_px": 0.0, "y1_px": 100.0},
          "opening_px": 5.5, "halo_opening_px": 4, "fixed": (GAP,)}
    return fine, kw


def test_a_stripe_the_cleanup_would_neck_is_refused():
    # A 0.5 mm stripe through the hole: the rim's fill narrowed it to 0.125 mm at row
    # 200, and opened at 0.4 mm it fell in two (it did not before).
    from tdmg.hole_rim import RimCheckError
    fine = np.zeros((400, 400), np.uint8)
    fine[:, 80:104] = 1
    fine, kw = _codex_square(fine)
    with pytest.raises(RimCheckError, match="too thin to print") as e:
        clean_rim(fine, 4, **kw)
    r, c = e.value.at_px
    assert 0 <= r < 400 and 0 <= c < 400


def test_three_color_stripes_that_would_leave_islands_are_refused():
    # Codex: the cleanup made 20 pieces that a 0.4 mm opening removes whole.
    from tdmg.hole_rim import RimCheckError
    fine = np.tile((np.arange(400) // 20 % 3).astype(np.uint8), (400, 1))
    fine, kw = _codex_square(fine)
    with pytest.raises(RimCheckError, match="too thin to print"):
        clean_rim(fine, 4, **kw)
    with pytest.raises(RimCheckError, match="too thin to print"):
        clean_rim(fine, 4, **kw, _min_margin=WHOLE)


def test_the_postcondition_passes_and_is_recorded_on_a_clean_case():
    fine, kw = _codex_neck()
    rim = clean_rim(fine, 4, **kw)
    assert rim.checked is True
