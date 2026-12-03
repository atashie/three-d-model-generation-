"""The traced outline on the fine map: `colors.outlines: trace`
(docs/plans/2026-12-01-traced-outline-and-hole.md, Task 3; design
docs/plans/2026-12-01-traced-outline-design.md, part "The design", items 3 and 4). Pure
functions, with no I/O and no rule read: the caller passes every value in pixels. Two
functions join them to the stages (Task 5): model_region (the model's outline S, as tdmg
flat --colors builds it; it reads the cleanup rules and flat.smooth.sigma_px) and
traced_fine (trace_line with the values of a colors record's trace block). tdmg.colors'
preview and tdmg.colored_flat's build both call them on the same inputs, so regions.png
shows the map that is built.

The method is the prototype the owner approved,
research/verification/2026-12-01-traced-outline/v2.py, with these differences (plan,
"Questions before building"): the line is painted over smooth_labels' fine map instead of
every fine pixel taking the nearest color (item 2); the cutout's outside is filled before
the blur (item 3); the clip and the cleanup use the model's outline S, sampled at the
fine-pixel centres, instead of the prototype's own blurred mask (item 5); the line grows
by the given grow_px (from traced_width_px, item 4) instead of v2.py's fixed 10 px; the
color conversion is tdmg.color's float64 CIELAB instead of OpenCV's 8-bit Lab.

Coordinates: the fine map has supersample s; fine pixel (row i, column j) is the cell
[j/s, (j + 1)/s] x [i/s, (i + 1)/s] of the source's pixel-cell coordinates, with its
centre at ((j + 0.5)/s, (i + 0.5)/s), as tdmg.smoothing.smooth_labels. Widths and radii
are given in source pixels and multiplied by s here. s must be a power of two (1, 2, 4,
8, ...; the default supersample is 4): OpenCV's bicubic resize places fine row i at
source row (i + 0.5)/s - 0.5, which is exact in float64 only when 1/s is, so only then
does a band give the same values as one resize of the whole image (measured 2026-12-01 in
the Task 3 review: maximum difference 0.0 at s = 2, 4, 8 and about 1e-4 at s = 3, 5, 6,
7). Any other s is refused.

trace_line, step by step:

1. classify_fine: where on the fine map the drawing has the line color.
   a. Fill: each source pixel outside the mask takes the RGB of its nearest mask pixel
      (scipy's exact Euclidean distance transform, return_indices; skipped when the mask
      covers the image). The cutout is black outside the mask, and a blur of that black
      would draw a false dark rim along the subject's edge. Which of several equally near
      mask pixels is taken is deterministic for a scipy build; it only affects pixels
      outside the mask.
   b. Blur: OpenCV GaussianBlur in float64, sigma blur_px in x and y, BORDER_REPLICATE,
      against the JPEG's noise (the rule color.outline.trace_blur_px). Skipped at 0.
   c. Upsample: OpenCV resize, INTER_CUBIC, float64, by s in x and y, so the soft line's
      sub-pixel edges come through (v2.py). It runs in bands of _band_rows fine rows, each
      from its source rows plus a margin of _CUBIC_MARGIN rows each side; that gives the
      same values as one resize of the whole image (bicubic reads 2 source rows each side;
      measured 2026-12-01: maximum difference 0.0 with a 2-row margin, 16.95 with 1;
      tests/test_color_trace.py compares band sizes). Values are clipped to [0, 255].
   d. Nearest color: each fine pixel goes to CIELAB (tdmg.color.srgb_to_lab, float64, no
      BLAS) and takes the palette color at the least squared CIELAB distance, summed per
      channel in a fixed order; a strict < keeps the lowest index on a tie. The indices
      are returned in the smallest unsigned dtype that holds them (uint8 for up to 256
      colors), to save memory at the job's size (about 68 M fine pixels).
2. drawn: the fine pixels inside S (`inside`) that took the line color.
3. Growth: every fine pixel inside S whose centre is within grow_px x s of a drawn pixel's
   centre takes the line color (grow_line: an exact disc dilation). This thickens the
   line evenly on both sides, with no ridge spurs or end blobs (design item 3).
3b. The outer edge (design, "Addendum 2026-12-02: the outline along the model's outer
   edge"): the growth is clipped to S, so where the line meets S's edge it grows inward
   only and ends narrower than the setting's width. edge_band widens it there: every
   fine pixel inside S whose nearest outside pixel is one the line touches, within
   edge_px x s plus EDGE_SLACK of it, takes the line color (edge_band's docstring has the
   construction and its guarantee). edge_px is the rule color.outline.trace_edge_width in
   source pixels at the plan's scale (0 leaves the edge as grown). Lines that do not
   touch S's edge are not changed.
4. Cleanup (design item 4): for each label present inside S, its fine pixels inside S are
   opened at opening_px x s (tdmg.color.open_mask, whose error bound is documented
   there); the union of what each opening keeps is `kept`. Every other pixel inside S
   (`removed`) takes the label of its nearest kept pixel (nearest_kept: exact squared
   distances, the lowest label on a tie). So every line part left is one the opening
   keeps (for a straight strip: wider than the opening; open_mask removes a strip of
   width <= the opening), and a narrower strip of any color goes to its neighbours.
   If no pixel inside S survives the opening, nothing is cleaned: the map is left as
   grown, and this width guarantee then does not hold.
5. Fine pixels outside S are never changed.

Every step is deterministic: the fill and the distances are exact integer distance
transforms; the blur and the upsample are fixed float64 OpenCV kernels; the color test is
explicit float64 arithmetic with a fixed tie rule; the dilation is an exact disc on
integer offsets; the opening is a deterministic set operation whose error bound is
open_mask's. Band sizes (_BAND_ROWS, _CLASSIFY_BAND_ROWS) bound the working memory only
and do not change the result.

The fixed parts of the method (bicubic upsample, the disc growth, nearest-kept fill) are
the prototype's definition, not thresholds. The numbers in use (blur, growth, opening,
supersample) come in as arguments from the rules and the record.
"""

from __future__ import annotations

import math
import numbers
from dataclasses import dataclass
from fractions import Fraction

import cv2
import numpy as np
import shapely
from scipy import ndimage

from tdmg.color import d2_nearest, open_mask, srgb_to_lab
from tdmg.color_config import SMOOTH_RULE
from tdmg.color_outline import stroke_width_px
from tdmg.flat import FlatError, cleaning_params, silhouette

# /2 (2026-12-02): w, the traced line's width that sets the growth, is the percentile
# color.outline.trace_width_percentile (5) of its ridge widths, not the median (/1).
# /3 (2026-12-02): the line is widened where it meets the model's outer edge (step 3b,
# edge_band, the rule color.outline.trace_edge_width), before the cleanup.
TRACE_METHOD = "traced-outline/3"
BLUR_RULE = "color.outline.trace_blur_px"
# The least width of the line, measured inward from the model's outer edge, where the line
# touches that edge (step 3b; design addendum 2026-12-02).
EDGE_RULE = "color.outline.trace_edge_width"
# The percentile of the traced line's ridge widths taken as its width w (traced_width_px;
# the caller passes the rule's value). Not the outline family's stroke_width_px, its 90th
# percentile, which counts the blurred fringe tones as family and so overstates the line
# (controller's decision 2026-12-01, after Task 5). Not the median either: on
# roadie-holiday-ornament with 4 colors the classified line includes its soft fringe, the
# median read 12.5 px, the growth was 0.12 px and cleanup removed the hat's thinner lines;
# the 5th percentile reads 10.0 px and gives v2.py's growth (plan Task 8, the owner's
# choice of 2026-12-02; research/verification/2026-12-01-traced-outline/README.md).
WIDTH_PERCENTILE_RULE = "color.outline.trace_width_percentile"

# Fine rows classified (and tested for inside) at a time. It bounds the working memory
# only: every fine pixel is computed from the same values by the same arithmetic whatever
# the band, so the result does not depend on it.
_BAND_ROWS = 512

# Fine rows classified at a time by classify_fine. Memory only, as _BAND_ROWS, but
# smaller: srgb_to_lab makes several float64 copies of a band of (rows, W * s, 3).
_CLASSIFY_BAND_ROWS = 128

# What edge_band adds to the width to reach every pixel it must: 3 sqrt(2) / 2 fine px.
# Part of the construction, not a threshold (edge_band's docstring derives it): a point x
# within the width of the edge lies in a pixel whose centre is within sqrt(2) / 2 of x,
# and the outside pixel centre nearest the edge point z nearest x is within sqrt(2) of z.
EDGE_SLACK = 3 * math.sqrt(2) / 2

# Source rows added above and below each band before the bicubic resize. Bicubic reads two
# source rows on each side of a sample, so two rows make each band equal to the whole
# resize (measured 2026-12-01: maximum difference 0.0 with 2 rows, 16.95 with 1). Part of
# the method, not a threshold.
_CUBIC_MARGIN = 2


class TraceError(ValueError):
    """Bad input to tdmg.color_trace."""


@dataclass(frozen=True, eq=False)
class Traced:
    """The result of trace_line. eq=False: compared by identity (numpy arrays).

    fine: the new fine map, in the input's dtype, with the read-only flag set.
    drawn_px: fine pixels inside S that took the line color (before growth).
    grown_px: fine pixels that the growth added to the line.
    edge_px: fine pixels that the widening at S's edge (step 3b) added to the line.
    cleaned_px: fine pixels whose label the cleanup changed.
    """

    fine: np.ndarray
    drawn_px: int
    grown_px: int
    edge_px: int
    cleaned_px: int


def _int(name: str, value, low: int) -> int:
    if isinstance(value, bool) or not isinstance(value, numbers.Integral) or int(value) < low:
        raise TraceError(f"{name} must be an integer >= {low}, got {value!r}")
    return int(value)


def _number(name: str, value, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise TraceError(f"{name} must be a number, got {value!r}")
    value = float(value)
    if not math.isfinite(value) or value < 0 or (positive and value == 0):
        bound = "> 0" if positive else ">= 0"
        raise TraceError(f"{name} must be finite and {bound}, got {value!r}")
    return value


def _palette(palette_rgb) -> np.ndarray:
    pal = np.asarray(palette_rgb)
    if pal.dtype != np.uint8 or pal.ndim != 2 or pal.shape[1] != 3 or pal.shape[0] < 1:
        raise TraceError(f"palette_rgb must be (k, 3) uint8, got {pal.dtype} {pal.shape}")
    return pal


def _supersample(value) -> int:
    s = _int("supersample", value, 1)
    if s & (s - 1):
        raise TraceError(f"supersample must be a power of two (1, 2, 4, 8, ...), got {s}: "
                         "only then is the banded bicubic upsample equal to a whole one")
    return s


def _source(cutout_rgb, mask) -> tuple[np.ndarray, np.ndarray]:
    rgb = np.asarray(cutout_rgb)
    mask = np.asarray(mask)
    if rgb.dtype != np.uint8 or rgb.ndim != 3 or rgb.shape[2] != 3:
        raise TraceError(f"cutout_rgb must be (H, W, 3) uint8, got {rgb.dtype} {rgb.shape}")
    if mask.shape != rgb.shape[:2]:
        raise TraceError(f"mask must be {rgb.shape[:2]}, got {mask.shape}")
    mask = mask.astype(bool, copy=False)
    if not mask.any():
        raise TraceError("mask has no pixel")
    return rgb, mask


def _index_dtype(k: int) -> type:
    """The smallest unsigned dtype that holds the indices 0..k-1."""
    return next(d for d in (np.uint8, np.uint16, np.uint32) if k - 1 <= np.iinfo(d).max)


def classify_fine(cutout_rgb, mask, supersample, palette_rgb, blur_px, *,
                  _band_rows=_CLASSIFY_BAND_ROWS) -> np.ndarray:
    """The palette index ((H * s, W * s), the smallest unsigned dtype that holds k - 1:
    uint8 up to 256 colors) of each fine pixel of the cutout: fill outside the mask, blur,
    bicubic upsample, nearest palette color in CIELAB (module docstring, step 1).
    cutout_rgb: (H, W, 3) uint8. supersample: a power of two. TraceError for any invalid
    argument."""
    rgb, mask = _source(cutout_rgb, mask)
    s = _supersample(supersample)
    pal = _palette(palette_rgb)
    blur = _number("blur_px", blur_px)
    band = _int("_band_rows", _band_rows, 1)

    if mask.all():
        filled = rgb.astype(np.float64)
    else:
        iy, ix = ndimage.distance_transform_edt(~mask, return_distances=False,
                                                return_indices=True)
        filled = rgb[iy, ix].astype(np.float64)
        del iy, ix
    if blur > 0:
        filled = cv2.GaussianBlur(filled, (0, 0), blur, sigmaY=blur,
                                  borderType=cv2.BORDER_REPLICATE)
    h, w = mask.shape
    plab = srgb_to_lab(pal.astype(np.float64))
    out = np.empty((h * s, w * s), _index_dtype(pal.shape[0]))
    for a in range(0, h * s, band):
        b = min(a + band, h * s)
        r0 = max(0, a // s - _CUBIC_MARGIN)
        r1 = min(h, -(-b // s) + _CUBIC_MARGIN)
        up = cv2.resize(filled[r0:r1], (w * s, (r1 - r0) * s),
                        interpolation=cv2.INTER_CUBIC)[a - r0 * s:b - r0 * s]
        lab = srgb_to_lab(np.clip(up, 0.0, 255.0))
        del up
        best = np.full(lab.shape[:2], np.inf)
        idx = np.zeros(lab.shape[:2], out.dtype)
        for k, p in enumerate(plab):
            d = ((lab[..., 0] - p[0]) ** 2 + (lab[..., 1] - p[1]) ** 2) + (lab[..., 2] - p[2]) ** 2
            closer = d < best
            best[closer] = d[closer]
            idx[closer] = k
        out[a:b] = idx
    return out


def grow_line(drawn: np.ndarray, radius: float) -> np.ndarray:
    """bool: every pixel whose centre is within radius (<=) of a drawn pixel's centre.

    An exact disc dilation: the kernel is the integer offsets (dy, dx) with
    dy^2 + dx^2 <= radius^2, compared exactly (the float radius as a Fraction), applied
    with OpenCV dilate on uint8 (beyond the array counts as not drawn). radius 0 returns a
    copy."""
    drawn = np.asarray(drawn)
    if drawn.ndim != 2:
        raise TraceError(f"drawn must be 2-D, got shape {drawn.shape}")
    radius = _number("radius", radius)
    drawn = drawn.astype(bool)
    m = math.floor(radius)
    if m == 0 or not drawn.any():
        return drawn.copy()
    rr = Fraction(radius) ** 2
    d = np.arange(-m, m + 1)
    kernel = np.array([[dy * dy + dx * dx <= rr for dx in d] for dy in d], np.uint8)
    grown = cv2.dilate(drawn.astype(np.uint8), kernel, borderType=cv2.BORDER_CONSTANT,
                       borderValue=0)
    return grown.astype(bool)


def _d2_to(target: np.ndarray) -> np.ndarray:
    """int64: the exact squared distance from each pixel centre to the nearest True pixel
    centre of target (scipy's exact Euclidean feature transform; which of several equally
    near pixels it picks does not change the distance). target must have a True pixel."""
    iy, ix = ndimage.distance_transform_edt(~target, return_distances=False,
                                            return_indices=True)
    dy = iy.astype(np.int64) - np.arange(target.shape[0], dtype=np.int64)[:, None]
    dx = ix.astype(np.int64) - np.arange(target.shape[1], dtype=np.int64)[None, :]
    return dy * dy + dx * dx


def edge_band(line, inside, width_px, *, contact=None, beyond_outside: bool = True,
              _band_rows=_BAND_ROWS) -> np.ndarray:
    """bool: the pixels inside S, not line, that widen the line where it touches S's edge
    to at least width_px, measured inward from the edge (trace_line, step 3b). All in
    fine pixels: line and inside are bool maps of one shape; width_px >= 0 (0 gives no
    pixel).

    The construction. Outside: every pixel not inside, and, with beyond_outside, a
    one-pixel frame beyond the array (S is clipped to the image box, so the array's edge
    is S's edge there). The line's contacts T: the outside pixels (only those of contact,
    when it is given, and then never the frame) that are 8-neighbours of a line pixel
    inside. A pixel p inside, not line, is in the band when
    - d2_out(p) <= (width_px + EDGE_SLACK)^2, d2_out being the exact squared distance from
      p's centre to the nearest outside pixel centre, and
    - d2_T(p) == d2_out(p): one of p's nearest outside pixels is a contact.
    So the line grows inward along the normals of the part of S's edge it touches, and
    not sideways along the edge: a pixel whose nearest edge is another color's stays. On
    a straight edge it reaches one pixel beyond the contact (the 8-neighbours); where S's
    edge is concave the normals spread and the band widens a little with depth; where it
    is convex they meet. Lines that touch no contact are not changed.

    The guarantee: where every outside pixel near a stretch of S's edge is a contact,
    every inside pixel whose square comes within width_px of S's edge (S's real edge,
    between the inside and outside centres) is line after widening. Proof sketch: a point
    x of such a square is within sqrt(2)/2 of its centre p; the edge point z nearest x is
    within width_px of x; the point z + (sqrt(2)/2) n, n the outward normal, lies in a
    pixel whose centre is outside (or on the edge, which fine_inside counts as outside)
    and within sqrt(2) of z. So d_out(p) <= width_px + 3 sqrt(2)/2 = width_px +
    EDGE_SLACK. tests/test_color_trace.py checks it on a 30 degree edge.

    It runs in bands of _band_rows rows (memory only), each with ceil(reach) + 2 rows of
    margin above and below: every outside pixel within reach of a band's pixel is in its
    window, so the distances that decide (those <= reach) are those of the whole map,
    and the result does not depend on the band size. TraceError for an invalid
    argument."""
    line = np.asarray(line)
    inside = np.asarray(inside)
    if inside.ndim != 2 or line.shape != inside.shape:
        raise TraceError("line and inside must be 2-D arrays of one shape")
    if contact is not None:
        contact = np.asarray(contact)
        if contact.shape != inside.shape:
            raise TraceError(f"contact must be {inside.shape}, got {contact.shape}")
        contact = contact.astype(bool, copy=False)
    inside = inside.astype(bool, copy=False)
    line = line.astype(bool) & inside
    width = _number("width_px", width_px)
    rows = _int("_band_rows", _band_rows, 1)
    band = np.zeros(inside.shape, bool)
    if width == 0 or not line.any():
        return band
    reach = width + EDGE_SLACK
    reach2 = reach * reach
    margin = math.ceil(reach) + 2
    h, w = inside.shape
    frame = int(bool(beyond_outside))
    ring = np.ones((3, 3), np.uint8)
    for a in range(0, h, rows):
        b = min(a + rows, h)
        r0, r1 = max(0, a - margin), min(h, b + margin)
        top = frame if r0 == 0 else 0
        bottom = frame if r1 == h else 0
        shape = (r1 - r0 + top + bottom, w + 2 * frame)
        core = (slice(top, top + r1 - r0), slice(frame, frame + w))
        ins = np.zeros(shape, bool)
        ins[core] = inside[r0:r1]
        lin = np.zeros(shape, bool)
        lin[core] = line[r0:r1]
        out = ~ins
        if contact is None:
            con = out
        else:
            con = np.zeros(shape, bool)
            con[core] = contact[r0:r1]
            con &= out
        touch = con & cv2.dilate(lin.view(np.uint8), ring, borderType=cv2.BORDER_CONSTANT,
                                 borderValue=0).astype(bool)
        if not touch.any():
            continue
        d2_out = _d2_to(out)
        sel = ins & ~lin & (d2_out <= reach2)
        if sel.any():
            sel &= _d2_to(touch) == d2_out
        band[a:b] = sel[top + a - r0:top + b - r0, frame:frame + w]
    return band


def fine_inside(region_mm, transform: dict, shape: tuple[int, int],
                supersample: int) -> np.ndarray:
    """bool (H * s, W * s): the fine pixels whose centres lie inside region_mm.

    As tdmg.flat.rasterise, at the fine-pixel centres: column j is at x = (j + 0.5)/s and
    row i at y = (i + 0.5)/s in source pixel-cell coordinates, mapped to model mm by
    to_model's transform (x_mm = (x - x0) * scale, y_mm = (y1 - y) * scale), and tested
    with shapely's contains_xy (an exact point-in-polygon test) on the prepared region.
    Only the region's bounding box, widened by one fine pixel, is tested, in bands of
    _BAND_ROWS rows (memory only). shape is the source (H, W). A copy of region_mm is
    prepared; the caller's geometry is left as it is."""
    s = _int("supersample", supersample, 1)
    h, w = (_int("shape", v, 0) for v in shape)
    return fine_inside_box(region_mm, transform, (0, h * s, 0, w * s), s)


def fine_box_of(geometry_mm, transform: dict, supersample: int) -> tuple[int, int, int, int]:
    """(r0, r1, c0, c1): the fine rows and columns (half-open, not clipped to any array)
    whose pixel cells meet geometry_mm's bounding box, widened by one fine pixel: the
    transform of fine_inside, inverted (column x/scale + x0, row y1 - y/scale, times s)."""
    s = _int("supersample", supersample, 1)
    scale, x0, y1 = (float(transform[k]) for k in ("scale_mm_per_px", "x0_px", "y1_px"))
    minx, miny, maxx, maxy = geometry_mm.bounds
    return (math.floor((y1 - maxy / scale) * s) - 1, math.ceil((y1 - miny / scale) * s) + 1,
            math.floor((minx / scale + x0) * s) - 1, math.ceil((maxx / scale + x0) * s) + 1)


def fine_inside_box(region_mm, transform: dict, box: tuple[int, int, int, int],
                    supersample: int) -> np.ndarray:
    """bool (r1 - r0, c1 - c0): fine_inside's map on the fine rows r0..r1 and columns
    c0..c1 (half-open, box = (r0, r1, c0, c1), each at least 0), by the same arithmetic:
    the window of the whole map's result. Only the part of the window within the
    region's bounding box, widened by one fine pixel (fine_box_of), is tested."""
    s = _int("supersample", supersample, 1)
    br0, br1, bc0, bc1 = (_int("box", v, 0) for v in box)
    inside = np.zeros((max(br1 - br0, 0), max(bc1 - bc0, 0)), bool)
    if region_mm is None or region_mm.is_empty:
        return inside
    scale, x0, y1 = (float(transform[k]) for k in ("scale_mm_per_px", "x0_px", "y1_px"))
    r0, r1, c0, c1 = fine_box_of(region_mm, transform, s)
    c0, c1 = max(c0, bc0), min(c1, bc1)
    r0, r1 = max(r0, br0), min(r1, br1)
    if c0 >= c1 or r0 >= r1:
        return inside
    region_mm = shapely.from_wkb(shapely.to_wkb(region_mm))  # a copy, prepared below
    shapely.prepare(region_mm)
    x_mm = ((np.arange(c0, c1) + 0.5) / s - x0) * scale
    for a in range(r0, r1, _BAND_ROWS):
        b = min(a + _BAND_ROWS, r1)
        y_mm = (y1 - (np.arange(a, b) + 0.5) / s) * scale
        xx, yy = np.meshgrid(x_mm, y_mm)
        inside[a - br0:b - br0, c0 - bc0:c1 - bc0] = shapely.contains_xy(region_mm, xx, yy)
    return inside


def nearest_kept(labels: np.ndarray, kept: np.ndarray, where: np.ndarray) -> np.ndarray:
    """A copy of labels in which each pixel of `where` takes the label of its nearest kept
    pixel (exact squared distance between pixel centres, tdmg.color.d2_nearest); a tie
    between labels goes to the lowest label (labels in ascending order, strict <).

    The work is cropped to the bounding box of kept | where, which holds every candidate,
    so it equals the whole-image result. TraceError if where has pixels and kept none."""
    labels = np.asarray(labels)
    kept = np.asarray(kept, bool)
    where = np.asarray(where, bool)
    if labels.ndim != 2 or kept.shape != labels.shape or where.shape != labels.shape:
        raise TraceError("labels, kept and where must be 2-D arrays of one shape")
    out = labels.copy()
    if not where.any():
        return out
    if not kept.any():
        raise TraceError("no kept pixel to take a label from")
    both = kept | where
    rows, cols = np.flatnonzero(both.any(1)), np.flatnonzero(both.any(0))
    box = (slice(rows[0], rows[-1] + 1), slice(cols[0], cols[-1] + 1))
    lab, kp, wh = labels[box], kept[box], where[box]
    ty, tx = np.nonzero(wh)
    take, _ = nearest_kept_d2(lab, kp, ty, tx)
    sub = out[box]
    sub[ty, tx] = take
    return out


def nearest_kept_d2(labels: np.ndarray, kept: np.ndarray, ty: np.ndarray,
                    tx: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(take, d2): for each pixel (ty[n], tx[n]), the label of its nearest kept pixel and
    the exact squared distance to it (tdmg.color.d2_nearest), a tie between labels going
    to the lowest label (labels in ascending order, strict <). nearest_kept's arithmetic;
    kept must have a pixel."""
    best = np.full(ty.size, np.iinfo(np.int64).max, np.int64)
    take = np.zeros(ty.size, labels.dtype)
    for c in np.unique(labels[kept]):
        d = d2_nearest(kept & (labels == c), ty, tx)
        closer = d < best
        best[closer] = d[closer]
        take[closer] = c
    return take, best


def trace_line(fine, supersample, *, cutout_rgb, mask, inside, palette_rgb, line_index,
               blur_px, grow_px, opening_px, edge_px, classified=None,
               _band_rows=_CLASSIFY_BAND_ROWS) -> Traced:
    """The fine map with the drawn line traced, grown and cleaned up (module docstring).

    fine: smooth_labels' fine map (H * s, W * s) for the cutout's (H, W). inside: bool, the
    fine pixels inside the model outline S (fine_inside). palette_rgb: (k, 3) uint8, the
    final palette; line_index: the line color's index in it. cutout_rgb: (H, W, 3) uint8.
    supersample: a power of two. blur_px, grow_px, edge_px (>= 0) and opening_px (> 0) are
    in source pixels; edge_px is the line's least width at S's edge (step 3b; 0 leaves the
    edge as grown). If no pixel inside S survives the opening, nothing is cleaned.
    classified: classify_fine(cutout_rgb, mask, supersample, palette_rgb, blur_px), when the
    caller has it already (trace_maps), so the full-size classification runs once per
    command; None computes it here. TraceError for any invalid argument."""
    s = _supersample(supersample)
    rgb, mask = _source(cutout_rgb, mask)
    fine = np.asarray(fine)
    h, w = mask.shape
    if fine.ndim != 2 or fine.shape != (h * s, w * s):
        raise TraceError(f"fine must be {(h * s, w * s)} for the cutout, got {fine.shape}")
    if not np.issubdtype(fine.dtype, np.integer):
        raise TraceError(f"fine must hold integer labels, got {fine.dtype}")
    inside = np.asarray(inside)
    if inside.shape != fine.shape:
        raise TraceError(f"inside must be {fine.shape}, got {inside.shape}")
    inside = inside.astype(bool, copy=False)
    pal = _palette(palette_rgb)
    line = _int("line_index", line_index, 0)
    if line >= pal.shape[0]:
        raise TraceError(f"line_index {line} is not in a palette of {pal.shape[0]}")
    if line > np.iinfo(fine.dtype).max:
        raise TraceError(f"line_index {line} does not fit in {fine.dtype}")
    blur = _number("blur_px", blur_px)
    grow = _number("grow_px", grow_px)
    opening = _number("opening_px", opening_px, positive=True)
    edge = _number("edge_px", edge_px)

    if classified is None:
        classified = classify_fine(rgb, mask, s, pal, blur, _band_rows=_band_rows)
    drawn = (_classified(classified, fine.shape, pal.shape[0]) == line) & inside
    grown = grow_line(drawn, grow * s) & inside
    out = fine.copy()
    out[grown] = line
    grown_px = int(np.count_nonzero(grown & ~drawn))
    widened = edge_band(out == line, inside, edge * s)
    out[widened] = line
    edge_count = int(np.count_nonzero(widened))
    del widened

    kept = np.zeros(out.shape, bool)
    for c in np.flatnonzero(np.bincount(out[inside])):
        kept |= open_mask((out == c) & inside, opening * s)
    kept &= inside
    removed = inside & ~kept
    cleaned_px = 0
    if removed.any() and kept.any():
        filled = nearest_kept(out, kept, removed)
        cleaned_px = int(np.count_nonzero(filled != out))
        out = filled
    out.setflags(write=False)
    return Traced(fine=out, drawn_px=int(np.count_nonzero(drawn)), grown_px=grown_px,
                  edge_px=edge_count, cleaned_px=cleaned_px)


def _classified(classified, shape: tuple[int, int], k: int) -> np.ndarray:
    """classified (a classify_fine map) checked for its shape, an unsigned integer dtype and
    indices below k. That it was made from the same cutout, blur and palette is the
    caller's to ensure (trace_maps makes it with them)."""
    classified = np.asarray(classified)
    if classified.shape != tuple(shape):
        raise TraceError(f"classified must be {tuple(shape)}, got {classified.shape}")
    if not np.issubdtype(classified.dtype, np.unsignedinteger):
        raise TraceError(f"classified must hold palette indices, got {classified.dtype}")
    if classified.size and int(classified.max()) >= k:
        raise TraceError(f"classified holds an index outside a palette of {k}")
    return classified


@dataclass(frozen=True, eq=False)
class TraceMaps:
    """The full-size maps a trace reads, made once per command (trace_maps) and passed to
    traced_width_px and traced_fine. inside: bool, fine_inside's S. classified: the
    classify_fine map. Both read-only. supersample, blur_px, palette_rgb (a read-only
    copy) and transform (a copy of the dict): the values they were made with, which
    traced_fine compares with its own before it uses them (check_maps). The cutout, the
    mask and the region are not stored: the caller must pass the ones it made them from
    (tdmg.colors and tdmg.colored_flat both read the plan's selection, and both make the
    region with tdmg.flat.silhouette from the same values). eq=False: compared by identity
    (numpy arrays)."""

    inside: np.ndarray
    classified: np.ndarray
    supersample: int
    blur_px: float
    palette_rgb: np.ndarray
    transform: dict


def trace_maps(cutout_rgb, mask, supersample, palette_rgb, blur_px, region_mm,
               transform: dict) -> TraceMaps:
    """fine_inside(region_mm, transform, the mask's shape, supersample) and
    classify_fine(cutout_rgb, mask, supersample, palette_rgb, blur_px), each once. tdmg.colors
    passes them to both the trace block's width and the preview's trace, and tdmg.colored_flat
    can do the same for its build. TraceError for any invalid argument."""
    s = _supersample(supersample)
    rgb, mask = _source(cutout_rgb, mask)
    pal = _palette(palette_rgb).copy()
    blur = _number("blur_px", blur_px)
    inside = fine_inside(region_mm, transform, mask.shape, s)
    classified = classify_fine(rgb, mask, s, pal, blur)
    for a in (inside, classified, pal):
        a.setflags(write=False)
    return TraceMaps(inside=inside, classified=classified, supersample=s, blur_px=blur,
                     palette_rgb=pal, transform=dict(transform))


def check_maps(maps: TraceMaps, supersample, blur_px, palette_rgb, transform: dict) -> None:
    """TraceError unless maps were made with these values: the same supersample, blur_px
    (as floats, exactly), palette_rgb (exactly) and transform (equal dicts, floats
    exactly), so that maps made in one place cannot be used for a trace with other
    values."""
    if not isinstance(maps, TraceMaps):
        raise TraceError(f"maps must be a TraceMaps, got {type(maps).__name__}")
    differ = [name for name, same in (
        ("supersample", maps.supersample == _supersample(supersample)),
        ("blur_px", maps.blur_px == _number("blur_px", blur_px)),
        ("palette_rgb", np.array_equal(maps.palette_rgb, _palette(palette_rgb))),
        ("transform", maps.transform == dict(transform))) if not same]
    if differ:
        raise TraceError(f"the given trace maps were made with another {', '.join(differ)} "
                         "than this trace's; they cannot be used for it")


def traced_width_px(cutout_rgb, mask, supersample, palette_rgb, line_index, blur_px,
                    inside, *, percentile, classified=None) -> float | None:
    """The traced line's drawn width w in source pixels, or None when no fine pixel inside
    S takes the line color: stroke_width_px at `percentile` (numpy's percentile, 0 to 100,
    of 2 x the distance to the nearest non-line fine pixel at the line's ridge; tdmg.colors
    passes the rule color.outline.trace_width_percentile, WIDTH_PERCENTILE_RULE) of the
    fine pixels that classify_fine gives line_index and that are inside (fine_inside's S),
    before any growth, divided by the supersample. One w serves the whole line: parts drawn
    thinner than w end thinner than the target width after growth, and the cleanup can
    still remove them.

    It is measured on the line mask's bounding box, with no explicit pad: stroke_width_px
    (stroke_ridge's distances) counts a one-pixel frame beyond the array as not line, and
    every fine pixel outside the box is not line, so a pixel beyond the box is no nearer
    than that frame pixel found by clamping its coordinates to the box; the widths are those
    of the whole map. A straight line n fine px wide reads n or n + 1 fine px
    (stroke_width_px), so w is within 1/s source px above the width the classification
    gives. classified: as for trace_line (trace_maps), or None to classify here. TraceError
    for any invalid argument."""
    s = _supersample(supersample)
    rgb, mask = _source(cutout_rgb, mask)
    pal = _palette(palette_rgb)
    line = _int("line_index", line_index, 0)
    if line >= pal.shape[0]:
        raise TraceError(f"line_index {line} is not in a palette of {pal.shape[0]}")
    inside = np.asarray(inside)
    h, w = mask.shape
    if inside.shape != (h * s, w * s):
        raise TraceError(f"inside must be {(h * s, w * s)}, got {inside.shape}")
    blur = _number("blur_px", blur_px)
    pct = _number("percentile", percentile)
    if pct > 100:
        raise TraceError(f"percentile must be at most 100, got {pct!r}")
    if classified is None:
        classified = classify_fine(rgb, mask, s, pal, blur)
    drawn = (_classified(classified, inside.shape, pal.shape[0]) == line) & inside
    rows, cols = np.flatnonzero(drawn.any(1)), np.flatnonzero(drawn.any(0))
    if not rows.size:
        return None
    box = drawn[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
    width = stroke_width_px(box, percentile=pct)
    return None if width is None else width / s


def model_region(mask, width_mm: float, rules: dict, printer) -> tuple[object, dict]:
    """The model's outline S in model mm, and its transform, exactly as tdmg flat --colors
    makes them (tdmg.colored_flat): tdmg.flat.silhouette(mask, width_mm, the rule
    flat.smooth.sigma_px, the cleanup's opening and island area (tdmg.flat.cleaning_params
    for printer), image_box=True), its cleaned parts joined by shapely.union_all.
    TraceError if the outline cannot be made."""
    opening, island = cleaning_params(rules, printer)
    try:
        _, transform, parts, _ = silhouette(np.asarray(mask, bool), width_mm,
                                            float(rules[SMOOTH_RULE].default),
                                            opening["value"], island["value"],
                                            image_box=True)
    except FlatError as e:
        raise TraceError(f"the model's outline: {e}") from None
    return shapely.union_all(parts), transform


def traced_fine(fine, supersample, block: dict, *, cutout_rgb, mask, region_mm,
                transform: dict, palette_rgb, maps: TraceMaps | None = None) -> Traced:
    """trace_line with the values of a colors record's trace block (tdmg.colors.trace_block:
    line_index, blur_px, grow_px, opening_px and edge_width_px as edge_px, all in source
    pixels at the plan's scale),
    inside = fine_inside(region_mm, transform, the mask's shape, supersample). region_mm
    and transform: model_region's. The one call behind regions.png (tdmg.colors) and tdmg
    flat --colors (tdmg.colored_flat), so both get the same map from the same inputs.
    maps: trace_maps(cutout_rgb, mask, supersample, palette_rgb, block["blur_px"],
    region_mm, transform) when the caller made them already (the result is the same; it
    saves the full-size work); None makes them here. Given maps must have been made with
    this call's supersample, block["blur_px"], palette_rgb and transform (check_maps), or
    TraceError. TraceError for a block of another method or any invalid argument."""
    if not isinstance(block, dict) or block.get("method") != TRACE_METHOD:
        raise TraceError(f"the trace block's method must be {TRACE_METHOD}")
    mask = np.asarray(mask, bool)
    if maps is None:
        maps = trace_maps(cutout_rgb, mask, supersample, palette_rgb, block["blur_px"],
                          region_mm, transform)
    else:
        check_maps(maps, supersample, block["blur_px"], palette_rgb, transform)
    return trace_line(fine, supersample, cutout_rgb=cutout_rgb, mask=mask,
                      inside=maps.inside, palette_rgb=palette_rgb,
                      line_index=block["line_index"], blur_px=block["blur_px"],
                      grow_px=block["grow_px"], opening_px=block["opening_px"],
                      edge_px=block["edge_width_px"], classified=maps.classified)
