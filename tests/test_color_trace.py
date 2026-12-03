"""tdmg.color_trace: the traced outline on the fine map
(docs/plans/2026-12-01-traced-outline-and-hole.md, Task 3)."""
import numpy as np
import pytest
import shapely
from scipy import ndimage

from tdmg.color_outline import stroke_width_px
from tdmg.color_trace import (
    EDGE_RULE,
    TRACE_METHOD,
    WIDTH_PERCENTILE_RULE,
    TraceError,
    TraceMaps,
    classify_fine,
    edge_band,
    fine_inside,
    grow_line,
    nearest_kept,
    trace_line,
    trace_maps,
    traced_fine,
    traced_width_px,
)
from tdmg.flat import to_model
from tdmg.rules import load_rules
from tdmg.smoothing import smooth_labels

S = 4
WHITE, RED, GREEN = (240, 240, 240), (200, 30, 30), (48, 76, 65)
PALETTE = np.array([WHITE, RED, GREEN], np.uint8)
LINE = 2
# The rule's percentile, as tdmg.colors.trace_block passes it (color.outline.trace_width_
# percentile).
P = float(load_rules()[WIDTH_PERCENTILE_RULE].default)


def soft_vline(h, w, centre, width, left=WHITE, right=WHITE, ink=GREEN):
    """A vertical line `width` px wide centred at column coordinate `centre` (pixel-cell
    coordinates), anti-aliased by exact area coverage, as a JPEG's soft line; the two
    sides take `left` and `right`, split at the centre."""
    x0, x1 = centre - width / 2, centre + width / 2
    cols = np.arange(w, dtype=float)
    cover = np.clip(np.minimum(cols + 1, x1) - np.maximum(cols, x0), 0.0, 1.0)
    bg = np.where((cols + 0.5 < centre)[:, None], np.array(left, float),
                  np.array(right, float))
    row = cover[:, None] * np.array(ink, float) + (1 - cover[:, None]) * bg
    return np.repeat(np.rint(row)[None], h, axis=0).astype(np.uint8)


def fine_of(labels):
    return smooth_labels(np.asarray(labels, np.int32), 0.0, S).fine


def run(rgb, labels, **kw):
    h, w = labels.shape
    args = {"cutout_rgb": rgb, "mask": np.ones((h, w), bool),
            "inside": np.ones((h * S, w * S), bool), "palette_rgb": PALETTE,
            "line_index": LINE, "blur_px": 0.8, "grow_px": 0.0, "opening_px": 1.0,
            "edge_px": 0.0}
    args.update(kw)
    return trace_line(fine_of(labels), S, **args)


def edges(row_mask):
    j = np.flatnonzero(row_mask)
    return int(j.min()), int(j.max()) + 1


@pytest.mark.parametrize("centre", [30.0, 30.3, 30.5, 30.75])
def test_a_soft_line_between_two_colors_is_placed_within_a_fine_pixel(centre):
    h, w = 40, 60
    rgb = soft_vline(h, w, centre, 3.0, left=WHITE, right=RED)
    labels = np.zeros((h, w), np.int32)
    labels[:, round(centre):] = 1                 # drop gave the line to the sides
    out = run(rgb, labels).fine
    for i in range(8 * S, (h - 8) * S):
        a, b = edges(out[i] == LINE)
        assert abs((a + b) / 2 / S - centre) <= 1 / S, (i, a, b)


def test_a_line_narrower_than_w_grows_by_e_on_both_sides():
    h, w = 40, 60
    rgb = soft_vline(h, w, 30.3, 3.0)
    labels = np.zeros((h, w), np.int32)
    bare = run(rgb, labels, grow_px=0.0).fine
    grown = run(rgb, labels, grow_px=1.25).fine
    for i in range(8 * S, (h - 8) * S):
        a0, b0 = edges(bare[i] == LINE)
        a1, b1 = edges(grown[i] == LINE)
        assert abs((a0 - a1) - 1.25 * S) <= 1 and abs((b1 - b0) - 1.25 * S) <= 1


def test_every_line_part_left_after_cleanup_is_wider_than_the_opening():
    # Top half drawn 2 px, bottom half 5 px; grown 0.25 px a side, opened at 3.5 px.
    h, w = 64, 60
    rgb = np.vstack([soft_vline(32, w, 30.5, 2.0), soft_vline(32, w, 30.5, 5.0)])
    labels = np.zeros((h, w), np.int32)
    before = run(rgb, labels, grow_px=0.25, opening_px=0.5).fine
    after = run(rgb, labels, grow_px=0.25, opening_px=3.5).fine
    assert (before[6 * S:26 * S] == LINE).any(axis=1).all()     # the thin half was traced
    assert not (after[6 * S:26 * S] == LINE).any()              # and cleaned away
    for i in range(38 * S, 58 * S):
        a, b = edges(after[i] == LINE)
        assert b - a > 3.5 * S


def test_a_color_strip_narrower_than_the_opening_becomes_line():
    h, w = 40, 80
    rgb = np.full((h, w, 3), WHITE, np.uint8)
    rgb[:, 20:23] = GREEN
    rgb[:, 23:26] = RED                  # a 3 px red strip between two lines
    rgb[:, 26:29] = GREEN
    rgb[:, 50:75] = RED                  # a wide red area: stays red
    labels = np.zeros((h, w), np.int32)
    labels[:, 22:27] = 1                 # as drop leaves it: the strip plus the line halves
    labels[:, 50:75] = 1
    # The lines grow from 3 px to 4 px (0.5 px a side) and the red strip shrinks to 2 px.
    # open_mask removes a straight strip of width <= the opening, so the opening must be
    # below 4 px for the lines to stay (the plan's draft had 4.0, which removed them too).
    out = run(rgb, labels, grow_px=0.5, opening_px=3.5).fine
    rows = slice(8 * S, (h - 8) * S)
    assert (out[rows, 23 * S:26 * S] == LINE).all()
    assert (out[rows, 55 * S:70 * S] == 1).all()


def test_pixels_outside_the_silhouette_and_the_input_are_unchanged():
    h, w = 40, 60
    rgb = soft_vline(h, w, 30.3, 3.0)
    fine = fine_of(np.zeros((h, w), np.int32))
    inside = np.zeros(fine.shape, bool)
    inside[:, : 30 * S] = True                         # the right half is outside S
    before = fine.copy()
    t = trace_line(fine, S, cutout_rgb=rgb, mask=np.ones((h, w), bool), inside=inside,
                   palette_rgb=PALETTE, line_index=LINE, blur_px=0.8, grow_px=1.0,
                   opening_px=1.0, edge_px=0.0)
    assert np.array_equal(fine, before)
    assert t.fine.dtype == fine.dtype and not t.fine.flags.writeable
    assert np.array_equal(t.fine[~inside], fine[~inside])
    assert (t.fine[inside] == LINE).any() and t.drawn_px > 0 and t.grown_px > 0


@pytest.mark.parametrize("radius", [0.0, 1.0, 2.5, 5.2])
def test_grow_line_is_every_pixel_centre_within_the_radius(radius):
    drawn = np.random.default_rng(1).random((50, 70)) > 0.97
    assert np.array_equal(grow_line(drawn, radius),
                          ndimage.distance_transform_edt(~drawn) <= radius)


@pytest.mark.parametrize("s", [2, 4, 8])
def test_classify_fine_does_not_depend_on_the_band_size(s):
    rgb = np.random.default_rng(2).integers(0, 256, (37, 41, 3), dtype=np.uint8)
    mask = np.ones((37, 41), bool)
    mask[:5] = False
    a = classify_fine(rgb, mask, s, PALETTE, 0.8, _band_rows=7)
    b = classify_fine(rgb, mask, s, PALETTE, 0.8, _band_rows=100_000)
    assert a.shape == (37 * s, 41 * s) and a.dtype == np.uint8 and np.array_equal(a, b)


def test_a_supersample_that_is_not_a_power_of_two_is_refused():
    # OpenCV's bicubic row coordinate (i + 0.5)/s - 0.5 is exact only when 1/s is, so
    # banding is bit-equal to one whole resize only for s a power of two.
    rgb = np.zeros((10, 10, 3), np.uint8)
    with pytest.raises(TraceError, match="power of two"):
        classify_fine(rgb, np.ones((10, 10), bool), 3, PALETTE, 0.8)
    with pytest.raises(TraceError, match="power of two"):
        trace_line(np.zeros((30, 30), np.uint8), 3, cutout_rgb=rgb,
                   mask=np.ones((10, 10), bool), inside=np.ones((30, 30), bool),
                   palette_rgb=PALETTE, line_index=LINE, blur_px=0.8, grow_px=0.0,
                   opening_px=1.0, edge_px=0.0)


def test_classify_fine_ignores_the_black_outside_the_mask():
    # The cutout is black outside the mask; with the nearest fill, a white subject's
    # edge is not classified as a dark line.
    rgb = np.zeros((30, 30, 3), np.uint8)
    mask = np.zeros((30, 30), bool)
    mask[5:25, 5:25] = True
    rgb[mask] = WHITE
    lab = classify_fine(rgb, mask, S, PALETTE, 0.8)
    assert (lab[5 * S:25 * S, 5 * S:25 * S] == 0).all()


def test_fine_inside_is_the_fine_centres_inside_the_region():
    region_mm, transform = to_model(shapely.box(2.0, 3.0, 12.5, 9.25), 21.0)
    inside = fine_inside(region_mm, transform, (12, 16), S)
    i, j = np.mgrid[0:12 * S, 0:16 * S]
    x, y = (j + 0.5) / S, (i + 0.5) / S
    assert np.array_equal(inside, (x > 2) & (x < 12.5) & (y > 3) & (y < 9.25))


def test_nearest_kept_takes_the_lowest_label_on_a_tie():
    labels = np.array([[0, 5, 1]], np.int32)
    kept = np.array([[True, False, True]])
    assert nearest_kept(labels, kept, ~kept).tolist() == [[0, 0, 1]]
    labels = np.array([[1, 5, 0]], np.int32)
    assert nearest_kept(labels, kept, ~kept).tolist() == [[1, 0, 0]]


def test_nearest_kept_refuses_where_without_a_kept_pixel():
    labels = np.zeros((3, 3), np.int32)
    with pytest.raises(TraceError):
        nearest_kept(labels, np.zeros((3, 3), bool), np.ones((3, 3), bool))


def test_fine_inside_does_not_prepare_the_callers_geometry():
    region_mm, transform = to_model(shapely.box(2.0, 3.0, 12.5, 9.25), 21.0)
    fine_inside(region_mm, transform, (12, 16), S)
    assert not shapely.is_prepared(region_mm)


@pytest.mark.parametrize("bad", [{"blur_px": -1.0}, {"grow_px": float("nan")},
                                 {"opening_px": 0.0}, {"line_index": 3},
                                 {"edge_px": -0.5}, {"edge_px": float("inf")}])
def test_bad_arguments_are_refused(bad):
    h, w = 10, 10
    with pytest.raises(TraceError):
        run(np.zeros((h, w, 3), np.uint8), np.zeros((h, w), np.int32), **bad)


def _trace_kw(h=10, w=10):
    return {"cutout_rgb": np.zeros((h, w, 3), np.uint8), "mask": np.ones((h, w), bool),
            "inside": np.ones((h * S, w * S), bool), "palette_rgb": PALETTE,
            "line_index": LINE, "blur_px": 0.8, "grow_px": 0.0, "opening_px": 1.0,
            "edge_px": 0.0}


@pytest.mark.parametrize("change", [
    {"cutout_rgb": np.zeros((10, 10, 3), np.float64)},        # not uint8
    {"cutout_rgb": np.zeros((10, 10, 3), np.uint16)},
    {"cutout_rgb": np.zeros((10, 10), np.uint8)},             # not (H, W, 3)
    {"cutout_rgb": np.zeros((10, 10, 4), np.uint8)},
    {"mask": np.zeros((10, 10), bool)},                       # empty mask
    {"mask": np.ones((10, 9), bool)},                         # mask shape
    {"inside": np.ones((40, 36), bool)},                      # inside shape
    {"palette_rgb": PALETTE.astype(np.int32)},                # palette dtype
    {"palette_rgb": np.zeros((3, 4), np.uint8)},              # palette shape
    {"fine": np.zeros((40, 40), np.float64)},                 # float fine map
    {"fine": np.zeros((40, 36), np.uint8)},                   # fine shape
    {"fine": np.zeros((40, 40, 1), np.uint8)},                # fine not 2-D
    {"palette_rgb": np.zeros((300, 3), np.uint8), "line_index": 299},  # beyond uint8
])
def test_bad_inputs_are_refused(change):
    kw = _trace_kw()
    fine = change.pop("fine", np.zeros((40, 40), np.uint8))
    kw.update(change)
    with pytest.raises(TraceError):
        trace_line(fine, S, **kw)


# --- the traced line's width (controller's decision 2026-12-01, after Task 5) ---------------

def test_traced_width_is_the_rules_percentile_of_the_classified_line_ridge_widths():
    h, w = 40, 60
    rgb = soft_vline(h, w, 30.0, 3.0)                     # a 3 px soft line
    mask = np.ones((h, w), bool)
    inside = np.ones((h * S, w * S), bool)
    got = traced_width_px(rgb, mask, S, PALETTE, LINE, 0.8, inside, percentile=P)
    line = classify_fine(rgb, mask, S, PALETTE, 0.8) == LINE
    assert got == stroke_width_px(line, percentile=P) / S
    assert P == 5.0                                       # the rule's value (2026-12-02)
    assert abs(got - 3.0) <= 2 / S                        # n or n + 1 fine px, both sides


def test_traced_width_takes_the_given_percentile():
    # Two lines, 6 and 3 px wide: the 5th percentile reads the thin one, the median and the
    # 90th the wide one; each is stroke_width_px at that percentile.
    h, w = 40, 60
    rgb = np.full((h, w, 3), WHITE, np.uint8)
    for centre, width, cols in ((15.0, 6.0, slice(0, 30)), (45.0, 3.0, slice(30, 60))):
        rgb[:, cols] = soft_vline(h, w, centre, width)[:, cols]
    mask = np.ones((h, w), bool)
    inside = np.ones((h * S, w * S), bool)
    line = classify_fine(rgb, mask, S, PALETTE, 0.8) == LINE
    got = {p: traced_width_px(rgb, mask, S, PALETTE, LINE, 0.8, inside, percentile=p)
           for p in (5.0, 50.0, 90.0)}
    for p, v in got.items():
        assert v == stroke_width_px(line, percentile=p) / S
    assert got[5.0] < got[90.0]
    assert abs(got[5.0] - 3.0) <= 2 / S


@pytest.mark.parametrize("bad", [-1.0, 100.5, float("nan"), float("inf"), "5", True, None])
def test_a_bad_percentile_is_refused(bad):
    rgb = soft_vline(20, 30, 15.0, 3.0)
    with pytest.raises(TraceError, match="percentile"):
        traced_width_px(rgb, np.ones((20, 30), bool), S, PALETTE, LINE, 0.8,
                        np.ones((80, 120), bool), percentile=bad)


def test_traced_width_counts_only_line_pixels_inside_s():
    h, w = 40, 60
    rgb = soft_vline(h, w, 30.0, 3.0)
    mask = np.ones((h, w), bool)
    inside = np.zeros((h * S, w * S), bool)
    inside[:, : 30 * S] = True                            # only the line's left half
    half = traced_width_px(rgb, mask, S, PALETTE, LINE, 0.8, inside, percentile=P)
    full = traced_width_px(rgb, mask, S, PALETTE, LINE, 0.8, np.ones_like(inside),
                           percentile=P)
    assert half < full


def test_traced_width_works_on_the_line_bounding_box():
    # The same line placed in a larger image gives the same width.
    small = soft_vline(40, 60, 30.0, 3.0)
    big = np.full((80, 140, 3), WHITE, np.uint8)
    big[20:60, 40:100] = small
    a = traced_width_px(small, np.ones((40, 60), bool), S, PALETTE, LINE, 0.8,
                        np.ones((160, 240), bool), percentile=P)
    inside = np.zeros((320, 560), bool)
    inside[20 * S:60 * S, 40 * S:100 * S] = True
    b = traced_width_px(big, np.ones((80, 140), bool), S, PALETTE, LINE, 0.8, inside,
                        percentile=P)
    assert a == b


def test_no_traced_line_gives_none():
    rgb = np.full((20, 30, 3), WHITE, np.uint8)
    assert traced_width_px(rgb, np.ones((20, 30), bool), S, PALETTE, LINE, 0.8,
                           np.ones((80, 120), bool), percentile=P) is None


def test_stroke_width_percentile_parameter_keeps_the_default():
    s = np.zeros((20, 40), bool)
    s[2, 2:11] = True
    s[10:15, 20:25] = True
    assert stroke_width_px(s) == stroke_width_px(s, percentile=90) == pytest.approx(2.4)
    assert stroke_width_px(s, percentile=50) == 2.0


def _wide_and_thin(thin_rows):
    """Three soft vertical lines 6 px wide over the whole height and one 2 px wide over
    thin_rows, on white, 40 x 120 px; the thin line's centre column."""
    h, w = 40, 120
    rgb = np.full((h, w, 3), WHITE, np.uint8)
    for centre, width, rows in ((15.0, 6.0, slice(None)), (45.0, 6.0, slice(None)),
                                (75.0, 6.0, slice(None)), (100.0, 2.0, thin_rows)):
        line = soft_vline(h, w, centre, width)
        cols = slice(int(centre - 8), int(centre + 8))
        rgb[rows, cols] = line[rows, cols]
    return rgb, 100


def _trace_at_the_rules_width(rgb):
    """w at the rule's percentile, and the trace grown to W = 6.5 px from it, opened at
    4 px."""
    h, w = rgb.shape[:2]
    wpx = traced_width_px(rgb, np.ones((h, w), bool), S, PALETTE, LINE, 0.8,
                          np.ones((h * S, w * S), bool), percentile=P)
    grow = max(0.0, (6.5 - wpx) / 2)
    return wpx, run(rgb, np.zeros((h, w), np.int32), grow_px=grow, opening_px=4.0).fine


def test_a_line_thinner_than_the_rules_percentile_is_cleaned_away():
    """The limit of one width for the whole drawing: w is the rule's percentile of the
    traced line's widths, so a line much thinner than that, and too short to reach it,
    grows by too little and the cleanup removes it, while the others are kept (the
    rule's notes)."""
    rgb, thin = _wide_and_thin(slice(16, 24))               # 8 px long: under 5% of ridge
    mask = np.ones(rgb.shape[:2], bool)
    wpx, out = _trace_at_the_rules_width(rgb)
    assert 5.0 <= wpx <= 7.0                              # the wide lines' width
    drawn = classify_fine(rgb, mask, S, PALETTE, 0.8) == LINE
    cols = slice((thin - 4) * S, (thin + 4) * S)
    assert drawn[:, cols].any()                           # the thin line is traced ...
    assert not (out[:, cols] == LINE).any()               # ... and cleaned away
    rows = slice(8 * S, 32 * S)
    for centre in (15, 45, 75):
        assert (out[rows, centre * S] == LINE).all()      # the wide lines are kept


def test_a_thin_line_long_enough_to_set_the_percentile_is_kept():
    """The same thin line drawn over the whole height holds more than 5% of the ridge
    widths: w reads it, every line grows past the opening and the thin line is kept (the
    median would read the wide lines and lose it)."""
    rgb, thin = _wide_and_thin(slice(None))
    wpx, out = _trace_at_the_rules_width(rgb)
    assert wpx <= 3.0
    rows = slice(8 * S, 32 * S)
    for centre in (15, 45, 75, thin):
        assert (out[rows, centre * S] == LINE).all()
    h, w = rgb.shape[:2]
    median = traced_width_px(rgb, np.ones((h, w), bool), S, PALETTE, LINE, 0.8,
                             np.ones((h * S, w * S), bool), percentile=50.0)
    assert median >= 5.0


def test_the_bounding_box_width_equals_the_full_map_width():
    # A line well inside a larger image, away from its edge: the crop to the line's box
    # gives the width that stroke_width_px gives on the whole map.
    h, w = 120, 160
    rgb = np.full((h, w, 3), WHITE, np.uint8)
    line = soft_vline(60, 40, 20.3, 3.0)
    rgb[30:90, 60:100] = line
    mask = np.ones((h, w), bool)
    inside = np.ones((h * S, w * S), bool)
    full = classify_fine(rgb, mask, S, PALETTE, 0.8) == LINE
    assert full.any() and not full[:4].any() and not full[:, :4].any()
    want = stroke_width_px(full, percentile=P) / S
    assert traced_width_px(rgb, mask, S, PALETTE, LINE, 0.8, inside, percentile=P) == want


def _region_transform(h, w):
    from tdmg.flat import mask_outline
    outline = mask_outline(np.ones((h, w), bool))
    return to_model(outline, float(w))


def test_trace_maps_give_the_same_trace_as_computing_them_inside():
    h, w = 40, 60
    rgb = soft_vline(h, w, 30.3, 3.0)
    mask = np.ones((h, w), bool)
    region, transform = _region_transform(h, w)
    maps = trace_maps(rgb, mask, S, PALETTE, 0.8, region, transform)
    assert isinstance(maps, TraceMaps)
    assert not maps.inside.flags.writeable and not maps.classified.flags.writeable
    block = {"method": TRACE_METHOD, "line_index": LINE, "blur_px": 0.8,
             "grow_px": 1.0, "opening_px": 1.0, "edge_width_px": 0.0}
    fine = fine_of(np.zeros((h, w), np.int32))
    kw = {"cutout_rgb": rgb, "mask": mask, "region_mm": region, "transform": transform,
              "palette_rgb": PALETTE}
    a = traced_fine(fine, S, block, **kw)
    b = traced_fine(fine, S, block, maps=maps, **kw)
    assert np.array_equal(a.fine, b.fine) and (a.drawn_px, a.grown_px, a.cleaned_px) == (
        b.drawn_px, b.grown_px, b.cleaned_px)
    assert traced_width_px(rgb, mask, S, PALETTE, LINE, 0.8, maps.inside, percentile=P,
                           classified=maps.classified) == traced_width_px(
        rgb, mask, S, PALETTE, LINE, 0.8, maps.inside, percentile=P)


@pytest.mark.parametrize("bad", ["shape", "dtype", "index"])
def test_a_bad_classified_map_is_refused(bad):
    h, w = 20, 30
    rgb = soft_vline(h, w, 15.0, 3.0)
    mask = np.ones((h, w), bool)
    inside = np.ones((h * S, w * S), bool)
    cls = classify_fine(rgb, mask, S, PALETTE, 0.8)
    cls = {"shape": cls[:-1], "dtype": cls.astype(np.int32),
           "index": np.full_like(cls, len(PALETTE))}[bad]
    with pytest.raises(TraceError, match="classified"):
        traced_width_px(rgb, mask, S, PALETTE, LINE, 0.8, inside, percentile=P,
                        classified=cls)


@pytest.mark.parametrize("other", ["supersample", "blur_px", "palette_rgb", "transform"])
def test_maps_made_with_other_values_are_refused(other):
    # traced_fine compares the maps' recorded values with its own (check_maps).
    h, w = 40, 60
    rgb = soft_vline(h, w, 30.3, 3.0)
    mask = np.ones((h, w), bool)
    region, transform = _region_transform(h, w)
    block = {"method": TRACE_METHOD, "line_index": LINE, "blur_px": 0.8,
             "grow_px": 1.0, "opening_px": 1.0, "edge_width_px": 0.0}
    made = {"supersample": S, "blur_px": 0.8, "palette_rgb": PALETTE,
            "transform": transform}
    if other == "supersample":
        made["supersample"] = 2 * S
    elif other == "blur_px":
        made["blur_px"] = 0.9
    elif other == "palette_rgb":
        made["palette_rgb"] = PALETTE[::-1].copy()
    else:
        made["transform"] = {**transform, "x0_px": transform["x0_px"] + 1e-9}
    maps = trace_maps(rgb, mask, made["supersample"], made["palette_rgb"], made["blur_px"],
                      region, made["transform"])
    assert maps.supersample == made["supersample"] and maps.blur_px == made["blur_px"]
    assert not maps.palette_rgb.flags.writeable
    fine = fine_of(np.zeros((h, w), np.int32))
    with pytest.raises(TraceError, match=f"made with another {other} than this trace's"):
        traced_fine(fine, S, block, cutout_rgb=rgb, mask=mask, region_mm=region,
                    transform=transform, palette_rgb=PALETTE, maps=maps)


def test_trace_maps_keep_copies_of_their_values():
    h, w = 20, 30
    rgb = soft_vline(h, w, 15.0, 3.0)
    mask = np.ones((h, w), bool)
    region, transform = _region_transform(h, w)
    pal = PALETTE.copy()
    maps = trace_maps(rgb, mask, S, pal, 0.8, region, transform)
    pal[0] = (1, 2, 3)
    transform["x0_px"] += 1.0
    assert np.array_equal(maps.palette_rgb, PALETTE) and maps.transform != transform


# --- the outer edge (docs/plans/2026-12-01-traced-outline-design.md, "Addendum 2026-12-02:
# the outline along the model's outer edge") ----------------------------------------------

def _edge_case(h=100, w=120, edge=100, rows=(20, 81), line_cols=10):
    """inside: the columns left of `edge`; the line: `line_cols` px along the edge on rows
    [rows[0], rows[1]); every other inside pixel is not line."""
    inside = np.zeros((h, w), bool)
    inside[:, :edge] = True
    line = np.zeros((h, w), bool)
    line[rows[0]:rows[1], edge - line_cols:edge] = True
    return line, inside


def test_edge_band_widens_a_line_at_the_edge_to_the_width_and_no_further():
    line, inside = _edge_case()
    # The array's own edges are not S's edge here (else rows near the top are nearer the
    # frame above them, which the line does not touch).
    band = edge_band(line, inside, 30.0, beyond_outside=False)
    assert not (band & line).any() and not (band & ~inside).any()
    # Pixel centres within 30 + 3 sqrt(2) / 2 of the outside column's centres (column
    # 100): columns 68 to 99, 32 px, so the line is at least 30 px wide from the edge.
    widened = band | line
    for i in range(20, 81):
        cols = np.flatnonzero(widened[i])
        assert cols.min() == 68 and cols.max() == 99, i
    # Along the edge it reaches one pixel past the line's contact (the 8-neighbours of the
    # line's edge pixels), and no further.
    assert np.flatnonzero(band.any(axis=1)).tolist() == list(range(19, 82))


def test_edge_band_leaves_a_line_that_does_not_reach_the_edge():
    line, inside = _edge_case()
    line[:, 99] = False                          # one pixel of another color at the edge
    assert not edge_band(line, inside, 30.0).any()


def test_edge_band_is_empty_at_width_zero():
    line, inside = _edge_case()
    assert not edge_band(line, inside, 0.0).any()


def test_beyond_the_array_is_outside_unless_told_otherwise():
    line = np.zeros((60, 80), bool)
    line[:, :4] = True                           # along the array's left edge
    inside = np.ones((60, 80), bool)
    band = edge_band(line, inside, 10.0)
    # Centres within 10 + 3 sqrt(2) / 2 of the frame column -1: columns 0 to 11, on the
    # rows nearer the left frame than the top and bottom frames (which it does not touch
    # beyond column 4).
    assert (band | line)[12:48, :12].all() and not band[:, 12:].any()
    assert not edge_band(line, inside, 10.0, beyond_outside=False).any()


def test_only_the_given_contact_pixels_widen_the_line():
    # A square hole in the middle of S: the line touches both the hole and S's edge, but
    # only the hole's pixels are contacts.
    h, w = 80, 80
    inside = np.ones((h, w), bool)
    hole = np.zeros((h, w), bool)
    hole[30:50, 30:50] = True
    inside[hole] = False
    line = np.zeros((h, w), bool)
    line[25:30, :] = True                        # along the hole's top, to the array edge
    band = edge_band(line, inside, 8.0, contact=hole)
    assert band.any()
    assert not band[:, :20].any() and not band[:, 60:].any()   # not at the array's edges
    assert (band | line)[20:30, 31:49].all()      # 8 + 2.12 above the hole's top row
    assert not band[:19].any()


def test_edge_band_does_not_depend_on_the_band_size():
    rng = np.random.default_rng(5)
    inside = ndimage.binary_opening(rng.random((150, 140)) > 0.25, iterations=3)
    line = inside & ndimage.binary_dilation(rng.random((150, 140)) > 0.995, iterations=4)
    a = edge_band(line, inside, 12.5, _band_rows=7)
    b = edge_band(line, inside, 12.5, _band_rows=100_000)
    assert a.any() and np.array_equal(a, b)


def test_edge_band_covers_the_width_from_a_slanted_edge():
    """S's edge at 30 degrees: every inside pixel whose square comes within M of the edge,
    away from the ends of the line's contact, ends as line."""
    h, w, m = 160, 160, 20.0
    poly = shapely.Polygon([(-50, -50), (-50, 300), (100, 300), (100 + 350 * np.tan(
        np.radians(30)), -50)])
    i, j = np.mgrid[0:h, 0:w]
    inside = shapely.contains_xy(poly, j + 0.5, i + 0.5)
    edge_dist = shapely.distance(poly.exterior, shapely.points(j + 0.5, i + 0.5))
    line = inside & (edge_dist <= 3.0)           # a 3 px line along the edge
    widened = edge_band(line, inside, m) | line
    squares_near = inside & (edge_dist <= m + np.sqrt(2) / 2)
    core = (i >= 20) & (i < h - 20) & (j < w - 2)   # away from the array's edges
    assert widened[squares_near & core].all()
    assert not widened[inside & (edge_dist > m + 2 * np.sqrt(2)) & core].any()


def test_trace_line_widens_the_line_only_at_the_edge():
    h, w = 40, 60
    rgb = np.full((h, w, 3), WHITE, np.uint8)
    rgb[:, 27:30] = GREEN                        # a 3 px line ending at S's edge (col 30)
    rgb[:, 10:13] = GREEN                        # a 3 px line inside S
    labels = np.zeros((h, w), np.int32)
    inside = np.zeros((h * S, w * S), bool)
    inside[:, :30 * S] = True
    plain = run(rgb, labels, inside=inside)
    wide = run(rgb, labels, inside=inside, edge_px=6.0)
    rows = slice(8 * S, (h - 8) * S)
    assert plain.edge_px == 0 and wide.edge_px > 0
    for i in range(8 * S, (h - 8) * S):
        a, b = edges(wide.fine[i, 20 * S:] == LINE)
        assert b + 20 * S == 30 * S and b - a >= 6 * S
    # The inner line and everything outside S are as without the edge width.
    assert np.array_equal(wide.fine[rows, :20 * S], plain.fine[rows, :20 * S])
    assert np.array_equal(wide.fine[:, 30 * S:], plain.fine[:, 30 * S:])


def test_the_edge_rule_is_named_for_the_colors_identity():
    assert EDGE_RULE == "color.outline.trace_edge_width"
    assert TRACE_METHOD == "traced-outline/3"
