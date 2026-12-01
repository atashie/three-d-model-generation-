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
