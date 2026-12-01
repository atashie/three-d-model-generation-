# Independent review of the built gap-lines feature, 2026-11-30

Change: commit 8bc2e0c (plan `docs/plans/2026-11-23-gap-lines.md`, Tasks 1 and 2) and the
uncommitted Tasks 3 and 4 on top of it (the groove build, `F4.color_partition` with
grooves, the required check `F3.gap_open`, OrcaSlicer's `Bridge` feature), against the
design `docs/plans/2026-11-22-gap-lines-design.md`. This is the plan's Task 5.

**How the reviews were run:** OpenAI Codex CLI,
`codex exec --sandbox read-only --ephemeral -C <repo> -o <out> "$(cat <prompt>)" < /dev/null`.

| Round | Prompt | Response (verbatim) | Reviewed |
|---|---|---|---|
| 1 | `prompt-gap-lines.md` | `codex-review-gap-lines.txt` | 8bc2e0c and the uncommitted Tasks 3-4 |
| 2 | `prompt-gap-lines-fixes.md` | `codex-review-gap-lines-fixes.txt` | the round 1 fixes (uncommitted, on 8bc2e0c) |
| 3 | `prompt-gap-lines-fixes2.md` | `codex-review-gap-lines-fixes2.txt` | the round 2 fix (uncommitted, on 8bc2e0c) |

Codex ran read-only tests and in-memory reproductions; it ran no slicer and no
`library verify`.

## How the findings were checked

Before Codex, a Claude spec reviewer and a Claude code-quality reviewer (two passes)
reviewed Tasks 3-4; the implementer (a Claude subagent) fixed their points, tests first.
Each Codex finding was then checked against the code by the implementer, reproduced by a
test that failed before the fix, and fixed. After each round: `ruff`, the full suite, the
`-m slicer` tests with the pinned OrcaSlicer 2.5.0 and PrusaSlicer 2.9.7,
`compare_remove_widen_bytes.py 8bc2e0c` (53 remove and widen outputs, 0 differ),
`tdmg library verify roadie-drop` (identical to the historical run, exit 0) and
`measure_gap_open.py` on the turkey (results unchanged).

## Findings and handling

| # | Severity | Finding | Handling |
|---|---|---|---|
| 1.1 | Medium | Deleting `colored.json`'s `lines` block, or setting `cut: 0` and `centre_lines: []`, changes no identity or model hash, and `slice_face` then leaves out the required `F3.gap_open`: a filled 0.2 mm groove passes the gate | Fixed: `tdmg slice` derives "grooves exist" from the bodies (bound by their STL hashes and `F2.export_3mf_matches_bodies`): `open_skin_area` is the outline less the union of body sections in the skin; `check_grooves_recorded` refuses open skin with no groove recorded, and grooves recorded with no open skin. Tolerance from the overlay bound `F4.color_partition` uses (perimeters × `vertex_dist`). Remove and widen identities unchanged. Tests: lines removed, grooves emptied, widen relabelled as gap, all refused |
| 1.2 | Low | `test_gap_bodies_are_closed_and_every_ams_check_passes` keyed results by check id, so the last body's results hid the base's | Fixed: keyed by (body, check id), with every body asserted present |
| 1.3 | Low | `color-multi.md` said inlays and base top partition S; with grooves they do not | Fixed: inlays, base top and, under `thin_lines: gap`, the groove regions partition S; volumes sum to area × T less groove area × d |
| 2.1 | Medium | `check_grooves_recorded` only asked whether any groove was recorded: deleting one of two `centre_lines` entries (and setting `cut` 2 to 1) was accepted, and the omitted groove could be filled with every required check passing | Fixed: every connected part of the open skin (face up, colored.json's frame) must lie within reach of a recorded centre line, or the slice is refused, naming the part's area and a point in it. The reach is derived from the cut: `width_mm`/2 plus half a fine pixel's diagonal plus `snap_move_mm(grid_mm)`, buffered with `QUAD_SEGS` and corrected by 1/cos(π/(4·QUAD_SEGS)) so the polygon contains the round reach; a part's tolerance is its perimeter × `vertex_dist`. "Within reach", not "crossed", so a groove the clip to S leaves as a sliver beside its centre line is still accepted. Tests: two grooves with one entry deleted (refused), both recorded (accepted), a groove clipped at the mask edge (accepted). Residual: `width_mm` and `scale_mm_per_px` come from the record, not the identity, so inflating them widens the reach; caught by the same stage hashes and rebuilds as the widen case below |
| 3.1 | Medium | Reach is not completeness: a groove lying wholly inside a recorded groove's reach can be left out of the record and pass (Codex's synthetic case: 0.114 mm grooves, an omitted straight line inside a recorded U, a 0.05 mm bead filling it; every required check passed, and restoring the entry made `F3.gap_open` FAIL) | Not fixed; recorded as a known limit. Codex suggested binding the centre lines to the build identity, but `colorflat_id` is the hash of an identity stored in the same `colored.json`, so an edit can recompute it; no binding inside the record stops a deliberate edit. What does: `tdmg job run` hashes `colored.json` into its stage state (an edited record makes the stage stale), and `tdmg finish` and `tdmg library verify` rebuild the record and compare it, lines block included. The slice-stage checks (rows 1.1, 2.1) catch an absent or missing groove that a careless edit or a stale record would cause; an omitted groove inside another's reach (within about half a groove width plus a fine pixel of it) is not caught there |

**Known, not closed (owner decision):** deleting a widen plan's `lines` block likewise
drops `F3.line_coverage`. The bodies cannot show it (a widened line is an ordinary inlay
region), and binding the block to the widen identity would change widen identities and
bytes. Existing mitigation: `tdmg job run` hashes `colored.json` into its stage state, so
a hand-edited record makes the stage stale; `tdmg library verify` and `tdmg finish`
rebuild and compare the whole record, lines block included.

## Task 6 docs review, 2026-12-01

Prompt `prompt-docs.md`, response `codex-review-docs.txt`: the uncommitted docs for widen
plan Task 6 (remove, widen and gap) against HEAD 46b958a. Checked by reading the cited
code and test; then `ruff`, the docs, rules, skill and evidence-inventory tests,
`gen_docs.py --check` and `evidence_inventory.py --check`.

| # | Severity | Finding | Handling |
|---|---|---|---|
| D.1 | Medium | The skill said `F3.gap_open` "makes sure the slicer leaves the groove empty"; it samples the centre line with an allowance (`test_color_gcode.py` passes plastic 0.1 mm into each side of a 1 mm groove) | Fixed: the skill now says the check keeps the groove's centre open in tdmg's OrcaSlicer check slice, within the gate's allowance, and some plastic may reach the groove's edges |
| D.2 | Low | The skill's groove depth (0.6 mm) had no rule id | Fixed: `color.skin.depth_mm`, currently 0.6 mm |
| D.3 | Low | `docs/design/evidence-inventory.md` was stale after the STATUS edit | Fixed: regenerated after STATUS settled; `--check` passes |
