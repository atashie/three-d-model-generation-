# A traced outline for soft-edged drawings, 2026-12-01

**What this is:** software measurements, no print. Validation level: measured (software
behaviour, without printing), on one image. They led to the design
`docs/plans/2026-12-01-traced-outline-design.md`.

## The job and the problem

- **The job:** `roadie-holiday-ornament` (git-ignored), R2, 60 mm wide. The source is a
  generated JPEG (the owner: "gemini"), 2128 x 2016 px, SHA-256
  `8e3805e0e0a83706d7bceb79425ade7310245d710e18af62b3e087f6c1509c8d`: Roadie in a Santa
  hat on a dark brown disc. The owner wanted "only the bird.", with the outline black.
- **The drawing:** every color border carries a dark green line (#304c41), soft-edged by
  the JPEG. Its width, measured as 2 x the distance transform at the line's ridge: median
  10 px, 10th percentile 8 px, 90th 12.6 px. At 60 mm (0.03927 mm/px) that is 0.39 mm,
  below cleanup's opening (`flat.sliver.opening_width`, 0.4 mm).
- **The owner's verdict on `outlines: keep`:** "the image on the right has some missing
  borders as well as some borders that \"bleed over\" too much. Border lines should be
  smooth, as the are on teh original image".

## How it was measured

`border_diff.py` compares the plan's outline color (`labels.png`) with the source's
dark pixels (r + g + b < 300, g >= r - 5, inside the selection):
- **missing:** ridge points of the drawn line (distance-transform local maxima, at
  least 2 px deep) with no outline pixel within 4 px;
- **bleed:** outline pixels more than 4 px from any drawn line pixel.

`sheet.py`, `proto.py`, `proto_thicken.py` and `v2.py` render source | plan crops; the
crops were judged by eye, by Claude and then by the owner. Images are not kept here (they
are copies of the owner's image; source images are never committed).

## Results with existing settings (tdmg colors-2, `outline-thin-share/3`)

| Settings | Missing | Bleed | Notes |
|---|---|---|---|
| `outlines: drop` (default) | - | - | 3 colors, no outline, pupil lost |
| `keep`, `outline_color: auto` | - | - | core is the brownish fringe #603a32; pupil lost; lumps at joins |
| `keep`, `outline_color: [1]` (the dark green) | 1.3% | 3.3% | shown to the owner, rejected (quote above) |
| `keep`, `[1, 4]` (green and the dark-red blend) | 0% | 23.5% | band along every red edge |
| `keep`, auto, `extract: 8` | 0.1% | 6.3% | core brownish |
| `keep`, `[1]`, `outline_width_mm: 0.45` | 1.6% | 2.6% | |
| `keep`, auto, extract 8, 0.45 mm | 2.3% | 4.1% | |
| `keep`, `[1]`, extract 8, 0.45 mm | 1.3% | 3.7% | |
| `keep`, `outline_width_mm: 0.4` | - | - | refused: must be wider than the 0.4 mm opening |
| `extract: 4`, `outline_color: none` | - | - | the line is an ordinary color: smooth and placed as drawn in 3 of 4 crops (owner: "the image looks great in 3 of the 4 tiles"); the hat, pom-pom and hat-band outlines and the hat's fold line, all under 0.4 mm, are removed by cleanup |

Cause of the `keep` failures: the band is redrawn at one width along the ridge of the
pixels the thinness rule calls outline. On a soft JPEG the blend tones (dark red, brown)
are their own k-means colors, so the family either misses lines (gaps) or takes blend
edges (bleed), and ridges of noisy masks give spurs and end blobs.

## Prototypes (scripts here; numbers on `roadie-holiday-ornament`)

1. **`proto_thicken.py`:** nearest-of-4-colors at source resolution, the thin line parts
   redrawn with `stroke_band` at 0.5 mm, cleanup emulated (each color's `open_mask` at
   0.4 mm, removed pixels to the nearest kept pixel). Line pixels removed by cleanup:
   19,621 without thickening, 11,856 with. Rejected by eye: `stroke_band` also draws
   0.5 mm in from the outer edge, which ate the red strip of the upper head feather, and
   the edges stay pixel-stepped.
2. **`proto_thicken_spare.py`:** as 1, with thickened pixels given back to a color that
   would lose area to cleanup. It gave back nearly everything (line pixels after cleanup
   160,659 vs 160,623 with no thickening). Rejected.
3. **`v2.py` (accepted):** on a fine grid (supersample 4; 2 for the whole-bird view):
   - the cutout is blurred (Gaussian, sigma 0.8 source px, against JPEG noise),
     upsampled bicubically, and each fine pixel takes the nearest of the 4 colors in Lab
     (#db292c, #394a3f, #fcfdfd, #fadd1f, the `extract: 4` palette);
   - the selection mask is upsampled and smoothed (sigma 2.5 source px, as
     `flat.smooth.sigma_px`) and thresholded at 0.5;
   - the line color is grown by a disc of radius e = (W - 10 px x 0.03927 mm/px) / 2,
     with W = 0.5 mm (`color.outline.keep_width`): e = 1.37 source px, about 0.054 mm
     a side;
   - cleanup as above, at the fine scale.

   Results (missing: drawn-line points 2 or more source px deep with no outline within
   1 source px; bleed: outline more than e + 2 source px from the drawn line, in fine
   pixels):

   | Run | Missing | Bleed | Outline px removed by cleanup |
   |---|---|---|---|
   | W 0.5, crops hat and beak (SS 4) | 0 of 401,834 | 3,814 | 9,060 |
   | W 0.5, feathers, tail, belly (SS 4) | 0 of 447,651 | 4,574 | 10,723 |
   | W 0.5, shoes and legs (SS 4) | 0 of 410,626 | 2,188 | 10,407 |
   | W 0.5, whole bird (SS 2) | 9 of 492,767 | 1,860 | 22,697 |
   | W 0.45, hat and feathers (SS 4) | 38 of 340,553 (a break at the pom-pom join) | 4,778 | 13,126 |

   What is lost: the pointed red tips of the upper head feather and the tail spikes,
   where the red is narrower than 0.4 mm; they become outline. Lines print at about
   0.5 mm against 0.39 mm drawn. The owner, shown the whole bird and the close-ups:
   "vamazing work, the new image looks great."

## Reproduce

From the repo root, with the job present:

```bash
uv run python research/verification/2026-12-01-traced-outline/v2.py jobs/roadie-holiday-ornament OUT.png 0.5 auto 0.8 990,400 1230,700
SS=2 H=990 OUTW=4200 uv run python research/verification/2026-12-01-traced-outline/v2.py jobs/roadie-holiday-ornament OUT.png 0.5 auto 0.8 1064,1010
```

`border_diff.py` and `sheet.py` read the job's current `colors/labels.png`, so their
numbers depend on the job's settings at the time (the table above names them). The
scripts hard-code this job's palette and scale.

## Addendum, built (2026-12-01)

**What this is:** `measure_trace.py` run on `roadie-holiday-ornament` with the code at
commit 938240e (plan `docs/plans/2026-12-01-traced-outline-and-hole.md`, Task 8). It
reads the job only, and it writes to a folder outside the repo. Validation level:
measured (software only, no print). This addendum gives the result: **the built trace
does not match the look of `v2.py` on the hat.** The runs A, B and C below take w as the
median (the 50th percentile) of the traced line's width, as the code at 938240e does. The
section "Width from the 5th percentile (2026-12-02)" after them gives the runs that led to
the change.

**Settings:** `outlines: trace`, `outline_color: [1]`, width 60 mm, and the other settings
at their defaults (`outline_width_mm` 0.5, `colors` 4, `edges: smooth`), supersample 4.
The runs:
- A: `extract` 6, no merge;
- B: `extract` 6 with `merge: [[5, 0]]`, which is the merge that the plan's not-ready
  message suggests;
- C: `extract` 4.

**Definitions:** the definitions in `v2.py`, at fine scale. The crops are centre +-170
source px with 30 px trimmed. Missing: the reference points at least 2 source px deep
that have no traced line within 1 source px. Bleed: line pixels more than e + 2 source px
from the reference. "Dark" is the reference from the plan: the source's dark pixels,
nearest-upsampled. "Cls." is the reference that `v2.py` used: the pixels classified as
line, which here is the trace's own classification inside S. Cleanup: the line pixels
after the growth that the cleanup gave to another color. `v2.py` counted the line pixels
that the opening did not keep, so the two counts are not the same quantity.

| Run | w (px) | e = grow_px | grow_mm | Hat crop (990,400): missing (dark / cls.) | Bleed (dark / cls.) | Beak crop (1230,700): missing, bleed (dark / cls.) | Crop (1064,1010): missing, bleed (dark) | Line px changed by cleanup (crops 1+2) |
|---|---|---|---|---|---|---|---|---|
| `v2.py` (README, W 0.5) | 10 (fixed) | 1.37 | 0.054 | 0 of 161,453 (cls.) | 3,575 (cls.) | 0 of 240,381; 239 (cls.) | 0 of 45,997; 64 (cls.) | 9,060 (not kept) |
| A, extract 6 | 10.308 | 1.213 | 0.0476 | 19,264 of 106,336 / 20,945 of 113,809 | 3,967 / 4,042 | 0; 2,617 / 0; 2,816 | 0; 162 | 60,216 |
| B, extract 6, merge [5, 0] | 12.5 | 0.117 | 0.0046 | 25,214 of 106,336 / 39,519 of 156,774 | 8,935 / 2,335 | 0; 7,998 / 0; 1,088 | 0; 685 | 74,380 |
| C, extract 4 | 12.5 | 0.117 | 0.0046 | 23,265 of 106,336 / 36,158 of 157,752 | 8,588 / 1,812 | 0; 7,092 / 0; 433 | 0; 915 | 66,232 |

The whole of S, at s = 4, with the dark reference:
- A: missing 31,459 of 1,420,136, bleed 13,422;
- B: missing 40,762, bleed 44,320;
- C: missing 36,859, bleed 45,716.

Note that the README's whole-bird row is at SS 2, so it is not comparable.

**What the crops show:**
- The beak and the body (crops 2 and 3) are traced smoothly, as in `v2.py`.
- On the hat (crop 1), the lines along the hat's outer edge, the fold line and part of
  the band's edges are missing. The band's lower line breaks into beads.
- In B and C, most of the pom-pom ring is missing too.
- These lines are drawn thinner than the line elsewhere: in the hat crop, the dark-pixel
  width is p10 7, p50 8 and p90 10.1 source px. The grown line stays near or under the
  0.4 mm opening (10.19 px), so the cleanup removes it or breaks it.
- In A, the plan has 5 colors, so it is **not ready**: the brown fringe #603a32 stays as
  a color under drop, takes line-fringe pixels in the classification, and shows as brown
  strips on the hat brim and the feather tips.
- w is the median of the classified line. With 4 colors (B and C), the classified line
  includes the soft fringe, so w is 12.5 px (0.49 mm) and the growth is almost zero.
  `v2.py` grew every line by 1.37 px from a fixed 10 px.
- A probe outside the repo ran B's plan with `grow_px` set to 1.37, `v2.py`'s value, and
  everything else unchanged. Hat crop: missing 0 of 106,336, bleed 11,118 (dark). The
  look matched `v2.py`'s.

**Only the line is painted** (plan question 2): the trace paints the line over the fine
map of `smooth_labels`. The other borders are as `smooth_labels` makes them.

**Times** (Windows PC):

| Step | A | B | C |
|---|---|---|---|
| colors stage (`make_colors`, whole) | 144.5 s | 131.1 s | 132.6 s |
| `verify_colors` (rebuild with trace maps) | not ready | 31.7 s | 31.3 s |
| `trace_maps` (A only, made by the script) | 22.5 s | - | - |
| `smooth_labels` | 5.9 s | 4.9 s | 4.9 s |
| `traced_fine` with maps (`trace_line`) | 103.6 s | 89.3 s | 87.8 s |
| peak working set (psutil) | 1.95 GB | 1.95 GB | 1.95 GB |

`make_colored_flat` at 3.0 mm on B's plan was refused: "the colored geometry was refused:
2 pinch points remain after 4 rounds of joining, first at (28.562, 14.648) (labels [0])".
It wrote no files, so it has no build time.

**Extract 4:** the line is #394a3f, index 1. The result is the same as B: w is 12.5 px,
the growth is almost zero, and the hat and pom-pom lines are missing.

**Result:** the look does not match the prototype's look on the hat. The missing count is
far above `v2.py`'s 0 in that crop. This is the stop condition of Task 8, so the question
goes back to the controller before Task 9.

## Width from the 5th percentile (2026-12-02)

**What this is:** runs C and B again, with w taken as the 5th percentile of the traced
line's ridge widths instead of the median. A scratch driver outside the repo set
`tdmg.color_trace.TRACED_WIDTH_PERCENTILE` to 5 and then ran `measure_trace.py`, with the
code at commit 938240e otherwise unchanged. Same job, settings, definitions and crops as
above. Validation level: measured (software only, no print). One image.

**Why:** at the median, w is 12.5 px with 4 colors, because the classified line includes
its soft fringe. Then e is 0.12 px, and the cleanup removes the hat's lines, which are
thinner than the line elsewhere. In the hat crop (990,400, trimmed as above), the
classified line's ridge width is p10 9.55 px and p50 10.5 px (fine scale, s = 4, divided
by s), against p50 12.5 px over the whole of S; the dark pixels' ridge width there is p10
8, p50 8.49 and p90 10.77 source px. (Measured on run C's plan, from the built code's run
below, with `trace_maps` and `tdmg.color_outline._ridge_d2`, by a script outside the repo.
The p50 section above gives p10 7, p50 8 and p90 10.1 for the dark pixels; its method is
not recorded here, and the two differ slightly.) The
5th percentile takes w from the thinnest part of the traced line, so the thin lines grow
past the opening.

**Run C at the 5th percentile** (`extract` 4):
- w = 5th percentile: 10.0 px, e = 1.367 px; hat crop missing 0.
- w is 10.0 px (0.393 mm), grow_px 1.367 and grow_mm 0.0537. This equals `v2.py`'s
  e = 1.37 px, from its fixed 10 px.
- Hat crop (990,400): missing 0 of 106,336 (dark) and 0 of 157,752 (cls.); bleed 11,802
  (dark) and 2,851 (cls.).
- Beak crop (1230,700): missing 0; bleed 6,369 (dark) and 244 (cls.).
- Crop (1064,1010): missing 0; bleed 963 (dark) and 4 (cls.).
- The whole of S: missing 0 of 1,420,136 (dark); bleed 49,608 (dark) and 7,282 (cls.).
  Line px changed by cleanup, over the whole of S: 9,267. This is not comparable with
  `v2.py`'s 9,060 (two crops, and pixels the opening did not keep) or with the p50
  table's last column (crops 1 + 2).
- Times: colors stage 131.1 s (its log; B at p50 also took 131.1 s, by chance);
  `traced_fine` with maps 108.0 s.
- `make_colored_flat` at 3.0 mm built the model in 265.2 s (under cProfile), peak
  2.93 GB, verdict NOT CERTIFIED. Every check passed except F6.slicer, which is UNKNOWN
  until the model is sliced, and F3.thin_regions on each of the 4 bodies, which is
  UNKNOWN because it is information only.
- By eye (Claude, on the hat crop): the hat's outer edge, the fold line, the band's
  edges and the pom-pom ring are all traced and smooth. The narrow left end of the red
  strip on the brim becomes line, as the red narrower than 0.4 mm does in `v2.py`.

| Run (5th percentile) | w (px) | e = grow_px | grow_mm | Hat crop (990,400): missing (dark / cls.) | Bleed (dark / cls.) | Beak crop (1230,700): missing, bleed (dark / cls.) | Crop (1064,1010): missing, bleed (dark / cls.) |
|---|---|---|---|---|---|---|---|
| C, extract 4 | 10.0 | 1.367 | 0.0537 | 0 of 106,336 / 0 of 157,752 | 11,802 / 2,851 | 0; 6,369 / 0; 244 | 0; 963 / 0; 4 |
| B, extract 6, merge [5, 0] | 10.0 | 1.367 | 0.0537 | 0 of 106,336 / 0 of 156,774 | 11,118 / 2,833 | 0; 6,238 / 0; 518 | 0; 798 / 0; 3 |

**Run B at the 5th percentile** (`extract` 6, `merge: [[5, 0]]`): the same w and e as C,
and the same look. But `make_colored_flat` refused to build it: "the colored geometry
was refused: 2 pinch points remain after 4 rounds of joining, first at
(28.56244659423828, 14.648479461669922) (labels [0])". The point is in model mm, at
source px (999.5, 1311.0). B's build was refused for pinch points. This is a known issue and it was
not pursued, because the chosen plan is C.

**The built code:** with the rule `color.outline.trace_width_percentile` (5) in the code
(this commit), and no patch, `measure_trace.py jobs/roadie-holiday-ornament OUT 4 --flat`
reproduced run C at the 5th percentile exactly. The trace block's numbers (w, e,
grow_mm, the opening) and every count in the crops and the whole of S were the same, and
labels.png, the crop images, model.3mf and top.png were byte for byte the same. Times:
colors stage 116.5 s; `traced_fine` with maps 83.3 s; `make_colored_flat` 266.3 s, peak
2.93 GB, with the same checks. After the method was renamed `traced-outline/2` (the trace
block also records `width_percentile` 5.0), a second run gave the same counts and the same
files again; its times are not comparable, because another job ran at the same time.

**Limit:** lines drawn thinner than the 5th percentile of the traced line's width still
grow by too little, and the cleanup can still remove them.

**The owner's decision (2026-12-02):** asked whether the growth should be set from the
thinnest 5% of the traced line, with 4 extracted colors for the job, the owner answered
"1) yes. Proceed to 2-7". The rule `color.outline.trace_width_percentile` (5) records the
choice.

## Addendum, the outer edge (2026-12-02)

**The finding.** The job `roadie-holiday-ornament` (`outlines: trace`, `extract` 4,
`outline_color: [1]`, `outline_width_mm` W = 0.5, 60 mm, 3.0 mm thick, a 5 mm hanging
hole, `traced-outline/2`) sliced NOT CERTIFIED on both faces with the pinned OrcaSlicer
2.5.0, and only the required silhouette `F3.edge_coverage` failed. Face up its worst gap
was 0.587 mm and 16.8% of the edge samples were over the allowance; face down 1.586 mm
and 78.0%. On the face-up skin layer z 2.6 mm, 7,586 of the 7,595 edge samples over the
allowance are on the traced line (tool T1). That is 99.9%. The investigation's analysis
puts 7,584 of the 7,595 on the model's outer boundary, where OrcaSlicer prints no T1 bead
at all.

**The cause.** In `tdmg.color_trace.trace_line` the growth is clipped to the model's
outline S (`grown = grow_line(drawn, grow*s) & inside`). At the outer edge the line can
only grow inward, so it ends narrower than W there. The traced line along the model's
outer edge is 0.40-0.45 mm wide where W is 0.5 mm.

**The profile.** The pinned A1 process profile (`0.20mm Standard @BBL A1`, flattened in
`artifacts/tools/orcaslicer-2.5.0/profiles-flat/process.json`) has `wall_generator =
classic`, `detect_thin_wall = 0`, `wall_loops = 2`, `outer_wall_line_width = 0.42`,
`inner_wall_line_width = 0.45`, `top_surface_line_width = 0.42`,
`initial_layer_line_width = 0.5` and `layer_height = 0.2`. With classic walls and thin
walls off, a band too narrow for a wall loop gets no bead.

**How it was measured.** `edge_widths.py` (here) takes every silhouette edge sample of
`F3.edge_coverage` on the first multicolor layer face up and the first two face down. For
each sample it finds the body that owns the edge (T1 when the sample is within 0.01 mm of
T1's section) and that body's local band width: 2 x the largest inscribed disc that
touches the sample, on a 0.01 mm raster. It then gives the share of samples over the
allowance in each width bin. The builds come from `run_width.py` (here), which copies the
job's selection into a scratch folder and runs `make_colors`, `make_colored_flat` and
`make_color_slice` with the job's settings and the given W. No job data is in this
folder. Software measurements on one image; nothing was printed.

**Measured share of T1 edge samples over the allowance, by local line width** (the job's
build, W = 0.5; n = samples in the bin):

| Local T1 width (mm) | Face up, z 2.6 (allowance 0.2) | Face down, z 0.4 (allowance 0.2) | Face down, first layer z 0.2 (allowance 0.275) |
|---|---|---|---|
| 0.40-0.45 | 89.7% (n 6,575) | 89.3% (6,423) | 97.4% (6,422) |
| 0.45-0.50 | 60.6% (1,774) | 64.4% (1,949) | 87.1% (1,935) |
| 0.50-0.55 | 3.5% (14,231) | 3.3% (13,818) | 96.0% (14,149) |
| 0.55-0.60 | 0.0% (14,598) | 0.0% (14,963) | 90.6% (14,722) |
| 0.60-0.65 | 0.0% (1,180) | 0.0% (1,211) | 14.3% (1,161) |
| 0.65-0.70 | 0.0% (662) | 0.0% (754) | 2.1% (721) |
| 0.70 and above | 0.0% (5,609) | 0.0% (5,543) | 0.0% (5,544) |

Skin layers: 90% of the T1 edge samples are over the allowance at 0.40-0.45 mm, 61% at
0.45-0.50 mm, 3.5% at 0.50-0.55 mm and 0% at 0.55 mm and above.

The face-down first layer is over the allowance in most bins up to 0.60 mm, and reaches
0% only from 0.70 mm.

In the build at W = 0.6 the 0.55-0.60 bin was not quite clean on the skin layers: 0.5% of
13,372 samples face up (z 2.6) and 0.4% of 13,202 face down (z 0.4) were over the
allowance, and 0.0% from 0.60 mm. At W = 0.8 the face-down first layer had 1.4% of 12,803
samples over at 0.65-0.70 mm and 0% from 0.70 mm.

**Wider outlines everywhere** (the same build at each W; `F3.edge_coverage` of the
silhouette, worst gap in mm and share of samples over the allowance; T1 is that tool's
own `F3.edge_coverage`, a warning):

| W (mm) | grow_mm | Face up | Face down | Look (regions.png crops of the hat, tail and beak) |
|---|---|---|---|---|
| 0.5 (the job) | 0.054 | NOT CERTIFIED: 0.587, 16.8%; T1 FAIL | NOT CERTIFIED: 1.586, 78.0%; T1 FAIL | the approved look |
| 0.6 | 0.104 | NOT CERTIFIED: 0.583, 8.9%; T1 FAIL | NOT CERTIFIED: 1.224, 64.9%; T1 FAIL | slightly heavier lines |
| 0.7 | 0.154 | NOT CERTIFIED: 0.488, 0.85%; T1 FAIL | NOT CERTIFIED: 1.065, 36.8%; T1 FAIL | heavier; the thin red streaks in the crest fill with line |
| 0.8 | 0.204 | NOT CERTIFIED: 0.438, 0.11%; T1 PASS | NOT CERTIFIED: 0.880, 14.2%; T1 FAIL | heavier again |
| 1.0 | 0.304 | NOT CERTIFIED: 0.386, 0.16%; T1 PASS | NOT CERTIFIED: 0.629, 0.24%; T1 FAIL | much heavier; the eye's white crescent shrinks |

Wider outlines everywhere fix the outer edge only from 0.8 mm face up and 1.0 mm face
down, with a much heavier look.

**The hole.** The hole is cut after the colors (`tdmg.colored_flat`, step 2b), 0.91 mm
from the outer edge of the hat. That leaves a thin red crescent between the hole and the
traced black line along the hat's edge; OrcaSlicer prints no bead in it. At W = 0.8
(face up) and W = 1.0 (both faces) the only samples left over the allowance are at the
hole's edge (face up 0.8: worst 0.438 mm at (30.51, 50.40) mm, 2.5 mm from the hole's
centre (32.79, 49.36) mm). `F3.hole_wall` passes in every build: the plastic is there
below the skin.

**The owner's choice (2026-12-02).** Offered a fix of the outer edge and the hole, a
wider outline everywhere, or printing as is, the owner chose:
"Fix outer edge + hole (Recommended)". Face up is the target face.

**Reproduce:**

    uv run python research/verification/2026-12-01-traced-outline/run_width.py 0.5 OUTROOT
    uv run python research/verification/2026-12-01-traced-outline/edge_widths.py \
        OUTROOT/w0.5/colored_flat OUTROOT/w0.5/slice OUT.json

`run_width.py` builds at the code it runs with; the numbers above are from
`traced-outline/2` (commit 1a7d949). The W = 0.5 rows are the job's own slice
(`jobs/roadie-holiday-ornament/slice/`); the other widths are `run_width.py` builds. Each
build took about 6 minutes and each slice about 2 minutes on the PC.

**The fix, built and sliced (2026-12-02).** `traced-outline/3` (the line widened at the
outer edge to `color.outline.trace_edge_width`, 0.55 mm) and `hole-rim/1` (the colors at
the hole's rim opened again at `flat.sliver.opening_width`, the hole counted as outside,
and the line widened at the rim), built from a copy of the job's selection with the
job's settings (`outline_width_mm` left at its default, 0.5 mm) and sliced on both faces
with the pinned OrcaSlicer 2.5.0 and PrusaSlicer 2.9.7. Not written to `jobs/`.
- Trace block: `edge_width_mm` 0.55; `drawn_px` 2,629,797, `grown_px` 328,612, `edge_px`
  96,494, `cleaned_px` 40,329 (the job: 36,268).
- Hole block: clearance 0.910 mm, both hole checks PASS; rim `opening_px` 10.187,
  `edge_width_px` 14.007, `reach_px` 58.15 (fine px), `widened_px` 1,118, `cleaned_px`
  1,361.
- Face up: NOT CERTIFIED, by `F3.edge_coverage` only: worst gap 0.387 mm, 0.044% of the
  samples over the allowance, at (30.86, 50.94) mm, 2.50 mm from the hole's centre. On
  the skin layer z 2.6, 21 of 45,135 samples are over, all on the red base color (T0) at
  the hole's rim: 9 on a red piece 0.48 mm wide, which the 0.4 mm opening keeps, and 12
  on a narrower red part (local width 0.06-0.39 mm). The traced line (T1) has 0 of
  44,807 samples over (36,389 of them at 0.55-0.60 mm). T1's own `F3.edge_coverage` (a
  warning) still FAILs: 1.713 mm, 4.6%.
- Face down: NOT CERTIFIED, by `F3.edge_coverage` only: worst gap 1.396 mm, 37.8%. On
  the first layer 17,042 of the 17,083 samples over are T1, all in the 0.55-0.60 mm bin
  (46.7% of its samples), as measured above for face down; on z 0.4, 20 samples over,
  all T0 at the hole's rim.
- The look (a scratch comparison of the two `top.png` files): 25,878 of 2,276,123 model
  pixels changed. Away from the hole, 94.8% of them lie within 0.6 mm of the outer edge;
  the rest are 50 small pieces up to 0.96 mm deep, where the widening left a color strip
  narrower than the opening and the cleanup gave it to the line.

So the outer edge is fixed face up, and the one failure left face up is red at the
hole's rim in pieces wider than the 0.4 mm opening but narrower than a bead.

**The rim's red (2026-12-02).** The face-up samples over the allowance in that build
were all red (T0) at the hole's rim, none on the line. This sentence is the one a rule
cites:

At the hole's rim face up (z 2.6 mm), 21 red edge samples were over the allowance: 9 on a red piece 0.48 mm wide and 12 on narrower red (0.06-0.39 mm).

The 0.4 mm opening keeps a piece 0.48 mm wide, and OrcaSlicer printed no bead in it. So a
piece of any color at an edge narrower than about 0.55 mm can go unprinted, not only the
line. On the controller's decision (2026-12-02) the rim's opening became the larger of
`flat.sliver.opening_width` and `color.outline.trace_edge_width`.

**The fix with the rim opened at 0.55 mm (2026-12-02).** The same rebuild and slice
(scratch copy, the job's settings) with the rim's opening at 0.55 mm:
- Hole block: clearance 0.910 mm, both hole checks PASS on both faces; rim `opening_mm`
  0.55, `opening_px` 14.007, `reach_px` 58.15, `widened_px` 1,118, `cleaned_px` 13,534.
  The trace block is unchanged (`edge_px` 96,494, `cleaned_px` 40,329).
- Face up: PRINTABLE. `F3.edge_coverage` PASS, worst gap 0.153 mm, no sample over the
  allowance. T1's own `F3.edge_coverage` (a warning) FAILs: 1.714 mm, 4.5%.
- Face down: NOT CERTIFIED, by `F3.edge_coverage` only: worst gap 1.396 mm, 37.4% of the
  samples over the allowance, on the first layer only (the line at the outer edge needs
  about 0.70 mm there).
- In `top.png` the red piece left of the hole became line, joining the black fold line
  into a wider black wedge at the hole's left; the red crescent right of the hole,
  wider than 0.55 mm, stays.

The traced line in the fix build, as one sentence a rule cites (the build with the rim
at 0.4 mm, face up):

In the fix build face up (z 2.6 mm), the traced line (T1) had 0 of 44,807 edge samples over the allowance, 36,389 of them at 0.55-0.60 mm.

**After the review of the edge and rim fix (2026-12-03).** The rim's nearest kept colors
became the whole map's, and a halo beside the rim is cleaned once at
`flat.sliver.opening_width` (`research/reviews/2026-12-01-traced-outline-and-hole/
codex-review-edge-and-rim.txt`, Medium 1; Claude's review, Important 1). The same
rebuild and slice:
- Rim: `cleaned_px` 13,534 (unchanged), `halo_cleaned_px` 970, `halo_px` 101.0 fine px,
  `widened_px` 1,118.
- Face up: PRINTABLE; `F3.edge_coverage` PASS, worst gap 0.144 mm, no sample over.
- Face down: NOT CERTIFIED by `F3.edge_coverage` on the first layer only: 1.396 mm,
  37.4%.
- By eye, `top.png`: the red speck left of the hole is gone; the halo's cleanup narrowed
  the black fold line to a neck of about 0.2 mm where it joins the black wedge left of
  the hole (inside the model, so no required check measures it).

**After Codex's review of the fixes (2026-12-03).** Codex
(`research/reviews/2026-12-01-traced-outline-and-hole/codex-review-edge-and-rim-fixes.txt`)
showed that one opening and a nearest-color fill could thin a precleaned 0.50 mm line
beside the rim to 0.35 mm (rim pass) and 0.20 mm (halo pass). Repeating the halo pass
until nothing changed did not settle on that case. Over the whole halo it crept along an
acute contact with the hole for 35 passes, ending with the base in a thin taper at the
rim. On the ring beyond the rim only, four pixels flipped back and forth for ever. So
the method changed instead:
- the rim pass removes only the thin pieces that touch the hole;
- a removed pixel takes the nearest pixel of another color that stays, or a kept pixel
  of its own color;
- the halo runs once, on the ring beyond the rim, on the pieces that touch a changed
  pixel.

On Codex's case the line stays 20 fine px or wider at row 175, and opened at 0.4 mm it
stays one piece. The same rebuild and slice:
- Rim: `cleaned_px` 14,427, `halo_cleaned_px` 191, `widened_px` 1,118. `clean_rim`
  took 4.6 s on the job's map; its window was 926 x 927 fine px.
- Face up: PRINTABLE; `F3.edge_coverage` PASS, worst gap 0.172 mm, no sample over.
- Face down: NOT CERTIFIED by `F3.edge_coverage` on the first layer only: 1.396 mm,
  37.4%.
- By eye, `top.png`: the fold line left of the hole joins the black wedge with no neck,
  and no red is left between them.

**The postcondition (2026-12-03).** Codex
(`research/reviews/2026-12-01-traced-outline-and-hole/codex-review-edge-and-rim-fixes2.txt`)
showed two maps on which the fill still makes a neck (a 0.5 mm stripe through the hole,
narrowed to 0.125 mm) or islands (three-color stripes, 20 pieces that a 0.4 mm opening
removes whole). On the controller's decision, `clean_rim` now checks its result instead
of trying to repair every map (`tdmg.hole_rim.check_thin`). Near the hole, each color's
pieces before and after are compared under an opening at `flat.sliver.opening_width`.
A new piece that the opening removes whole, or splits into more parts than it had,
refuses the hole: "try another hole diameter". Both of Codex's maps are refused. The
check also found an island of line that the rim's widening had made past a groove, and
the widening now stops at the line's own connected part.

On the job (the same scratch rebuild and slice), the check passed, and face up is
PRINTABLE. Every output file is byte-identical to the previous build. In `colored.json`
the only difference is the new `hole.rim.checked`. But `clean_rim` now takes 243 s
instead of 4.6 s: the check compares whole pieces, and the traced line is one piece
across the whole model, so its window grows to the whole map.
