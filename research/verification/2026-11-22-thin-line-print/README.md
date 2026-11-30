# A 0.41 mm drawn line, printed: it left a gap, 2026-11-22

**What this is:** the first print of a plan with `colors.thin_lines: widen`
(`docs/plans/2026-11-19-widen-lines-design.md`). Validation level: calibrated (printed
on our printer), for this one print only.

## What was printed

- **The job:** `roadie-thanksgiving`, a 4-color Thanksgiving Roadie, 60 mm wide, 2.5 mm
  thick, colored skin 0.6 mm (`color.skin.depth_mm`). The turkey has two thin red lines
  inside brown, drawn by `thin_lines: widen` at 0.41 mm (`color.lines.width`, the
  owner's number). Red #f50506 is the base color, so each line was a 0.41 mm strip of
  the base body that rose through the brown skin to the top.
- **The file:** `jobs/roadie-thanksgiving/colored_flat/model.3mf`, SHA-256
  `bad109a321f0eb72ce767a9adf2d3993961fffb3e5801a7b381289e5b8dba69d` (the job is
  git-ignored; the file reaches the library only through `tdmg finish`).
- **How:** face up (as `model.3mf` opens), sliced and printed from Bambu Studio by the
  owner on the A1 with the AMS lite. Filaments: red #F50506, white #F5F3F3, dark brown
  #4A1A14, yellow #F0EE15.
- **What tdmg had said:** the pinned OrcaSlicer 2.5.0 slice was face down PRINTABLE,
  face up NOT CERTIFIED (on layer 10, the first skin layer, only red printed:
  `F6.tool_placement`, `F6.color_changes`, `F3.edge_overprint`). Face down, the per-tool
  warning `F3.edge_coverage.T0` showed red edge 4.458 mm from red plastic on 3 layers,
  on the turkey's lines; the line-width sweep in
  `research/verification/2026-11-19-widen-lines/README.md` showed the same at 0.41 mm
  face up (3.884 mm). The required line-coverage check (widen plan, Task 5b) was not yet
  built, so the gap was a warning only.

## The owner's words

The print (recorded as confirmation 3 of the job, `--route ams --face up
--accept-not-certified`, dated 2026-11-22):

> I printed it; it looked quite good and I'm happy with the product. However teh fine
> lines of red that helped define the turkey did not print, but instead a gap was left
> where the lines should have been.

In the same message: "That is actually a pretty good result, as a gap in teh brown helps
delineate teh leg (etc) of teh chicken just as well, if not better, than the red outline
would have done".

Asked, on 2026-11-22, (1) whether to record the print accepting that face up was NOT
CERTIFIED, (2) whether the top looked complete, with no missing color and no red where
it should not be, and (3) whether the bottom of the grooves was red or just looked like
a dark gap, the owner answered: "Yes, yes, gap".

## What this shows, and what it does not

- **Shown, for this print:** a 0.41 mm strip of one color inside another, in the 0.6 mm
  skin, printed face up from Bambu Studio on the A1, did not print as a line. The
  neighbouring brown stopped at the strip's edge, so the strip came out as an open,
  dark-looking groove. A line this thin does not print as a colored line.
- **Shown, for this print:** the groove read as a border. The owner judged it as good
  as or better than the red line would have been.
- **Shown:** Bambu Studio's face-up slice did not have the layer-10 fault that the
  pinned OrcaSlicer's face-up slice had (the owner saw a complete top). This is one
  print; it does not show why OrcaSlicer differs.
- **Not shown:** whether a wider line (0.45 to 0.6 mm) prints as a line; whether face
  down behaves the same; whether a groove narrower than 0.41 mm stays open; how deep the
  groove was (the owner saw a dark gap, not the red base).

## What follows

- `thin_lines: widen` at 0.41 mm should not be PRINTABLE when the slicer leaves the
  lines empty: the required check `F3.line_coverage` (widen plan, Task 5b).
- The owner chose (2026-11-22) a third mode, `thin_lines: gap`: each thin line is cut
  as an empty, skin-deep groove of one width, default 0.41 mm, the printed value.

## Addendum, 2026-11-23: the line-coverage check on this job (software, not printed)

The required check `F3.line_coverage` (widen plan, Task 5b) was run on this job's
inputs, rebuilt in a scratch folder with the pinned OrcaSlicer 2.5.0 and PrusaSlicer
2.9.7 (validation: measured). A line sample counts only on layers where its host body
(brown) has a section, i.e. the skin layers; the allowance is
`acceptance.dimension.tolerance` plus the first layer's elephant-foot compensation.

| Line width | Face | F3.line_coverage | Worst gap | Where | Samples over | Face verdict |
|---|---|---|---|---|---|---|
| 0.41 mm (2 lines) | up | FAIL | 4.241 mm vs 0.2 | layer 11 (z 2.2), line item 0, model (52.62, 30.94) | 770 | NOT CERTIFIED |
| 0.41 mm | down | FAIL | 4.241 mm vs 0.2 | layer 2 (z 0.4), same point | 1158 | NOT CERTIFIED |
| 0.6 mm (1 line found) | up | PASS | 0 | layers 10 to 12 | 0 | NOT CERTIFIED (other checks) |
| 0.6 mm | down | FAIL | 0.626 mm vs 0.275 | layer 1, model (53.04, 31.38) | 23 | NOT CERTIFIED |

At 0.41 mm the check FAILs on both faces, which agrees with the print. Face up was NOT
CERTIFIED for other reasons at both widths (`F6.color_changes`, `F6.tool_placement`,
`F3.edge_overprint.T0`, the OrcaSlicer layer-10 fault). At 0.6 mm the plan found one
line, not two. **How to run:** from the repository root, with
`jobs/roadie-thanksgiving/` present (the job is git-ignored, so the script runs only while
it exists, like the 2026-11-19-widen-lines scripts):
`uv run python research/verification/2026-11-22-thin-line-print/measure_line_coverage.py job OUT`
(or `0.6` in place of `job`), with `OUT` a folder outside the repository; it prints the
table's rows for both faces. The table above came from the scratch script this one was
cleaned from; its logs were not kept.

## Addendum, 2026-11-24: the same job with `thin_lines: gap` (software, not printed)

The job's inputs were remade with `thin_lines: gap` (the job's other colors settings,
`gap_width_mm` at its rule default, 0.41 mm), built and sliced on both faces with the
pinned OrcaSlicer 2.5.0 and PrusaSlicer 2.9.7, in a scratch folder outside the repository
(validation: measured). The plan found the same two lines and cut both; the red stays a
final color (it is the base). The model has 2 grooves, 5.63 mm² in all; the glue route is
not built.

| Groove width | Face | F3.gap_open | Worst sample | Where | F3.edge_overprint | Face verdict |
|---|---|---|---|---|---|---|
| 0.41 mm (2 grooves) | up | PASS | 0.188 mm from plastic, need 0.005 mm | layer 11 (z 2.2), item 0, nearest T2, colored.json (55.64, 32.28) | FAIL | NOT CERTIFIED |
| 0.41 mm | down | UNKNOWN | not measured | - | UNKNOWN | NOT CERTIFIED |
| 0.41 mm, re-run 2026-11-30 with `Bridge` read | down | PASS | 0.188 mm from plastic, need 0.005 mm | layer 2 (z 0.4), item 0, nearest T2, colored.json (55.64, 32.28) | PASS | NOT CERTIFIED |

- **Face up:** the grooves stay open (no sample covered; the nearest plastic is 0.188 mm
  from a centre line). The face is NOT CERTIFIED for the same OrcaSlicer fault as the
  widen plan: on layer 10, the first skin layer, only red prints (`F6.color_changes`,
  `F6.tool_placement`, `F3.edge_coverage`, `F3.edge_overprint`, `F3.edge_overprint.T0`).
- **Face down:** OrcaSlicer exits 0, but the G-code cannot be measured: on the layers
  just above the grooves (at the bed face down) it prints a `Bridge` feature over them,
  which the reader does not know (it knows `Internal Bridge` only), so every G-code
  check, `F3.gap_open` included, is UNKNOWN.
- **Face down, re-run 2026-11-30** after `Bridge` was added to the model features (see
  the paragraph below): the G-code is measured. The grooves stay open (`F3.gap_open`
  PASS, the same worst sample as face up). The only required check not passing is the
  whole model's `F3.edge_coverage`: FAIL, 0.399 mm against 0.2 mm on layer 2 (z 0.4, a
  skin layer), at face-down model (9.85, 31.40) mm, the point face up names as (50.15,
  31.40) mm, beside the turkey's grooves; 3 layers are over. Face up was re-run too and
  is unchanged.
- **Neither face is PRINTABLE.** No face is preferred.

How to run (while `jobs/roadie-thanksgiving/` exists):
`uv run python research/verification/2026-11-22-thin-line-print/measure_gap_open.py default OUT`
(or a width in mm in place of `default`), with `OUT` a new folder outside the repository.
It prints the plan's summary and the table rows, and leaves the plan's `regions.png` and
the build's `top.png` in `OUT/colors/` and `OUT/colored_flat/`.

**Remove and widen unchanged (byte identity, 2026-11-30).** With the gap code (Tasks
1-4, the `Bridge` feature and the spec-review fixes) in the working tree,
`uv run python research/verification/2026-11-22-thin-line-print/compare_remove_widen_bytes.py 8bc2e0c OUT`
printed `compared 53 files against 8bc2e0c: 0 differ` on the Windows PC: every
`tdmg colors` output (colors.json, labels.png, regions.png) of `lined_disc` and
`roadie_like` with no config file, `thin_lines: remove`, `thin_lines: widen` and widen with
`outlines: keep`, and every `tdmg flat --colors` output of `lined_disc`'s no-config and
widen plans. Earlier runs of the same comparison, against 13a204c and then 8bc2e0c, also
found no difference. The files are compared byte for byte on one machine: hashes are not
pinned, since the PNG and float results are not shown to be the same across machines. The
script checks, and prints, that each build imported tdmg from its own tree (REV's
extracted `src/`, then this checkout's); re-run after the quality review's fixes, it again
printed `compared 53 files against 8bc2e0c: 0 differ`.

**The `Bridge` feature face down (observation, 2026-11-24).** The pinned OrcaSlicer's
face-down G-code of this run has one `; FEATURE: Bridge` section, on layer 4 (the first
layer above the 0.6 mm skin, which is at the bed face down), over the grooves: 47 moves
longer than 0.5 mm, all with `; LINE_WIDTH: 0.4` and `; LAYER_HEIGHT: 0.2`. Their written E
per mm is 0.980 times the rectangle-with-round-ends bead (h (w - h (1 - pi / 4))) and
0.557 times the round bead (pi w^2 / 4), with the filament's `filament_flow_ratio` 0.98, so
they are not round beads. The G-code's config says `thick_bridges = 0` and
`thick_internal_bridges = 1`. The v2.5.0 source agrees
(https://github.com/OrcaSlicer/OrcaSlicer/tree/v2.5.0): `ExtrusionEntity.cpp` names
`erBridgeInfill` "Bridge" and `erInternalBridgeInfill` "Internal Bridge" (lines 705-706);
`Fill/Fill.cpp` gives a non-internal bridge surface `erBridgeInfill` (lines 988-992) and
its flow from `LayerRegion::bridging_flow(role, is_thick_bridge)` (lines 1068-1073), with
`is_thick_bridge` from `thick_bridges` for an external bridge; `LayerRegion.cpp`
`bridging_flow` (lines 58-85) makes a round `Flow::bridging_flow` only when the bridge is
thick, and otherwise the normal flow with the bridge flow ratio; `PrintConfig.cpp` defaults
`thick_bridges` to false and `thick_internal_bridges` to true (lines 2416-2432). So under
the pinned profile `Bridge` is a rectangular bead, unlike `Internal Bridge`. Decision
(2026-11-30): `Bridge` is added to `tdmg.printed.MODEL_FEATURES` only, read as the normal
rectangle bead, and not to `BRIDGE_FEATURES`; a profile with `thick_bridges` on writes a
round bead's E, which the reader's amount check refuses (UNKNOWN).
