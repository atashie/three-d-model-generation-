# C2 One body per filament

## What it is

The print uses several filaments. Each color is a separate body, and the slicer gives
each body its own filament. On a flat print (G1) the plan is:
- a base of one color at full thickness;
- one thin inlay body per other color in the top skin (the design is in
  [the R2 color design](../../plans/2026-11-11-color-design.md)).

The same color plan serves two routes:
- **AMS:** one print. The A1 changes filament where the colors meet.
- **Glue:** the base has shallow pockets. Each color is printed separately and glued
  into its pocket.

**Status (2026-11-16):** steps 1 to 4 are done. Step 5 (prints): part 1, the test
strips, is closed (the skin strip was printed and calibrated; the owner skipped the
clearance strip). Part 2, prints of owner plans, has begun.
- `tdmg colors` turns a selection into a reviewed color plan (step 1).
- `tdmg flat --colors` turns a ready plan into gated STL bodies for both routes
  (step 2), and writes the AMS bodies as one multicolor `model.3mf` (step 3).
- `tdmg slice` slices the AMS version with the pinned OrcaSlicer, each color on its own
  filament, both faces by default with face down preferred when PRINTABLE (since
  2026-11-16), and checks the G-code against the bodies. It also
  slices each glue plate (step 4; see the
  [pipeline guide](../../guide/pipeline-and-gate.md)).
- `tdmg strip OUT` makes two calibration prints for two of this page's rules (step 5,
  part 1; [the test strip plan](../../plans/2026-11-14-test-strip.md)). The first AMS and
  glue prints of an owner plan are part 2.
- `thin_lines` (built 2026-11-19 to 2026-11-30): thin lines drawn inside one color are
  removed (the default), widened, or cut as grooves (`gap`). See Pipeline specifics,
  step 6.
- `outlines: trace` (built 2026-12-01 to 2026-12-02): a drawn outline along every color
  border, in a JPEG or a generated image, is traced from the image on the fine map and
  grown evenly, so that a line at the 5th percentile of its width reaches
  `outline_width_mm`; thinner parts stay thinner. Where the line runs along the model's
  outer edge it is widened inward to at least `color.outline.trace_edge_width` (0.55
  mm; added 2026-12-02). See Pipeline specifics, step 2.
- A hanging hole (`colored_flat.hole_mm`, built 2026-12-02): a round hole through the
  model, on the vertical through its balance point. See step 2, the bodies.

On the owner's four plans, face up is PRINTABLE, with warnings. One owner plan has been
printed on the AMS, from Bambu Studio's own slice: Roadie, outline dropped, smeared face
up and good face down by the owner's eye (2026-11-15/16,
`research/verification/2026-11-15-first-ams-print/README.md`; nothing measured). Oddie
has not been printed. A second plan, `roadie-thanksgiving` with `thin_lines: widen` at
0.41 mm, was printed face up from Bambu Studio on 2026-11-22: the thin red lines did not
print, and a dark groove was left in their place, which the owner liked as a border
(`research/verification/2026-11-22-thin-line-print/README.md`).

## When to use / when not to

- **Use** for images with a few flat colors, such as cartoons, logos and badges.
- **Use with care** for images with shading or gradients. Shades of one color become
  separate colors, and the owner must choose which to merge. The preview shows the
  likely pairs.
- **Do not use** for photos. Color reduction to 4 colors does not keep a photo's look.
- **Do not use** when the shape matters more than color. Use C1.

## Pipeline specifics

S6 (color) is done by `tdmg colors SELECTION_DIR --width-mm W --out DIR`, before any
geometry. The steps, all deterministic:

1. **Extract** `extract` colors (default 6) inside the mask, with k-means in CIELAB.
2. **Outlines:** a color made mostly of thin lines is the outline family.
   - `outlines: drop` (default) gives its pixels to the nearest other color. Wide dark
     areas, such as a pupil, stay.
   - `outlines: keep` redraws the drawing's own lines as one even band of
     `outline_width_mm`, plus a band along the outer edge.
   - `outlines: trace` gives the outline's pixels away as `drop` does, then traces the
     line from the image after smoothing (step 5), on the fine map: the cutout is blurred
     (`color.outline.trace_blur_px`) and upsampled, and each fine pixel inside the model
     takes the nearest final color or the line color. Every part of the line grows by
     the same amount e on each side. e is set so that a line of width w, the traced
     line's own width at the 5th percentile (`color.outline.trace_width_percentile`),
     reaches `outline_width_mm` (e is 0 if w is already that wide). Parts drawn thinner
     than w stay thinner than `outline_width_mm`. The growth stops at the model's
     outline, so along the outer edge the line grows inward only; wherever the line
     touches the outer edge it is widened inward to at least
     `color.outline.trace_edge_width` (0.55 mm), measured from the edge, without
     spreading along the edge into a neighbouring color (at 0.40 to 0.45 mm wide there,
     OrcaSlicer printed no bead on `roadie-holiday-ornament`). Then every color is opened at
     `flat.sliver.opening_width` on the fine map: a line part still narrower than that
     is removed, and a color strip narrower than that between two lines becomes line.
     The line color is a palette color: an existing final color with the core's color,
     or an entry added at the end with no pixel in `labels.png`. `trace` is refused with
     `thin_lines: widen` or `gap`, and when there is no outline family or no line to
     trace.
3. **Merges:** the owner's `merge: [[from, into], ...]`, by the extraction index shown
   in the preview. Likely shade pairs are flagged, never merged automatically.
4. **Cleanup:** regions too thin or too small to print go to a neighbour color, as R1
   does for the outline.
5. **Smoothing:** all region borders are smoothed together, so neighbours cannot gap or
   overlap (`edges: smooth | furry | exact`).
6. **Thin drawn lines** (`thin_lines: remove | widen | gap`, a config-file key; in a job,
   `colors.thin_lines`). This is for a thin line drawn inside one other color, such as
   the red lines on `roadie-thanksgiving`'s brown turkey, which is narrower than
   cleanup's floor (`flat.sliver.opening_width`, 0.4 mm).
   - `remove` (the default): cleanup removes the line (step 4), and the color around it
     fills its place.
   - `widen`: the line is drawn in its own color at `line_width_mm` (default
     `color.lines.width`, 0.41 mm, which must be above the 0.4 mm floor). **A colored
     line this thin is not expected to print:** on the owner's print at 0.41 mm it came
     out as an open, dark groove, not a red line
     (`research/verification/2026-11-22-thin-line-print/README.md`).
   - `gap`: the line is cut out of the colored skin as an empty groove `gap_width_mm`
     wide (default `color.lines.gap_width`, 0.41 mm; any width above 0), skin-deep, with
     the base below. Nothing is printed in the groove, so the groove is the border line.
     **This is the way to get a border line**: it is what the print showed, and the owner
     liked it as a border.

   Both modes find the lines on the extracted colors (before steps 2 to 4), with the six
   `color.lines.*` detection rules, at the mode's width, so the width also sets which
   lines are found. They draw or cut them after cleanup and smoothing, on the smoothed
   fine map, so cleanup does not erase them. Each mode records only its own width key; a
   width key set for another mode is accepted, left out of the record, and named in a
   `note:` line ("... is set but unused ..."). The preview draws widened lines in their
   color and grooves in magenta (a display color only), each with a legend row; under
   `gap`, a color used only by the lines leaves the palette.

Outputs: `labels.png` (the region map), `regions.png` (the preview) and `colors.json`
(the record, with `colors_id`). When more colors remain than `colors` (default 4, the
AMS lite's slots), the plan is written as not ready, and the command exits 1. A plan that
is not ready cannot be built. The settings come from flags, then a YAML config file, then
the rules; see the [pipeline guide](../../guide/pipeline-and-gate.md). A `widen` or
`gap` plan's record is `tdmg.colors/5`, with a `lines` block: each line found, its color
and host, its ridge (centre line), and `drawn` (widen) or `cut` (gap, with `mode:
"gap"`), with the reason when not. A `remove` plan's record stays `tdmg.colors/4`, byte
for byte as before the setting existed. A `trace` plan's record is `tdmg.colors/6`, with
a `trace` block (method `traced-outline/3`): the line's color and palette index, w
(`traced_width_px`, `traced_width_mm`, `width_percentile`), W, the growth (`grow_px`,
`grow_mm`), the blur, the opening and the edge width (`edge_width_mm`,
`edge_width_px`). Its `regions.png` shows the traced line, exactly as
it is built, with a legend row; `labels.png` is the drop plan's map, without the line.

**Step 2, the bodies:** `tdmg flat SELECTION_DIR --colors COLORS_DIR --thickness-mm T
--out DIR` (design: [the step 2 plan](../../plans/2026-11-12-color-geometry.md)). It first
checks the plan with `tdmg.colors_verify.verify_colors` against the same selection folder.
The silhouette is R1's, made by the same code and clipped to the image box.

- **AMS:** a base body of the base color over the whole silhouette, and one inlay body
  per other color in the top `color.skin.depth_mm` (0.6 mm). The inlays are exactly the
  approved preview: the plan's smoothed regions inside the smoothed silhouette, with no
  further cleaning (owner decision "Match preview", 2026-11-12). Thin parts are reported,
  not removed.
- **Glue:** a base with a pocket `color.skin.depth_mm` deep for each glue region, and per
  color the pieces: each is its pocket shrunk by `color.glue.clearance_mm` on every side,
  as thick as the pocket, and placed where it sits in the model.
  - A region with no shrunk piece of at least `color.glue.min_piece_side_mm` squared
    (4 mm²) is folded into the neighbour with the longest shared boundary. Folding
    repeats until nothing changes. A region folded into the base has no pocket.
  - In the regions that stay, smaller pieces are dropped too, and the pocket area that no
    kept piece needs becomes base color, so no pocket is empty (owner decision "Fold small
    pieces too", 2026-11-12). This leftover area is reported per color.
- **No glue version for a drawn outline:** a plan made with `outlines: keep` and an
  outline color draws an outline band, and the plan does not record which outline-color
  pixels are the band. Such a plan gets the AMS version only. For a glue print, make the
  plan with `outlines: drop` (owner decision, 2026-11-12: a kept outline "would be
  unrealistic to glue on").
- **Thin drawn lines:** the plan's lines are drawn (`widen`) or cut (`gap`) on the
  model's own fine map after smoothing, at the plan's width on the model's scale. A
  widened line is part of its color's body. A groove gets the base body up to
  T − `color.skin.depth_mm` and nothing above, so it is open to the top. A model with a
  drawn line or a groove gets the AMS version only; for a glue print, use `thin_lines:
  remove`. `colored.json`'s `lines` block gives each line's or groove's centre line in
  model mm (`centre_lines`), which `tdmg slice` measures (step 4), and `top.png` shows
  grooves in magenta.
- **A traced outline** (`outlines: trace`): the line is traced again on the model's fine
  map by the same call as the preview, on the same inputs, so the model has exactly the
  line `regions.png` shows. The line is an ordinary inlay in its color. A trace plan gets
  the AMS version only: a traced outline is unrealistic to glue on, as a kept one is.
  `colored.json`'s `trace` block gives the line's color, w, the growth, the edge width
  and the trace's pixel counts (`edge_px`: made line at the outer edge).
- **A hanging hole** (`--hole-mm D`, or `colored_flat.hole_mm` in a job; no default): a
  round through-hole of diameter D on the vertical line through the balance point (the
  area centroid of the model's outline), as high as it fits with
  `fdm.wall.min_thickness` of plastic to every edge. It is cut after the colors are
  placed, so every body has it and no outline ring is drawn around it. Then the colors
  at its rim are cleaned again with the hole counted as outside (`tdmg.hole_rim`): a
  color strip at the rim narrower than the larger of `flat.sliver.opening_width` and
  `color.outline.trace_edge_width` (0.55 mm) and touching the hole takes its
  neighbours' colors (then the ring beside the rim is cleaned once at
  `flat.sliver.opening_width`), and under `trace` a traced line meeting the rim is first
  widened to the edge width. Only pixels near the hole change. If the cleanup would leave
  a new color piece that a 0.4 mm opening removes whole or splits, the build stops
  ("try another hole diameter"). If the hole does not
  fit, nothing is written, and the message names the largest diameter that fits. It is
  recorded in `colored.json` (`hole`, with its `rim`) and shown in `top.png` (not in
  `regions.png`).
  Details: [G1 flat](geometry-flat.md) and the
  [pipeline guide](../../guide/pipeline-and-gate.md).

All 2-D geometry is snapped to a storage grid, a power of two in mm chosen so that every
grid point is a float32 number; writing the STL therefore moves no x or y coordinate. Each
body is meshed directly from the shared grid cells, without 3-D booleans: a manifold3d
union first tried here failed F1 after STL storage on 3 of the 4 owner plans.

Outputs: `ams-base.stl` and `ams-color-<i>-<rrggbb>.stl` (one per inlay color);
`model.3mf` (the AMS bodies as one 3MF object with one closed shell per color, colored per
triangle with the 3MF Materials extension) and `palette.json` (what each shell is);
`glue-base.stl` and `glue-color-<i>-<rrggbb>.stl` (all pieces of one color, one plate);
`top.png` (the AMS top skin, to compare with the plan's `regions.png`); `parts.png` (the
glue layout with each piece numbered, the folds and the leftovers); and the record
`colored.json`, with `colorflat_id`. A plan with a drawn outline gets no `glue-*.stl` and
no `parts.png`. The file names give the palette index and color, never AMS slots. There is
no `DIR/flat.json`; `tdmg slice` reads `colored.json` instead (step 4).

**On the owner's four approved plans** (Roadie and Oddie at 60 × 3 mm, Windows PC,
`research/verification/2026-11-12-color-geometry/colored-runs.txt`), no check FAILed, so
the command exits 0; the only checks that did not pass are the UNKNOWN `F3.thin_regions`
and `F6.slicer`, so the verdict is NOT CERTIFIED. The two `outlines: drop` plans got a
glue version, with 7 and 5 pieces (smallest 6.12 and 23.98 mm²). On Roadie's, color 3
(4.18 mm²) has no glue piece: it was folded, and the record warns about it. The two
`outlines: keep` plans got the AMS version only. The owner reviewed `top.png` and
`parts.png`: "teh colors match"; the folds and piece sizes were accepted.

**The 3MF (step 3):** the encoding was chosen by real imports, not by reading slicer
source. Separate objects per color were dropped to the bed by the OrcaSlicer and
PrusaSlicer CLIs, and PrusaSlicer crashed on them. One object with one shell per color
stays in place in both, and the owner's Bambu Studio shows its colors. The owner opened
the Roadie drop plan's `model.3mf` in Bambu Studio: the parts were in place, each color
could be given a filament, and it sliced ("1) yes. 2) yes. 3) yes"). The pinned
OrcaSlicer and PrusaSlicer CLIs slice all four plans' `model.3mf` in place (exit 0), but
OrcaSlicer prints everything with one filament: the CLI does not assign filaments from
the file's colors. Assign the filaments in the slicer, using `palette.json`.

**Step 4, slicing:** `tdmg slice COLORED_DIR --out DIR [--face up|down|both|auto]` (design:
[the step 4 plan](../../plans/2026-11-13-color-slicing.md)).
- **The input for OrcaSlicer:** `orca-input.3mf`, written from the same gated meshes as
  `model.3mf`, with one part per body and a settings file that puts each part on its own
  filament. It is a slicer input, not a deliverable. The base is filament 1; the inlays
  follow by palette index.
- **The filament profiles:** the pinned filament profile with only `filament_colour` set
  to each color, because OrcaSlicer computes the flush and the tool order from it.
- **Faces:** by default both faces are sliced, and face down is preferred when it is
  PRINTABLE (owner decision, 2026-11-16: "Slice both, prefer down (Recommended)";
  [the face-down plan](../../plans/2026-11-16-face-down-default.md), Decision 1a).
  - **Why face down:** the first AMS print of Roadie face up came out smeared; the same
    `model.3mf` turned over in Bambu Studio printed well
    (`research/verification/2026-11-15-first-ams-print/README.md`).
  - **Why both:** re-slicing then showed the two outline-kept plans FAIL
    `F3.edge_coverage` face down (part of the outer edge unprinted on the first layer)
    but pass face up.
  - **The choice:** face down if it is PRINTABLE, else face up if it is, else none. The
    record gives `preferred_face` and the reason; the message prints the chosen face's
    instructions and why. A FAIL on the face not chosen does not set exit 1.
  - **Explicit faces:** `--face up` or `--face down` slices one face; `--face both`
    slices both and chooses none.

  Face up was the default from 2026-11-13 to 2026-11-16. Face down is the model turned
  180° about the y axis, a rotation and not a mirror; every coordinate stays an exact
  float32 number. `model.3mf` stays face up, and so does the skin strip.
  - **To print face down:** in Bambu Studio, select the model, Rotate (R), 180° about X.
    The same face is on the bed as in `face-down/`; `tdmg` turns it about y, so the plate
    layout is turned 180°.
  - **Stale text in existing records:** `colored.json` records made by
    `tdmg flat --colors` say "tdmg slice slices this folder (face up, face down and each
    glue plate)" (`REVIEW_END` in `src/tdmg/colored_flat.py`). It was wrong from
    2026-11-13 to 2026-11-16, when one face was sliced by default. With the default
    slicing both faces it is right again, but it does not say that face down is
    preferred. It is deliberately not changed now: changing it needs a colorflat version
    bump and a rebuild of the owner's plans.
- **Edge coverage near-passes are settled** (2026-11-16, the same decision). A layer
  whose largest sampled edge gap is within the allowance, but less than 0.025 mm under
  it, was UNKNOWN. Now its edge samples are refined by bisection: two neighbouring
  samples s apart, with gaps d_a and d_b, leave at most (d_a + d_b + s) / 2 between them;
  each pair whose bound is over the allowance is split, down to 0.001 mm. The result is
  PASS, FAIL, or UNKNOWN when a pair is still open at 0.001 mm (a stopping choice, which
  can leave a case UNKNOWN but never gives a wrong verdict). It applies to the whole
  model's and each color's `F3.edge_coverage`; `F3.edge_overprint` is not refined. The
  tolerance does not change. Details:
  [the pipeline guide](../../guide/pipeline-and-gate.md).
- **Outputs:** `face-up/` and `face-down/` (one of them with `--face up` or
  `--face down`) with `orca-input.3mf`,
  `plate_1.gcode` (or `plate_1.gcode.failed`) and the slicer statistics; `filaments/`
  with the profiles; one folder per glue plate with R1's files; PrusaSlicer's
  `prusaslicer.portability-only.gcode.txt` from `model.3mf`; and the record `slice.json`
  (schema `tdmg.colorslice/1`, with `colorslice_id`).
- **The message:** per face, the verdict, the color changes, flush, prime tower and time,
  and the warnings. Then the filament for each color. To print, open `model.3mf` in
  Bambu Studio and give each color the filament listed; `tdmg`'s G-code is for checking
  only.

**On the owner's four plans** (face up, 2026-11-13,
`research/verification/2026-11-13-color-slicing/owner-slices-task7.txt`): all four are
PRINTABLE, with warnings. Each has 9 color changes (the minimum) and a prime tower of
1054.7 mm³. The flush is 951.3 mm³ (both Roadie plans), 900.0 mm³ (Oddie merge blues) and
600.0 mm³ (Oddie keep). The slicer's time estimate is 1873 to 2124 s.
- **The keep plans:** the slicer skips the thin outline lines inside the picture; the outer
  outline band prints. The outline color's largest edge gap is 4.99 mm (Roadie) and
  4.72 mm (Oddie), reported as a warning.
- **Face down** was measured too: about half the prime tower (548–592 mm³), and the time
  within 2 minutes. Roadie drop face down was NOT CERTIFIED then (the whole model's edge
  coverage UNKNOWN), and on the keep plans layer 1 skips most of the outline color.
- **Re-run with refinement** (2026-11-16;
  `research/verification/2026-11-15-first-ams-print/README.md`, last two sections):
  Roadie drop face down is PRINTABLE (its z 0.2 layer refined: largest pair bound
  0.257 mm against 0.275 mm), and so is Oddie merge blues. The two keep plans FAIL face
  down (part of the outer edge unprinted on the first layer: 1.179 and 0.637 mm) and are
  PRINTABLE face up, so the default chooses face down for the drop plans and face up for
  the keep plans.
- **The glue route** is not printable on either drop plan: the glue base and some small
  color plates FAIL F3 (Roadie drop: `glue-color-2`; Oddie merge blues: `glue-color-2`
  and `glue-color-3`).

**Step 5, part 1, the test strips:** `tdmg strip OUT [--slicer-dir DIR] [--timeout-s N]`
(design: [the test strip plan](../../plans/2026-11-14-test-strip.md)). The slicer folder
is `--slicer-dir`, else `$TDMG_ORCASLICER_DIR`, as for `tdmg slice`. PrusaSlicer is not
run. It builds, gates and slices two strips with the owner's values (2026-11-14):
- **Clearance strip** (for `color.glue.clearance_mm`): a 3 mm base with six 10 mm square
  pockets, 0.6 mm deep, and six pieces made by the real glue code with gaps of 0.10 to
  0.35 mm per side. Pocket k has k label holes. `clearance/base.stl` and
  `clearance/pieces.stl` are two plates, printed in the same filament. The pieces look
  alike, so they are told apart by their order on the plate, left to right.
- **Skin strip** (for `color.skin.depth_mm`): one two-color `skin/model.3mf`, black base
  with white patches 0.2 to 1.0 mm deep, plus a black-only and a full-white reference.
  It is laid out long along y, because the pinned OrcaSlicer turns a part long along x
  on the A1. Print it on the AMS: filament 1 black (the base), filament 2 white.
- **Outputs:** the files above, each strip's `slice/` folder, `strip.json` (schema
  `tdmg.strip/1`, with `strip_id`) and `results-template.md`, the form to fill in after
  printing: one row per gap, judged in three steps (the owner's decision of 2026-11-14:
  goes in: "won't go in", "pressed in" or "drops in"; sits flat on the pocket floor: yes
  or no; side-to-side play: none, a little or a lot), and one per patch ("dark shows",
  "slight shadow", "looks like full white"). It also gives the print settings the strips
  were checked with and asks for the ones used.
- **Skin strip gating:** "outer edge only", as for an owner plan's face, and in addition
  the white tool's `F3.edge_coverage.T1` and `F3.printed_connectivity.T1` are required
  (the owner's decision of 2026-11-14), so a white patch left unprinted blocks.
- **Exit codes:** 0 when no required check FAILed, except the owner-accepted
  `F3.printed_connectivity` failure of the clearance base plate (see the failure table);
  1 for any other required FAIL; 2 for an input or setup error, with nothing written, or
  an I/O failure while writing (such a folder is incomplete; do not use it).

**On this PC** (2026-11-14, pinned OrcaSlicer 2.5.0, app tree checked; numbers are the
slicer's estimates): the skin strip is PRINTABLE (15 color changes, 2727 s, 10.29 g). The
clearance strip is NOT CERTIFIED: its pieces plate is PRINTABLE (3 layers, 490 s,
0.47 g), and its base plate FAILs `F3.printed_connectivity` on 2 of 15 layers (z 1.6 and
2.0 mm, one printed part more than the model, 21 holes for 21; 1372 s, 6.12 g). The owner
decided to keep the FAIL and print it anyway. The command exits 0. The owner printed the
skin strip on 2026-11-15 and skipped the clearance strip. Record:
`research/verification/2026-11-14-test-strips/README.md`.

## Parameters

- `color.extract.default_count`: how many colors to extract before merges.
- `color.edges.furry_sigma_px`: the blur of the `furry` edge preset. `smooth` uses
  `flat.smooth.sigma_px`.
- `color.outline.thin_share`: when a color counts as outline.
- `color.outline.keep_area_width_ratio`: which wide areas of the outline color stay
  under `drop`.
- `color.outline.keep_width`: the default width of the kept outline, and under `trace`
  the default least width W of the traced line.
- `color.outline.trace_blur_px` (0.8 source px): under `trace`, the blur of the cutout
  before the line is traced, against JPEG noise.
- `color.outline.trace_width_percentile` (5): under `trace`, the percentile of the
  traced line's widths taken as its width w, which sets the growth.
- `color.outline.trace_edge_width` (0.55 mm): under `trace`, the least width of the line
  where it touches the model's outer edge or a hanging hole's rim. A tool limit, from a
  software measurement on one image with the pinned OrcaSlicer profile (face up; the
  face-down first layer needs about 0.70 mm); not printed. It also sets the opening at
  a hanging hole's rim (the larger of it and `flat.sliver.opening_width`). It holds for
  OrcaSlicer 2.5.0 with the pinned profile only.
- `fdm.hole.min_diameter` and `fdm.wall.min_thickness`: with a hanging hole, the
  smallest hole and the least plastic around it (see [G1 flat](geometry-flat.md)). Both
  are empirical values from published design guidelines, untested on our A1.
- `color.shade.max_hue_diff_deg` and `color.shade.min_chroma`: when two colors are
  flagged as a shade pair.
- `flat.sliver.opening_width` and `flat.island.min_square_side`: the cleanup limits,
  shared with R1. In step 2 they also clean the glue pieces and leftovers, and the
  opening width sets which parts are reported as thin.
- `color.skin.depth_mm` (0.6 mm): the top skin of the AMS inlays; for glue, the pocket
  depth and the piece thickness.
- `color.glue.clearance_mm` (0.2 mm): the gap per side between a glue piece and its
  pocket.
- `color.glue.min_piece_side_mm` (2 mm): the smallest glue piece, as the side of a
  square.
- `color.lines.width` (0.41 mm): the default `line_width_mm` under `thin_lines: widen`.
- `color.lines.gap_width` (0.41 mm): the default `gap_width_mm` under `thin_lines: gap`.
- `color.lines.host_share`, `color.lines.min_elongation`, `color.lines.loop_path_factor`,
  `color.lines.run_tolerance`, `color.lines.close_reach` and `color.lines.ridge_smooth`:
  how a thin line inside one color is found, joined and smoothed, under `widen` and
  `gap`.

All of these are untested hypotheses, except where noted. The color rules rest on two
images, the line rules on one (`roadie-thanksgiving`), and the two trace rules on one
(`roadie-holiday-ornament`). The three step 2 rules are
starting values the owner approved; the minimum piece side has no source. The skin depth
is calibrated (see "Calibration needed"). `color.lines.gap_width` is empirical,
calibrated by one print: `widen` strips at 0.41 mm, face up, which came out as grooves.

## Failure modes

| Symptom | Cause | Check | Mitigation |
|---|---|---|---|
| Too many colors for the AMS | Shading or outlines give extra colors | The record's `ready` flag; exit 1 | Merge flagged shade pairs, or raise `colors` if the setup has more slots |
| Outline left on some edges only | Cleanup removes only the thinnest parts of a line | The owner's preview review | `outlines` is an explicit choice: drop removes it everywhere; keep redraws it as one even band along every line, with small breaks where lines meet (cleanup removed 1.7% of Roadie's band and 0.3% of Oddie's at 0.5 mm) |
| Drawn border lines with gaps, or bleeding into the colors, in a JPEG or a generated image | The JPEG's soft edges are blend tones that become colors of their own; `keep` redraws the band along the ridge of the pixels it calls outline, so it misses parts of the line or takes the blend edges (on `roadie-holiday-ornament`, every keep setting: up to 2.3% of the line missing, or 2.6–23.5% of the band bleeding) | The owner's review of `regions.png`, with crops at the thinnest lines; missing and bleed measured by `research/verification/2026-12-01-traced-outline/measure_trace.py` | `outlines: trace`: it traces the line from the image itself on the fine map (there: no line point missing at `extract: 4`) |
| Thin parts of a traced line lost (`outlines: trace`) | A part drawn thinner than w (the 5th percentile of the traced line's width) grows by too little, and the fine-map opening removes it; with w at the median, the hat's thinner lines were lost | The legend row (w and e) and crops of `regions.png` | Accept it, print larger, or a wider `outline_width_mm` |
| A traced plan with an extra fringe color (`outlines: trace`) | The blend tone between the line and a color is extracted as its own color and stays under drop (on `roadie-holiday-ornament` with `extract: 6`, a brown fringe: 5 colors, not ready) | The record's `ready` flag; brown strips in `regions.png` | `extract: 4` there; merging the brown into red was refused at 3 mm for pinch points (a known issue) |
| A wanted dark area disappears | `drop` treats it as outline | The preview; the record lists the kept areas | `outlines: keep`, or report the image so the rule can be checked |
| A small colored detail is lost | It is below the printable size, or a wide kept outline covers it | The record's cleanup counts; the fate `band` in the extraction list | Print larger (a larger `--width-mm`), or a narrower `outline_width_mm` |
| Gaps or overlaps between colors | Each color smoothed on its own | One shared smoothing of all borders (by construction) | None needed |
| The wrong filament in a slot | The file names colors, not slots | The palette in the preview and record; the file names and `top.png`'s legend | Assign spools in the slicer from the palette |
| A color is missing from the glue version | All its regions are too small for a piece, so they were folded | A warning in the record and the command's output; `parts.png` lists the color as "no pieces (all folded)" | Print larger, or use the AMS version |
| No glue version at all | The plan keeps or traces a drawn outline | The command prints "glue: not built" with the reason | Make the plan with `outlines: drop` |
| A glue piece does not drop in, or sits loose | The printer's error differs from `color.glue.clearance_mm` | `F4.glue_fit` checks the model only, not the print | Print the clearance strip (`tdmg strip`) and record each fit in `results-template.md`; the rule is then set from it (plan Decision 5) |
| The clearance strip is NOT CERTIFIED | On the base plate, a piece of infill inside the part does not touch the other beads in the bead model (2 of 15 layers, measured 2026-11-14); the outer edge and the holes are sliced as modelled | `F3.printed_connectivity` (required); the record's `known_failures` note gives this run's layers | Owner decision (2026-11-14): keep the FAIL and print it anyway. `tdmg strip` exits 0 for this failure alone; any other required FAIL exits 1 |
| The accepted base plate note hides a split plate | The `known_failures` note counts printed parts; it does not size them (Codex review 2026-11-14, finding 2) | None: the note's `limit` says so, and `tdmg strip` says this run's parts are counted, not sized | Owner decision (2026-11-14, "Not now"): no sizing; the limit stays stated |
| A white patch shows the black below | The skin is too thin to hide a dark base | None in the model; the owner's eye on the skin strip | Print the skin strip and record each patch in `results-template.md` |
| A white patch is not printed at all | The slicer leaves it out; the white tool still prints the other patches | The white tool's `F3.edge_coverage.T1` and `F3.printed_connectivity.T1`, required for the skin strip (owner decision, 2026-11-14) | None needed: the skin strip is NOT CERTIFIED and `tdmg strip` exits 1 |
| Pieces tried in the wrong pockets | The pieces look alike; a row turned half a turn still runs left to right | None (how Bambu Studio places `pieces.stl` is not checked) | The form: do not move, turn or arrange the pieces; mark piece 1 with a pen before taking them off the plate (owner decision, 2026-11-14: "Pen mark is enough") |
| A depth patch is not the depth in the form | Bambu Studio printed at another layer height | None; the form records the settings used | The form gives the checked settings (`print_settings` in `strip.json`); print with them |
| Thin outline lines missing in the print | A kept outline line is narrower than the slicer prints; the slicer skips it | That color's `F3.edge_coverage` in `tdmg slice` (a warning, not blocking) | Accept it (the outer band prints), make the plan with a wider `outline_width_mm`, or use `outlines: drop` |
| Drawn lines (`thin_lines: widen`) missing in the print | The line is too narrow for the slicer, which leaves it out (`roadie-thanksgiving`, 0.41 mm red lines, printed 2026-11-22: a dark groove was left instead) | `F3.line_coverage` in `tdmg slice` (required): it FAILs naming the worst unprinted point (at 0.41 mm on that job, both faces) | None needed: the face is NOT CERTIFIED. For a border line, use `thin_lines: gap`; for a colored line, try a wider `line_width_mm` and slice again (0.6 mm passed the check face up only, in software) |
| No line found, or not the lines wanted (`widen` or `gap`) | The lines are searched for at the mode's width, so a width far from the drawn lines' finds none | The legend row in `regions.png` and the command's output; a gap plan with none found prints a `warning:` | Set the width near the drawn lines' width, or accept it |
| A groove filled with plastic (`thin_lines: gap`) | The slicer prints a bead across the groove | `F3.gap_open` in `tdmg slice` (required): it FAILs naming the worst sample | None needed: the face is NOT CERTIFIED; try a wider `gap_width_mm` (it also changes which lines are found) |
| A groove's edge not reached by the plastic beside it (`thin_lines: gap`, face down) | The plastic stops short of the model's edge beside the groove; on `roadie-thanksgiving`, at the groove's acute inner corners (`docs/STATUS.md`) | The whole model's `F3.edge_coverage` (required): on `roadie-thanksgiving`, 0.399 mm against 0.2 mm, worst on layer 2, 3 layers over (software, not printed; `research/verification/2026-11-22-thin-line-print/README.md`) | The face is NOT CERTIFIED; the owner may accept that, or reshape the line |
| A color on the wrong body, or the print turned | The slicer input or the tool order is wrong | `F6.tool_placement` and `F6.filaments_used` (required) | None needed: the face is NOT CERTIFIED |
| More color changes than needed | OrcaSlicer orders each layer without looking ahead (face down) | `F6.color_changes` records the true minimum beside the count | Accept it (one change more; face down is preferred by default since 2026-11-16), or print face up (`--face up`) |
| A connectivity warning on every plan | Two colors' beads meet edge to edge; the bead model leaves a hairline between them | `F3.printed_connectivity` (a warning) | None needed; the outer edge is still checked |

## Required checks

- **Step 1 (exists):** `verify_colors` re-reads the plan with its selection folder. It
  checks the record's consistency, the printer's color cap, the method versions and that
  the rule values are today's. Then it runs the plan again from the selection and the
  recorded settings: the labels and every record field that can be rebuilt must come out
  the same. So hand edits to them are refused, even with the hashes updated. The plan must
  be ready. Not rebuilt: the preview (`regions.png`, only hashed), and these, which are
  checked in form only: the software versions, the settings' sources and config hash, and
  the colors that vanished in smoothing. Under `trace`, the `trace` block is rebuilt too,
  and w must come out the same exactly.
- **Step 2 (exists):** every body is read back from its STL bytes and gets the F1
  topology checks and its own `F2.export_matches_geometry`.
  - **AMS:** `F4.color_partition` (the inlays, the base top and, under `thin_lines:
    gap`, the groove regions do not overlap, their union equals the silhouette, and the
    volumes sum to its area × T, less the grooves' area × d, all within derived rounding
    bounds); `F4.filaments` (the non-empty bodies are at most `colors` and the
    printer's slots); `F2.fits_build_volume` on all bodies together and `F5.triangles` on
    their sum, as one plate; `F2.export_3mf_matches_bodies` (lib3mf reads `model.3mf`
    back, and each shell must be its body's gated mesh exactly, in its color; the zip
    holds only the writer's three parts, and the build item has no transform).
  - **Glue:** `F4.glue_partition` (the base's cells cover the silhouette, the pockets do
    not overlap and lie inside it, and the base's volume is right); `F4.glue_fit` (each
    piece, grown by the clearance less a derived rounding margin, lies inside its pocket;
    it reports the smallest gap); `F2.fits_build_volume` and `F5.triangles` per plate (the
    base, and each color).
  - **With a hanging hole** (AMS, required only then): `F2.hole_diameter` (the built
    hole's inscribed diameter against `fdm.hole.min_diameter`; UNKNOWN when the
    thickness, the hole's depth, is outside the rule's 2 to 6 mm) and `F3.hole_wall`
    (the thinnest plastic between the hole and any other edge, against
    `fdm.wall.min_thickness`). Both are measured on the built outline, after the
    storage grid.
  - `F3.thin_regions` per body is information only (UNKNOWN), and `F6.slicer` is UNKNOWN
    in `colored.json`. So that record's verdict is always NOT CERTIFIED; `tdmg slice`
    replaces `F6.slicer` with measured checks.
- **Step 4 (exists):** `tdmg slice` on the colored folder. Each face sliced requires:
  - the colored record's AMS checks (with a hanging hole, the two hole checks among
    them; the glue plates do not require them);
  - `F2.orca_input_matches_bodies`: `orca-input.3mf` is exactly the writer's bytes, and
    lib3mf reads each part back as its body's gated mesh, on its own filament;
  - `F6.color_changes`: each layer's tools are its bodies, each tool prints in one run
    per layer, the change count follows from the layers, each change is inside the A1's
    change code, and the start code loads exactly one filament, the first one on layer 1;
  - `F6.tool_placement`: each tool prints only on its body's layers and inside its
    body's outline, within the F3 allowance, at the slicer's placement (not turned);
    every body is printed by its own tool; the prime tower stays out of the model;
  - `F6.filaments_used`: exactly the plan's filaments, one per body, in its colors;
  - R1's `F6.slicer_exit`, `F6.gcode_present`, `F6.layer_count` and `F6.single_object`;
  - F3 "outer edge only" (owner decision, 2026-11-13): the whole model's
    `F3.edge_coverage` and `F3.edge_overprint`, and each color's `F3.edge_overprint`;
  - with drawn lines (`thin_lines: widen`), `F3.line_coverage`: each drawn line's centre
    line, sampled every 0.05 mm, within the F3 allowance of its color's plastic on every
    layer where the color it is drawn inside has a body;
  - with grooves (`thin_lines: gap`), `F3.gap_open`: each groove's centre line, on every
    skin layer, clipped to that layer's grooves and sampled every 0.05 mm, at least half
    the groove width less the F3 allowance from every color's plastic, and never
    covered;
  - `F6.portability` on `model.3mf` (PrusaSlicer; its volume is information only).

  **Warnings**, recorded and printed but never blocking: each color's
  `F3.edge_coverage`, and every `F3.printed_connectivity`. **Information** (UNKNOWN):
  `F6.color_waste`, `F6.color_time` and `F6.color_filament`. Each glue plate requires
  R1's checks except `F2.target_width`, with `F4.body_count` against its pieces, and the
  glue assembly's `F4.glue_fit` and `F4.glue_partition`.

## Calibration needed

- The skin depth (`color.skin.depth_mm`, 0.6 mm): **calibrated 2026-11-15** for hiding
  black under white, eSUN PLA+ on our A1 only (every depth from 0.2 mm looked like full
  white; the owner kept 0.6 mm). Still open: other filament pairs, and whether 0.6 mm
  glue pieces survive handling.
- The pocket clearance for the glue route (`color.glue.clearance_mm`). The owner skipped
  its test strip (2026-11-15); the first glue print of a figure will test it.
- The smallest piece a person can glue (`color.glue.min_piece_side_mm`).
- Whether a 0.5 mm kept outline prints cleanly. The slicer already skips the thin
  interior lines (step 4).
- Whether a traced line (`outlines: trace`, about 0.5 mm, black between colors) prints
  cleanly. Nothing traced has been printed.
- Whether OrcaSlicer's flush amounts give clean colors. They are the slicer's, measured
  and not tuned.
- Thin drawn lines. `color.lines.gap_width` (0.41 mm) is calibrated by one print only:
  `widen` strips, face up, sliced in Bambu Studio, which came out as grooves. Still open:
  whether a groove cut by `thin_lines: gap` prints the same; narrower and wider widths;
  face down; how deep the printed groove is; and whether any `line_width_mm` prints as a
  colored line.

The skin depth is calibrated for one filament pair; each of the others needs a test
print, and none is done. `tdmg strip` can still make the clearance strip.

## Evidence

- The palette method, the outline and shade measures, and the owner's reviews:
  [the color palette record](../../../research/verification/2026-11-11-color-palette/README.md).
- The design and the owner's decisions:
  [R2 color design](../../plans/2026-11-11-color-design.md),
  [the step 1 plan](../../plans/2026-11-11-color-palette.md),
  [the step 2 plan](../../plans/2026-11-12-color-geometry.md),
  [the step 3 plan](../../plans/2026-11-12-color-3mf.md) and
  [the step 4 plan](../../plans/2026-11-13-color-slicing.md) (with the owner's Task 7
  decisions).
- The step 2 measurements, the owner-plan runs and the owner's review:
  [the color geometry record](../../../research/verification/2026-11-12-color-geometry/README.md)
  (`colored-runs.txt`, `bodies.txt`, `glue.txt`).
- The 3MF encoding tests, the re-import of the four plans and the owner's Bambu Studio
  checks: [the color 3MF record](../../../research/verification/2026-11-12-color-3mf/README.md).
- The A1 profile fix (the A1's own start and change G-code) and the G-code reader's
  firmware rule:
  [the A1 profile record](../../../research/verification/2026-11-13-a1-profile-include/README.md).
- The slicing experiment (16 slices: tool order, counting rules, markers, flush and
  prime tower, face up against face down), the owner-plan slices and the owner's review
  material: [the color slicing record](../../../research/verification/2026-11-13-color-slicing/README.md)
  (`owner-slices-task7.txt`, `owner-review.txt`).
- The test strips (why the skin strip runs along y, the clearance base plate's infill
  islands, the repeat run):
  [the test strip record](../../../research/verification/2026-11-14-test-strips/README.md).
- The AMS lite's 4 slots: `profiles/printers/bambu-a1.yaml`.
- Thin drawn lines: the designs
  [widen](../../plans/2026-11-19-widen-lines-design.md) and
  [gap](../../plans/2026-11-22-gap-lines-design.md); the prototypes and the line-width
  slicing sweep:
  [the widen lines record](../../../research/verification/2026-11-19-widen-lines/README.md);
  the owner's print of `roadie-thanksgiving` at 0.41 mm, and the software runs of
  `F3.line_coverage` and `F3.gap_open` on that job:
  [the thin-line print record](../../../research/verification/2026-11-22-thin-line-print/README.md).
- The traced outline: the design
  [traced outline](../../plans/2026-12-01-traced-outline-design.md) (the owner's words
  and the dead ends); the `keep` measurements, the prototypes, the built trace measured on
  `roadie-holiday-ornament` and the owner's choice of the 5th percentile:
  [the traced outline record](../../../research/verification/2026-12-01-traced-outline/README.md)
  and its addenda; the outer edge (the line's width there against the slicer's beads,
  per outline width, and the owner's choice "Fix outer edge + hole (Recommended)") in
  its addendum "The outer edge (2026-12-02)". The rules `color.outline.trace_blur_px`,
  `color.outline.trace_width_percentile` and `color.outline.trace_edge_width` cite it.
- The hanging hole: the design
  [hanging hole](../../plans/2026-12-01-hanging-hole-design.md) (with its addendum on the
  colors at the hole's edge) and the
  [plan](../../plans/2026-12-01-traced-outline-and-hole.md) (with the placement change
  made while building Task 9).

## Open gaps

- Nothing is printed, single-color or multicolor, from `tdmg`'s G-code. The G-code is
  not compared with Bambu Studio's own slice of `model.3mf`, which is what the owner
  would print.
- Under "outer edge only", a color left partly unprinted inside the model (half an
  inlay, or only a dot of it) only warns; half the base's first layer is still caught
  (`tests/test_color_gcode.py`). The owner accepted this trade-off.
- On the keep plans, the slicer skips the thin outline lines inside the picture. This is
  reported as a warning, not fixed.
- PrusaSlicer's volume for `model.3mf` differs from the bodies' sum by −1.23 to
  +0.25 mm³ on the owner plans. The cause is not known, so the volume is information only.
- Face down was not re-run with the final F3 rule except on Roadie drop. Why
  OrcaSlicer skips most of the outline color on face-down layer 1 is not tested (it
  prints layer 1 with 0.5 mm lines; that this is the cause is an inference).
- How OrcaSlicer computes each flush amount, and how its statistics split the flush per
  filament, were not read from its source.
- The slicing experiment measured 4-color plans only (all four owner plans have 4
  colors).
- The glue route is not printable on either owner plan that has one (F3 FAILs on the
  glue base and on some small plates).
- `thin_lines: gap` has not been printed. On `roadie-thanksgiving` (software only) both
  faces are NOT CERTIFIED: face up by the OrcaSlicer layer-10 fault, face down by the
  whole model's `F3.edge_coverage` beside a groove.
- The OrcaSlicer CLI slices `model.3mf` on one filament, so `tdmg slice` gives OrcaSlicer
  its own input, `orca-input.3mf`; per-color filaments for printing are assigned in the
  slicer GUI (Bambu Studio was checked by the owner).
- In `model.3mf` the shells touch along their shared walls. Each shell is closed on its
  own; the 3MF core spec treats touching shells only as a self-intersection warning
  (`format.3mf.self_intersection_is_warning`).
- The three step 2 rules are untested hypotheses.
- In the glue version, pocket strips that no piece covers beyond the clearance are left
  for the glue to fill: 1.59 and 2.12 mm² on the two owner plans built with glue
  (`glue.txt`).
- The rules rest on two images, and the wide-area rule on one example.
- The owner-image tests and runs (steps 1 and 2) ran on the Windows PC only, not on the
  Mac. A plan made on one machine and checked on another is refused if their results
  differ.
- The smoothed region borders (the fine map) and R1's outline are now blurred in
  float64. With float32, their last bits depended on which internal code path OpenCV
  used. In float64 they are the same either way on the PC; this is not shown on the Mac.
- Empty spots between parts of the subject are not filled. No evidence shows a need yet.
- The color changes and the flush and prime-tower waste are measured from the slicer's
  G-code only, not on a print.
- `outlines: trace` has not been printed: how a 0.5 mm black line between colors prints
  on the A1 is untested (the 0.41 mm red lines of `roadie-thanksgiving` did not print;
  those were lines inside one color). It was measured on one generated JPEG; on photos
  (`roadie-mural`) it is untested. It cannot be combined with `thin_lines: widen` or
  `gap` yet.
- Outline-kept plans can be NOT CERTIFIED face down (above), and so is the traced
  `roadie-holiday-ornament`: its first layer needs the line about 0.70 mm wide at the
  outer edge, more than the 0.55 mm of `color.outline.trace_edge_width`. Face up, with the
  edge widened, the line has no edge sample over the allowance; red pieces about
  0.48 mm wide at the hanging hole's rim were then the only failure, so the rim's opening
  became 0.55 mm, and face up is PRINTABLE (2026-12-02, software only, a scratch copy;
  the traced outline record's addendum "The outer edge").
- The glue plates are not checked for a hanging hole: the hole is cut in the glue bodies
  too, but nothing measures a glue piece's hole edge, and the glue verdict does not
  require the hole checks.
