"""`tdmg colors`: the color plan of a selected subject, for review
(docs/plans/2026-11-11-color-palette.md, Decisions 1, 2, 6, 7 and 8; Tasks 6, 7b and 7c).

make_colors reads a verified tdmg select folder (tdmg.selection.read_selection, with the
cutout), resolves the settings (tdmg.color_config: flags, then the config file, then the
defaults), and then:

1. mm_per_px = width_mm / the mask's exact bounding-box width in pixels (mask_mm_per_px),
   and printable_limits_px at that scale.
2. tdmg.color_plan.plan_colors, the pure pipeline: quantize to `extract` colors (the
   extraction indices that outline_color and merge use), the outline step (the family
   found by the thinness rule or named in the config, dropped or redrawn as one band),
   the owner's merges, the shade-pair flags (reported, never applied), and clean_regions,
   which gives the final palette, re-sorted by final area. It also gives each extracted
   color's fate and final index.
3. The base color: `auto` is index 0 (the largest area after cleanup); a number must be an
   index of the final palette (check_base), ready or not.
4. Ready: the plan is ready when the final palette has at most `colors` colors. When it
   has more, every output is still written, with ready false and the reason (which lists
   the flagged shade pairs as merges to consider), so the owner can choose merges from
   the preview; verify_colors refuses such a plan.
5. smooth_labels(cleaned labels, the edges preset's sigma, supersample): the fine map, used
   here for the preview only. Design step 2 (geometry) recomputes it from labels.png and
   the recorded sigma.
6. Under thin_lines widen only (docs/plans/2026-11-19-widen-lines.md, Task 5): the thin
   lines inside one other color are found on the extracted colors (lines_block,
   tdmg.color_lines.find_lines) and recorded, ridges included, in the record's lines
   block (schema tdmg.colors/5, methods.lines and the six line rules in the identity).
   The preview draws them on the fine map (draw_recorded_lines) and lists them in a
   legend row; labels.png stays the cleaned map without them, and tdmg flat --colors
   draws them from the record. Under remove none of this happens and the record is the
   tdmg.colors/4 record from before the line step.
7. Under thin_lines gap only (docs/plans/2026-11-23-gap-lines.md, Task 2): the same lines
   are found and recorded (lines_block, with mode "gap", width_mm settings.gap_width_mm,
   and cut instead of drawn), with methods.lines GAPS_METHOD and the same six line rules
   (schema tdmg.colors/5). The plan's cleaned map is the remove plan's: the lines went to
   their host in cleanup, so a color used only by the lines leaves the palette. The
   preview cuts the grooves on the fine map (cut_recorded_lines) and shows them in
   GAP_DISPLAY_RGB, a display color only, with a legend row (lines_legend); labels.png
   stays the cleaned map without them.
8. Under outlines trace only (docs/plans/2026-12-01-traced-outline-and-hole.md, Task 5):
   the plan is drop's (labels.png is the drop plan's), and the core's color is the line
   color (tdmg.color_plan's line_index; when the drop left the core no pixel, it is
   appended to the palette with count 0, as it has no pixel in labels.png). The record's
   trace block (trace_block; schema tdmg.colors/6, methods.trace, and the rules
   color.outline.trace_blur_px, color.outline.trace_width_percentile and
   flat.smooth.sigma_px in the identity) holds the values
   the trace runs with. The preview traces the line on the fine map
   (tdmg.color_trace.traced_fine, inside the model's outline S from model_region) and adds
   a legend row (trace_legend); tdmg flat --colors calls the same function on the same
   inputs.

It writes labels.png, regions.png and colors.json (the record, last) into a new or empty
folder, through tdmg.records.write_outputs. Everything is computed and encoded in memory
first, so a refused input writes nothing. No gate checks run here.

tdmg.color, tdmg.color_outline, tdmg.color_plan and tdmg.smoothing stay free of I/O; this
module does the reading and writing, the record and the preview; tdmg.colors_verify reads
a folder back (verify_colors).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import numbers
from pathlib import Path

import numpy as np
import scipy
import shapely
from PIL import Image, ImageDraw, ImageFont

from tdmg import __version__
from tdmg.color import (
    CLEANUP_METHOD,
    METHOD,
    OUTSIDE,
    ColorError,
    changed_mask,
    printable_limits_px,
    srgb_to_lab,
)
from tdmg.color_config import (
    SMOOTH_RULE,
    ColorConfigError,
    check_base,
    cuts_gaps,
    edge_sigma_px,
    finds_lines,
    palette_cap,
    recorded_settings,
    resolve_color_config,
    traces,
)
from tdmg.color_lines import (
    GAPS_METHOD,
    LINES_METHOD,
    closing_params,
    cut_lines,
    draw_lines,
    find_lines,
    paint_lines,
)
from tdmg.color_outline import SHADE_METHOD
from tdmg.color_plan import final_color, plan_colors
from tdmg.color_trace import (
    BLUR_RULE,
    EDGE_RULE,
    TRACE_METHOD,
    WIDTH_PERCENTILE_RULE,
    TraceError,
    TraceMaps,
    model_region,
    trace_maps,
    traced_fine,
    traced_width_px,
)
from tdmg.profiles import PrinterProfile
from tdmg.records import (
    RecordError,
    canonical_json,
    check_output_dir,
    environment,
    png_bytes,
    record_text,
    write_outputs,
)
from tdmg.selection import CHECKER_CELL_PX, SelectionError, pixels_sha256, read_selection
from tdmg.smoothing import (
    LABELS_METHOD,
    SUPERSAMPLE,
    SmoothingError,
    check_supersample,
    smooth_labels,
    smooth_outline,
)

# colors-2 (Tasks 7b and 7c, unreleased): extraction at `extract`, the outline step, the
# owner's merges, the shade-pair flags and the ready flag. tdmg.colors/2 adds the
# extraction, outline, merges, shade_pairs and ready fields; tdmg.colors/3 (Task 7e-b)
# adds the outline_width_mm setting and the outline block's stroke_width_px,
# wide_components and specks_not_drawn (the changed outline step is methods.outline);
# tdmg.colors/4 (Task 8 review) adds the extraction fate "band". tdmg.colors/5
# (docs/plans/2026-11-19-widen-lines.md, Task 5) adds the lines block, methods.lines and
# the line rules (LINES_RULES) in identity.rules; only a thin_lines widen or gap plan is
# written as /5 (a gap plan's lines block has mode "gap", and its methods.lines is
# GAPS_METHOD; docs/plans/2026-11-23-gap-lines.md, Task 2), so a remove plan stays the /4
# record it was before the line step existed. tdmg.colors/6
# (docs/plans/2026-12-01-traced-outline-and-hole.md, Task 5) adds the trace block,
# methods.trace and the two trace rules; only an outlines trace plan is written as /6.
COLORS_ALGORITHM_VERSION = "colors-2"
REMOVE_RECORD_SCHEMA = "tdmg.colors/4"     # thin_lines remove (or absent)
WIDEN_RECORD_SCHEMA = "tdmg.colors/5"      # thin_lines widen or gap
TRACE_RECORD_SCHEMA = "tdmg.colors/6"      # outlines trace
RECORD_SCHEMAS = (REMOVE_RECORD_SCHEMA, WIDEN_RECORD_SCHEMA, TRACE_RECORD_SCHEMA)
RECORD_NAME = "colors.json"
# The printer profile tdmg colors plans for (its palette cap and nozzle); tdmg job run uses
# the same one.
COLORS_PRINTER = "bambu-a1"
OUTPUT_FILES = ("labels.png", "regions.png")
LABELS_OUTSIDE = 255   # labels.png value outside the mask; palette indices are below it
REVIEW = "Open regions.png to check the colors before building geometry."

# --- regions.png layout. Display only: none of these is a threshold. ---------------------
# Each image pixel is shown as PREVIEW_SCALE x PREVIEW_SCALE screen pixels. 2 is enough to
# see whether an edge is smooth or furry on the owner's ~800-1000-px images (the smoothed
# edge is drawn from the 4x fine map). The preview is 2 * PREVIEW_SCALE * W wide and
# PREVIEW_SCALE * (H + ROW_PX * strip rows) tall, where the strip has the legend rows, one
# row per final color, a heading, one row per extracted color and the merge hint, and a
# last row when the plan is not ready (_regions_image).
PREVIEW_SCALE = 2
CHANGED_DASH_PX = 3                       # dash length of the cleanup outline
CHANGED_DASH = ((0, 0, 0), (255, 255, 255))   # black and white, visible on any color
STRIP_BACKGROUND = (255, 255, 255)
STRIP_TEXT = (0, 0, 0)
# The swatch strip is drawn at 1x, then enlarged by PREVIEW_SCALE like the panels.
ROW_PX = 14                               # one text line per row
SWATCH_PX = 10
MARGIN_PX = 4
TEXT_X_PX = MARGIN_PX + SWATCH_PX + 6
LEGEND = ("left: cutout. right: final colors with the {edges} edges. "
          "black/white dashes: changed by cleanup")
OUTER_OUTLINE = ("outer outline: smoothed as the model will be built. grey checker: "
                 "background, not part of the model")
BASE_HINT = ("base: auto = the largest color (index 0); set base: N in the config file to "
             "choose another")
# The background behind the subject (Task 7e-b): a checker of two mid greys. The owner read
# white areas (cuffs, eye white) on tdmg select's light-grey checker (200/235) as empty
# spots; the 7e-a record found no hole there. Mid greys (L* about 47 and 60) are far from
# white and black, carry no hue (the owner's images have blue-grey tones, so a blue-grey
# background could be confused with them), and the checker pattern marks them as
# background. Display only, not a threshold.
BACKGROUND_SHADES = (112, 144)
FINAL_HEADING = "final colors (base uses these indices):"
EXTRACTED_HEADING = ("extracted colors ({n}): outline_color and merge in the config file use "
                     "these indices")
FLAGGED = "; flagged shade pairs: "   # where not_ready_reason lists the flagged pairs
MERGE_HINT = ("to merge two colors, add merge: [[from, into]] to the config file (extraction "
              "indices); shade pairs are only flagged, never merged for you")

# --- thin_lines widen (docs/plans/2026-11-19-widen-lines.md, Task 5) ----------------------
# The rules the line step takes, with their units: the two find_lines tests, the three
# that close a found line's loops (tdmg.color_lines.closing_params) and the ridge
# smoothing that draw_lines takes. The width rule (color.lines.width) only gives
# line_width_mm's default, so it is hashed as that setting, not in identity.rules, and the
# lines block does not list it (the width is settings.line_width_mm and the block's
# width_mm; Codex review 2026-11-19, finding 5, as for color.outline.keep_width).
LINES_HOST_RULE = "color.lines.host_share"
LINES_ELONGATION_RULE = "color.lines.min_elongation"
LINES_LOOP_RULE = "color.lines.loop_path_factor"
LINES_TOLERANCE_RULE = "color.lines.run_tolerance"
LINES_REACH_RULE = "color.lines.close_reach"
LINES_SMOOTH_RULE = "color.lines.ridge_smooth"
LINES_RULE_UNITS = {LINES_HOST_RULE: "ratio", LINES_ELONGATION_RULE: "ratio",
                    LINES_LOOP_RULE: "ratio", LINES_TOLERANCE_RULE: "px",
                    LINES_REACH_RULE: "px", LINES_SMOOTH_RULE: "px"}
LINES_RULES = tuple(LINES_RULE_UNITS)
LINES_DRAWN_AFTER = "cleanup and smoothing, on the fine map"
LINES_NOTE = ("drawn after cleanup and smoothing, so cleanup's flat.sliver.opening_width "
              "floor does not apply to them; printing them at this width is untested")
LINES_LEGEND = ("lines: {drawn} drawn at {width:g} mm after cleanup (thin_lines: widen)"
                "{skipped}; untested in print")
# Why a line that could be drawn is not: it would paint no pixel (Codex review 2026-11-19,
# finding 3).
LINES_PAINTS_NOTHING = ("it paints no pixel: no pixel of its host {host} is left within its "
                        "drawn width after cleanup (covered, for example by the kept "
                        "outline band)")

# --- thin_lines gap (docs/plans/2026-11-23-gap-lines.md, Task 2) ---------------------------
# The same lines and rules as widen; the lines block adds mode "gap" (absent means widen,
# so a widen block is the one from before gap existed) and records cut, not drawn.
GAP_MODE = "gap"
GAPS_CUT_AFTER = "cleanup and smoothing, on the fine map"
GAPS_NOTE = ("cut after cleanup and smoothing as empty grooves (no plastic in the colored "
             "skin, the base below), so cleanup's flat.sliver.opening_width floor does not "
             "apply to them; one print at 0.41 mm, face up, is the only evidence for this "
             "width (color.lines.gap_width)")
# The preview's color for groove pixels. Display only: not a filament and not a threshold.
# Magenta, which no filament or kept outline band is likely to look like (a dark grey, as
# the printed groove looked, could not be told from a near-black band; quality review of
# gap Tasks 1-2, M2).
GAP_DISPLAY_RGB = (255, 0, 255)
GAPS_LEGEND = "gap (no plastic), {cut} line{s}, {width:g} mm (thin_lines: gap){skipped}"
# Why a line whose host is final is not cut: its discs cover no pixel of the model on the
# cleaned labels at the fine map's resolution (as LINES_PAINTS_NOTHING for widen).
GAPS_CUTS_NOTHING = ("it cuts no pixel: no pixel of the model is left within its groove "
                     "width after cleanup that an earlier line has not cut")
# The note a gap plan adds when find_lines found no line (spec review of gap Tasks 1-2):
# find_lines runs at gap_width_mm, as widen's at line_width_mm, so the width also sets
# which lines are found, and a groove width far from the drawn lines' finds none.
GAPS_NONE_FOUND = ("thin_lines gap: no thin line was found, so no groove is cut; "
                   "gap_width_mm also sets which lines are found (lines about that wide), "
                   "so a width far from the drawn lines' finds none")

# --- outlines trace (docs/plans/2026-12-01-traced-outline-and-hole.md, Task 5) -------------
# The rules the trace reads (identity.rules under trace only), with their units: the blur,
# the percentile of the traced line's widths taken as its width w (plan Task 8, the owner's
# choice of 2026-12-02), the R1 outline smoothing that sets the model's outline S, to
# which the line is clipped, and the line's least width at S's edge (design addendum
# 2026-12-02, the outer edge). The width is the setting outline_width_mm (hashed as a
# setting, as under keep), and the opening is the cleanup's rule, already in
# identity.rules.
TRACE_RULE_UNITS = {BLUR_RULE: "px", WIDTH_PERCENTILE_RULE: "percentile", SMOOTH_RULE: "px",
                    EDGE_RULE: "mm"}
TRACE_RULES = tuple(TRACE_RULE_UNITS)
TRACE_SILHOUETTE = ("the model's outline S: tdmg.flat.silhouette at flat.smooth.sigma_px, "
                    "cleaned (flat.sliver.opening_width, flat.island.min_square_side), "
                    "sampled at the fine pixel centres")
TRACE_DRAWN_AFTER = "cleanup and smoothing, on the fine map"
TRACE_NOTE = ("traced after smoothing, on the fine map: the line is the image's own (blurred "
              "by color.outline.trace_blur_px, upsampled bicubically, nearest final color in "
              "CIELAB), thickened by grow_mm on each side and clipped to the model, "
              "widened inward to at least edge_width_mm (color.outline.trace_edge_width) "
              "where it touches the model's outer edge, then "
              "every color is opened at flat.sliver.opening_width; a color narrower than "
              "that between lines becomes line. grow_mm comes from traced_width_px, the "
              "width of the traced line itself at the percentile width_percentile "
              "(color.outline.trace_width_percentile, set on one image to give the approved "
              "prototype's growth), not from the outline family's stroke_width_px, which "
              "counts the blurred fringe tones as family and is its 90th percentile. Lines "
              "drawn thinner than traced_width_px end below width_mm, and one thinner than "
              "the opening less 2 x grow_mm is removed by the opening. Printing a line this "
              "thin is untested.")
TRACE_LEGEND = ("traced line {hex}: width {w:.2f} px ({wmm:.3f} mm) at percentile {p:g}, "
                "thickened {e:.3f} mm a "
                "side to at least {W:g} mm where drawn that wide and {edge:g} mm along "
                "the model's edge, colors opened at "
                "{opening:g} mm on the fine map (outlines: trace); untested in print")
# Refused: no fine pixel inside the model takes the line color, so there is nothing to
# trace (as color_outline.TRACE_NO_STROKE for the family).
TRACE_NO_LINE = ("outlines: trace: no fine pixel inside the model takes the line color, so "
                 "there is no line to trace")
# The line color's final palette row in regions.png. Display only.
TRACE_ROW_NOTE = "traced line"
TRACE_ROW_APPENDED = "traced line (not in labels.png)"


def legend_rows(edges: str) -> list[str]:
    """The legend lines above the swatches in regions.png, ending with the final palette's
    heading."""
    return [LEGEND.format(edges=edges), OUTER_OUTLINE, BASE_HINT, FINAL_HEADING]


def background(h: int, w: int) -> np.ndarray:
    """H x W x 3 uint8: the preview's background, a checker of BACKGROUND_SHADES in cells
    of tdmg select's CHECKER_CELL_PX; the top-left cell uses BACKGROUND_SHADES[1]."""
    rows = (np.arange(h) // CHECKER_CELL_PX % 2).astype(bool)
    cols = (np.arange(w) // CHECKER_CELL_PX % 2).astype(bool)
    cell = rows[:, None] ^ cols[None, :]
    grey = np.where(cell, np.uint8(BACKGROUND_SHADES[0]), np.uint8(BACKGROUND_SHADES[1]))
    return grey[..., None].repeat(3, axis=2)


def outline_preview_mask(mask: np.ndarray, sigma_px: float) -> np.ndarray:
    """(H P, W P) bool, P = PREVIEW_SCALE: the preview pixels whose centre lies inside
    the R1-smoothed outer outline, smooth_outline(mask, sigma_px) (tdmg.smoothing; tdmg
    flat builds its outline with it at flat.smooth.sigma_px), in its pixel-cell
    coordinates. Preview pixel (row a, column b) has its centre at ((b + 0.5) / P,
    (a + 0.5) / P) in image pixels; shapely's contains_xy (exact; a centre on the outline
    counts as outside) decides. A straight axis-aligned edge stays on its cell edge under
    the blur, and no centre lies on a cell edge, so along such an edge this is exactly the
    enlarged mask.

    It matches tdmg flat only at flat's default smooth_px (the same rule) and only before
    flat's clean (tests/test_colors.py ties it to flat.rasterise of the uncleaned to_model
    output). Not shown: that clean (tdmg.flat.clean), which removes features narrower
    than the opening width, also rounds every convex corner to radius opening/2 and drops
    islands below the island area. Measured on the owner's images at 60 mm (Windows PC,
    2026-11-11, an inline check, not committed), it changes 20 image pixels on Roadie (16
    removed, 4 added) and 10 on Oddie, out of about 75,000 and 298,000."""
    h, w = mask.shape
    p = PREVIEW_SCALE
    region = smooth_outline(mask, sigma_px)
    out = np.zeros((h * p, w * p), bool)
    minx, miny, maxx, maxy = region.bounds
    c0, c1 = max(math.floor(minx * p) - 1, 0), min(math.ceil(maxx * p) + 1, w * p)
    r0, r1 = max(math.floor(miny * p) - 1, 0), min(math.ceil(maxy * p) + 1, h * p)
    if c0 >= c1 or r0 >= r1:
        return out
    shapely.prepare(region)
    xs = (np.arange(c0, c1) + 0.5) / p
    ys = (np.arange(r0, r1) + 0.5) / p
    out[r0:r1, c0:c1] = shapely.contains_xy(region, xs[None, :], ys[:, None])
    return out


def not_ready_line(reason: str) -> str:
    """The last line of regions.png's strip when the plan is not ready."""
    return f"NOT READY: {reason}"


class ColorsError(ValueError):
    """The selection cannot be made into a color plan as asked. Nothing is written."""


def mask_mm_per_px(mask: np.ndarray, width_mm: float) -> float:
    """width_mm over the mask's exact bounding-box width in pixels.

    The width is (last column with a True pixel) - (first one) + 1: the extent of the
    exact pixel-cell outline (tdmg.flat.mask_outline), so this equals the scale_mm_per_px
    that tdmg.flat.to_model gives for the exact outline (tests/test_colors.py checks it).
    tdmg flat with smoothing on takes the smoothed outline's extent instead, which can
    differ by a fraction of a pixel.
    """
    cols = np.flatnonzero(np.asarray(mask).any(axis=0))
    if len(cols) == 0:
        raise ColorsError("the selection's mask is empty")
    return width_mm / float(cols[-1] - cols[0] + 1)


def colors_identity(*, methods: dict, selection_id: str, cutout_pixels_sha256: str,
                    mask_pixels_sha256: str, settings: dict, width_mm: float, printer: str,
                    nozzle_diameter_mm: float, rules: dict, supersample: int) -> dict:
    """The identity of a color plan: the dict that colors_id hashes, stored in colors.json.

    methods: the algorithm versions (colors, quantize, outline, cleanup, labels, and lines
    under widen or gap). settings: the resolved values of every key (colors, extract,
    edges, base, outlines, outline_color, merge, outline_width_mm, thin_lines and
    line_width_mm under thin_lines widen only, thin_lines and gap_width_mm under gap only:
    tdmg.color_config.recorded_settings leaves the line keys out under remove, so a remove
    plan keeps the colors_id from before they existed, and gap_width_mm out under widen,
    so a widen plan keeps the colors_id from before gap existed), not their sources: the
    same values from a flag, a file or a default give the same plan. outline_width_mm is
    in it under drop too, where it is unused: a documented choice, so the identity is
    every resolved setting (but the line keys the mode does not use). The rules that only
    give a setting's default (color.extract.default_count, color.outline.keep_width,
    color.lines.width, color.lines.gap_width) are therefore never in rules; their values
    are hashed as settings.extract, settings.outline_width_mm, (under widen)
    settings.line_width_mm and (under gap) settings.gap_width_mm.
    printer: the profile id (as flat_identity's params hold it). rules: {rule id: registry
    value} for every rule used: the two cleanup rules (the island rule's own
    min_square_side, not the derived area), the edges preset's rule, if any, the outline
    rules that decided the plan (the thin share under auto, the
    wide-area ratio with a family), the two shade rules, and under thin_lines widen or gap
    only the six line rules (LINES_RULES: color.lines.host_share and min_elongation, added
    with the line step, docs/plans/2026-11-19-widen-lines.md Task 5, and the four ridge
    rules, loop_path_factor, run_tolerance, close_reach and ridge_smooth, added after the
    Codex review of the fixes), and under outlines trace only the two trace rules
    (TRACE_RULES: color.outline.trace_blur_px, color.outline.trace_width_percentile,
    flat.smooth.sigma_px, which sets the model's outline S the line is clipped to, and
    color.outline.trace_edge_width, the line's least width at S's edge), with
    methods.trace (TRACE_METHOD) in
    methods; the trace's width is outline_width_mm, hashed as a setting as before. Outside
    trace, the preview's
    outer outline (flat.smooth.sigma_px) is display only and not part of it. The edges
    sigma is hashed only there; `exact` has no rule and sigma 0 by definition.
    supersample: the fine map's factor. The environment is never part of it.
    """
    return {"methods": dict(methods), "selection_id": selection_id,
            "cutout_pixels_sha256": cutout_pixels_sha256,
            "mask_pixels_sha256": mask_pixels_sha256, "settings": dict(settings),
            "width_mm": width_mm, "printer": printer,
            "nozzle_diameter_mm": nozzle_diameter_mm, "rules": dict(rules),
            "supersample": supersample}


def colors_id(identity: dict) -> str:
    """SHA-256 of the canonical JSON of identity (colors_identity's dict). Raises
    ColorsError if it cannot be encoded (NaN or infinity, or text UTF-8 cannot encode)."""
    try:
        return hashlib.sha256(canonical_json(identity)).hexdigest()
    except ValueError as e:              # includes UnicodeEncodeError
        raise ColorsError(f"the colors identity cannot be hashed: {e}") from None


def check_width_mm(width_mm) -> float:
    if isinstance(width_mm, bool) or not isinstance(width_mm, numbers.Real):
        raise ColorsError(f"width_mm must be a number, got {width_mm!r}")
    value = float(width_mm)
    if not math.isfinite(value) or value <= 0:
        raise ColorsError(f"width_mm must be a finite number above 0, got {value}")
    return value


def json_plain(obj):
    """A JSON round trip: tuples become lists and dataclasses must already be dicts."""
    return json.loads(canonical_json(obj))


# --- regions.png --------------------------------------------------------------------------

def _row_box(row: int, height_px: int) -> tuple[int, int, int, int]:
    s = PREVIEW_SCALE
    top = s * height_px + s * (ROW_PX * row + (ROW_PX - SWATCH_PX) // 2)
    left = s * MARGIN_PX
    return top, left, top + s * SWATCH_PX, left + s * SWATCH_PX


def swatch_box(index: int, height_px: int) -> tuple[int, int, int, int]:
    """(top, left, bottom, right) of final palette entry index's swatch in regions.png, for
    an image height_px tall. The strip starts with the legend rows (legend_rows); entry i
    is the row after them plus i."""
    return _row_box(index + len(legend_rows("")), height_px)


def extracted_swatch_box(index: int, height_px: int, n_final: int
                         ) -> tuple[int, int, int, int]:
    """The same for extracted color index: after the legend, the n_final final colors and
    the extraction heading (EXTRACTED_HEADING)."""
    return _row_box(len(legend_rows("")) + n_final + 1 + index, height_px)


def enlarge(a: np.ndarray, s: int) -> np.ndarray:
    """a with each pixel repeated s times along both axes (nearest-neighbour upscaling)."""
    return np.repeat(np.repeat(a, s, axis=0), s, axis=1)


def _fine_to_preview(fine: np.ndarray, h: int, w: int, s: int) -> np.ndarray:
    """The fine map sampled at the preview's pixel centres, by nearest fine pixel.

    Preview pixel (row a, column b) has its centre at ((b + 0.5) / P, (a + 0.5) / P) in
    image pixels (P = PREVIEW_SCALE); the fine pixel that contains it is
    floor((a + 0.5) s / P). A centre on a fine-pixel boundary (s = 4, P = 2: every one)
    takes the fine pixel below and to the right of it.
    """
    p = PREVIEW_SCALE
    rows = np.floor((np.arange(h * p) + 0.5) * s / p).astype(np.int64)
    cols = np.floor((np.arange(w * p) + 0.5) * s / p).astype(np.int64)
    return fine[np.ix_(rows, cols)]


def _inner_edge(region: np.ndarray) -> np.ndarray:
    """Pixels of region with a 4-neighbour outside it (or on the image border)."""
    padded = np.pad(region, 1, constant_values=False)
    core = (padded[:-2, 1:-1] & padded[2:, 1:-1] & padded[1:-1, :-2] & padded[1:-1, 2:])
    return region & ~core


def swatch_strip(rows: list[tuple[tuple[int, int, int] | None, str]], width: int) -> np.ndarray:
    """The swatch strip at 1x: one ROW_PX row per entry, a swatch (or none) and its text.

    Text uses Pillow's built-in bitmap font (ImageFont.load_default_imagefont, Pillow
    10.1 or later), which has no anti-aliasing and no FreeType dependency, so the pixels
    are expected to be the same on every platform with the same Pillow version; that is
    not yet compared across machines. The record's regions_pixels_sha256 (decoded pixels)
    and outputs["regions.png"] (file bytes) let a pixel difference be told apart from an
    encoding difference. The rows after the last swatch row (the merge hint, the flagged
    pairs, the not-ready reason) are wrapped (wrap_text) so that none is wider than the
    strip. The rows up to the last swatch are not: wrapping them would move the swatches
    that swatch_box and extracted_swatch_box locate, so their text is cut off where it is
    wider than the strip (on the owner's images it fits).
    """
    font = ImageFont.load_default_imagefont()
    last = max((i for i, (rgb, _) in enumerate(rows) if rgb is not None), default=-1)
    lines: list[tuple[tuple[int, int, int] | None, str]] = []
    for n, (rgb, text) in enumerate(rows):
        if rgb is None and n > last:
            lines.extend((None, t) for t in wrap_text(text, width - 2 * MARGIN_PX, font))
        else:
            lines.append((rgb, text))
    rows = lines
    im = Image.new("RGB", (width, ROW_PX * len(rows)), STRIP_BACKGROUND)
    draw = ImageDraw.Draw(im)
    for i, (rgb, text) in enumerate(rows):
        top = ROW_PX * i
        x = MARGIN_PX
        if rgb is not None:
            y = top + (ROW_PX - SWATCH_PX) // 2
            draw.rectangle((MARGIN_PX, y, MARGIN_PX + SWATCH_PX - 1, y + SWATCH_PX - 1),
                           fill=tuple(int(v) for v in rgb))
            x = TEXT_X_PX
        draw.text((x, top + 1), text, fill=STRIP_TEXT, font=font)
    return np.asarray(im)


def wrap_text(text: str, width_px: int, font=None) -> list[str]:
    """text as lines no wider than width_px in the strip's font (Pillow's built-in bitmap
    font unless given), split at spaces; a word wider than the line is split by
    characters. Continuation lines are indented by two spaces."""
    font = font or ImageFont.load_default_imagefont()
    out, line = [], ""
    for word in text.split(" "):
        cand = word if not line else f"{line} {word}"
        if font.getlength(cand) <= width_px:
            line = cand
            continue
        if line:
            out.append(line)
        line = "  " + word if out or line else word
        while font.getlength(line) > width_px and len(line) > 3:
            cut = len(line)
            while cut > 3 and font.getlength(line[:cut]) > width_px:
                cut -= 1
            out.append(line[:cut])
            line = "  " + line[cut:]
    out.append(line)
    return out


def _regions_image(cutout_rgb: np.ndarray, mask: np.ndarray, palette: list[dict],
                   fine: np.ndarray, supersample: int, changed: np.ndarray,
                   edges: str, vanished: set[int], extracted: list[dict],
                   outline: dict, shade: list[dict],
                   not_ready_reason: str | None, outer: np.ndarray,
                   lines_row: str | None = None, gap_row: str | None = None,
                   trace_row: str | None = None, line_index: int | None = None
                   ) -> np.ndarray:
    """The review preview: two panels side by side, then the swatch strip.

    fine is smooth_labels' fine map at supersample s (its shape is (H s, W s)); vanished
    holds the palette indices that smoothing removed. outer: outline_preview_mask, the
    preview pixels inside the R1-smoothed outer outline.

    Left: the cutout, PREVIEW_SCALE x nearest, on the preview background (background(),
    a mid-grey checker) outside the mask. Right: the final palette colors from the
    smoothed fine map (_fine_to_preview) inside the smoothed outer outline (outer), on the
    same background outside it: so subject pixels outside the smoothed outline show as
    background, and background pixels inside it show the fine map's color there (the
    nearest labelled pixel's color, as smooth_labels fills OUTSIDE).
    Pixels whose color cleanup changed (changed_mask) are outlined on the right: the inner
    edge of the changed region, enlarged, drawn in black and white dashes of
    CHANGED_DASH_PX along the diagonals, so it shows on any color. Below: the legend rows
    (legend_rows; they say that the outer outline is smoothed as the model will be built,
    what the background is and how to choose the base, and end with the final palette's
    heading), then one row per final
    palette entry with its swatch, index, hex code, area share, and whether it is the base
    or vanished in smoothing. Then, separated by a heading row (EXTRACTED_HEADING), one row
    per extracted color (the extraction record's palette): its swatch, extraction index,
    hex code, share of the extraction, its fate and flags (extracted_text, from the
    record's outline block and shade pairs), then the merge hint (MERGE_HINT) and the
    shade-pair rows. lines_row (thin_lines widen only: lines_legend) is the next row; the
    caller has already drawn the lines on fine. gap_row (thin_lines gap only:
    lines_legend): the caller has cut the grooves on fine with the label len(palette),
    which the right panel shows in GAP_DISPLAY_RGB, and the row, with a swatch of that
    color, comes right after the extracted colors' rows (before the merge hint, which so
    still wraps; the extracted swatches keep their place). trace_row and line_index
    (outlines trace only): the caller has traced the line on fine (traced_fine); the
    palette row line_index notes TRACE_ROW_NOTE (TRACE_ROW_APPENDED when its count is 0:
    appended, with no pixel in labels.png), and trace_row (trace_legend) comes where
    lines_row does. When the plan is not ready, a last row gives the reason
    (not_ready_line).
    """
    h, w = mask.shape
    p = PREVIEW_SCALE
    big_mask = enlarge(mask, p)
    board = background(h * p, w * p)
    left = np.where(big_mask[..., None], enlarge(cutout_rgb, p), board)
    pal = np.array([e["rgb"] for e in palette]
                   + ([list(GAP_DISPLAY_RGB)] if gap_row is not None else []), np.uint8)
    right = np.where(outer[..., None], pal[_fine_to_preview(fine, h, w, supersample)],
                     board)
    edge = _inner_edge(enlarge(changed, p))
    yy, xx = np.nonzero(edge)
    dash = ((yy + xx) // CHANGED_DASH_PX) % 2
    right[yy, xx] = np.array(CHANGED_DASH, np.uint8)[dash]
    panels = np.concatenate([left, right], axis=1).astype(np.uint8)
    rows = [(None, line) for line in legend_rows(edges)]
    for e in palette:
        notes = (["base"] if e["base"] else []) + (
            ["vanished in smoothing"] if e["index"] in vanished else [])
        if line_index is not None and e["index"] == line_index:
            notes.append(TRACE_ROW_APPENDED if e["count"] == 0 else TRACE_ROW_NOTE)
        rows.append((e["rgb"], f"{e['index']}  {e['hex']}  {e['share']:6.1%}  "
                               + "  ".join(notes)))
    rows.append((None, EXTRACTED_HEADING.format(n=len(extracted))))
    for e in extracted:
        rows.append((e["rgb"], f"{e['index']}  {e['hex']}  {e['share']:6.1%}  "
                               + extracted_text(e, outline, shade, extracted)))
    if gap_row is not None:
        rows.append((GAP_DISPLAY_RGB, gap_row))
    rows.append((None, MERGE_HINT))
    for line in shade_pair_lines(shade):
        rows.append((None, line))
    if lines_row is not None:
        rows.append((None, lines_row))
    if trace_row is not None:
        rows.append((None, trace_row))
    if not_ready_reason is not None:
        # The flagged pairs have their own rows above; the reason's list of them is not
        # repeated here (the record and the CLI keep the whole reason).
        rows.append((None, not_ready_line(not_ready_reason.split(FLAGGED)[0])))
    strip = enlarge(swatch_strip(rows, 2 * w), p)
    return np.concatenate([panels, strip], axis=0)


def extracted_fate(e: dict) -> str:
    """What became of an extracted color (its record entry's fate), for the preview and
    the CLI."""
    return {"final": f"final {e['final_index']}", "merged": f"merged into {e['merged_into']}",
            "outline": "outline color", "band": "covered by the kept outline",
            "cleanup": "dropped by cleanup"}[e["fate"]]


def shade_pair_lines(shade: list[dict]) -> list[str]:
    """One preview row per flagged shade pair, with the merge to consider."""
    return [f"shade pair (flagged, never merged for you): {p['i']} {p['hex_i']} and "
            f"{p['j']} {p['hex_j']}; consider merge: [{p['merge']}]" for p in shade]


def extracted_text(e: dict, outline: dict, shade: list[dict], extracted: list[dict]) -> str:
    """An extracted color's fate and flags, for the preview and the CLI: outline-family
    members say so, with their thinness (the core: "outline core, kept as final i" when it
    is in the final palette; under outlines trace "outline core, the traced line, final
    i"), a merge into a color that cleanup then removed says so, and a color in a flagged
    shade pair names its partners. extracted: the record's extraction palette (for the
    merges' targets)."""
    i = e["index"]
    if i in outline["family"]:
        thin = f"thin {outline['thinness'][i]:.1%}"
        if i != outline["core"]:
            text = f"outline ({thin})"
        elif outline["outlines"] == "trace" and e["fate"] == "final":
            text = f"outline core ({thin}), the traced line, final {e['final_index']}"
        elif e["fate"] == "final":
            text = f"outline core ({thin}), kept as final {e['final_index']}"
        elif e["fate"] == "outline":
            text = f"outline core ({thin}), no wide area left"
        else:
            text = f"outline core ({thin}), {extracted_fate(e)}"
    else:
        text = extracted_fate(e)
        if e["fate"] == "merged" and extracted[e["merged_into"]]["fate"] == "cleanup":
            text += " (then removed by cleanup)"
    partners = sorted(p["j"] if p["i"] == i else p["i"] for p in shade if i in (p["i"], p["j"]))
    if partners:
        text += "; shade pair with " + ", ".join(str(k) for k in partners)
    return text


def shade_pair_records(pairs) -> list[dict]:
    """The record's shade_pairs entries (tdmg.color_outline.ShadePair, by extraction index)."""
    return [{"i": p.i, "hex_i": p.hex_i, "j": p.j, "hex_j": p.hex_j, "dh_deg": p.dh_deg,
             "chroma_i": p.chroma_i, "chroma_j": p.chroma_j, "dl": p.dl,
             "merge": list(p.merge)} for p in pairs]


# --- make_colors ------------------------------------------------------------------------

def make_colors(selection_dir, out_dir, *, width_mm, flags: dict, config_path,
                rules: dict, printer: PrinterProfile, supersample: int = SUPERSAMPLE) -> dict:
    """Write labels.png, regions.png and colors.json from a tdmg select folder; return the
    record. See the module docstring for the steps.

    flags: any of tdmg.color_config.KEYS (the CLI gives colors, extract, edges, base and
    outlines), None for "not given". config_path: a YAML file or None. rules: the registry
    (tdmg.rules.load_rules()); printer: the printer profile (its palette cap and nozzle).
    supersample: the factor of smooth_labels' fine map, an int >= 1
    (tdmg.smoothing.SUPERSAMPLE by default; it is part of the identity). width_mm must be a
    finite number above 0.

    A plan with more final colors than `colors` is still written, with ready false and
    not_ready_reason; the caller decides what to do (the CLI exits 1).

    Raises ColorsError for any refused input, setting, selection or output folder, with
    nothing written. An OSError while writing can leave a folder without colors.json,
    which is incomplete and must not be used. The output file hashes are integrity hashes,
    valid within this environment only (PNG bytes depend on the Pillow and zlib versions).
    """
    try:
        return _make_colors(Path(selection_dir), out_dir, check_width_mm(width_mm), flags,
                            config_path, rules, printer, supersample)
    except (SelectionError, ColorConfigError, ColorError, SmoothingError, RecordError) as e:
        raise ColorsError(str(e)) from None


def _make_colors(selection_dir, out_dir, width_mm, flags, config_path, rules, printer,
                 supersample) -> dict:
    resolved = resolve_color_config(flags, config_path, rules, printer)
    edge_sigma_px(resolved.settings["edges"], rules)    # refuse a bad preset before reading
    sel = read_selection(selection_dir, cutout=True)
    create_folder = check_output_dir(out_dir)
    # The record's settings and sources, and so the identity's settings, hold only the line
    # keys of the plan's mode: none under remove (a plan byte-identical to one made before
    # the keys existed), thin_lines and line_width_mm under widen (as before gap existed),
    # thin_lines and gap_width_mm under gap (recorded_settings).
    settings_block = resolved.as_record()
    settings_block["settings"], settings_block["sources"] = recorded_settings(
        settings_block["settings"], settings_block["sources"])
    record, files, _, _ = build_colors(sel, width_mm, resolved.settings, settings_block,
                                       rules, printer, supersample, render=True)
    try:
        data = record_text(record)
    except ValueError as e:
        raise ColorsError(f"the record cannot be stored as strict JSON: {e}") from None
    write_outputs(out_dir, files, RECORD_NAME, data, create_folder=create_folder)
    return json.loads(data)


def colors_environment() -> dict:
    """The library versions a colors record gives (provenance, never part of an id)."""
    return {**environment(), "scipy": scipy.__version__}


# The library names in a record's environment (verify_colors checks them in form only).
ENVIRONMENT_KEYS = frozenset(colors_environment())


# The record fields that build_colors(render=False) sets to None, because they depend on
# the fine map (an OpenCV blur, not shown to be bit-identical across machines), on the PNG
# encoder or on the software versions. verify_colors compares every other field of a
# rebuilt record with the stored one. Dotted names are nested fields.
UNRENDERED_FIELDS = ("tdmg_version", "environment", "outputs", "regions_pixels_sha256",
                     "smoothing.vanished")


def build_colors(sel, width_mm: float, settings, record_settings: dict, rules: dict,
                 printer: PrinterProfile, supersample: int, *, render: bool
                 ) -> tuple[dict, dict, np.ndarray, TraceMaps | None]:
    """A plan's record, output files and labels.png pixels (uint8, LABELS_OUTSIDE outside
    the mask), in memory; nothing is read or written. Fourth, under outlines trace only,
    the full-size maps the trace read (tdmg.color_trace.trace_maps, read-only, made with
    model_region's outline and the record's palette and blur), None otherwise:
    verify_colors' rebuild hands them to tdmg flat --colors, which traces with them.

    sel: a read_selection result with the cutout. settings: the resolved settings;
    record_settings: their record form (settings, sources, config_sha256), stored as given.
    render: True makes the fine map, labels.png and regions.png (make_colors). False
    (verify_colors' rebuild) skips them: files is empty and the UNRENDERED_FIELDS are
    None. Raises what plan_colors and the checks below raise.
    """
    sigma, edge_rule = edge_sigma_px(settings["edges"], rules)
    supersample = check_supersample(supersample)
    mm_per_px = mask_mm_per_px(sel.mask, width_mm)
    limits = printable_limits_px(mm_per_px, rules, printer)
    plan = plan_colors(sel.cutout_rgb, sel.mask, settings, limits, rules)
    extracted, outline, merges = plan.extracted, plan.outline, plan.merges
    lines_record = (lines_block(plan, settings, rules, mm_per_px, limits, supersample)
                    if finds_lines(settings) else None)
    gap = cuts_gaps(settings)
    cleaned, log = plan.cleaned, plan.log
    n_ext = len(extracted.hex)
    # Under trace, an appended line color is one more palette entry (with no pixel).
    k = len(cleaned.hex) + (1 if plan.line_appended else 0)
    if k >= LABELS_OUTSIDE:     # extract is capped below it (tdmg.color_config.MAX_EXTRACT)
        raise ColorsError(f"{k} colors do not fit an 8-bit labels.png with "
                          f"{LABELS_OUTSIDE} outside")
    check_base(settings["base"], k)
    if plan.line_appended and settings["base"] == plan.line_index:
        # The appended line has no pixel in labels.png, so it cannot be the base body.
        raise ColorsError(f"base {plan.line_index} is the traced line's color, which is "
                          "appended with no pixel in labels.png (outlines: trace); choose a "
                          "color that has an area, or auto")
    base_index = 0 if settings["base"] == "auto" else settings["base"]
    ready = k <= settings["colors"]
    reason = None if ready else not_ready_reason(
        k, settings["colors"], len(merges), palette_cap(printer),
        outline=bool(outline.family),
        suggestions=[(p.j, p.i, p.hex_j, p.hex_i) for p in plan.shade_pairs])
    smoothed = smooth_labels(cleaned.labels, sigma, supersample) if render else None
    into = dict(merges)
    core = outline.core
    outline_record = {
        "outlines": settings["outlines"],
        "outline_color": json_plain(settings["outline_color"]),
        "found_by": outline.found_by, "family": list(outline.family),
        "family_hex": [extracted.hex[i] for i in outline.family],
        "core": core, "core_hex": None if core is None else extracted.hex[core],
        "thinness": list(outline.thinness),
        "thresholds": dict(outline.thresholds),
        "stroke_width_px": outline.stroke_width_px,
        "wide_components": [{"area_px": c.area_px, "inscribed_px": c.inscribed_px,
                             "centroid": list(c.centroid), "kept": c.kept}
                            for c in outline.wide_components],
        "keep_width": (None if outline.keep_width_mm is None else
                       {"mm": outline.keep_width_mm, "px": outline.keep_width_px}),
        "specks_not_drawn": (None if outline.specks is None else
                             {"count": outline.specks[0], "px": outline.specks[1]}),
        "method": outline.method, "notes": list(outline.notes)}
    shade_record = shade_pair_records(plan.shade_pairs)
    extraction_palette = [
        {"index": i, "hex": extracted.hex[i], "rgb": extracted.rgb[i].tolist(),
         "lab": extracted.lab[i].tolist(), "share": extracted.shares[i],
         "count": extracted.counts[i], "fate": plan.fate[i],
         "final_index": plan.final_index[i], "merged_into": into.get(i)}
        for i in range(n_ext)]

    labels8 = np.where(cleaned.labels == OUTSIDE, LABELS_OUTSIDE,
                       cleaned.labels).astype(np.uint8)
    palette = [{"index": i, "hex": cleaned.hex[i], "rgb": cleaned.rgb[i].tolist(),
                "lab": cleaned.lab[i].tolist(), "share": cleaned.shares[i],
                "count": cleaned.counts[i], "base": i == base_index}
               for i in range(len(cleaned.hex))]
    if plan.line_appended:
        li, rgb = plan.line_index, np.asarray(outline.core_rgb, np.uint8)
        palette.append({"index": li, "hex": extracted.hex[core], "rgb": rgb.tolist(),
                        "lab": srgb_to_lab(rgb[None].astype(np.float64))[0].tolist(),
                        "share": 0.0, "count": 0, "base": li == base_index})
    trace_record = region = transform = maps = None
    palette_rgb = np.array([p["rgb"] for p in palette], np.uint8)
    if traces(settings):
        # The model's outline S and the full-size maps (S on the fine map and the
        # classification), once: the trace block's width and the preview both use them.
        try:
            region, transform = model_region(sel.mask, width_mm, rules, printer)
            maps = trace_maps(sel.cutout_rgb, sel.mask, supersample, palette_rgb,
                              _trace_rule(rules, BLUR_RULE), region, transform)
            trace_record = trace_block(plan, settings, rules, mm_per_px, limits, supersample,
                                       sel.cutout_rgb, sel.mask, palette_rgb, maps)
        except TraceError as e:
            raise ColorsError(f"outlines: trace: {e}") from None
    # The preview's outer outline is R1's smoothed one (Task 7e-b); display only, so its
    # sigma is recorded under "preview", not in the identity.
    outer_sigma = float(rules[SMOOTH_RULE].default)
    files, regions = {}, None
    if render:
        fine = smoothed.fine
        if gap:
            fine = cut_recorded_lines(fine, smoothed.supersample, lines_record, k)
        elif lines_record is not None:
            fine = draw_recorded_lines(fine, smoothed.supersample, lines_record)
        elif trace_record is not None:
            # The same call, on the same inputs, as tdmg flat --colors (tdmg.colored_flat).
            try:
                fine = traced_fine(fine, smoothed.supersample, trace_record,
                                   cutout_rgb=sel.cutout_rgb, mask=sel.mask,
                                   region_mm=region, transform=transform,
                                   palette_rgb=palette_rgb, maps=maps).fine
            except TraceError as e:
                raise ColorsError(f"outlines: trace: {e}") from None
        legend = None if lines_record is None else lines_legend(lines_record)
        regions = _regions_image(sel.cutout_rgb, sel.mask, palette, fine,
                                 smoothed.supersample, changed_mask(plan.banded, cleaned),
                                 settings["edges"], set(smoothed.vanished),
                                 extraction_palette, outline_record, shade_record, reason,
                                 outline_preview_mask(sel.mask, outer_sigma),
                                 lines_row=lines_notice(lines_record) if gap else legend,
                                 gap_row=legend if gap else None,
                                 **({} if trace_record is None else
                                    {"trace_row": trace_legend(trace_record, mm_per_px),
                                     "line_index": trace_record["line_index"]}))
        files = {"labels.png": png_bytes(labels8), "regions.png": png_bytes(regions)}

    methods = {"colors": COLORS_ALGORITHM_VERSION, "quantize": METHOD,
               "outline": outline.method, "shade": SHADE_METHOD, "cleanup": CLEANUP_METHOD,
               "labels": LABELS_METHOD}
    used_rules = {limits.opening_rule: float(rules[limits.opening_rule].default),
                  limits.island_rule: float(rules[limits.island_rule].default)}
    if edge_rule is not None:
        used_rules[edge_rule] = sigma
    # The outline and shade rules that decided this plan (outline.thresholds holds the
    # thin share and the wide-area ratio when they were used).
    used_rules.update(dict(outline.thresholds))
    used_rules.update(dict(plan.shade_rules))
    if lines_record is not None:
        methods["lines"] = lines_record["method"]     # LINES_METHOD, or GAPS_METHOD
        used_rules.update({rid: lines_record["rules"][rid] for rid in LINES_RULES})
    if trace_record is not None:
        methods["trace"] = trace_record["method"]      # TRACE_METHOD
        used_rules.update(trace_record["rules"])
    limits_record = json_plain(dataclasses.asdict(limits))
    identity = colors_identity(
        methods=methods, selection_id=sel.record["selection_id"],
        cutout_pixels_sha256=sel.cutout_pixels_sha256,
        mask_pixels_sha256=sel.record["mask_pixels_sha256"],
        settings=record_settings["settings"], width_mm=width_mm, printer=printer.id,
        nozzle_diameter_mm=limits.nozzle_diameter_mm, rules=used_rules,
        supersample=supersample)
    record = {
        "schema": (TRACE_RECORD_SCHEMA if trace_record is not None else
                   WIDEN_RECORD_SCHEMA if lines_record is not None else REMOVE_RECORD_SCHEMA),
        "tdmg_version": __version__ if render else None,
        "algorithm": COLORS_ALGORITHM_VERSION,
        "colors_id": colors_id(identity), "identity": identity,
        "input": {"selection_id": sel.record["selection_id"],
                  "selection_json_sha256": sel.record_sha256,
                  "cutout_pixels_sha256": sel.cutout_pixels_sha256,
                  "mask_pixels_sha256": sel.record["mask_pixels_sha256"],
                  "width_px": int(sel.mask.shape[1]), "height_px": int(sel.mask.shape[0])},
        "settings": record_settings,
        "width_mm": width_mm, "mm_per_px": mm_per_px, "printer": printer.id,
        "limits": limits_record,
        "palette": palette, "base_index": base_index,
        "ready": ready, "not_ready_reason": reason,
        # The extracted colors, by extraction index (the indices outline_color and merge
        # use). fate, followed through the steps' index arrays: final (final_index is its
        # index in the final palette; this includes the outline core when its wide areas
        # remain), merged (merged_into: the extraction index it went to), outline (an
        # outline-family member that the outline handling removed), band (the kept
        # outline band painted over all of it) or cleanup (cleanup removed it);
        # final_index is null unless the fate is final.
        "extraction": {"extract": settings["extract"], "n_extracted": n_ext,
                       "palette": extraction_palette},
        # The outline step: the family (extraction indices and hexes), its core (the
        # darkest member, which keeps the wide areas that pass the ratio rule and draws
        # the kept band), every extracted color's thinness, the thresholds used (rule id:
        # value), the family's stroke width, the core's wide areas (area, inscribed width,
        # centroid, kept), the kept band's width and the stroke specks it left out.
        "outline": outline_record,
        "merges": [{"from": a, "from_hex": extracted.hex[a], "into": b,
                    "into_hex": extracted.hex[b]} for a, b in merges],
        # Likely shade pairs among the colors left after the outline step and the merges
        # (the core excluded), by extraction index; flagged for the owner, never applied.
        # merge: the suggested [from, into].
        "shade_pairs": shade_record,
        # Under thin_lines widen or gap only (lines_block): the thin lines found inside one
        # other color, drawn (widen) or cut as grooves (gap) on the fine map after cleanup
        # and smoothing.
        **({} if lines_record is None else {"lines": lines_record}),
        # Under outlines trace only (trace_block): the values the line is traced with on
        # the fine map, by the preview and by tdmg flat --colors.
        **({} if trace_record is None else {"trace": trace_record}),
        # The extraction (quantize at extract colors). dropped: palette colors the final
        # nearest reassignment left empty.
        "quantize": {"iterations": extracted.iterations, "converged": extracted.converged,
                     "n_requested": extracted.n_requested,
                     "n_distinct_colors": extracted.n_distinct_colors,
                     "dropped": extracted.dropped, "palette_hex": list(extracted.hex)},
        # The log's limits are the top-level "limits"; they are not repeated here.
        "cleanup": {k: v for k, v in json_plain(dataclasses.asdict(log)).items()
                    if k != "limits"},
        "smoothing": {"sigma_px": sigma, "edge_rule": edge_rule,
                      "supersample": supersample,  # method: methods.labels
                      "vanished": None if not render else [
                          {"index": i, "hex": cleaned.hex[i]} for i in smoothed.vanished]},
        "methods": methods,
        "preview": {"scale": PREVIEW_SCALE,
                    "right_panel": "final colors from the fine map, nearest fine pixel to "
                                   "each preview pixel centre, inside the smoothed outer "
                                   "outline; background outside it",
                    "outer_outline": OUTER_OUTLINE,
                    "outer_outline_smoothing": {"rule": SMOOTH_RULE, "sigma_px": outer_sigma},
                    "background": {"checker_shades": list(BACKGROUND_SHADES),
                                   "cell_px": CHECKER_CELL_PX},
                    "changed_outline": "inner edge of the pixels cleanup changed, black and "
                                       "white dashes",
                    # Under thin_lines gap only: the grooves' display color.
                    **({"gap_rgb": list(GAP_DISPLAY_RGB)} if gap else {})},
        "outputs": ({name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
                    if render else None),
        # Decoded pixels, so a pixel difference can be told from a PNG encoding difference.
        "regions_pixels_sha256": pixels_sha256(regions) if render else None,
        "environment": colors_environment() if render else None,
        "review": REVIEW,
    }
    return record, files, labels8, maps


def line_rule(rules: dict, rule_id: str) -> float:
    """A line rule's default as a float, after checking that it is in the registry, in
    its unit (LINES_RULE_UNITS) and finite. Raises ColorsError otherwise."""
    if rule_id not in rules:
        raise ColorsError(f"rule {rule_id} is not in the rules registry")
    rule = rules[rule_id]
    unit = LINES_RULE_UNITS[rule_id]
    if rule.unit != unit:
        raise ColorsError(f"{rule_id} must be in {unit!r}, got {rule.unit!r}")
    value = float(rule.default)
    if not math.isfinite(value):
        raise ColorsError(f"{rule_id} must be finite, got {value}")
    return value


def lines_block(plan, settings, rules: dict, mm_per_px: float, limits,
                supersample: int) -> dict:
    """The record's lines block under thin_lines widen (docs/plans/2026-11-19-widen-
    lines.md, Task 5; design item 5) or gap (docs/plans/2026-11-23-gap-lines.md, Task 2).

    Under gap (gap_block, below) the lines are found as here, at width_px = gap_width_mm /
    mm_per_px. Under widen:

    width_px = line_width_mm / mm_per_px. find_lines runs on the extracted colors with the
    outline family, the limits (island area), width_px and the two rules. Each line's color
    and host (extraction indices) get their final indices (tdmg.color_plan.final_color:
    a merged color's is that of the color it went into). A line can be drawn when both
    are set and differ; otherwise drawn is false and reason says why. A line that can be
    drawn is drawn only if it paints at least one pixel (Codex review 2026-11-19, finding
    3): tdmg.color_lines.paint_lines draws those lines, in order, at width_px on the
    cleaned labels split into supersample x supersample fine pixels with no smoothing (so
    the record does not depend on the smoothing blur, which UNRENDERED_FIELDS leave out
    for not being shown bit-identical across machines); a line that changes no pixel there
    (every host pixel under it is gone, for example covered by the kept outline band) has
    drawn false and reason LINES_PAINTS_NOTHING. items keep find_lines' order (by color,
    then first ridge point), which is the drawing order. ridge: [[row, col], ...] half
    pixels (tdmg.color_lines.Line). rules: the LINES_RULES' values (all in
    identity.rules); the width is the setting line_width_mm (width_mm here), not the
    width rule's default. Drawing reads its smoothing from rules (draw_recorded_lines).
    """
    gap = cuts_gaps(settings)
    values = {rid: line_rule(rules, rid) for rid in LINES_RULES}
    try:
        closing = closing_params(values[LINES_LOOP_RULE], values[LINES_TOLERANCE_RULE],
                                 values[LINES_REACH_RULE])
    except ColorError as e:
        raise ColorsError(f"the line rules: {e}") from None
    width_mm = settings["gap_width_mm"] if gap else settings["line_width_mm"]
    width_px = width_mm / mm_per_px
    found = find_lines(plan.extracted, plan.outline.family, limits, width_px,
                       values[LINES_HOST_RULE], values[LINES_ELONGATION_RULE], closing)
    if gap:
        return gap_block(plan, found, values, width_mm, width_px, supersample)
    hexes = plan.extracted.hex
    items = []
    for ln in found:
        cf, hf = final_color(plan, ln.color), final_color(plan, ln.host)
        reason = None
        if cf is None:
            reason = _no_final_color("color", ln.color, plan)
        elif hf is None:
            reason = _no_final_color("host", ln.host, plan)
        elif cf == hf:
            reason = f"its color and its host end in the same final color {cf} (a merge)"
        items.append(_line_item(ln, hexes, cf, hf, "drawn", reason))
    eligible = [it for it in items if it["drawn"]]
    if eligible:
        s = check_supersample(supersample)
        unsmoothed = _unsmoothed_fine(plan, s)
        _, painted = paint_lines(unsmoothed, s, [(it["color_final"], it["host_final"],
                                                  it["ridge"]) for it in eligible], width_px,
                                 smooth_px=values[LINES_SMOOTH_RULE])
        for it, n in zip(eligible, painted, strict=True):
            if not n:
                it["drawn"] = False
                it["reason"] = LINES_PAINTS_NOTHING.format(host=it["host_hex"])
    return {"method": LINES_METHOD, "width_mm": width_mm, "width_px": width_px,
            "rules": values,
            "drawn_after": LINES_DRAWN_AFTER, "notes": [LINES_NOTE], "items": items}


def gap_block(plan, found, values: dict, width_mm: float, width_px: float,
              supersample: int) -> dict:
    """The lines block under thin_lines gap (docs/plans/2026-11-23-gap-lines.md, Task 2):
    the lines find_lines found (found), each recorded with the same fields as under widen
    but cut (and its reason) in place of drawn. A line is cut when its host has a final
    color (its own color is not needed: a color used only by the lines leaves the palette
    in cleanup) and it cuts at least one pixel: tdmg.color_lines.cut_lines cuts the lines
    that may be cut, in order, at width_px on the cleaned labels split into supersample x
    supersample fine pixels with no smoothing (as lines_block's paint test, so the record
    does not depend on the smoothing blur), with a label outside the palette; a line that
    changes no pixel there is not cut (GAPS_CUTS_NOTHING). values: the LINES_RULES'
    values. The block's keys: mode (GAP_MODE), method (GAPS_METHOD), width_mm (the setting
    gap_width_mm), width_px, rules, cut_after, notes and items."""
    hexes = plan.extracted.hex
    items = []
    for ln in found:
        cf, hf = final_color(plan, ln.color), final_color(plan, ln.host)
        reason = None if hf is not None else _no_final_color("host", ln.host, plan)
        items.append(_line_item(ln, hexes, cf, hf, "cut", reason))
    eligible = [it for it in items if it["cut"]]
    if eligible:
        s = check_supersample(supersample)
        unsmoothed = _unsmoothed_fine(plan, s)
        _, counts = cut_lines(unsmoothed, s, [it["ridge"] for it in eligible], width_px,
                              smooth_px=values[LINES_SMOOTH_RULE],
                              gap_label=len(plan.cleaned.hex))
        for it, n in zip(eligible, counts, strict=True):
            if not n:
                it["cut"] = False
                it["reason"] = GAPS_CUTS_NOTHING
    return {"mode": GAP_MODE, "method": GAPS_METHOD, "width_mm": width_mm,
            "width_px": width_px, "rules": values, "cut_after": GAPS_CUT_AFTER,
            "notes": gap_notes(items), "items": items}


def _line_item(ln, hexes, cf, hf, flag: str, reason: str | None) -> dict:
    """A lines block's item for found line ln: flag is "drawn" (widen) or "cut" (gap),
    true exactly when there is no reason. The key order is the widen record's."""
    return {"color": ln.color, "color_hex": hexes[ln.color], "host": ln.host,
            "host_hex": hexes[ln.host], "color_final": cf, "host_final": hf,
            "area_px": ln.area_px, "width_px": ln.width_px, "length_px": ln.length_px,
            flag: reason is None, "reason": reason, "ridge": [[r, c] for r, c in ln.ridge]}


def _unsmoothed_fine(plan, s: int) -> np.ndarray:
    """The plan's cleaned labels split into s x s fine pixels with no smoothing, as int16:
    the map the paint and cut tests run on. int16 holds every final index, OUTSIDE (-1)
    and the gap label (the palette's size): the palette is below LABELS_OUTSIDE (255),
    which build_colors checks before writing labels.png, and here below 2 ** 15 - 1."""
    k = len(plan.cleaned.hex)
    if k >= 2 ** 15 - 1:
        raise ColorsError(f"{k} colors do not fit the line test")
    cleaned = np.asarray(plan.cleaned.labels).astype(np.int16)
    return np.repeat(np.repeat(cleaned, s, axis=0), s, axis=1)


def gap_notes(items: list) -> list[str]:
    """A gap block's notes: GAPS_NOTE, and GAPS_NONE_FOUND when no line was found."""
    return [GAPS_NOTE] + ([] if items else [GAPS_NONE_FOUND])


def lines_notice(block: dict) -> str | None:
    """The plan's warning about its lines, for the preview's and the CLI's rows: under gap
    with no line found, GAPS_NONE_FOUND; otherwise None (widen has none)."""
    if block.get("mode") == GAP_MODE and not block["items"]:
        return GAPS_NONE_FOUND
    return None


def _no_final_color(what: str, i: int, plan) -> str:
    """Why a line's color or host (extraction index i) has no final color: its own fate,
    or, when it was merged, the color it was merged into and that color's fate."""
    hexes, into = plan.extracted.hex, dict(plan.merges)
    if i in into:
        j = into[i]
        why = f"merged into {j}, fate {plan.fate[j]}"
    else:
        why = f"fate {plan.fate[i]}"
    return f"its {what} {i} ({hexes[i]}) has no final color ({why})"


def drawn_lines(block: dict) -> list[tuple[int, int, list]]:
    """The (color_final, host_final, ridge) of a lines block's drawn items, in record
    order: what tdmg.color_lines.draw_lines takes."""
    return [(it["color_final"], it["host_final"], it["ridge"])
            for it in block["items"] if it["drawn"]]


def draw_recorded_lines(fine: np.ndarray, supersample: int, block: dict) -> np.ndarray:
    """fine with a lines block's drawn items drawn at its width_px (draw_lines), in
    record order: line_width_mm on the plan's scale (mm_per_px), as the preview draws
    them. tdmg flat --colors draws the same items at line_width_mm on the model's own
    scale instead (tdmg.colored_flat), since the model's scale is the smoothed outline's,
    which can differ from the plan's (Codex review 2026-11-19, finding 2)."""
    return draw_lines(fine, supersample, drawn_lines(block), block["width_px"],
                      smooth_px=block["rules"][LINES_SMOOTH_RULE])


def cut_recorded_lines(fine: np.ndarray, supersample: int, block: dict,
                       gap_label: int) -> np.ndarray:
    """fine with a gap lines block's cut items cut out as gap_label (cut_lines), in record
    order, at its width_px: gap_width_mm on the plan's scale (mm_per_px), as the preview
    cuts them. gap_label: a label outside fine's palette (the preview uses len(palette)).

    The preview's fine map is smooth_labels', which fills the pixels outside the mask with
    the nearest color, so a groove near the edge also cuts that filled border; only the
    preview's outer outline hides it there. The 3D build (docs/plans/2026-11-23-gap-
    lines.md, Task 3) must clip the grooves to the model."""
    ridges = [it["ridge"] for it in block["items"] if it["cut"]]
    return cut_lines(fine, supersample, ridges, block["width_px"],
                     smooth_px=block["rules"][LINES_SMOOTH_RULE], gap_label=gap_label)[0]


def lines_legend(block: dict) -> str:
    """The preview's (and the CLI's) row about the lines: under widen how many were drawn
    (LINES_LEGEND), under gap how many were cut (GAPS_LEGEND)."""
    if block.get("mode") == GAP_MODE:
        cut = sum(it["cut"] for it in block["items"])
        skipped = len(block["items"]) - cut
        return GAPS_LEGEND.format(cut=cut, s="" if cut == 1 else "s",
                                  width=block["width_mm"],
                                  skipped=f", {skipped} found but not cut" if skipped else "")
    drawn = sum(it["drawn"] for it in block["items"])
    skipped = len(block["items"]) - drawn
    return LINES_LEGEND.format(drawn=drawn, width=block["width_mm"],
                               skipped=f", {skipped} found but not drawn" if skipped else "")


def _trace_rule(rules: dict, rule_id: str) -> float:
    """A trace rule's default (TRACE_RULES) as a float, after checking that it is in the
    registry, in its unit (TRACE_RULE_UNITS), finite and at least 0, and a percentile at
    most 100. Raises ColorsError otherwise."""
    if rule_id not in rules:
        raise ColorsError(f"rule {rule_id} is not in the rules registry")
    rule = rules[rule_id]
    unit = TRACE_RULE_UNITS[rule_id]
    if rule.unit != unit:
        raise ColorsError(f"{rule_id} must be in {unit!r}, got {rule.unit!r}")
    value = float(rule.default)
    if not math.isfinite(value) or value < 0:
        raise ColorsError(f"{rule_id} must be finite and at least 0, got {value}")
    if unit == "percentile" and value > 100:
        raise ColorsError(f"{rule_id} must be at most 100, got {value}")
    return value


def trace_block(plan, settings, rules: dict, mm_per_px: float, limits, supersample: int,
                cutout_rgb, mask, palette_rgb, maps) -> dict:
    """The record's trace block under outlines trace (docs/plans/2026-12-01-traced-outline-
    and-hole.md, Task 5), keys in this order:

    method: TRACE_METHOD. line_index, appended: the plan's (tdmg.color_plan: the final
    palette entry with the core's color, or one appended past the last). line_hex, core:
    the outline core's hex and extraction index. traced_width_px: the traced line's own
    width w, tdmg.color_trace.traced_width_px (the percentile width_percentile of the
    ridge widths of the fine pixels that take the line color inside the model's outline S,
    before growth; cutout_rgb, mask, the final palette's rgb (palette_rgb) and maps,
    tdmg.color_trace.trace_maps on model_region's outline with the blur rule, are its
    inputs, the same the preview's trace reads), and
    traced_width_mm = w x mm_per_px. Not the outline family's stroke_width_px: that is the
    90th percentile and counts the blurred fringe tones as family (4.0 px against about
    2.5 px traced on tests/test_colors.py's soft_cartoon, which left the grown line below
    the opening; controller's decision 2026-12-01). width_percentile: the rule
    color.outline.trace_width_percentile (5: the median read the soft fringe on
    roadie-holiday-ornament and the growth was too small to keep the hat's thinner lines;
    plan Task 8, the owner's choice of 2026-12-02). The rebuild in verify_colors computes
    w again and compares it exactly. width_mm: the setting outline_width_mm, W.
    grow_mm = max(0, (W - w x mm_per_px) / 2), the growth on each side, and
    grow_px = grow_mm / mm_per_px. blur_px: color.outline.trace_blur_px.
    opening_px = flat.sliver.opening_width / mm_per_px. edge_width_mm: the rule
    color.outline.trace_edge_width, the line's least width where it touches the model's
    outer edge (tdmg.color_trace.edge_band), and edge_width_px = edge_width_mm /
    mm_per_px. Every width is at the plan's scale
    (mm_per_px), as under keep (plan, question 5), so the preview and the build trace the
    same line. rules: the four TRACE_RULES' values. silhouette, traced_after, notes: what the
    line is clipped to, when it is traced, and TRACE_NOTE."""
    o = plan.outline
    values = {rid: _trace_rule(rules, rid) for rid in TRACE_RULES}
    w = traced_width_px(cutout_rgb, mask, supersample, np.asarray(palette_rgb, np.uint8),
                        plan.line_index, values[BLUR_RULE], maps.inside,
                        percentile=values[WIDTH_PERCENTILE_RULE], classified=maps.classified)
    if w is None:
        raise ColorsError(TRACE_NO_LINE)
    width = settings["outline_width_mm"]
    grow_mm = max(0.0, (width - w * mm_per_px) / 2)
    return {"method": TRACE_METHOD, "line_index": plan.line_index,
            "line_hex": plan.extracted.hex[o.core], "core": o.core,
            "appended": plan.line_appended, "traced_width_px": w,
            "width_percentile": values[WIDTH_PERCENTILE_RULE],
            "traced_width_mm": w * mm_per_px, "width_mm": width, "grow_mm": grow_mm,
            "grow_px": grow_mm / mm_per_px, "blur_px": values[BLUR_RULE],
            "opening_px": limits.opening_width_mm / mm_per_px,
            "edge_width_mm": values[EDGE_RULE],
            "edge_width_px": values[EDGE_RULE] / mm_per_px, "rules": values,
            "silhouette": TRACE_SILHOUETTE, "traced_after": TRACE_DRAWN_AFTER,
            "notes": [TRACE_NOTE]}


def trace_legend(block: dict, mm_per_px: float) -> str:
    """The preview's (and the CLI's) row about the traced line (TRACE_LEGEND). The opening
    is shown in mm: opening_px x mm_per_px, the plan's scale (the record's mm_per_px)."""
    return TRACE_LEGEND.format(hex=block["line_hex"], w=block["traced_width_px"],
                               wmm=block["traced_width_mm"], p=block["width_percentile"],
                               e=block["grow_mm"], W=block["width_mm"],
                               edge=block["edge_width_mm"],
                               opening=block["opening_px"] * mm_per_px)


def not_ready_reason(n_final: int, colors: int, n_merges: int, cap: int, *,
                     outline: bool = False, suggestions=()) -> str:
    """Why a plan is not ready, for the record, the preview and the CLI.

    cap: the printer's palette cap (tdmg.color_config.palette_cap). Raising colors is
    suggested only when colors is below it; at the cap, merges are the only way. outline:
    whether an outline family was handled (named among the steps). suggestions: the
    flagged shade pairs as (from, into, from_hex, into_hex) merges, by extraction index;
    each is listed as "consider merge: [[from, into]] (#from into #into)".
    """
    steps = (["outline handling"] if outline else []) + (
        [f"{n_merges} merge(s)"] if n_merges else []) + ["cleanup"]
    after = steps[0] if len(steps) == 1 else ", ".join(steps[:-1]) + " and " + steps[-1]
    limit = f"{colors} (the printer's palette)" if colors >= cap else f"{colors}"
    advice = ("add merge pairs (by extraction index, from regions.png) to the config file"
              + ("" if colors >= cap else f", or raise colors up to the printer's palette "
                                          f"({cap})"))
    flagged = "; ".join(f"consider merge: [[{a}, {b}]] ({ha} into {hb})"
                        for a, b, ha, hb in suggestions)
    if flagged:
        flagged = FLAGGED + flagged
    return (f"{n_final} colors remain after {after}, but colors allows at most {limit}; "
            f"{advice}{flagged}")

