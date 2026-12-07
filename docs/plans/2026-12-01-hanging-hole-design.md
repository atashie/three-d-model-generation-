# A hanging hole for ornaments: design

**Status:** **built** (2026-12-02), to plan
`docs/plans/2026-12-01-traced-outline-and-hole.md` (Tasks 9-11), in commits 21201d7,
f4633a6 and c56da11; docs and skill in the commit that adds this line. Not yet printed.
The owner chose its form on 2026-12-01 (below).

**Changed while building** (2026-12-02):
- Item 2: the highest centre is computed exactly on the vertical, segment by segment
  (plan, "Changed while building Task 9"), and the margin is one grid snap more:
  `needed = R + wall + 2 x snap + vd`.
- Item 2: a hole that fits only below the balance point is refused (plan question 9). The
  "largest diameter that would fit" in the message is rounded down to 2 decimals, and
  never named below `fdm.hole.min_diameter`.
- Item 4: `regions.png` (the colors preview) shows no hole, because the hole is cut after
  the colors; `top.png` is the first image with it. The status names the hole and its
  `clearance_mm`, the plastic between the hole's edge and the model's edge (0.910 mm on
  the job), not the centre's distance of 3.41 mm.
- Item 5: the two checks are `F2.hole_diameter` (UNKNOWN when the thickness is outside the
  rule's 2-6 mm depth range) and `F3.hole_wall`, measured on the built outline after the
  grid, required only with a hole. The glue plates are not checked for the hole.

## The owner's words (2026-12-01)

- The request, starting `roadie-holiday-ornament`: "Let's start work on a new project:
  roadie-holiday-ornament. Start with the attached image, and let's work to turn it into a
  3d printable object, but this time we'll additionally add a small \"hole\" to loop
  string or an ornament hanger from".
- Offered a loop tab above the balance point, a tab at the hat tip, or a hole through the
  hat, the owner answered: "Hole through the hat place straight through the bird's
  balance point so the ornament hangs level; this may not be the highest part of the hat".
- Asked what it hangs from (string or wire hook, about 3 mm; or ribbon, about 5 mm):
  "Ribbon".
- Shown a 5 mm hole drawn on the traced plan, with and without a 0.5 mm outline ring:
  "5 mm (Recommended)" and "Plain hole".

## Measured on the job (60 mm, 0.03927 mm/px)

- The balance point (the area centroid of the selection) is at source pixel (1106.6,
  1050.6), in the empty space between the tail and the legs.
- The vertical line through it crosses the model from y 297 to 812 px (20.2 mm: hat,
  head and neck) and again lower down (legs).
- The highest centre on that line where a 5 mm hole keeps `fdm.wall.min_thickness`
  (0.9 mm) of plastic to the outer edge is y = 425 px, in the hat, 3.41 mm from the
  edge. The hole takes most of the hat's red and cuts into the white band.

## The design

1. **Setting:** `colored_flat.hole_mm`, the hole's diameter in mm. Unset (the default)
   means no hole, and records are byte-identical to today. The value must be finite and
   at least `fdm.hole.min_diameter` (2.0 mm). There is no default diameter: the owner
   gives the number (here 5). R2 only for now; R1 (the keychain loop, STATUS) can reuse
   it later.
2. **Where:** on the vertical line (image up) through the balance point, as high as the
   hole fits.
   - The balance point is the area centroid of the model's outline (the smoothed
     silhouette tdmg builds). This assumes uniform thickness and density: every body is
     the same plastic family, and the colored skin is only `color.skin.depth_mm` deep.
   - The centre is the highest point on that line whose distance to the outline is at
     least the radius plus `fdm.wall.min_thickness`. The hole's centre is then above the
     balance point, so the ornament hangs level.
   - If no point fits, the build stops and says so, naming the largest diameter that
     would fit. It never moves the hole off the line.
3. **Cut:** a round through-hole (polygonised with the build's usual segments, as
   `tdmg.flat`'s buffers are) is removed from the outline before the bodies are built, so
   every body (base and inlays) gets the same hole. It is cut after the colors are
   placed, so no outline ring is drawn around it ("Plain hole"). The hole's own edge is
   a wall of the model, at least 0.9 mm from the outer edge.
4. **Records and preview:** `colored.json` records the diameter, the centre in mm and in
   source pixels, the balance point, the clearance to the edge and the rules used.
   `top.png` shows the hole. The status names it in the print instructions.
5. **Checks:** the existing gate runs unchanged on the holed model (watertight,
   partition, slices). The recorded clearance is checked against `fdm.wall.min_thickness`
   and the diameter against `fdm.hole.min_diameter`.

## Not covered, and untested

- Holes print slightly undersized (`fdm.hole.min_diameter`'s summary); how much on the
  A1 is untested (5 mm when this was written; the job now has 2 mm, see the addendum of
  2026-12-03).
- How level it hangs is untested: the centroid ignores the small density differences
  between filament colors.
- A hole placed by a point the owner picks, a ring around the hole, and R1 holes: not
  built until asked for.

## Addendum 2026-12-02: the colors at the hole's edge

**Found:** on `roadie-holiday-ornament` the hole, cut after the colors, leaves a thin red
crescent between the hole and the traced black line on the skin layers. OrcaSlicer
prints no bead there, and `F3.edge_coverage` fails at the hole on both faces; no outline
width fixes it (evidence: `research/verification/2026-12-01-traced-outline/README.md`,
addendum "The outer edge"). `F3.hole_wall` passes: the plastic is there below the skin.

**The owner's choice (2026-12-02):** "Fix outer edge + hole (Recommended)".

**Design:** after the hole is placed, the fine map is cleaned again around the hole's
edge, with the hole counted as outside the model: color pieces too thin to print that
touch the hole take, pixel by pixel, the color of the nearest pixel of another color that
stays (or a kept pixel of their own color), and a traced line meeting the rim is widened
as at the outer edge. (Changed 2026-12-03, after the Codex reviews of the build: first
"the nearest kept color", which could cut a line beside the hole into a neck. A
postcondition now refuses a hole whose cleanup would still leave a new piece too thin to
print; `tdmg.hole_rim` has the method.) Away from the hole the fine map is unchanged, so `top.png` equals
`regions.png` except at the hole, which `regions.png` does not show.

## Addendum 2026-12-03: a smaller hole

**The owner, after seeing the 5 mm hole in `top.png`:** "great effort, but the hole is too big by far (make it about a quarter its current size) and can be moved up slightly". Then: "Please proceed as you see fit, following those instructions, until the new model is generated".

**Done:** a quarter of 5 mm (1.25 mm) is below `fdm.hole.min_diameter` (2.0 mm), and no
rule was changed, so the job was set to `colored_flat.hole_mm=2`, the smallest allowed.
The design is unchanged: the hole still sits as high as it fits on the balance vertical,
so the smaller hole moved up by itself. Its centre went from y = 49.36 mm to 52.22 mm
(2.86 mm up), with 0.904 mm of plastic to the edge (`fdm.wall.min_thickness` 0.9 mm), so
it cannot go higher without a thinner wall. The rim cleaned 2,891 fine pixels (14,427 at
5 mm) and widened none. Sliced: face up PRINTABLE, face down NOT CERTIFIED on its first
layer, as before; about 31 minutes and 5.05 g (the slicer's own estimate).

**For a ribbon,** 2 mm is too small; a thread, a string or a wire hook fits. How much
under 2 mm it prints on the A1 is untested.
