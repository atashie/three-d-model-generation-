# Traced Outline and Hanging Hole Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** Build two features for `roadie-holiday-ornament`:
- `colors.outlines: trace` (design `docs/plans/2026-12-01-traced-outline-design.md`). The drawn line is traced from the image on the fine map, thickened evenly to at least `outline_width_mm`, and cleaned up there, so `regions.png` shows what is built.
- `colored_flat.hole_mm` (design `docs/plans/2026-12-01-hanging-hole-design.md`). A round through-hole on the vertical through the balance point, placed as high as it fits.

With neither setting used, every record and output file stays byte-identical to the commit before Task 1.

**Architecture:**
- **New module `src/tdmg/color_trace.py`.** It holds pure functions:
  - `classify_fine`: blur, then bicubic upsample, then the nearest palette color in CIELAB.
  - `grow_line`: an exact disc dilation.
  - `fine_inside`: the fine-pixel centres inside the model outline S.
  - `nearest_kept`.
  - `trace_line`: the whole step.
  - `traced_fine`: runs `trace_line` from a record's `trace` block.
- **`tdmg.colors.build_colors`** and **`tdmg.colored_flat.make_colored_flat`** both call `traced_fine`. They pass the same `smooth_labels` fine map, the same cutout, the same S from `tdmg.flat.silhouette` and the same recorded pixel values, so `regions.png` equals the build.
- **The plan step (`tdmg.color_plan`).** It runs trace as `drop` and then adds the core (the line color) to the final palette. If the core is already a final color, its index is reused. Otherwise it is added as a last entry with count 0, because the core has no pixel in `labels.png`.
- **The record.** It is `tdmg.colors/6`, with a `trace` block and `methods.trace`. The identity adds the rules `color.outline.trace_blur_px` and `flat.smooth.sigma_px`.
- **New module `src/tdmg/hanging_hole.py`.** It holds pure placement code: `place_hole` and `largest_fitting_diameter`.
- **The hole in `make_colored_flat`.** It is cut from S after the fine map is final and before `color_regions` and `color_cells`, so every body has it. It is recorded in `colored.json` (`hole` block, and `identity.params.hole`). It is measured on the gridded cells by two new checks, `F2.hole_diameter` and `F3.hole_wall`. These checks are required only when there is a hole.

**Tech Stack:** Python 3.13, numpy, scipy (`ndimage`), opencv (`GaussianBlur`, `resize` INTER_CUBIC, `dilate`; all float64 or exact), shapely 2, pydantic, typer, pytest. Nothing new to install.

**Conventions (binding; read `CLAUDE.md` first):**
- Every number lives in `rules/` with a `ref` and an exact `locator`. Method constants (supersample, band rows, bisection steps, polygon segments) are documented as approximation or memory settings, not thresholds.
- After a change to `rules/`, run `uv run python scripts/gen_docs.py`.
- In each task, run `uv run ruff check .` and the task's tests. Before the last code commit, run the full `uv run pytest -q`.
- Never `git add -A` or `-f`. Never add anything under `jobs/` or `prints/` by hand. Never rewrite a cited record: add a new script or an addendum instead.
- The controller commits after each task's reviews.
- Commit messages end with the attribution lines that the session's system reminder gives.
- BASE is the commit before Task 1. Write down `git rev-parse HEAD` at Task 0.

---

## Questions before building

Each item was found by reading the code against the designs. Items marked **(owner)** need the owner's answer. The others are decisions this plan takes; the controller confirms them or changes them before Task 2.

1. **(owner, wording) The line color must be a palette color, but the design says the colors stage "runs as under drop".**
   - Under `drop`, the core leaves the palette unless it keeps a wide area, such as the pupil. `colored_flat` builds bodies only from `plan.palette`.
   - Decision: under trace, the core's RGB is the line color. If it is already final, its index is reused. Otherwise it is appended as the last palette entry, with `count: 0` and `share: 0.0` (`labels.png` has no line pixel).
   - The line counts toward `colors` (the AMS cap) and is a filament. On this job the core keeps the pupil, so it is reused and the plan stays at 4 colors (red, green, white, yellow). Confirm that the owner expects the line to use the green filament slot.
2. **The design and the prototype differ on what is painted.** `v2.py` gives every fine pixel the nearest of the four colors in Lab, so all borders come from the image. Design item 3 classifies every pixel but paints only the line over `smooth_labels`' map.
   - This plan follows the design. Borders that carry no drawn line stay as `smooth_labels` makes them. On this image every border carries a line, which then covers it.
   - Task 8 measures missing and bleed against the README's table. If the look differs from what the owner approved, stop and ask before Task 9.
3. **The cutout is black outside the mask.** `v2.py` blurred the source JPEG, background included. Blurring the cutout as it is would draw a false dark rim along the outer edge.
   - Decision: before the blur, each pixel outside the mask takes its nearest mask pixel's RGB (exact EDT).
   - The drawn outer line is inside the mask, so it is still traced.
4. **The design's test "every line is at least W wide after cleanup" is not guaranteed.**
   - w is `stroke_width_px`, which is the 90th percentile, so a line part drawn thinner than w ends below W. Cleanup only guarantees that every line part left is wider than `flat.sliver.opening_width`.
   - The tests check what holds: a line drawn at width x grows to x + 2e (within 1 fine px), and every line run left is wider than the opening.
   - On this job, `stroke_width_px` with `outline_color: [1]` is 10.198 px (0.400 mm), so e = 0.050 mm (1.27 px). `v2.py` used the median of 10 px (e = 1.37 px). This plan follows the design (`stroke_width_px`). Task 8 reports the difference.
5. **Silhouette and scale.**
   - Clipping and cleanup use the model's outline S: `tdmg.flat.silhouette(mask, width_mm, flat.smooth.sigma_px, opening, island, image_box=True)`, sampled at fine-pixel centres. The colors stage computes the same S that `colored_flat` uses. (`v2.py` used its own blurred-mask threshold.)
   - The grow and opening widths in pixels use the plan's scale (`mm_per_px`) in both stages, as `keep` does. This differs from widen and gap, which use the model's scale in `colored_flat`; it is the existing open question in STATUS ("kept outline band ... use the plan's scale"). This is what makes preview equal build.
6. **Combinations this plan refuses.**
   - `outlines: trace` with `thin_lines: widen` or `gap`: the gap label `len(cleaned.hex)` would collide with an appended line index, and the combination is untested. The refusal message names both keys.
   - `trace` with an empty outline family, or a family with no thin pixel (`stroke_width_px` None). `keep` only adds a note in that case, but a trace with no line means nothing.
7. **The evidence for `color.outline.trace_blur_px` is thin.** The README records only that the accepted look used sigma 0.8 against JPEG noise; it records no sweep. The rule is a `hypothesis`, `untested`, and its notes say "not compared against other values". Optional: record a short sweep in Task 8.
8. **(owner) The hole rule's depth condition.** `fdm.hole.min_diameter` has `conditions: {hole_depth_min_mm: 2, hole_depth_max_mm: 6}`, and its notes say a check outside that range "must return UNKNOWN". The hole goes through the whole part, so its depth is the thickness.
   - If the ornament is thinner than 2 mm or thicker than 6 mm, `F2.hole_diameter` is UNKNOWN and the verdict is NOT CERTIFIED (the owner can print with `--accept-not-certified`).
   - Ask for the thickness with this in mind (3 mm, as Roadie, is inside the range).
9. **(owner) The hole must be above the balance point.** The design says the centre "is then above the balance point, so the ornament hangs level" but does not say what happens otherwise. A hole below the centre of mass hangs upside down.
   - Decision: refuse, naming both heights.
10. **Check names.**
    - `F2.hole_diameter`: the hole's inscribed diameter as built, against `fdm.hole.min_diameter`.
    - `F3.hole_wall`: the thinnest plastic between the hole and any other edge as built, against `fdm.wall.min_thickness`.
    - Both are added to `assembly.ams`, are required only with a hole, and are inherited by `tdmg slice` faces.
    - The glue plates are not checked for the hole: a hole plan with glue (outlines `drop`) still gets the hole in the glue bodies, because they are built from the same cells.
11. **Placement precision.** The highest centre is found on `S.buffer(-c / cos(pi/(4 QUAD_SEGS)))`, which is contained in the true set of valid centres. It can be up to c(1/cos(pi/32) − 1), about 0.5% of c (0.017 mm at c ≈ 3.4 mm), lower than the true highest point. The exact clearance is then measured and recorded.
12. **Runtime (measured 2026-12-01 on the PC).**
    - `open_mask` on a 2000×2000 mask at width 40 px took 2.64 s.
    - At s=4 this job's fine map is 8512×8064 px with an opening of about 40.7 fine px, so the fine-map cleanup is estimated at 1–3 minutes per stage, run twice (colors and colored_flat). `fine_inside` adds a `contains_xy` over about 68 M points.
    - Task 8 times it. If it is too slow for the owner, stop and ask; do not change the method silently.

---

**Controller's answers (2026-12-01), before Task 2:**
- 1: the line reuses the core's palette entry (here the green, which the owner loads as
  black filament: the owner asked for a black outline); a count-0 entry otherwise.
  Confirmed.
- 2: paint only the line over `smooth_labels`' map, as the design says. Task 8 must
  show the owner's approved look (missing and bleed within the README's table); stop if
  not.
- 3-7, 9-12: confirmed as written.
- 8: asked when the owner gives the thickness (Task 15).

**Changed while building Task 9 (2026-12-02):** question 11's negative buffer is not
conservative. GEOS rounds its fillet step to the nearest whole number of segments, so one
chord can span up to 1.5 x pi/16 and E came within 3.411 mm of a notch tip where 3.412 mm
was needed (41 of 150 notch shapes raised the bug guard; found by the Task 9 review).
`place_hole` instead computes the valid centres on the vertical exactly: for every
boundary segment, the part of the line within `needed` of it is one interval in closed
form; the centre is the top of the highest gap inside S. It is the true highest point
(on the job, 1.55 px higher than the buffer gave). The margin is also one grid snap more
than the method text below: `needed = R + wall + 2 x snap + vd`, as
`calibration_strip` checks. The same chord argument backs `tdmg.color_slicing`'s groove
reach (color_slicing.py:843-846): it can make the reach up to about 0.6% too small (a
false refusal at a sharp bend, never a missed groove); open, in STATUS.

---

### Task 0: baseline

**Files:** none.
1. Run `git status --short` and confirm it is clean, apart from `jobs/` and `prints/`, which are ignored.
2. Write down `BASE=$(git rev-parse HEAD)`.
3. Run `uv run pytest -q` and write down the pass count.
4. Run with the pinned slicers and confirm exit 0:

   ```bash
   uv run tdmg library verify roadie-drop --slicer-dir artifacts/tools/orcaslicer-2.5.0 --prusaslicer-dir artifacts/tools/prusaslicer-2.9.7
   ```

No commit.

**Done (2026-12-01):** BASE is c7c72b2 (the design commit).

---

### Task 1: the rule `color.outline.trace_blur_px`

**Files:**
- Modify `rules/color.yaml`: add the rule after `color.outline.keep_width`.
- Regenerate `docs/reference/rules.md`.
- Test: `tests/test_rules.py`.

**Step 1: failing test** (append to `tests/test_rules.py`):

```python
def test_trace_blur_rule_is_a_one_image_hypothesis_in_source_pixels():
    # docs/plans/2026-12-01-traced-outline-and-hole.md, Task 1
    rule = RULES["color.outline.trace_blur_px"]
    assert (rule.unit, rule.default, rule.kind) == ("px", 0.8, "hypothesis")
    assert rule.best_validation == "untested"
    assert rule.applies_to == {"color": ["C2"]}
    assert {e.ref for e in rule.evidence} == {
        "research/verification/2026-12-01-traced-outline/README.md"}
```

**Step 2:** run `uv run pytest tests/test_rules.py -q -k trace_blur`. Expected: FAIL with `KeyError: 'color.outline.trace_blur_px'`.

**Step 3: the rule.** Copy each locator character for character from the README (lines 65, 84 and 90).

```yaml
- id: color.outline.trace_blur_px
  kind: hypothesis
  summary: "Under `outlines: trace`, the Gaussian blur (sigma, in source image pixels) applied to the cutout before it is upsampled to the fine map, where each fine pixel takes the nearest final color in CIELAB; it keeps JPEG noise from breaking the traced line into specks."
  unit: px
  default: 0.8
  applies_to: {color: [C2]}
  evidence:
    - ref: research/verification/2026-12-01-traced-outline/README.md
      locator: "the cutout is blurred (Gaussian, sigma 0.8 source px, against JPEG noise),"
      provenance: primary
      validation: untested
      claim: "Our own prototype (v2.py; software only, no print) on one generated JPEG, roadie-holiday-ornament at 60 mm: the look the owner accepted used sigma 0.8 source px."
    - ref: research/verification/2026-12-01-traced-outline/README.md
      locator: "| W 0.5, whole bird (SS 2) | 9 of 492,767 | 1,860 | 22,697 |"
      provenance: primary
      validation: untested
      claim: "With it, over the whole bird at supersample 2, 9 of 492,767 drawn-line points had no traced line within one source pixel (software measurement)."
    - ref: research/verification/2026-12-01-traced-outline/README.md
      locator: "vamazing work, the new image looks great."
      provenance: unverified
      validation: untested
      claim: "The owner's verdict on the prototype's look, judged by eye on a screen. A preference, not a measurement."
  notes: "In source pixels because the noise comes from the image's compression, not the print size. Not compared against other values: the README records no sweep of sigma. One image."
```

**Step 4:** run `uv run python scripts/gen_docs.py`, then `uv run pytest tests/test_rules.py tests/test_docs.py -q`. Expected: PASS.

**Step 5: commit** `rules/color.yaml`, `docs/reference/rules.md`, `tests/test_rules.py` with the message: "Traced outline Task 1: the rule color.outline.trace_blur_px".

**Done:** with Task 2 (see its note).

---

### Task 2: the setting `outlines: trace`

**Files:**
- `src/tdmg/color_config.py`:
  - `Outlines = Literal["drop", "keep", "trace"]`.
  - The module docstring: an `outlines` paragraph.
  - New `traces(settings)`.
  - The refusal in `resolve_color_config`.
- `src/tdmg/cli.py`: the `--outlines` help: "drop (default), keep or trace the cartoon outline."
- Tests: `tests/test_color_config.py`, `tests/test_jobs.py`.

**Step 1: failing tests** (append to `tests/test_color_config.py`):

```python
# --- traced outline (docs/plans/2026-12-01-traced-outline-and-hole.md, Task 2) -------------

def test_outlines_trace_is_accepted_from_a_flag_and_a_file(tmp_path):
    from tdmg.color_config import traces
    r = _resolve({"outlines": "trace"})
    assert r.settings["outlines"] == "trace" and traces(r.settings)
    r = _resolve(path=_config(tmp_path, "outlines: trace\noutline_width_mm: 0.55\n"))
    assert (r.settings["outlines"], r.settings["outline_width_mm"]) == ("trace", 0.55)
    assert not traces({"outlines": "keep"}) and not traces({})


@pytest.mark.parametrize("mode", ["widen", "gap"])
def test_trace_with_thin_lines_is_refused(tmp_path, mode):
    path = _config(tmp_path, f"outlines: trace\nthin_lines: {mode}\n")
    with pytest.raises(ColorConfigError, match=r"outlines: trace.*thin_lines"):
        _resolve(path=path)


def test_trace_width_must_be_wider_than_the_opening(tmp_path):
    with pytest.raises(ColorConfigError, match="outline_width_mm"):
        _resolve(path=_config(tmp_path, "outlines: trace\noutline_width_mm: 0.4\n"))


def test_a_trace_record_holds_the_same_setting_keys_as_drop():
    assert record_setting_keys({"outlines": "trace"}) == record_setting_keys({})
```

Append to `tests/test_jobs.py`:

```python
def test_colors_outlines_trace_is_a_valid_job_value(base):
    validate_job(_set(base, "stages.colors.outlines", "trace"))
```

**Step 2:** run `uv run pytest tests/test_color_config.py tests/test_jobs.py -q -k "trace"`. Expected: FAIL. There is an import error for `traces`, and `outlines must be` drop or keep.

**Step 3: implement.**
- `Outlines = Literal["drop", "keep", "trace"]`.
- `_validate`'s generic message already names the key. Check the existing test of the message text for `outlines` and update it to "drop, keep or trace" if one asserts the list.
- Add:

  ```python
  def traces(settings) -> bool:
      """True when settings (a mapping) has outlines trace: the line is traced on the fine
      map (docs/plans/2026-12-01-traced-outline-design.md). The one test of trace."""
      return isinstance(settings, Mapping) and settings.get("outlines") == "trace"
  ```

- In `resolve_color_config`, after the thin-lines width check:

  ```python
  if traces(settings) and finds_lines(settings):
      raise ColorConfigError(
          f"outlines: trace cannot be combined with thin_lines {settings['thin_lines']} "
          "yet (docs/plans/2026-12-01-traced-outline-and-hole.md, question 6); use "
          "thin_lines: remove with outlines: trace")
  ```

- `outline_width_mm` is already checked against the opening for every mode, so nothing changes there.
- CLI: change the `--outlines` help text.

**Step 4:** run `uv run pytest tests/test_color_config.py tests/test_jobs.py tests/test_cli.py -q`. Expected: PASS. A test that lists `Outlines` values may need "trace" added: update it, and do not weaken it.

**Step 5: commit** with the message "Traced outline Task 2: outlines: trace setting".

**Done (2026-12-01):** Tasks 1 and 2 in one commit, 9c7c6ac.

---

### Task 3: the trace step as pure functions (`src/tdmg/color_trace.py`)

**Files:** create `src/tdmg/color_trace.py` and `tests/test_color_trace.py`.

**API:**

```python
TRACE_METHOD = "traced-outline/1"
BLUR_RULE = "color.outline.trace_blur_px"
_BAND_ROWS = 512   # fine rows classified at a time: memory only, not a threshold

class TraceError(ValueError): ...

@dataclass(frozen=True, eq=False)
class Traced:
    fine: np.ndarray    # the new map, the input's dtype, read-only flag set
    drawn_px: int       # fine pixels inside that took the line color (before growth)
    grown_px: int       # pixels the growth added
    cleaned_px: int     # pixels the cleanup changed

def classify_fine(cutout_rgb, mask, supersample, palette_rgb, blur_px, *, _band_rows=_BAND_ROWS) -> np.ndarray
def grow_line(drawn: np.ndarray, radius: float) -> np.ndarray
def fine_inside(region_mm, transform: dict, shape: tuple[int, int], supersample: int) -> np.ndarray
def nearest_kept(labels: np.ndarray, kept: np.ndarray, where: np.ndarray) -> np.ndarray
def trace_line(fine, supersample, *, cutout_rgb, mask, inside, palette_rgb, line_index,
               blur_px, grow_px, opening_px, _band_rows=_BAND_ROWS) -> Traced
```

Units: `blur_px`, `grow_px` and `opening_px` are in source pixels. Fine pixel (i, j) has its centre at ((j+0.5)/s, (i+0.5)/s) in source pixel-cell coordinates.

**Step 1: failing tests** (`tests/test_color_trace.py`):

```python
"""tdmg.color_trace: the traced outline on the fine map
(docs/plans/2026-12-01-traced-outline-and-hole.md, Task 3)."""
import numpy as np
import pytest
import shapely
from scipy import ndimage

from tdmg.color_trace import (TraceError, classify_fine, fine_inside, grow_line,
                              nearest_kept, trace_line)
from tdmg.flat import to_model
from tdmg.smoothing import smooth_labels

S = 4
WHITE, RED, GREEN = (240, 240, 240), (200, 30, 30), (48, 76, 65)
PALETTE = np.array([WHITE, RED, GREEN], np.uint8)
LINE = 2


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
    args = dict(cutout_rgb=rgb, mask=np.ones((h, w), bool),
                inside=np.ones((h * S, w * S), bool), palette_rgb=PALETTE,
                line_index=LINE, blur_px=0.8, grow_px=0.0, opening_px=1.0)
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
    labels[:, int(round(centre)):] = 1                 # drop gave the line to the sides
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
    out = run(rgb, labels, grow_px=0.5, opening_px=4.0).fine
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
                   opening_px=1.0)
    assert np.array_equal(fine, before)
    assert t.fine.dtype == fine.dtype and not t.fine.flags.writeable
    assert np.array_equal(t.fine[~inside], fine[~inside])
    assert (t.fine[inside] == LINE).any() and t.drawn_px > 0 and t.grown_px > 0


@pytest.mark.parametrize("radius", [0.0, 1.0, 2.5, 5.2])
def test_grow_line_is_every_pixel_centre_within_the_radius(radius):
    drawn = np.random.default_rng(1).random((50, 70)) > 0.97
    assert np.array_equal(grow_line(drawn, radius),
                          ndimage.distance_transform_edt(~drawn) <= radius)


def test_classify_fine_does_not_depend_on_the_band_size():
    rgb = np.random.default_rng(2).integers(0, 256, (37, 41, 3), dtype=np.uint8)
    mask = np.ones((37, 41), bool)
    mask[:5] = False
    a = classify_fine(rgb, mask, S, PALETTE, 0.8, _band_rows=7)
    b = classify_fine(rgb, mask, S, PALETTE, 0.8, _band_rows=100_000)
    assert a.shape == (37 * S, 41 * S) and np.array_equal(a, b)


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


@pytest.mark.parametrize("bad", [dict(blur_px=-1.0), dict(grow_px=float("nan")),
                                 dict(opening_px=0.0), dict(line_index=3)])
def test_bad_arguments_are_refused(bad):
    h, w = 10, 10
    with pytest.raises(TraceError):
        run(np.zeros((h, w, 3), np.uint8), np.zeros((h, w), np.int32), **bad)
```

**Step 2:** run `uv run pytest tests/test_color_trace.py -q`. Expected: FAIL with `ModuleNotFoundError: No module named 'tdmg.color_trace'`.

**Step 3: implement.** The module docstring gives the method, cites the design and `v2.py`, and says why each step is exact or deterministic.

- **`classify_fine`:**
  1. `filled`: `cutout_rgb` as float64, with each pixel outside `mask` set to the RGB of its nearest mask pixel. Use `ndimage.distance_transform_edt(~mask, return_distances=False, return_indices=True)`; ties are deterministic for a scipy build and only affect pixels outside the mask.
  2. Blur: `cv2.GaussianBlur(filled, (0, 0), blur_px, sigmaY=blur_px, borderType=cv2.BORDER_REPLICATE)` in float64, skipped when `blur_px == 0`.
  3. Upsample in bands of `_band_rows` fine rows. For fine rows [a, b), take source rows [max(0, a//s − 2), min(H, ceil(b/s) + 2)) and call `cv2.resize(crop, (W*s, rows*s), interpolation=cv2.INTER_CUBIC)` in float64, then crop to [a, b). A 2-row margin gives bit-equal results to a full resize (measured 2026-12-01: max difference 0.0 with a 2-row margin, 16.95 with 1). Document this in the code.
  4. `lab = srgb_to_lab(np.clip(up, 0, 255))`. `tdmg.color.srgb_to_lab` takes float RGB.
  5. Nearest palette color: for each palette entry in order, `d = ((lab - p)**2).sum(-1)` written as explicit per-channel sums (no BLAS, as `tdmg.color`). Use a strict `<`, so the lowest index wins a tie. Return int32 indices.
- **`grow_line`:** the offsets (dy, dx) with dy² + dx² ≤ r² (integers, |dy|, |dx| ≤ floor(r)), as a uint8 kernel for `cv2.dilate` on `drawn.astype(np.uint8)` (outside counts as 0). `r = 0` returns a copy.
- **`fine_inside`:** as `tdmg.flat.rasterise`, but at fine-pixel centres: column index j maps to x = (j + 0.5)/s, and then to mm by the transform. Limit to the region's bounding box (widened by one fine pixel) and compute in bands of `_BAND_ROWS` rows with `shapely.contains_xy` on the prepared region.
- **`nearest_kept`:** for each label c in ascending order with kept pixels, `d2_nearest(kept & (labels == c), ty, tx)` (from `tdmg.color`) at the `where` pixels. A strict `<` keeps the lowest label on ties. Work on the bounding box of `kept | where`. Return a new array.
- **`trace_line`:**
  1. Validate:
     - `fine` is 2-D and `(H*s, W*s)` for the cutout's (H, W);
     - `inside` has `fine`'s shape;
     - `palette_rgb` is (k, 3) uint8 and `0 <= line_index < k`;
     - `blur_px >= 0` and `grow_px >= 0` are finite;
     - `opening_px > 0` is finite.

     Raise `TraceError` otherwise.
  2. `drawn = (classify_fine(...) == line_index) & inside`.
  3. `grown = grow_line(drawn, grow_px * s) & inside`, then `out = fine.copy()` and `out[grown] = line_index`.
  4. `kept`: for each label c in `np.unique(out[inside])`, OR in `open_mask((out == c) & inside, opening_px * s)`; then `kept &= inside`.
  5. `removed = inside & ~kept`. If both `removed` and `kept` have pixels, set `out[removed] = nearest_kept(out, kept, removed)[removed]`.
  6. Set the read-only flag and return `Traced` with its counts.

**Step 4:** run `uv run pytest tests/test_color_trace.py -q`, then `uv run ruff check .`. Expected: PASS.

If the placement test fails for the white|red case by more than one fine pixel, do not loosen it. Report the measured shift per centre value to the controller, because design question 2 depends on it.

**Step 5: commit** with the message "Traced outline Task 3: color_trace, the trace on the fine map".

**Done (2026-12-01):** b835c2d. The supersample must be a power of two, so that the
banded bicubic resize equals one resize of the whole image. One plan test changed its
opening from 4.0 to 3.5: the grown lines were exactly the opening's width, which
`open_mask` removes.

---

### Task 4: the plan step (outline handling and the line's palette entry)

**Files:**
- `src/tdmg/color_outline.py`: `handle_outlines` accepts `"trace"`.
- `src/tdmg/color_plan.py`: `ColorPlan.line_index` and `line_appended`, and the core's fate under trace.
- Tests: `tests/test_color_outline.py`, `tests/test_color_plan.py`.

**Step 1: failing tests.**

In `tests/test_color_outline.py`:

```python
def test_trace_drops_like_drop_and_draws_no_band(q):
    dropped, d = run(q, outlines="drop")
    traced, t = run(q, outlines="trace")
    assert np.array_equal(dropped.labels, traced.labels)
    assert t.band is None and t.keep_width_mm is None and t.specks is None
    assert t.family == d.family and t.core == d.core
    assert t.stroke_width_px == d.stroke_width_px
    assert t.notes[0] == d.notes[0] and "outlines: trace" in t.notes[-1]


def test_trace_with_no_family_is_refused(q):
    with pytest.raises(ColorError, match="outlines: trace needs an outline"):
        run(q, outline_color="none", outlines="trace")
```

In `tests/test_color_plan.py` (use its existing helpers; the cartoon has a pupil, so the core stays final):

```python
def test_trace_reuses_the_core_when_it_is_final(cartoon_plan_inputs):
    rgb, mask, settings, limits = cartoon_plan_inputs        # existing helper/fixture
    plan = plan_colors(rgb, mask, {**settings, "outlines": "trace"}, limits, RULES)
    core = plan.outline.core
    assert plan.fate[core] == "final" and plan.line_index == plan.final_index[core]
    assert plan.line_appended is False


def test_trace_appends_the_core_when_drop_left_it_no_pixel(cartoon_plan_inputs):
    rgb, mask, settings, limits = cartoon_plan_inputs
    rgb = rgb.copy()
    rgb[PUPIL] = RED                                         # no wide core area
    plan = plan_colors(rgb, mask, {**settings, "outlines": "trace"}, limits, RULES)
    core = plan.outline.core
    assert plan.line_appended is True
    assert plan.line_index == len(plan.cleaned.hex)
    assert plan.fate[core] == "final" and plan.final_index[core] == plan.line_index
    drop = plan_colors(rgb, mask, {**settings, "outlines": "drop"}, limits, RULES)
    assert np.array_equal(plan.cleaned.labels, drop.cleaned.labels)
    assert drop.line_index is None and drop.fate[core] == "outline"
```

Adapt the fixture names to the file. If no cartoon fixture exists there, import `cartoon` from `test_color_outline` as `tests/test_colors.py` does.

**Step 2:** run `uv run pytest tests/test_color_outline.py tests/test_color_plan.py -q -k trace`. Expected: FAIL ("outlines must be drop or keep"; there is no `line_index` attribute).

**Step 3: implement.**
- **`handle_outlines`:**
  - Accept `"trace"`.
  - With an empty family under trace, raise `ColorError(TRACE_NEEDS_FAMILY)`, with this text: "outlines: trace needs an outline color: outline_color is none, or auto found none; set outline_color to the line's extraction index". Under keep, the note stays as it is.
  - Under trace, step 4 (the drop) runs unchanged and there is no band.
  - If `dropped.stroke_px is None`, raise `ColorError` ("outlines: trace: the outline family has no thin pixel, so there is no line to trace").
  - Append the note `TRACE_NOTE_FMT.format(core=q.hex[core], w=stroke_px)`: "outlines: trace: the line in the core {core} is traced from the image on the fine map (drawn width {w:.2f} px); see colors.json's trace block".
  - `OUTLINE_METHOD` stays `outline-thin-share/3`; drop and keep output is unchanged.
- **`ColorPlan`:** add `line_index: int | None = None` and `line_appended: bool = False` at the end, so existing constructors keep working.
- **`plan_colors`, under trace:**
  - The merge check is the same as drop's, so a merge into a gone core is refused, because `band` is None.
  - After cleanup: `li` is the index of `cleaned.rgb` equal to `outline.core_rgb` if one matches, otherwise `len(cleaned.hex)` (appended).
  - In the fate loop, `i == core` gives `"final"` with final index `li`.
  - The "final color is the final index of an extracted color" loop must also hold for an appended `li`. Add the check for the appended entry against `extracted.hex[core]`.
- **Docstrings:** the module docstring gets step 6b (trace), and `FATES` stays the same.

**Step 4:** run `uv run pytest tests/test_color_outline.py tests/test_color_plan.py tests/test_color.py -q`. Expected: PASS.

**Step 5: commit** with the message "Traced outline Task 4: trace in the outline step and the plan".

**Done:** with Task 5 (see its note).

---

### Task 5: the record, the identity, the preview, verify and the CLI

**Files:**
- `src/tdmg/colors.py`:
  - `TRACE_RECORD_SCHEMA = "tdmg.colors/6"`, added to `RECORD_SCHEMAS`.
  - `trace_block`, `trace_legend`, `TRACE_NOTE` and `TRACE_DRAWN_AFTER`.
  - In `build_colors`: the palette, identity and preview.
  - `_regions_image` gains `trace_row=None` and `line_index=None`.
  - `extracted_text`: a trace branch.
- `src/tdmg/colors_verify.py`:
  - `record_schema`: /6 under trace.
  - `supported_methods`: add `methods.trace`.
  - The identity rules set.
  - `_check_trace`, plus the palette's count-0 rule.
  - `_check_rebuild` compares `trace` exactly.
  - `VerifiedColors.cutout_rgb`.
- `src/tdmg/color_trace.py`: `model_region(mask, width_mm, rules, printer)` and `traced_fine(...)`.
- `src/tdmg/cli.py`: `_colors_lines` gains the trace row.
- Tests: `tests/test_colors.py`, `tests/test_colors_verify.py` (or wherever the verify tamper tests live), `tests/test_cli.py`.

**The `trace` block:** present exactly under trace, with keys in this order:

```python
{"method": TRACE_METHOD, "line_index": li, "line_hex": hex, "core": core_ext_index,
 "appended": bool, "drawn_width_px": w, "drawn_width_mm": w * mm_per_px,
 "width_mm": W, "grow_mm": e, "grow_px": e / mm_per_px, "blur_px": blur,
 "opening_px": opening_mm / mm_per_px,
 "rules": {BLUR_RULE: blur, SMOOTH_RULE: sigma_outline},
 "silhouette": TRACE_SILHOUETTE, "traced_after": TRACE_DRAWN_AFTER, "notes": [TRACE_NOTE]}
```

- `w = outline.stroke_width_px`, `W = settings["outline_width_mm"]` and `e = max(0.0, (W - w * mm_per_px) / 2)`.
- `TRACE_SILHOUETTE`: "the model's outline S: tdmg.flat.silhouette at flat.smooth.sigma_px, cleaned (flat.sliver.opening_width, flat.island.min_square_side), sampled at the fine pixel centres".
- `TRACE_NOTE`: "traced after smoothing, on the fine map: the line is the image's own (blurred by color.outline.trace_blur_px, upsampled bicubically, nearest final color in CIELAB), thickened by grow_mm on each side and clipped to the model, then every color is opened at flat.sliver.opening_width; a color narrower than that between lines becomes line. Lines drawn thinner than drawn_width_px end below width_mm. Printing a line this thin is untested."
- Identity: `methods["trace"] = TRACE_METHOD`, and `used_rules` gains `BLUR_RULE` and `SMOOTH_RULE` (`flat.smooth.sigma_px`, which sets S). The record schema is `TRACE_RECORD_SCHEMA`.
- Palette: when `appended`, add the entry `{"index": li, "hex", "rgb", "lab": srgb_to_lab(rgb), "share": 0.0, "count": 0, "base": li == base_index}`. `k` and `ready` count it, and `check_base` uses this `k`.
- Preview (render only):
  - `region, transform = model_region(sel.mask, width_mm, rules, printer)`;
  - `fine = traced_fine(smoothed.fine, s, block, cutout_rgb=sel.cutout_rgb, mask=sel.mask, region_mm=region, transform=transform, palette_rgb=np.array([p["rgb"] for p in palette], np.uint8)).fine`;
  - the line's palette row notes "traced line" ("(not in labels.png)" when appended);
  - `trace_row = trace_legend(block)` = "traced line {hex}: drawn {w:.2f} px ({wmm:.3f} mm), thickened {e:.3f} mm a side to at least {W:g} mm where drawn that wide, colors opened at {opening:g} mm on the fine map (outlines: trace); untested in print".

  `model_region` calls `tdmg.flat.silhouette(mask, width_mm, rules[SMOOTH_RULE].default, *cleaning_params(rules, printer) values, image_box=True)` and returns `(union_all(parts), transform)`.

**Step 1: failing tests** (append to `tests/test_colors.py`):

```python
# --- traced outline (docs/plans/2026-12-01-traced-outline-and-hole.md, Task 5) -------------
from tdmg.color_trace import BLUR_RULE, TRACE_METHOD

TRACE_KEYS = ["method", "line_index", "line_hex", "core", "appended", "drawn_width_px",
              "drawn_width_mm", "width_mm", "grow_mm", "grow_px", "blur_px", "opening_px",
              "rules", "silhouette", "traced_after", "notes"]


def soft_cartoon(pupil=True):
    """green_cartoon softened like a JPEG (a blur inside the mask), black outline."""
    rgba = green_cartoon()
    if not pupil:
        from test_color_outline import PUPIL
        rgba[PUPIL][..., :3] = (37, 86, 27)
    rgb = cv2.GaussianBlur(rgba[..., :3], (0, 0), 0.7)
    return np.dstack([np.where(rgba[..., 3:] == 255, rgb, 0), rgba[..., 3]])


def _traced(folder, rgba, text=b"outlines: trace\n"):
    sel = write_sel(folder / "sel", rgba, SelectionSpec(keep_at=((30, 70),)))
    cfg = folder / "c.yaml"
    cfg.write_bytes(text)
    return sel, folder / "out", run(sel, folder / "out", width_mm=11.0, config_path=cfg)


@pytest.fixture(scope="module")
def traced(tmp_path_factory):
    return _traced(tmp_path_factory.mktemp("traced"), soft_cartoon())


@pytest.fixture(scope="module")
def traced_appended(tmp_path_factory):
    return _traced(tmp_path_factory.mktemp("traced_app"), soft_cartoon(pupil=False))


def test_trace_record_block_identity_and_schema(traced):
    sel, out, rec = traced
    assert rec["schema"] == "tdmg.colors/6"
    assert rec["methods"]["trace"] == TRACE_METHOD == rec["identity"]["methods"]["trace"]
    rules = rec["identity"]["rules"]
    assert rules[BLUR_RULE] == 0.8 and rules["flat.smooth.sigma_px"] == 2.5
    b = rec["trace"]
    assert list(b) == TRACE_KEYS
    o = rec["outline"]
    assert b["line_hex"] == o["core_hex"] and b["core"] == o["core"]
    assert b["drawn_width_px"] == o["stroke_width_px"]
    assert b["width_mm"] == rec["settings"]["settings"]["outline_width_mm"] == 0.5
    assert b["grow_mm"] == max(0.0, (0.5 - b["drawn_width_px"] * rec["mm_per_px"]) / 2)
    assert b["grow_px"] == b["grow_mm"] / rec["mm_per_px"]
    assert b["opening_px"] == 0.4 / rec["mm_per_px"]
    assert b["appended"] is False                        # the pupil keeps the core final
    assert rec["palette"][b["line_index"]]["hex"] == b["line_hex"]
    assert o["keep_width"] is None and "lines" not in rec
    verify_colors(out, sel)


def test_trace_appends_the_line_when_the_core_has_no_pixel(traced_appended):
    sel, out, rec = traced_appended
    b, pal = rec["trace"], rec["palette"]
    assert b["appended"] is True and b["line_index"] == len(pal) - 1
    assert (pal[-1]["count"], pal[-1]["share"], pal[-1]["hex"]) == (0, 0.0, b["line_hex"])
    assert len(pal) <= rec["identity"]["settings"]["colors"]
    verify_colors(out, sel)


def test_trace_keeps_the_drop_labels_and_paints_the_line_in_the_preview(traced, tmp_path):
    sel, out, rec = traced
    dropped = run(sel, tmp_path / "drop", width_mm=11.0, flags={"outlines": "drop"})
    assert (np.asarray(Image.open(out / "labels.png"))
            == np.asarray(Image.open(tmp_path / "drop" / "labels.png"))).all()
    assert dropped["schema"] == REMOVE_RECORD_SCHEMA and "trace" not in dropped
    assert "trace" not in dropped["methods"]
    w = rec["input"]["width_px"]
    line = tuple(rec["palette"][rec["trace"]["line_index"]]["rgb"])
    for row in (30, 50, 70):                    # the middle line, columns 59-60
        assert _right_panel_px(out / "regions.png", row, 60, w) == line
        assert _right_panel_px(tmp_path / "drop" / "regions.png", row, 60, w) != line


def test_the_preview_map_is_traced_fine_of_the_verified_plan(traced, monkeypatch):
    """regions.png and tdmg flat --colors use one function on the same inputs."""
    import tdmg.color_trace as ct
    sel, out, rec = traced
    seen = []
    real = ct.trace_line
    monkeypatch.setattr(ct, "trace_line", lambda *a, **k: seen.append(real(*a, **k)) or seen[-1])
    v = verify_colors(out, sel)
    region, transform = ct.model_region(v.labels != OUTSIDE, v.width_mm, RULES, A1)
    fine = smooth_labels(v.labels, v.sigma_px, v.supersample).fine
    pal = np.array([p["rgb"] for p in v.palette], np.uint8)
    t = ct.traced_fine(fine, v.supersample, rec["trace"], cutout_rgb=v.cutout_rgb,
                       mask=v.labels != OUTSIDE, region_mm=region, transform=transform,
                       palette_rgb=pal)
    assert t.drawn_px > 0 and seen


@pytest.mark.parametrize("field, value", [
    ("grow_mm", 0.0), ("line_index", 0), ("appended", True), ("blur_px", 1.0),
    ("opening_px", 1.0), ("method", "traced-outline/0")])
def test_verify_refuses_a_tampered_trace_block(traced, tmp_path, field, value):
    sel, out, rec = traced
    bad = tmp_path / "bad"
    shutil.copytree(out, bad)
    r = json.loads((bad / "colors.json").read_bytes())
    r["trace"][field] = value
    (bad / "colors.json").write_bytes(json.dumps(r).encode())
    with pytest.raises(ColorsError, match="trace"):
        verify_colors(bad, sel, check_preview=False)


def test_verify_refuses_a_zero_count_palette_entry_outside_trace(done, sel, tmp_path):
    rec, out = done
    bad = tmp_path / "bad"
    shutil.copytree(out, bad)
    r = json.loads((bad / "colors.json").read_bytes())
    r["palette"].append({**r["palette"][-1], "index": len(r["palette"]), "count": 0,
                         "share": 0.0, "base": False})
    (bad / "colors.json").write_bytes(json.dumps(r).encode())
    with pytest.raises(ColorsError):
        verify_colors(bad, sel, check_preview=False)
```

The monkeypatched preview test above is a weak check. The strong check, that preview equals build, is in Task 6, where both stages' maps are captured and compared. Keep this one only as a smoke test of `traced_fine`'s call signature, or drop it if Task 6 covers it.

**Step 2:** run `uv run pytest tests/test_colors.py -q -k "trace"`. Expected: FAIL (`tdmg.colors/6` is not a schema, and there is no `trace` key).

**Step 3: implement.**
- `build_colors`: add the block, palette entry, methods, rules, schema and preview as above.
- `colors_identity` docstring: say that under trace only, `methods.trace` and the two rules are in the identity, and that `outline_width_mm` is hashed as a setting, as before.
- `colors_verify`:
  - `record_schema`: `TRACE_RECORD_SCHEMA` if `traces(settings)`, elif `finds_lines` /5, else /4. Change the error text to name all three schemas.
  - `supported_methods`: add `"trace": TRACE_METHOD` under trace.
  - The identity rules `want` set adds `{BLUR_RULE, SMOOTH_RULE}` under trace.
  - `_check_trace(record, settings, rules, mm_per_px)`:
    - the block is present exactly under trace and its keys are `TRACE_KEYS` in order;
    - `method` is `TRACE_METHOD` and `rules` equals the identity's two values;
    - `blur_px` is the blur rule's value and `opening_px` equals opening / mm_per_px;
    - `drawn_width_px` equals `outline.stroke_width_px`, `drawn_width_mm` equals that × mm_per_px, and `width_mm` equals `settings.outline_width_mm`;
    - `grow_mm` and `grow_px` follow the formula exactly;
    - `line_index` is a palette index whose hex is `outline.core_hex`, and `core` equals `outline.core`;
    - `appended` is True if and only if that entry is the last and its count is 0;
    - every error says "trace".
  - `_check_palette` or `_verify`: a palette entry with count 0 is allowed only as the appended trace line.
  - `_check_fates` already accepts the core as final with `final_index = li`.
  - `_check_rebuild` compares `record["trace"]` exactly, as it does `lines`.
  - `VerifiedColors` gains `cutout_rgb: np.ndarray | None = None`, set from `sel.cutout_rgb` (read-only).
- `extracted_text`: if `outline["outlines"] == "trace"` and `i == outline["core"]`, return `f"outline core ({thin}), the traced line, final {e['final_index']}"`, plus the shade partners.
- `cli._colors_lines`: `if "trace" in rec: lines.append(trace_legend(rec["trace"]))`.

**Step 4:** run `uv run pytest tests/test_colors.py tests/test_cli.py -q` and the verify test file. Expected: PASS. The full color suites must also pass: `uv run pytest tests/test_color*.py tests/test_colors*.py -q`.

**Step 5: commit** with the message "Traced outline Task 5: tdmg.colors/6, the trace block, preview and verify".

**Done (2026-12-01):** Tasks 4 and 5 in one commit, ef4a487. Changed from the text above:
w is not the family's `stroke_width_px` (its 90th percentile counts the blurred fringe
tones: 4.0 px against a traced line of about 2.5 px on the test cartoon, so cleanup
removed the whole line). It is the width of the traced line itself, on the fine map,
before growth: at first its median (design item 3, "Changed while building"), and from
Task 8 its 5th percentile. Review fixes: one distance transform per stroke-width call,
the full-size maps built once per command, no width in the trace note, a rebuild tamper
test, and `base` on an added line entry refused. drop, keep, widen and gap
byte-identical to c7c72b2 (151 files); full suite 4098 passed, 15 skipped.

---

### Task 6: `tdmg flat --colors` builds the traced line

**Files:**
- `src/tdmg/colored_flat.py`:
  - After `smooth_labels`, under trace: `fine = traced_fine(...)`, with `plan.cutout_rgb`, `mask`, `region`, `transform` and the palette RGB.
  - `TRACE_GLUE_NOT_BUILT`.
  - Record a `trace` summary: `{"line_index", "line_hex", "width_mm", "grow_mm", "method", "drawn_px", "grown_px", "cleaned_px"}`, only under trace.
  - The module docstring gains a step 3 paragraph.
- Tests: `tests/test_colored_flat.py`.

**Step 1: failing tests** (append):

```python
# --- traced outline (docs/plans/2026-12-01-traced-outline-and-hole.md, Task 6) -------------
from test_colors import soft_cartoon     # Task 5's fixture image

import tdmg.color_trace as ct


@pytest.fixture(scope="module")
def traced_build(tmp_path_factory):
    root = tmp_path_factory.mktemp("traced")
    sel = write_sel(root / "sel", soft_cartoon(pupil=False),
                    SelectionSpec(keep_at=((30, 70),)))
    cfg = root / "c.yaml"
    cfg.write_bytes(b"outlines: trace\n")
    maps = []
    real = ct.trace_line
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(ct, "trace_line", lambda *a, **k: maps.append(real(*a, **k)) or maps[-1])
        plan = make_colors(sel, root / "colors", width_mm=11.0, flags=dict(NO_FLAGS),
                           config_path=cfg, rules=RULES, printer=A1)
        rec = make_colored_flat(sel, root / "colors", root / "out", thickness_mm=3.0)
    return plan, rec, root, maps


def test_the_build_uses_exactly_the_previewed_fine_map(traced_build):
    _, _, _, maps = traced_build
    preview, build = maps
    assert np.array_equal(preview.fine, build.fine)


def test_the_traced_line_is_an_inlay_and_there_is_no_glue_route(traced_build):
    plan, rec, root, _ = traced_build
    li = plan["trace"]["line_index"]
    bodies = {b["index"]: b for b in rec["bodies"] if b["route"] == "ams"}
    assert li in bodies and bodies[li]["top_area_mm2"] > 0
    assert rec["glue"]["built"] is False and "outlines: trace" in rec["glue"]["reason"]
    assert "parts.png" not in rec["outputs"]
    assert rec["required_checks"] == sorted(cf.COLORED_REQUIRED_CHECKS - cf.GLUE_ONLY_CHECKS)
    assert rec["trace"]["line_index"] == li and rec["trace"]["drawn_px"] > 0


def test_top_png_shows_the_line_where_regions_png_does(traced_build):
    plan, rec, root, _ = traced_build
    line = tuple(plan["palette"][plan["trace"]["line_index"]]["rgb"])
    top = _png(root / "out" / "top.png")
    for row in (30, 50, 70):
        assert tuple(top[row * P + 1, 60 * P + 1]) == line
```

If `test_colors` cannot be imported from `test_colored_flat`, because tests are not a package, move `soft_cartoon` and `green_cartoon` into `tests/selection_fixtures.py` in Task 5. That file is test code, not a record.

**Step 2:** run `uv run pytest tests/test_colored_flat.py -q -k trace`. Expected: FAIL. The build map has no line, so the arrays differ, and the glue route is built.

**Step 3: implement.**
- `trace = plan.record.get("trace")`. If it is set, after `fine = smooth_labels(...)` (and before `color_regions`):

  ```python
  traced = traced_fine(fine, plan.supersample, trace, cutout_rgb=plan.cutout_rgb,
                       mask=mask, region_mm=region, transform=transform,
                       palette_rgb=np.array([p["rgb"] for p in plan.palette], np.uint8))
  fine = traced.fine
  ```

- `no_glue.append(TRACE_GLUE_NOT_BUILT)` with this text: "the plan traces the outline (outlines: trace), and a traced outline is unrealistic to glue on, as a kept one (owner decision, Task 7 review); for a glue print, use a plan made with outlines: drop".
- Record `"trace"` only under trace, so a record without it has the same bytes as before.
- `ALGORITHM` stays `colorflat-3`, as for lines.

**Step 4:** run `uv run pytest tests/test_colored_flat.py tests/test_color_geometry.py tests/test_color_checks.py -q`. Expected: PASS.

**Step 5: commit** with the message "Traced outline Task 6: tdmg flat --colors builds the traced line".

**Done (2026-12-01):** 3b9d4f6. `make_colored_flat` traces with the full-size maps that
verify_colors' rebuild made (checked against the build's supersample, blur, palette and
transform), so the build's fine map equals the preview's. drop, keep, widen and gap
byte-identical to c7c72b2 (151 files); full suite 4103 passed, 15 skipped before the
review fixes, and the task's tests after.

---

### Task 7: byte identity of drop, keep, widen and gap against BASE

**Files:** create `research/verification/2026-12-01-traced-outline/compare_drop_keep_bytes.py`. It is a sibling of the cited `compare_remove_widen_bytes.py`, which must not be edited.

**Step 1: write the script.**
- It copies `compare_remove_widen_bytes.py`'s structure: `git archive` of REV's `src rules profiles tests/selection_fixtures.py uv.lock pyproject.toml`, two subprocesses, and a file-by-file comparison.
- Its BUILD script makes its cartoon image inline (numpy only, the same as `tests/test_color_outline.py`'s `cartoon()`), so the BASE tree needs no new fixture.
- Images: `roadie_like` (60 mm), `lined_disc` (18.1 mm) and the inline cartoon (11 mm, keep_at (30, 70)).
- Configs: none, `outlines: drop`, `outlines: keep`, `outlines: keep` with `outline_color: [<black index>]` (as auto finds it), `thin_lines: widen` and `thin_lines: gap`.
- `make_colored_flat` at 3.0 mm, with no hole, for:
  - lined: none, widen, gap;
  - cartoon: none, keep.

**Step 2: run it.**

```bash
uv run python research/verification/2026-12-01-traced-outline/compare_drop_keep_bytes.py "$BASE" C:/Users/arikt/AppData/Local/Temp/tdmg-bytes-trace
```

Expected: `compared N files against BASE: 0 differ`, exit 0. Any difference is a bug: find it with a failing test before changing code.

**Step 3: library entry.** Run:

```bash
uv run tdmg library verify roadie-drop --slicer-dir artifacts/tools/orcaslicer-2.5.0 --prusaslicer-dir artifacts/tools/prusaslicer-2.9.7
```

Expected: identical, exit 0.

**Step 4: commit** the script, with the message "Traced outline Task 7: drop, keep, widen and gap byte-identical to BASE". The output folder stays outside the repo.

**Done (2026-12-01):** 938240e. "compared 213 files against c7c72b2: 0 differ";
`library verify roadie-drop`: identical, exit 0.

---

### Task 8: trace on the real job (scratch, read-only from `jobs/`)

**Files:** create `research/verification/2026-12-01-traced-outline/measure_trace.py` and add an addendum to that folder's `README.md`. Append only: do not change existing text, because the rule cites its lines.

1. **The script** takes `JOB OUT_DIR [EXTRACT]`. It must not write into `jobs/`. It:
   - copies `jobs/NAME/select/` to `OUT_DIR`;
   - runs `make_colors` with `outlines: trace`, the job's `outline_color: [1]`, width 60 and `extract` (default 6; also run 4, as `v2.py` did);
   - rebuilds the traced fine map through `verify_colors`, `smooth_labels`, `model_region` and `traced_fine`;
   - measures, at fine scale, with the README's definitions against the source's dark pixels (r+g+b < 300, g ≥ r − 5, inside the mask; nearest-upsampled):
     - **missing**: ridge points at least 2 source px deep with no line within 1 source px;
     - **bleed**: line more than e + 2 source px from a dark pixel;
     - **line pixels removed by cleanup**: `Traced` counts;
   - writes the times of the colors stage and of `traced_fine`, and crops (source | traced) at the README's centres (990,400), (1230,700) and (1064,1010) as PNGs in `OUT_DIR` (outside the repo).
2. **Run it**, look at the crops and compare with the README's table (W 0.5: missing 0 / 9, bleed about 2–5 k per crop).
3. **README addendum** ("Addendum, built (date)"): the commit, the settings, the numbers, the times and e (1.27 px against `v2.py`'s 1.37). It says that only the line is painted (question 2), whether the look matches the prototype's, and the time per stage (question 12).
4. **Stop and report to the controller** with crop paths. If the look clearly differs from `v2.py`'s (missing or bleed several times the README's) or the time is too long, the controller asks the owner before Task 9.

**Commit** the script and the README addendum, with the message "Traced outline Task 8: measured on roadie-holiday-ornament".

**Done (2026-12-02):** 9d4bb3a. The stop condition was hit: with w at the median of the
traced line (12.5 px at `extract: 4`), e was 0.12 px and the cleanup removed the hat's
thinner lines (hat crop: 23,265 of 106,336 points missing). The owner chose to set the
growth from the thinnest 5% of the traced line, with 4 extracted colors: "1) yes.
Proceed to 2-7". New rule `color.outline.trace_width_percentile` (5, hypothesis,
untested), in the colors identity and the trace block (`width_percentile`); the method is
`traced-outline/2`. Built and measured on the job (`extract: 4`): w = 10.0 px, e =
1.367 px (the approved prototype's 1.37 px), no line point missing; the colors stage about
2 minutes; the 3 mm model builds in about 4.5 minutes, peak about 3 GB, NOT CERTIFIED
before slicing (F6.slicer UNKNOWN, F3.thin_regions UNKNOWN on all 4 bodies, information
only). With 6 colors, the brown fringe stays as a 5th color and the plan is not ready;
with it merged into red, the 3 mm build was refused for pinch points (a known issue, not
pursued). The numbers and times are in the evidence README's addendum; it also records
that only the line is painted (question 2). drop, keep, widen and gap byte-identical
to c7c72b2 (213 files); full suite 4125 passed before the review fixes, and the 617
affected tests after.

---

### Task 9: hole placement as pure functions (`src/tdmg/hanging_hole.py`)

**Files:** create `src/tdmg/hanging_hole.py` and `tests/test_hanging_hole.py`.

**API:**

```python
HOLE_METHOD = "balance-vertical/1"
WALL_RULE = "fdm.wall.min_thickness"
HOLE_RULE = "fdm.hole.min_diameter"
# A regular polygon of HOLE_SEGMENTS sides, the circle tdmg.flat's buffers draw
# (4 x QUAD_SEGS), as tdmg.calibration_strip's label holes. An approximation setting.
HOLE_SEGMENTS = 4 * QUAD_SEGS
BISECT_STEPS = 60   # bisection steps for largest_fitting_diameter: numerical, not a threshold

class HoleError(ValueError):
    def __init__(self, message, largest_mm=None): ...

@dataclass(frozen=True, eq=False)
class HolePlacement:
    diameter_mm: float; centre_mm: tuple[float, float]; balance_mm: tuple[float, float]
    apothem_mm: float; circumradius_mm: float; polygon: Polygon
    needed_mm: float      # centre-to-edge distance required
    clearance_mm: float   # measured: distance(polygon, S.boundary)

def check_hole_mm(value, rules) -> float          # finite, not bool, >= fdm.hole.min_diameter
def hole_polygon(centre, apothem) -> Polygon      # regular HOLE_SEGMENTS-gon, inscribed radius apothem
def place_hole(silhouette, diameter_mm, *, wall_mm, grid_mm) -> HolePlacement
def largest_fitting_diameter(silhouette, *, wall_mm, grid_mm) -> float
```

**The method:**
- The balance point is `silhouette.centroid` (the area centroid of S, in model mm).
- The line is `x = bx`, with image up being +y in model mm (`to_model` flips y).
- `snap = snap_move_mm(grid_mm)` and `vd = vertex_dist([silhouette])`.
- `apothem = d/2 + snap + vd`, so the gridded hole holds the circle of diameter d, as in `calibration_strip._layout`.
- `R = apothem / cos(pi / HOLE_SEGMENTS)`.
- `needed = R + wall + snap + vd`. The hole's snapped edge is within R + snap of the centre, and S's snapped edge moves inward by at most snap.
- `E = silhouette.buffer(-needed / cos(pi / (4 * QUAD_SEGS)), quad_segs=QUAD_SEGS)`. It is contained in {p : dist(p, ∂S) ≥ needed, p ∈ S}, by the same chord argument as `color_slicing`'s reach (question 11).
- `hits = E ∩ LineString([(bx, miny − 1), (bx, maxy + 1)])`; the centre y is the largest y of `hits`.
- Refuse (`HoleError`, with `largest_mm` set):
  - when the vertical line does not cross S;
  - when `hits` is empty: "a {d:g} mm hole does not fit on the vertical through the balance point (x = {bx:.2f} mm) with {wall:g} mm (fdm.wall.min_thickness) to the edge; the largest that fits there is {largest:.2f} mm" (or "no hole of at least fdm.hole.min_diameter fits there");
  - when `cy <= by` (question 9).
- Then measure: `clearance = distance(polygon, S.boundary)`. Assert that the centre is inside S and `clearance ≥ wall`; failing either is a bug, so raise `RuntimeError`.
- `largest_fitting_diameter`: bisection with `BISECT_STEPS` steps on d in [0, 2 × the longest vertical chord of S at x = bx], using the same fit test (`hits` non-empty), ignoring the above-the-balance-point test. It returns the largest d that fits, or 0.0.

**Step 1: failing tests:**

```python
"""tdmg.hanging_hole (docs/plans/2026-12-01-traced-outline-and-hole.md, Task 9)."""
import math

import pytest
import shapely

from tdmg.color_geometry import snap_move_mm, storage_grid_mm
from tdmg.flat import QUAD_SEGS
from tdmg.hanging_hole import (HOLE_SEGMENTS, HoleError, check_hole_mm, hole_polygon,
                               largest_fitting_diameter, place_hole)
from tdmg.rules import load_rules

RULES = load_rules()
WALL = RULES["fdm.wall.min_thickness"].default
CHORD = 1 / math.cos(math.pi / (4 * QUAD_SEGS))


def grid(s):
    return storage_grid_mm(float(max(abs(v) for v in s.bounds)))


def test_a_rectangle_puts_the_hole_at_the_top_on_the_centre_line():
    s = shapely.box(0, 0, 40, 60)
    h = place_hole(s, 5.0, wall_mm=WALL, grid_mm=grid(s))
    assert h.balance_mm == pytest.approx((20, 30))
    assert h.centre_mm[0] == pytest.approx(20, abs=1e-12)
    assert 60 - h.needed_mm * CHORD - 1e-9 <= h.centre_mm[1] <= 60 - h.needed_mm + 1e-9
    assert h.clearance_mm >= WALL
    assert h.polygon.contains(shapely.Point(h.centre_mm).buffer(2.5, quad_segs=64))
    assert len(h.polygon.exterior.coords) == HOLE_SEGMENTS + 1


def test_a_neck_too_narrow_above_moves_the_hole_down_into_the_wide_part():
    # A wide body (0..40 x 0..50) with a 4 mm wide stem up to y = 70 on the centre line.
    s = shapely.union_all([shapely.box(0, 0, 40, 50), shapely.box(18, 50, 22, 70)])
    h = place_hole(s, 5.0, wall_mm=WALL, grid_mm=grid(s))
    assert h.centre_mm[1] < 50 and h.centre_mm[1] > h.balance_mm[1]


def test_the_balance_point_may_lie_outside_the_model():
    # A ring: its centroid is in the hole; the vertical crosses the ring's top.
    s = shapely.Point(0, 0).buffer(30, quad_segs=32).difference(
        shapely.Point(0, 0).buffer(20, quad_segs=32))
    h = place_hole(s, 5.0, wall_mm=WALL, grid_mm=grid(s))
    assert not s.contains(shapely.Point(h.balance_mm))
    assert 20 < h.centre_mm[1] < 30


def test_no_fit_names_the_largest_diameter_that_fits():
    s = shapely.box(0, 0, 4, 60)          # 4 mm wide: d + 2 wall <= 4 -> about 2.2 mm
    with pytest.raises(HoleError, match="largest that fits there is 2.1") as e:
        place_hole(s, 5.0, wall_mm=WALL, grid_mm=grid(s))
    big = e.value.largest_mm
    place_hole(s, big, wall_mm=WALL, grid_mm=grid(s))
    with pytest.raises(HoleError):
        place_hole(s, big + 0.02, wall_mm=WALL, grid_mm=grid(s))
    assert big == pytest.approx(largest_fitting_diameter(s, wall_mm=WALL, grid_mm=grid(s)))


def test_a_hole_that_fits_only_below_the_balance_point_is_refused():
    # An upside-down T: a thin tall stem over a wide heavy foot.
    s = shapely.union_all([shapely.box(0, 0, 60, 20), shapely.box(28, 20, 32, 80)])
    with pytest.raises(HoleError, match="not above the balance point"):
        place_hole(s, 5.0, wall_mm=WALL, grid_mm=grid(s))


def test_a_vertical_that_misses_the_model_is_refused():
    s = shapely.union_all([shapely.box(0, 0, 10, 10), shapely.box(30, 0, 40, 10)])
    with pytest.raises(HoleError, match="does not cross the model"):
        place_hole(s, 3.0, wall_mm=WALL, grid_mm=grid(s))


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
```

The constant 2.1 in the match assumes the margins are tiny (grid about 1e-6 mm). If the exact value is 2.19…, match "2.1" still holds; adjust only if the formula gives otherwise, and record why in the test.

**Step 2:** run `uv run pytest tests/test_hanging_hole.py -q`. Expected: FAIL with `ModuleNotFoundError`.

**Step 3: implement** as above. `check_hole_mm` uses `rules[HOLE_RULE].default`; its message names `colored_flat.hole_mm` and the rule.

**Step 4:** run `uv run pytest tests/test_hanging_hole.py -q` and `uv run ruff check .`. Expected: PASS.

**Step 5: commit** with the message "Hanging hole Task 9: place_hole on the vertical through the balance point".

**Done (2026-12-02):** 21201d7. Built differently from the method above (see "Changed
while building Task 9" near the top): the highest valid centre is computed exactly, from
closed-form intervals on the vertical, one per boundary segment, not from a negative
buffer; the margin is `needed = R + wall + 2 x snap + vd`. The no-fit message names the
largest diameter that fits, rounded down to 2 decimals, and never names one below
`fdm.hole.min_diameter` ("no hole of at least 2 mm (fdm.hole.min_diameter) fits there").
On `roadie-holiday-ornament` at 60 mm, a 5 mm hole centres at source px (1107.1, 427.2),
with 0.910 mm of plastic to the edge; the largest that fits is 8.40 mm.

---

### Task 10: the `hole_mm` setting (job, CLI and command)

**Files:**
- `src/tdmg/jobs.py`:
  - `STAGE_FIELDS["colored_flat"]["hole_mm"] = _real(limit=_hole_limit)`, where `_hole_limit(v)` calls `check_hole_mm(v, load_rules())` and turns `HoleError` into the job error the module uses.
  - `ADDED_FIELDS["colored_flat"] = ("hole_mm",)`.
  - The comment cites this plan.
- `src/tdmg/job_runner.py`: `_run_colored_flat` passes `hole_mm=p["hole_mm"]`; update the module docstring's colored_flat line.
- `src/tdmg/colored_flat.py`: `make_colored_flat(..., hole_mm=None)` validates with `check_hole_mm` before anything is written (`ColoredFlatError`). The build comes in Task 11; this task only adds the parameter, which is accepted and ignored.
- `src/tdmg/cli.py`:
  - `flat` gains `--hole-mm` with this help: "With --colors only: a round through-hole of this diameter (mm) for hanging, on the vertical through the balance point, as high as it fits with fdm.wall.min_thickness to the edge; at least fdm.hole.min_diameter. No default."
  - It is refused without `--colors` (exit 2, "--hole-mm needs --colors").
  - The help lines stay short (an existing test checks this).
- Tests: `tests/test_jobs.py`, `tests/test_job_runner.py`, `tests/test_colored_flat.py` (CLI).

**Step 1: failing tests:**

```python
# tests/test_jobs.py
def test_colored_flat_has_the_hole_setting(base):
    assert base["stages"]["colored_flat"]["hole_mm"] is None
    assert STAGE_FIELDS["colored_flat"]["hole_mm"].real
    validate_job(_set(base, "stages.colored_flat.hole_mm", 5.0))
    with pytest.raises(JobError, match="fdm.hole.min_diameter"):
        validate_job(_set(base, "stages.colored_flat.hole_mm", 1.5))


def test_a_job_written_before_the_hole_setting_still_loads(base):
    old = dump_job(base).decode()
    line = "    hole_mm: null\n"
    assert old.count(line) == 1
    job = parse_job(old.replace(line, "").encode())
    assert job == base and dump_job(job) == dump_job(base)
```

In `tests/test_colored_flat.py`:

```python
def test_cli_hole_mm_needs_colors(plan, tmp_path):
    sel = plan[0]
    r = runner.invoke(app, ["flat", str(sel), "--width-mm", "60", "--thickness-mm", "3",
                            "--out", str(tmp_path / "o"), "--hole-mm", "5"])
    assert r.exit_code == 2 and "--hole-mm needs --colors" in _plain(r.output)
    assert not (tmp_path / "o").exists()


def test_a_hole_below_the_rule_is_refused_before_writing(plan, tmp_path):
    sel, colors, _ = plan
    with pytest.raises(ColoredFlatError, match="fdm.hole.min_diameter"):
        make_colored_flat(sel, colors, tmp_path / "o", thickness_mm=3.0, hole_mm=1.0)
    assert not (tmp_path / "o").exists()
```

In `tests/test_job_runner.py`, follow the existing pattern that checks `_run_colored_flat`'s arguments (monkeypatch `make_colored_flat` and assert `hole_mm` is passed).

**Step 2:** run the three files with `-k hole`. Expected: FAIL.

**Step 3: implement.** The library job.yaml test (`test_the_library_job_yaml_still_loads`) must still pass, because `ADDED_FIELDS` handles the missing key.

**Step 4:** run `uv run pytest tests/test_jobs.py tests/test_job_runner.py tests/test_colored_flat.py tests/test_cli.py tests/test_make_print_skill.py -q`. Expected: PASS.

**Step 5: commit** with the message "Hanging hole Task 10: colored_flat.hole_mm, --hole-mm".

**Done (2026-12-02):** f4633a6. A job.yaml without `hole_mm` loads as null (no hole).
Outputs without a hole byte-identical to c7c72b2 (213 files).

---

### Task 11: the hole in the model, the record, the checks, top.png and status

**Files:**
- `src/tdmg/colored_flat.py`:
  - Cut the hole from `region` after the fine map is final (after lines or trace) and before `color_regions`.
  - `hole_checks(...)`.
  - `colored_required_checks(glue_built, hole)`.
  - The record's `hole` block and `identity.params.hole`.
  - The `top_image` legend row.
  - Docstrings.
- `src/tdmg/color_slicing.py`: line ~546 uses `colored_required_checks(glue["built"], "hole" in record)`.
- `src/tdmg/job_runner.py` `_waits`: the print instruction names the hole.
- `src/tdmg/library.py`: card "Size" adds "A hanging hole, D mm (colored.json)." only when present.
- Tests: `tests/test_colored_flat.py`, `tests/test_color_slice.py`, `tests/test_job_runner.py`, `tests/test_library.py` (card text, if a card test exists).

**Build order in `make_colored_flat`:**

```python
_, transform, parts, cleaning = silhouette(...)
region = shapely.union_all(parts)
fine = smooth_labels(...).fine
# lines (widen/gap) or trace, unchanged, on the unholed region
hole = None
if hole_mm is not None:
    g = storage_grid_mm(float(np.abs(shapely.get_coordinates(region)).max()))
    try:
        hole = place_hole(region, hole_mm, wall_mm=wall, grid_mm=g)
    except HoleError as e:
        raise ColoredFlatError(f"the hanging hole: {e}") from None
    region = shapely.difference(region, hole.polygon)
regions = color_regions(fine, ..., region, ...)
cells = color_cells(regions, region, plan.base_index)
if hole is not None and cells.grid_mm != g:
    raise ColoredFlatError("the hole was placed on another grid than the cells'")   # a bug guard
```

**`hole_checks(cells, hole, thickness_mm, rules)`** measures on the built, gridded silhouette `cells.silhouette`:
- The ring is the interior ring of a polygon of `cells.silhouette` whose polygon contains `Point(hole.centre_mm)`. If there is none, both checks FAIL with "the hole is not in the model".
- `F2.hole_diameter`:
  - measured = 2 × distance(centre, ring);
  - threshold = `fdm.hole.min_diameter`;
  - UNKNOWN (measured recorded, note "fdm.hole.min_diameter gives no value for a hole {T:g} mm deep (its conditions: 2 to 6 mm)") when T is outside `rule.conditions["hole_depth_min_mm"]` to `["hole_depth_max_mm"]`;
  - otherwise PASS if measured ≥ threshold.
- `F3.hole_wall`: measured = distance(ring, every other ring of `cells.silhouette`); PASS if ≥ `fdm.wall.min_thickness`.
- Both go into `assembly["ams"]`. `required = colored_required_checks(build_glue, hole is not None)`, which adds `HOLE_CHECKS = frozenset({"F2.hole_diameter", "F3.hole_wall"})` when there is a hole.

**Record `"hole"`** (only when set):

```python
{"method": HOLE_METHOD, "diameter_mm", "segments": HOLE_SEGMENTS, "apothem_mm",
 "circumradius_mm", "centre_mm": [x, y], "centre_px": [x/s + x0, y1 - y/s],
 "balance_point_mm", "balance_point_px", "needed_mm", "clearance_mm",
 "rules": {WALL_RULE: wall, HOLE_RULE: min_d},
 "line": "the vertical through the balance point (the area centroid of the model's outline S), image up",
 "notes": ["cut from the outline after the colors are placed, so every body has it and no outline ring is drawn around it", "holes print slightly undersized; untested on the A1"]}
```

`identity.params["hole"] = {"diameter_mm": d, "segments": HOLE_SEGMENTS, "wall_mm": {"value": wall, "rule": WALL_RULE}, "min_diameter_mm": {"value": min_d, "rule": HOLE_RULE}}`, only when set.

**`top.png`:** the hole shows the background checker, because there are no cells there. Add a row without a swatch: `HOLE_ROW = "hanging hole: {d:g} mm through, centre ({x:.2f}, {y:.2f}) mm, {c:.2f} mm of plastic to the edge (fdm.wall.min_thickness {w:g} mm)"`.

**Status:** in `_waits`, when the colored_flat record has `hole`, append " The model has a {d:g} mm hanging hole ({c:.2f} mm from the edge)." to the "to print" line.

**Step 1: failing tests** (append to `tests/test_colored_flat.py`):

```python
# --- hanging hole (docs/plans/2026-12-01-traced-outline-and-hole.md, Task 11) --------------

@pytest.fixture(scope="module")
def holed(plan, tmp_path_factory):
    sel, colors, _ = plan
    out = tmp_path_factory.mktemp("holed") / "out"
    return make_colored_flat(sel, colors, out, thickness_mm=3.0, hole_mm=5.0), out


def test_the_hole_is_recorded_and_in_the_identity(holed, made):
    rec, _ = holed
    h = rec["hole"]
    assert h["diameter_mm"] == 5.0 and h["clearance_mm"] >= 0.9
    assert h["centre_mm"][1] > h["balance_point_mm"][1]
    assert h["centre_mm"][0] == pytest.approx(h["balance_point_mm"][0], abs=1e-9)
    assert rec["identity"]["params"]["hole"]["diameter_mm"] == 5.0
    assert "hole" not in made[0] and "hole" not in made[0]["identity"]["params"]
    assert rec["colorflat_id"] != made[0]["colorflat_id"]


def test_every_body_has_the_hole_and_the_hole_checks_pass(holed):
    rec, out = holed
    centre = rec["hole"]["centre_mm"]
    for b in rec["bodies"]:
        mesh = trimesh.load(out / b["file"], force="mesh")
        z = (mesh.bounds[0][2] + mesh.bounds[1][2]) / 2
        assert not mesh.contains([[centre[0], centre[1], z]])[0], b["file"]
    checks = {c["id"]: c for c in rec["assembly"]["ams"]}
    assert checks["F2.hole_diameter"]["status"] == "PASS"
    assert checks["F2.hole_diameter"]["measured"] >= 5.0
    assert checks["F3.hole_wall"]["status"] == "PASS"
    assert checks["F3.hole_wall"]["measured"] >= 0.9
    assert {"F2.hole_diameter", "F3.hole_wall"} <= set(rec["required_checks"])


def test_a_hole_outside_the_rules_depth_is_unknown(plan, tmp_path):
    sel, colors, _ = plan
    rec = make_colored_flat(sel, colors, tmp_path / "o", thickness_mm=1.5, hole_mm=5.0)
    checks = {c["id"]: c for c in rec["assembly"]["ams"]}
    assert checks["F2.hole_diameter"]["status"] == "UNKNOWN"
    assert rec["verdict"] == "NOT CERTIFIED"


def test_a_hole_too_big_is_refused_naming_the_largest(plan, tmp_path):
    sel, colors, _ = plan
    with pytest.raises(ColoredFlatError, match="largest that fits there is"):
        make_colored_flat(sel, colors, tmp_path / "o", thickness_mm=3.0, hole_mm=55.0)
    assert not (tmp_path / "o").exists()


def test_top_png_shows_the_hole_as_background(holed):
    rec, out = holed
    col, row = _preview_px(rec["hole"]["centre_mm"], rec["transform"])
    top = _png(out / "top.png")
    assert tuple(top[int(row), int(col)]) in {(112,) * 3, (144,) * 3}   # BACKGROUND_SHADES


def test_slice_accepts_a_holed_record(holed, tmp_path, monkeypatch):
    # As test_slice_takes_a_colored_folder: the required-set check accepts the hole checks.
    ...
```

Write the last test by copying `test_slice_takes_a_colored_folder`'s fake-slicer setup and pointing it at `holed`. In `tests/test_color_slice.py`, add a test that a colored.json whose `hole` block was deleted while its required set still lists the hole checks is refused, and the reverse.

Add one `@pytest.mark.slicer` test that slices `holed` with the pinned OrcaSlicer face up. Assert that `F3.printed_connectivity` PASSes, so the printed hole matches the model.

**Step 2:** run `uv run pytest tests/test_colored_flat.py tests/test_color_slice.py -q -k hole`. Expected: FAIL.

**Step 3: implement** as above. Update the `make_colored_flat` docstring (step 2b: the hole) and the module docstring.

**Step 4:** run:

```bash
uv run pytest tests/test_colored_flat.py tests/test_color_slice.py tests/test_job_runner.py tests/test_library.py -q
TDMG_ORCASLICER_DIR=artifacts/tools/orcaslicer-2.5.0 TDMG_PRUSASLICER_DIR=artifacts/tools/prusaslicer-2.9.7 uv run pytest -m slicer -k hole -q
```

Expected: PASS.

**Step 5: commit** with the message "Hanging hole Task 11: the hole in every body, colored.json, checks, top.png, status".

**Done (2026-12-02):** c56da11. Changed from the text above:
- The status sentence is "The model has a D mm hanging hole (C mm of plastic to the
  edge).", with C the hole block's `clearance_mm`: the plastic between the hole's edge
  and the model's edge (0.910 mm on the job), not the centre's distance (3.41 mm). The
  library card's Size section adds "A hanging hole, D mm (colored.json)."
- `tdmg slice` refuses a hole block with a missing, extra or invalid key, or one that
  disagrees with `identity.params.hole`.
- The slicer test does not assert that the whole model's `F3.printed_connectivity`
  PASSes: on the multicolor test plan it FAILs on the colored-skin layers with or
  without a hole (the known edge-to-edge warning). It checks each tool's
  `F3.printed_connectivity` (PASS) and, on the layers below the skin, that the printed
  parts and holes match the model's one for one, the hole among them.
- The glue plates' verdict does not require the hole checks: nothing checks a glue
  piece's hole edge (an open gap).
- The colors preview (`regions.png`) shows no hole; `top.png` is the first image with it.

On `roadie-holiday-ornament` (traced, `extract: 4`, 3 mm, 5 mm hole): both hole checks
PASS; the verdict before slicing is NOT CERTIFIED (F6.slicer UNKNOWN; F3.thin_regions
UNKNOWN on all 4 bodies, information only). Full suite 4207 passed before the review
fixes; the affected tests and the slicer hole test after. Outputs without a hole
byte-identical to c7c72b2 (213 files).

---

### Task 12: the whole suite and byte identity again

1. Run `uv run ruff check .` and `uv run pytest -q`. Expected: all pass, with the pass count above Task 0's.
2. Run the slicer tests: `TDMG_ORCASLICER_DIR=... TDMG_PRUSASLICER_DIR=... uv run pytest -m slicer -q`.
3. Run `compare_drop_keep_bytes.py "$BASE" <new out dir>`. Expected: 0 differ. This covers colored_flat with no hole.
4. Run `uv run tdmg library verify roadie-drop --slicer-dir artifacts/tools/orcaslicer-2.5.0 --prusaslicer-dir artifacts/tools/prusaslicer-2.9.7`. Expected: identical, exit 0.
5. Run `CI=true GITHUB_ACTIONS=true uv run pytest tests/test_cli.py tests/test_colored_flat.py -q -k "hole or trace"` (Rich output under CI).

No commit unless something is fixed (each fix starts with a failing test).

**Done (2026-12-02), at c56da11, nothing fixed:**
- `ruff check .`: clean. `pytest -q`: 4218 passed, 16 skipped.
- Slicer tests (`-m slicer`, both pinned slicers): 10 passed.
- `compare_drop_keep_bytes.py c7c72b2`: 213 files compared, 0 differ.
- CI mode (`CI=true GITHUB_ACTIONS=true`, `-k "hole or trace"` in `test_cli.py` and
  `test_colored_flat.py`): 32 passed.
- `library verify roadie-drop`: not identical. Only `slice.json` differs, because it
  records `environment.platform`, and the PC's Windows build changed from 10.0.26200 to
  10.0.26300 (an OS update since Task 7). That field is not treated as volatile. This is
  an open question for `docs/STATUS.md`, not a code regression.

---

### Task 13: docs, skill and generated docs

**Files:**
- `docs/guide/pipeline-and-gate.md`:
  - "Color plans": `outlines: trace`, the trace step after smoothing, the `tdmg.colors/6` record and its `trace` block, the appended line entry, and the refusals.
  - "Colored bodies": the traced line as an inlay, no glue, the hole, its record, `F2.hole_diameter` and `F3.hole_wall`, and their depth condition.
  - "Slicing a colored folder": the inherited hole checks.
- `docs/print-types/attributes/color-multi.md`: keep the template headings. Pipeline specifics item 5 (outlines) adds trace; Parameters; Failure modes (soft JPEG borders: keep misplaces, trace traces); Required checks; Evidence (the README and rule); Open gaps (printing a 0.5 mm black line untested; trace on photos untested).
- `docs/print-types/attributes/geometry-flat.md`: Parameters (`colored_flat.hole_mm`, R2 only for now; R1 keychain loop not built); Required checks (the two hole checks); Open gaps (undersized holes on the A1 untested; how level it hangs untested).
- `docs/design/color.md` and `docs/design/flat.md`: the standing decisions, with the owner's words and dates from the designs:
  - trace is a style choice, and a trace plan has no glue;
  - the hole is plain and on the balance vertical, with no default diameter;
  - questions 1, 3, 5, 6, 9 and 10 as decided.
- `.claude/skills/make-print/SKILL.md`:
  - **Step 6:** replace "Planned: `colors.outlines=trace` … Not built yet." with how to offer it: when to offer it; `uv run tdmg job set NAME colors.outlines=trace` with `colors.outline_color` naming the line's extraction number; what `regions.png` shows (the traced line row); that a plan with a traced line has no glue version; and what to check in crops (missing and bleed with `measure_trace.py`).
  - **Step 6.6 (thickness):** for an ornament or anything that hangs, ask for the hole's diameter, with no default (string or wire about 3 mm, ribbon about 5 mm, as the owner was asked), then run `uv run tdmg job set NAME colored_flat.hole_mm=5`. Say that the hole goes through the balance point's vertical, as high as it fits; that the build stops and names the largest that fits when it does not; and that a thickness outside 2–6 mm makes `F2.hole_diameter` UNKNOWN.
  - **Step 7:** show `top.png` and point at the hole.
  - **Step 8:** the status's print line names the hole.
  - `tests/test_make_print_skill.py` checks every `job set` line and STAGE.KEY.
- Mark both designs built: a **Status** line with the commits.
- `docs/plans/2026-12-01-traced-outline-and-hole.md`: "Done" notes per task.

Then run:

```bash
uv run python scripts/gen_docs.py
uv run python scripts/evidence_inventory.py
uv run pytest tests/test_docs.py tests/test_doclint.py tests/test_make_print_skill.py tests/test_rules.py tests/test_evidence_inventory.py -q
uv run python scripts/gen_docs.py --check && uv run python scripts/evidence_inventory.py --check
```

The controller updates `docs/STATUS.md` (item 11, next steps), then runs `evidence_inventory.py` again after STATUS has settled.

**Commit** with the message "Traced outline and hole Task 13: docs, skill, designs marked built".

**Done (2026-12-02):** this commit. The guide's three sections, both attribute pages, the
two design notes, the make-print skill (steps 6 to 8), both designs marked built, and
these notes. Pipeline specifics item 2 of `color-multi.md` (not item 5) is the outlines
step. `docs/STATUS.md` is the controller's.

---

### Task 14: Codex review

**Files:** create `research/reviews/2026-12-01-traced-outline-and-hole/` with `prompt-*.md`, `codex-review-*.txt` (verbatim) and `README.md`, laid out as `research/reviews/2026-11-23-gap-lines/README.md` is.

1. Write `prompt-traced-outline-and-hole.md`. It covers:
   - the diff `$BASE..HEAD`, the two designs, this plan and the questions;
   - what to look for: the preview equalling the build; byte identity of drop, keep, widen, gap and no-hole; the appended palette entry and verify's count-0 rule; tamper paths (a deleted `trace` or `hole` block, an edited `required_checks`); the `place_hole` geometry bounds (chord, snap, `vertex_dist`); the depth-condition UNKNOWN; and memory and time at the job's size.
2. Run:

   ```bash
   codex exec --sandbox read-only --ephemeral -C C:/Users/arikt/documents/github/three-d-model-generation- -o research/reviews/2026-12-01-traced-outline-and-hole/codex-review-traced-outline-and-hole.txt "$(cat research/reviews/2026-12-01-traced-outline-and-hole/prompt-traced-outline-and-hole.md)" < /dev/null
   ```

3. For each finding:
   - verify it against the source;
   - reproduce it with a test that fails before the fix;
   - fix it, then run `ruff`, the suite, `-m slicer`, `compare_drop_keep_bytes.py` and `library verify roadie-drop`;
   - record the handling in the README table (# | Severity | Finding | Handling).

   Run further rounds for the fixes, as gap-lines did.
4. **Commit** the review folder and the fixes, with the message "Traced outline and hole Task 14: Codex review".

---

### Task 15: rerun `roadie-holiday-ornament` with the owner

The controller does this task, not a subagent. Follow the make-print skill.

1. Set the outline and run:

   ```bash
   uv run tdmg job set roadie-holiday-ornament colors.outlines=trace
   uv run tdmg job run roadie-holiday-ornament --slicer-dir artifacts/tools/orcaslicer-2.5.0 --prusaslicer-dir artifacts/tools/prusaslicer-2.9.7
   ```

   `outline_color: [1]` stays. If Task 8 showed `extract: 4` looks closer to the approved prototype, also set `colors.extract=4` and check the new index of the dark green in `regions.png` before setting `colors.outline_color`.
2. Show the owner `jobs/roadie-holiday-ornament/colors/regions.png` (absolute path) and Task 8's crops at the hat, beak and feathers. Report missing and bleed from `measure_trace.py`, and say what is lost (the pointed red feather and tail tips become line).
3. When the owner says the colors are right, record their words:

   ```bash
   MSYS_NO_PATHCONV=1 uv run tdmg job confirm roadie-holiday-ornament --subject colors --owner-said 'THEIR EXACT WORDS' --prusaslicer-dir artifacts/tools/prusaslicer-2.9.7
   ```

4. Ask for the thickness (mention question 8's 2–6 mm range for the hole check), then set both values and run:

   ```bash
   uv run tdmg job set roadie-holiday-ornament colored_flat.thickness_mm=T colored_flat.hole_mm=5
   uv run tdmg job run roadie-holiday-ornament --slicer-dir artifacts/tools/orcaslicer-2.5.0 --prusaslicer-dir artifacts/tools/prusaslicer-2.9.7
   uv run tdmg job status roadie-holiday-ornament --prusaslicer-dir artifacts/tools/prusaslicer-2.9.7
   ```

5. Show `colored_flat/top.png`: the hole in the hat. The design measured the centre at y ≈ 425 px, 3.41 mm from the edge (the centre's distance); compare `colored.json`'s `hole.centre_px` and `needed_mm` (also a centre distance). `clearance_mm` is the plastic between the hole's edge and the model's edge (about 0.91 mm on this job), which the owner sees in the status. The colors preview (`regions.png`) shows no hole: the hole is cut after the colors, so `top.png` is the first image with it.
6. Explain the verdict per face, including the known keep-like face-down issue in STATUS, and the print instructions with the hole.
7. If the owner prints later, follow skill step 9. Update `docs/STATUS.md` (controller).

---

### Critical Files for Implementation
- C:\Users\arikt\documents\github\three-d-model-generation-\src\tdmg\colors.py
- C:\Users\arikt\documents\github\three-d-model-generation-\src\tdmg\colors_verify.py
- C:\Users\arikt\documents\github\three-d-model-generation-\src\tdmg\colored_flat.py
- C:\Users\arikt\documents\github\three-d-model-generation-\src\tdmg\color_plan.py
