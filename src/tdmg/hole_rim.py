"""The colors at a hanging hole's edge: the fine map cleaned again around the hole, with
the hole counted as outside the model.

docs/plans/2026-12-01-hanging-hole-design.md, "Addendum 2026-12-02: the colors at the
hole's edge" (the owner's choice of 2026-12-02, "Fix outer edge + hole (Recommended)").
The hole is cut after the colors (tdmg.colored_flat, step 2b), so it can leave a strip of
some color between the hole and the next color that is too thin to print. On
roadie-holiday-ornament it left a thin red crescent between the hole and the traced black
line, where OrcaSlicer prints no bead (research/verification/2026-12-01-traced-outline/
README.md, addendum "The outer edge (2026-12-02)").

clean_rim, step by step, all on the fine map (supersample s), in fine pixels:

1. The window: the hole polygon's fine box (tdmg.color_trace.fine_box_of) widened by a
   margin and clipped to the map. Inside it, S (region_mm, without the hole) and S less
   the hole (holed_mm) are sampled at the fine-pixel centres
   (tdmg.color_trace.fine_inside_box, fine_inside's arithmetic). The hole's pixels:
   inside S, not inside S less the hole.
2. The rim: the pixels inside S less the hole whose centre is within reach of a hole
   pixel's centre (exact squared distances). reach = max(opening_px, edge_px) x s +
   tdmg.color_trace.EDGE_SLACK (edge_px counts only with a line). It holds every pixel
   either step below can change because of the hole: counting the hole as outside
   changes the opening of a color only within the opening width w of the hole (an
   erosion by w/2 changes within w/2 of it, the dilation by w/2 spreads that by w/2;
   pixel squares add at most sqrt(2)/2, which EDGE_SLACK covers), and the widening
   reaches edge_px x s + EDGE_SLACK.
3. With a line (line_index and edge_px > 0, a trace plan): the line is widened where it
   meets the hole, as at the outer edge: tdmg.color_trace.edge_band on a window of
   margin ceil(2 x halo) + 3, with the hole's pixels as the only contacts and S less the
   hole as inside, kept to the rim and to the part joined to the line; fixed labels are
   not widened over, nor past (a groove between the line and other colors).
4. The rim's cleanup: each label present in S less the hole, except the fixed labels
   (the groove label GAP: a groove holds no plastic), is opened at opening_px x s
   (tdmg.color.open_mask; tdmg.colored_flat passes the larger of
   flat.sliver.opening_width and color.outline.trace_edge_width, the width measured to
   print at an edge: controller's decision 2026-12-02, after a 0.48 mm red piece at the
   rim did not print) with the hole and everything outside counted as outside. Removed:
   the rim pixels that no opening keeps, in the pieces (8-connected, per label, within
   the rim) that touch the hole. A thin piece that does not touch the hole is not cut:
   its edge is not the hole's (Codex's review of the fixes: cutting the side of a 0.5 mm
   line beside the rim, which then took the base's color, left a 0.20 mm neck; and
   Claude's review, Important 1: a 0.5 mm band became 0.30 mm). Each removed pixel takes
   the label of its nearest candidate: a pixel of another movable label that is not
   removed, or a kept pixel of its own label (the lowest label on a tie). So a thin strip
   between the hole and a line goes to the line beside it, and a removed piece does not
   grow back from its own remainder beyond the rim. Fixed labels are never changed and
   never given.
5. The halo's cleanup: step 4 cuts a thin piece that touches the hole at the rim's
   border, and what is left beyond it can be thinner than flat.sliver.opening_width. So
   the same cleanup runs once at halo_opening_px (flat.sliver.opening_width) on the ring
   beyond the rim, reach < distance <= halo = reach + halo_opening_px x s + EDGE_SLACK,
   on the pieces there that touch a pixel steps 3 and 4 changed. It never writes the rim,
   so it cannot undo step 4. Once, by design: repeated until nothing changed, it did not
   settle on Codex's case. Without the ring limit the passes crept along an acute
   contact with the hole, a few pixels each pass, for 35 passes, until the base lay in
   a thin taper at the rim. With it, four pixels at the line's junction flipped back and
   forth for ever. One opening and a nearest-color fill is not idempotent there. Every
   change of clean_rim is within halo of the hole (Rim.halo_px).

The candidates are the whole map's (Codex's review of the edge and rim fix, Medium 1: a
fixed window could hold only a farther color, or none). _clean_pass grows its window
until each pixel's nearest candidate in the window's exact part is provably nearer than
anything outside it; its docstring has the argument, and the tests compare with the
whole map. Everything is deterministic: exact integer distances, open_mask's fixed set
operations, connected components and the lowest-label tie rule. The order (widen, then
clean) is trace_line's.

6. The postcondition (check_thin; Codex's second review of the fixes showed that the
   fill can still make a neck or an island on adversarial maps, and the controller
   decided on 2026-12-03 to check rather than repair): near the hole, the pieces of each
   color before and after are compared under an opening at halo_opening_px; an after
   piece that the opening removes whole, or splits into more parts than its before
   pieces had, raises RimCheckError unless before had it already. A map that fails is
   never returned; tdmg.colored_flat refuses the hole ("try another hole diameter"). It
   is not a promise that nothing thinner than the opening is left: a piece that was too
   thin already and is only reshaped passes, and so do the corners any opening rounds.

It does not depend on outlines: trace. A plan without a traced line gets steps 1, 2, 4,
5 and 6 (no line to widen): a thin strip of any color that the hole leaves at its rim
does not print either. Only thin pieces that touch the hole (step 4) or a changed pixel
(step 5) are changed, and nothing beyond the halo's reach.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from tdmg.color import d2_nearest, open_mask
from tdmg.color_trace import (
    EDGE_SLACK,
    TraceError,
    _d2_to,
    _int,
    _number,
    edge_band,
    fine_box_of,
    fine_inside_box,
)

RIM_METHOD = "hole-rim/1"


@dataclass(frozen=True, eq=False)
class Rim:
    """The result of clean_rim. eq=False: compared by identity (numpy arrays).

    fine: the new fine map, in the input's dtype, read-only. method: RIM_METHOD.
    reach_px: the rim's reach in fine pixels (step 2). halo_px: the halo's reach (step 5),
    the bound of every change. window: the fine rows and columns worked on, (r0, r1, c0,
    c1), the hull of the windows the steps used. widened_px: rim pixels the line's
    widening made line (step 3). cleaned_px: rim pixels whose label the rim's cleanup
    changed (step 4). halo_cleaned_px: pixels whose label the halo's cleanup changed
    (step 5). checked: True when the postcondition (step 6, check_thin) passed; a map
    that fails it is never returned.
    """

    fine: np.ndarray
    method: str
    reach_px: float
    halo_px: float
    window: tuple[int, int, int, int]
    widened_px: int
    cleaned_px: int
    halo_cleaned_px: int
    checked: bool = False


class RimCheckError(TraceError):
    """The postcondition (check_thin) failed: the cleanup around the hole would leave a
    color piece too thin to print that the input did not have. at_px: (row, column) of a
    fine pixel of that piece."""

    def __init__(self, message: str, at_px: tuple[int, int]):
        super().__init__(message)
        self.at_px = at_px


class _Maps:
    """S and S less the hole on fine-pixel windows around the hole, made once per
    window (fine_inside_box)."""

    def __init__(self, region_mm, holed_mm, transform, s, shape, hole_box):
        self.region, self.holed, self.transform, self.s = region_mm, holed_mm, transform, s
        self.shape, self.box = shape, hole_box
        self.cache = {}

    def window(self, margin: int) -> tuple[int, int, int, int]:
        h, w = self.shape
        r0, r1, c0, c1 = self.box
        return (min(max(r0 - margin, 0), h), max(min(r1 + margin, h), 0),
                min(max(c0 - margin, 0), w), max(min(c1 + margin, w), 0))

    def at(self, win) -> tuple[np.ndarray, np.ndarray]:
        """(S less the hole, the hole's pixels) on win."""
        if win not in self.cache:
            inside = fine_inside_box(self.region, self.transform, win, self.s)
            holed = fine_inside_box(self.holed, self.transform, win, self.s)
            self.cache = {win: (holed, inside & ~holed)}
        return self.cache[win]


def _hull(a, b):
    return a if b is None else b if a is None else (
        min(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), max(a[3], b[3]))


_RING = np.ones((3, 3), bool)


def _touching(cand: np.ndarray, labels: np.ndarray, seed: np.ndarray) -> np.ndarray:
    """The pixels of cand in the pieces that touch seed: for each label, the 8-connected
    components of cand of that label that hold, or are 8-neighbours of, a seed pixel."""
    near = ndimage.binary_dilation(seed, _RING)
    out = np.zeros(cand.shape, bool)
    for c in np.unique(labels[cand]):
        comp, _n = ndimage.label(cand & (labels == c), _RING)
        hit = np.unique(comp[near & (comp > 0)])
        out |= np.isin(comp, hit[hit > 0])
    return out


def _clean_pass(out: np.ndarray, maps: _Maps, width: float, reach: float, fixed: tuple,
                min_margin: int, seed_of, inner: float = 0.0) -> tuple[int, tuple]:
    """One cleanup (steps 4 and 5): on out (changed in place), the thin pieces near the
    hole that touch the seed take their neighbours' colors, exactly as on the whole map.
    Returns (pixels changed, the last window).

    Removed: within reach of a hole pixel, the pixels of S less the hole of a movable
    label (not fixed) that the opening at width (fine px) of their label does not keep,
    in the pieces (8-connected, per label, within that reach) that touch the seed:
    seed_of(window, holed, hole) gives it (the hole's pixels for the rim; the pixels
    changed so far for the halo). A thin piece that does not touch the seed is left as it
    is: a 0.5 mm line beside the rim is not thinned (Codex's review of the fixes).
    Each removed pixel takes the label of its nearest candidate: a pixel of another movable
    label that is not removed, or a kept pixel of its own label (the lowest label on a
    tie). Its own label's thin remainder is no candidate, so a removed piece does not grow
    back from the part of it beyond the reach.

    Exactness. The window is the hole's fine box widened by a margin. open_mask decides a
    pixel from the pixels within width + 2 of it (tdmg.color.open_mask: an erosion and a
    dilation by width / 2), so kept is the whole map's on the window less a strip of
    e = ceil(width) + 2 pixels on every side that is not the map's own edge (where both
    count beyond as outside): the exact part E. The removed pixels, their pieces and the
    seed lie in E (the first margin is at least reach + e + 2). A pixel's nearest
    candidate in E is its nearest on the whole map when its squared distance is below the
    squared distance to the nearest pixel outside E (strict, so no pixel outside E ties
    it and the lowest-label rule sees every candidate). Otherwise, or when E has no
    candidate, the margin doubles and the pass is redone; a window that is the whole map
    has no pixel outside E."""
    h, w = maps.shape
    e = math.ceil(width) + 2
    margin = max(math.ceil(reach) + e + 2, min_margin)
    while True:
        win = maps.window(margin)
        r0, r1, c0, c1 = win
        holed, hole = maps.at(win)
        sub = out[r0:r1, c0:c1]                  # a view: writes go to out
        if not hole.any():
            return 0, win
        d2_hole = _d2_to(hole)
        near = holed & (d2_hole <= reach * reach) & (d2_hole > inner * inner)
        movable = holed & ~np.isin(sub, fixed)
        kept = np.zeros(sub.shape, bool)
        for c in np.unique(sub[movable]):
            kept |= open_mask((sub == c) & holed, width)
        kept &= movable
        removed = _touching(near & movable & ~kept, sub, seed_of(win, holed, hole))
        if not removed.any():
            return 0, win
        sides = (0 if r0 == 0 else e, 0 if r1 == h else e,
                 0 if c0 == 0 else e, 0 if c1 == w else e)
        top, bottom, left, right = sides
        exact = np.zeros(sub.shape, bool)
        exact[top:sub.shape[0] - bottom, left:sub.shape[1] - right] = True
        kept &= exact
        stays = movable & ~removed & exact
        ty, tx = np.nonzero(removed)
        own = sub[ty, tx]
        best = np.full(ty.size, np.iinfo(np.int64).max, np.int64)
        take = np.zeros(ty.size, sub.dtype)
        for c in np.unique(sub[stays]):
            mine, others = kept & (sub == c), stays & (sub == c)
            d_other = d2_nearest(others, ty, tx)
            d = (np.where(own == c, d2_nearest(mine, ty, tx), d_other) if mine.any()
                 else np.where(own == c, best, d_other))
            closer = d < best
            best[closer] = d[closer]
            take[closer] = c
        found = best < np.iinfo(np.int64).max
        if found.all():
            bound = np.full(ty.size, np.iinfo(np.int64).max, np.int64)
            if top:
                bound = np.minimum(bound, ty - top + 1)
            if bottom:
                bound = np.minimum(bound, sub.shape[0] - bottom - ty)
            if left:
                bound = np.minimum(bound, tx - left + 1)
            if right:
                bound = np.minimum(bound, sub.shape[1] - right - tx)
            far = bound == np.iinfo(np.int64).max
            if (far | (best < bound.astype(np.int64) ** 2)).all():
                changed = int(np.count_nonzero(take != own))
                sub[ty, tx] = take
                return changed, win
        elif win == (0, h, 0, w):
            # A removed pixel with no candidate anywhere: those keep their label, as
            # trace_line leaves the map when nothing survives.
            sub[ty[found], tx[found]] = take[found]
            return int(np.count_nonzero(take[found] != own[found])), win
        margin *= 2


def _pieces(mask: np.ndarray, kept: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(labels, kept_count): the 8-connected pieces of mask, and for each piece label the
    number of 8-connected components of kept inside it (index 0 unused)."""
    lab, n = ndimage.label(mask, _RING)
    klab, nk = ndimage.label(kept & mask, _RING)
    parent = np.zeros(nk + 1, np.int64)
    parent[klab[klab > 0]] = lab[klab > 0]
    return lab, np.bincount(parent[1:], minlength=n + 1)


def check_thin(before: np.ndarray, after: np.ndarray, maps: _Maps, width: float,
               reach: float, fixed: tuple, min_margin: int) -> None:
    """Step 6, the postcondition: RimCheckError if, near the hole, after has a color piece
    that an opening at width (fine px; flat.sliver.opening_width) removes whole, or splits
    into more parts than the before pieces it holds did, unless before had that already.

    For each movable label c, the pieces (8-connected, inside S less the hole) of c in
    before and in after that reach within reach of a hole pixel (clean_rim passes the
    halo plus the opening's reach plus EDGE_SLACK, the reach within which the opening of
    after can differ from before's) are compared, each with its opening kept parts K:
    - an after piece with no K is new when it holds no before piece of c (an island made
      of other colors' pixels) or the before pieces it holds had K (a printable piece
      made unprintable); a piece that was too thin already and is only reshaped is not;
    - an after piece with k >= 2 K parts is new when the before pieces it holds had fewer
      K parts in all.
    Pieces are compared whole: the window grows (margin doubling) until every compared
    piece lies in its exact part, where open_mask is the whole map's (_clean_pass), so
    the check is the whole map's. The message gives no repair: a hole that leaves such a
    piece is refused (the controller's decision 2026-12-03, after Codex's second review of
    the fixes showed that the fill can make necks and islands on adversarial maps)."""
    h, w = maps.shape
    e = math.ceil(width) + 2
    margin = max(math.ceil(reach) + e + 2, min_margin)
    while True:
        win = maps.window(margin)
        r0, r1, c0, c1 = win
        holed, hole = maps.at(win)
        if not hole.any():
            return
        near = holed & (_d2_to(hole) <= reach * reach)
        b, a = before[r0:r1, c0:c1], after[r0:r1, c0:c1]
        edge = np.ones(b.shape, bool)
        edge[0 if r0 == 0 else e:b.shape[0] - (0 if r1 == h else e),
             0 if c0 == 0 else e:b.shape[1] - (0 if c1 == w else e)] = False
        found, grow = None, False
        for c in np.unique(np.concatenate([b[near], a[near]])):
            if c in fixed:
                continue
            mb, ma = (b == c) & holed, (a == c) & holed
            lb, kb = _pieces(mb, open_mask(mb, width))
            la, ka = _pieces(ma, open_mask(ma, width))
            ids_a = np.unique(la[near & ma])
            ids_b = np.unique(lb[near & mb])
            if (np.isin(la[edge], ids_a[ids_a > 0]).any()
                    or np.isin(lb[edge], ids_b[ids_b > 0]).any()):
                grow = True
                break
            for i in ids_a[ids_a > 0]:
                piece = la == i
                held = np.unique(lb[piece & mb])
                held = held[held > 0]
                k_before = int(kb[held].sum())
                if ka[i] == 0:
                    new = held.size == 0 or k_before > 0
                else:
                    new = ka[i] >= 2 and ka[i] > k_before
                if new:
                    ys, xs = np.nonzero(piece & near)
                    found = (int(ys[0]) + r0, int(xs[0]) + c0)
                    kind = "is removed whole" if ka[i] == 0 else "is split"
                    break
            if found:
                break
        if found:
            raise RimCheckError(f"the cleanup around the hanging hole would leave a color "
                                f"piece too thin to print (label {int(c)}: an opening at "
                                f"flat.sliver.opening_width {kind}) at fine pixel {found}",
                                found)
        if not grow or win == (0, h, 0, w):
            return
        margin *= 2


def clean_rim(fine, supersample, *, region_mm, holed_mm, hole_mm, transform: dict,
              opening_px, halo_opening_px, line_index=None, edge_px=None, fixed=(),
              _min_margin: int = 0) -> Rim:
    """The fine map cleaned around the hole (module docstring).

    fine: the final fine map (H x s, W x s), integer labels. region_mm: the model's
    outline S without the hole; holed_mm: S less the hole (the region the colors are
    clipped to); hole_mm: the hole polygon; all in model mm, with tdmg.flat.to_model's
    transform. In source pixels: opening_px (> 0), the rim's opening (tdmg.colored_flat:
    the larger of flat.sliver.opening_width and color.outline.trace_edge_width);
    halo_opening_px (> 0), the halo's (flat.sliver.opening_width); edge_px (>= 0, or
    None) with line_index, the line's least width at the rim
    (color.outline.trace_edge_width); all at the plan's scale. fixed: labels never changed
    or given (the groove label). _min_margin: a least window margin in fine pixels (tests
    give the whole map, to compare). TraceError for an invalid argument."""
    fine = np.asarray(fine)
    if fine.ndim != 2 or not np.issubdtype(fine.dtype, np.integer):
        raise TraceError(f"fine must be a 2-D map of integer labels, got {fine.dtype} "
                         f"{fine.shape}")
    s = _int("supersample", supersample, 1)
    opening = _number("opening_px", opening_px, positive=True) * s
    halo_opening = _number("halo_opening_px", halo_opening_px, positive=True) * s
    line = None if line_index is None else _int("line_index", line_index, 0)
    edge = 0.0
    if line is not None and edge_px is not None:
        edge = _number("edge_px", edge_px) * s
    fixed = tuple(int(f) for f in fixed)
    min_margin = _int("_min_margin", _min_margin, 0)
    reach = max(opening, edge) + EDGE_SLACK
    halo = reach + halo_opening + EDGE_SLACK
    maps = _Maps(region_mm, holed_mm, transform, s, fine.shape,
                 fine_box_of(hole_mm, transform, s))
    out = fine.copy()
    widened = cleaned = halo_cleaned = 0
    first = maps.window(max(math.ceil(2 * halo) + 3, min_margin))
    window = first
    r0, r1, c0, c1 = first
    if r0 < r1 and c0 < c1:
        holed, hole = maps.at(first)
        if hole.any():
            if line is not None and edge > 0:
                sub = out[r0:r1, c0:c1]
                rim = holed & (_d2_to(hole) <= reach * reach)
                band = (edge_band(sub == line, holed, edge, contact=hole,
                                  beyond_outside=False) & rim & ~np.isin(sub, fixed))
                # Only the band joined to the line: beyond a fixed label (a groove) it
                # would be an island of line (found by the postcondition, check_thin).
                lab, _ = ndimage.label(band | ((sub == line) & holed), _RING)
                joined = np.unique(lab[(sub == line) & holed])
                band &= np.isin(lab, joined[joined > 0])
                sub[band] = line
                widened = int(np.count_nonzero(band))
            cleaned, win = _clean_pass(out, maps, opening, reach, fixed, min_margin,
                                       lambda win, holed, hole: hole)
            window = _hull(window, win)

            def changed(win, holed, hole):
                r0, r1, c0, c1 = win
                return out[r0:r1, c0:c1] != fine[r0:r1, c0:c1]
            halo_cleaned, win = _clean_pass(out, maps, halo_opening, halo, fixed,
                                            min_margin, changed, inner=reach)
            window = _hull(window, win)
            check_thin(fine, out, maps, halo_opening, halo + halo_opening + EDGE_SLACK,
                       fixed, min_margin)
    out.setflags(write=False)
    return Rim(fine=out, method=RIM_METHOD, reach_px=reach, halo_px=halo, window=window,
               widened_px=widened, cleaned_px=cleaned, halo_cleaned_px=halo_cleaned,
               checked=True)
