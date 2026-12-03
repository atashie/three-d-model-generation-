You are doing an independent, critical and adversarial review of a fix in this repository. Do not modify files. You may run read-only commands and tests (say which).

Read CLAUDE.md, then in research/reviews/2026-12-01-traced-outline-and-hole/ your reviews codex-review-edge-and-rim.txt and codex-review-edge-and-rim-fixes.txt with their prompts, for the context.

The fix is UNCOMMITTED on top of 1a7d949 (`git diff 1a7d949` plus untracked src/tdmg/hole_rim.py, tests/test_hole_rim.py and two research scripts). For your last Medium (the halo cleanup could return a sub-opening neck): repeating opening + nearest-kept fill did not settle on your case (it crept for 35 passes, or oscillated with period 2), so `tdmg.hole_rim` now uses a local method instead:
- rim pass: only thin pieces (8-connected, per color) that touch the hole are cut, at max(flat.sliver.opening_width, color.outline.trace_edge_width);
- fill: a removed pixel takes the nearest pixel of another color that stays, or a kept pixel of its own color, so a removed piece cannot regrow from its own remainder;
- halo: one pass at flat.sliver.opening_width on the ring beyond the rim only, on pieces touching a changed pixel; it never writes the rim;
- writes stay within `halo_px`; the window growth stays exact against the whole map.

Your neck case is a regression test (row 175 stays at least 20 fine px; the line opened at 0.4 mm stays one component; whole-map equality). On a scratch copy of the owner's job, face up is PRINTABLE and face down NOT CERTIFIED on its first layer only.

Look for: a remaining neck or sub-opening piece in the rim or halo (construct adversarial maps: thin pieces touching the hole that are part of larger regions, pieces touching both the rim and the halo, three colors meeting at the rim, an acute contact between a line and the hole, a hole near the map edge); a piece of one color that should have been cut but is not because it does not touch the hole; the fill choosing a color that leaves a new sub-opening piece; writes beyond `halo_px`; window dependence; the recorded counts and `_check_rim` still binding the record; the docs (docs/guide/pipeline-and-gate.md, docs/print-types/attributes/geometry-flat.md, docs/design/flat.md, the hanging-hole design addendum) describing the method truthfully; byte changes to plans without trace or a hole; cost at the job's size; tests that cannot fail.

Only report real, concrete defects with a reproduction or precise reasoning: severity High/Medium/Low, file:line, failure scenario, suggested change. If you find none of High or Medium severity, say so plainly. End with the most important remaining change, if any.
