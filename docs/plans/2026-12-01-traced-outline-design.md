# A traced outline for soft-edged drawings: design

**Status:** **built** (2026-12-02), to plan
`docs/plans/2026-12-01-traced-outline-and-hole.md`, in commits 9c7c6ac, b835c2d, ef4a487,
3b9d4f6, 938240e and 9d4bb3a; docs and skill in the commit that adds this line. Two
changes while building are marked "Changed" in item 3 below (w is the traced line's own
width at the 5th percentile). Not yet printed. Before: the look was approved by the owner
on 2026-12-01, on a prototype ("vamazing work, the new image looks great. Make sure you
update all relevant documentaiton and skills with these learnings, then let's proceed").

**Evidence:** `research/verification/2026-12-01-traced-outline/README.md` (software
measurements on one image; no print).

## The problem

`roadie-holiday-ornament` is a generated JPEG in which every color border carries a dark
line about 0.39 mm wide at 60 mm. The owner wanted the line printed black. With
`outlines: keep`, the owner said: "the image on the right has some missing borders as
well as some borders that \"bleed over\" too much. Border lines should be smooth, as the
are on teh original image".

Cause: `keep` redraws the line at one width along the ridge of the pixels that the
thinness rule calls outline. On a soft-edged JPEG the blend tones are their own extracted
colors, so the family either misses parts of the line (gaps) or takes blend edges
(bleed). Ridges of noisy masks also give spurs and blobs at joins and line ends.

## The owner's choices (2026-12-01)

- Offered "build the traced outline as a new feature (recommended)", "the same, printed
  larger" or "accept today's result", the owner chose **1**: 60 mm, lines thickened to
  the printable minimum.
- After `extract: 4` with `outline_color: none` was shown (smooth, but the thinnest lines
  lost), offered "A, a small thicken-instead-of-remove feature (recommended)" or "B, use
  the existing setting now": "Go with A, but note that the image looks great in 3 of the
  4 tiles (top right, bottom right, bottom left) but the top left tile has many errors in
  teh outline placement".
- Shown two thickening prototypes and asked whether the line or the color between lines
  wins where both cannot print: "These are all bad - run a few iterations and review them
  yourself, the revert to me". The third prototype (below) was approved.
- 2026-12-02, after the built trace lost the hat's thin lines (plan Task 8): asked
  whether the line's growth should be set from the thinnest 5% of the traced line
  (which gives the approved prototype's growth) and the job use 4 extracted colors:
  "1) yes. Proceed to 2-7".

## Dead ends (measured; details in the evidence README)

1. Every existing `keep` setting tried: missing 0-2.3% of the drawn line, or bleed
   2.6-23.5% of the band, with lumps at joins.
2. `extract: 4`, `outline_color: none`: the line as an ordinary color is smooth and in
   place, but cleanup removes every part under 0.4 mm (the hat, pom-pom and band
   outlines).
3. Thickening the thin parts with `stroke_band` at source resolution: the outer-edge
   rule of `stroke_band` ate the narrow red of the head feather; edges stayed
   pixel-stepped.
4. Giving thickened pixels back to colors that would lose area: it gave back almost all.

## The design

1. **Setting:** `colors.outlines` gains a third value, `trace` (with `drop`, the default,
   and `keep`). It is an owner style choice. Plans without it are byte-identical to
   today. `outline_color` picks the line color as under `keep` (`auto` or a list; the
   core, the family's darkest member, is the line color). `outline_width_mm` is the
   target line width W (default: the rule `color.outline.keep_width`, 0.5 mm; it must
   exceed `flat.sliver.opening_width`, as under `keep`). It is not a minimum: every line
   grows by the same e (item 3), so a line part drawn thinner than w stays thinner than
   W, and cleanup removes it only below the opening (Codex review 2026-12-01, round 2).
2. **The colors stage** runs as under `drop`: the family's pixels go to the nearest other
   color, then merges and cleanup, so the source-resolution labels hold no line. It
   records the line color (the core's RGB, as `keep` paints it) and the drawn width
   w = `stroke_width_px` of the family's strokes (the existing measure).
3. **Tracing, on the fine map** (supersample s, after `smooth_labels`, where `widen`
   draws and `gap` cuts):
   - The cutout is blurred with a Gaussian of a new rule, color.outline.trace_blur_px
     (planned; 0.8 source px: a hypothesis, measured on this image against JPEG noise), upsampled
     bicubically to the fine grid, and converted to CIELAB.
   - Each fine pixel inside the smoothed silhouette takes the nearest of the plan's
     final colors plus the line color, in Lab. The pixels that take the line color are
     the drawn line, placed between source pixels.
   - The line is grown by a disc of radius e = max(0, (W - w x mm_per_px) / 2), in fine
     pixels, and clipped to the silhouette.
     Every line grows by the same amount, so joins and ends stay smooth (no ridges are
     used).
     - Changed while building (2026-12-01, plan Tasks 4-5): w is the **median** width of
       the traced line itself (2 x the distance to its edge at its ridge, on the fine
       map, before growth), not the family's `stroke_width_px` of item 2. The family
       counts the blurred fringe tones and takes the 90th percentile: on the test
       cartoon it read 4.0 px against a traced line of 2.0 px, so e was too small and
       cleanup removed the whole line. The approved prototype used the median of the
       drawn line too. Line parts thinner than the opening less 2e are still removed.
     - Changed again (2026-12-02, plan Task 8, owner's choice above): w is the **5th
       percentile** of the traced line's width, the rule
       `color.outline.trace_width_percentile`. On the job the median (12.5 px) gave
       e = 0.12 px, and cleanup removed the hat's thinner lines (traced p10-p50 about
       9.5-10.5 px, dark pixels about 8-11 px; the evidence README's addendum); the 5th
       percentile (10.0 px) gives e = 1.37 px, the approved prototype's value, and keeps
       them.
   - The grown line is painted over the fine map.
4. **Fine-map cleanup:** after painting, each color's regions on the fine map get the
   same opening as cleanup (`flat.sliver.opening_width`, in fine pixels), and removed
   pixels take the nearest kept pixel's color. Narrow color strips between lines (the
   pointed feather tips) become line; that is the printable result.
5. **Records and preview:** `colors.json` records the mode, the line color, w, W, e, the
   blur and the method version. `regions.png` shows the traced fine map, so the owner
   reviews exactly what is built, with a legend row for the line. A plan with a traced
   line has no glue version, as under `keep`.
6. **Geometry and checks:** the line is an ordinary inlay color in the 3D model, as a kept
   band is. The required checks are those of a `keep` plan. The known open issue that
   outline-kept plans can fail face down (STATUS) may apply; tdmg reports it per face.

## Not covered here

- **The hanging hole** for the ornament is a separate design. The job waits for both.
- Photos (`roadie-mural`) have the same fringe problem but other causes too; trace may
  help there, untested.
- How a 0.5 mm black line between colors prints on the A1 is untested. The 0.41 mm red
  lines of `roadie-thanksgiving` did not print; those were lines inside one color, drawn
  by `widen`.

## Testing

- Unit tests on synthetic drawings: a soft line between two colors is placed within a
  fine pixel of its drawn centre; a line narrower than W grows by e on both sides; a line
  part narrower than the opening is removed by cleanup (not "every line is at least W":
  plan question 4); when the opening would remove every pixel of the map, cleanup
  changes nothing (`trace_line`'s fallback; Codex review 2026-12-01, round 3); a color strip narrower than the opening
  becomes line; `drop` and `keep` records are unchanged (byte comparison, as for
  `thin_lines`).
- On the job: the evidence README's measurements (missing and bleed) as a regression,
  and the owner's review of `regions.png`.

## Addendum 2026-12-02: the outline along the model's outer edge

**Found:** `roadie-holiday-ornament` (trace, 0.5 mm, 3 mm, 5 mm hole) sliced NOT
CERTIFIED on both faces by `F3.edge_coverage` only. 99.9% of the edge samples over the
allowance are on the traced line along the model's outer edge, where OrcaSlicer 2.5.0
(pinned profile, `classic` walls, `detect_thin_wall = 0`) prints no bead at all. The
growth is clipped to the outline S, so at the outer edge the line grows inward only and
is 0.40-0.45 mm wide where W is 0.5 mm. Measured share of edge samples over the
allowance by local line width: skin layers 90% at 0.40-0.45 mm, 61% at 0.45-0.50, 3.5%
at 0.50-0.55, 0% at 0.55 and above; the face-down first layer 0% only from 0.70 mm.
Wider outlines everywhere fix the edge only from 0.8 mm (face up) or 1.0 mm (both
faces), with a much heavier look. Evidence:
`research/verification/2026-12-01-traced-outline/README.md`, addendum "The outer edge".

**The owner's choice (2026-12-02):** offered a fix of the outer edge and the hole, a
wider outline everywhere, or printing as is, the owner chose "Fix outer edge + hole
(Recommended)".

**Design:** wherever the traced line meets the model's outer edge, it is widened inward
to at least a new rule's width, `color.outline.trace_edge_width` (0.55 mm, from the
measurement above; face up is the target face, face down's first layer needs about
0.70 mm and is not covered). Lines inside the model keep the approved look. It is done
in the trace step, before the fine-map cleanup, so `regions.png` still shows what is
built; the owner reviews it again.
