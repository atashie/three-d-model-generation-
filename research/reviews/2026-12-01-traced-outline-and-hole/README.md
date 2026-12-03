# Independent review of the traced outline and the hanging hole, 2026-12-02

Change: `colors.outlines: trace` and `colored_flat.hole_mm`, commits 9c7c6ac to 061f368
(`git diff c7c72b2..061f368`), built to plan
`docs/plans/2026-12-01-traced-outline-and-hole.md` (Tasks 1-13) against the designs
`docs/plans/2026-12-01-traced-outline-design.md` and
`docs/plans/2026-12-01-hanging-hole-design.md`. This is the plan's Task 14.

**How the reviews were run:** OpenAI Codex CLI,
`codex exec --sandbox read-only --ephemeral -C <repo> -o <out> "$(cat <prompt>)" < /dev/null`.

| Round | Prompt | Response (verbatim) | Reviewed |
|---|---|---|---|
| 1 | `prompt-traced-outline-and-hole.md` | `codex-review-traced-outline-and-hole.txt` | c7c72b2..061f368 |
| 2 | `prompt-traced-outline-and-hole-fixes.md` | `codex-review-traced-outline-and-hole-fixes.txt` | the round 1 fixes (uncommitted, on 061f368) |
| 3 | `prompt-traced-outline-and-hole-fixes2.md` | `codex-review-traced-outline-and-hole-fixes2.txt` | the round 2 fixes (uncommitted, on 061f368) |

Codex ran read-only tests and in-memory reproductions; it ran no slicer and no
`library verify`.

## How the findings were checked

Before Codex, each task had a Claude spec review and a Claude code-quality review; the
implementer (a Claude subagent) fixed their points, tests first. Each Codex finding was
then checked against the code, reproduced by a test that failed before the fix, and
fixed. After each round: `ruff`, the full suite, the `-m slicer -k hole` test with the
pinned OrcaSlicer 2.5.0 and PrusaSlicer 2.9.7, and
`research/verification/2026-12-01-traced-outline/compare_drop_keep_bytes.py c7c72b2`
(213 drop, keep, widen, gap and no-hole outputs, 0 differ). `tdmg library verify
roadie-drop` differs only in slice.json's `environment.platform` after a Windows update
(an open question in `docs/STATUS.md`, found before this review).

## Findings and handling

| # | Severity | Finding | Handling |
|---|---|---|---|
| 1.1 | Medium | `tdmg slice` compared only the hole block's `diameter_mm` and `segments` with `identity.params.hole`: edited rule values, a centre off the balance vertical, a tiny apothem or a large clearance were accepted | Fixed: `color_slicing._check_hole` refuses a block whose rules differ from the identity's, whose centre is not on the balance vertical or not above the balance point, whose apothem, circumradius or `needed_mm` do not follow from the diameter, segments and the identity's grid, whose clearance is outside [wall + 2 snap, needed - apothem], whose px points disagree with the transform, or whose hole checks have another rule or threshold. 22 tamper tests. Not compared against the meshes: colored.json does not record the gridded silhouette |
| 1.2 | Low | `near_intervals` treated the closed capsule as forbidden, so a centre at exactly `needed` from a vertical edge was refused (Codex: `box(-r, 0, r, 60)` with r = needed) | Fixed: open intervals (distance < needed forbidden); a tangent piece forbids nothing. Codex's case and 4 tangent cases as tests; the clearance guard and the 450-notch sweep still hold |
| 1.3 | Low | `measure_trace.py`'s internal `_flat` command skipped the outside-repository guard | Fixed: `flat_child` checks its destination itself; `tests/test_measure_trace.py` |
| 1.4 | Low | The make-print skill said trace thickens every line to at least `outline_width_mm` | Fixed: every line grows by one e, set so a line at the 5th percentile of the traced width reaches the target; thinner parts stay thinner. Also in `color-multi.md` and STATUS |
| 2.1 | Medium | A hole check's status was not checked against its measurement or the thickness: a 1.5 mm build with `F2.hole_diameter` edited from UNKNOWN to PASS, and `F3.hole_wall` measured 0.1 with PASS, were accepted | Fixed: `colored_flat.hole_check_status` decides each status; `hole_checks` and `_check_hole` both use it, from the identity's thickness. `measured` must be finite, or null exactly when the hole is not in the model. 19 tests, 17 failing before |
| 2.2 | Low | The traced-outline design still called W the minimum line width, and its Testing section promised every line is at least W | Fixed in the design (item 1 and Testing) |
| 3.1 | Low | The status check read the depth conditions from today's rules, not the record, so an untouched record would be refused if `fdm.hole.min_diameter`'s depth range changed | Fixed: `identity.params.hole.min_diameter_mm` records the rule's `conditions` (`hole_depth_min_mm`, `hole_depth_max_mm`); `hole_checks` and `_check_hole` use the recorded bounds, and `_check_hole` no longer loads the rules. Codex's case (a 2 mm build read with the rule's minimum depth changed to 3 mm) is accepted; edited bounds are refused. 10 tests failing before. Whether a record's rule values still match today's registry is left to `tdmg job run` (stale stage) and `tdmg library verify` (rebuild), as for every other colored_flat rule |
| 3.2 | Low | The design's replacement sentence ("every line part left after cleanup is wider than the opening") is false when the opening would remove every pixel: `trace_line` then leaves the grown map unchanged | Fixed in the design's Testing section: the fallback is stated |

**Not closed:** the hole block is checked for consistency with the identity and itself,
not against the meshes (colored.json does not record the gridded silhouette; a section
of the STL bodies would be needed). Round 3 found no High or Medium defects, so no fourth
round was run. After the round 3 fix: `ruff` clean; full suite 4293 passed, 16 skipped;
`-m slicer -k hole` 1 passed; `compare_drop_keep_bytes.py c7c72b2` 213 files, 0 differ.

## The outer edge and the hole's rim, 2026-12-02 to 2026-12-03

`tdmg slice` on the owner's job gave NOT CERTIFIED on both faces by `F3.edge_coverage`
(the traced line along the outer edge grew inward only, 0.40-0.45 mm, and OrcaSlicer
printed no bead; a thin red crescent at the hole's rim did not print). The owner chose
"Fix outer edge + hole (Recommended)" (designs' addenda 2026-12-02). The fix: rule
`color.outline.trace_edge_width` (0.55 mm, tool_limit, measured), `color_trace.edge_band`
(`traced-outline/3`) and `tdmg.hole_rim.clean_rim` (`hole-rim/1`). Reviewed by a Claude
spec-and-quality reviewer and three Codex rounds:

| Round | Prompt | Response (verbatim) |
|---|---|---|
| 4 | `prompt-edge-and-rim.md` | `codex-review-edge-and-rim.txt` |
| 5 | `prompt-edge-and-rim-fixes.md` | `codex-review-edge-and-rim-fixes.txt` |
| 6 | `prompt-edge-and-rim-fixes2.md` | `codex-review-edge-and-rim-fixes2.txt` |

| # | Severity | Finding | Handling |
|---|---|---|---|
| C.1 | Important (Claude) | The rim opening at 0.55 mm cut pieces 0.4-0.55 mm wide at the rim's boundary, leaving remnants thinner than the 0.4 mm opening (a 0.30 mm band beside a hole on a keep plan) | Fixed: a halo pass beyond the rim at `flat.sliver.opening_width`; then superseded by the local method and the postcondition (6.1) |
| C.2 | Important (Claude) | `kind: empirical` is for physical printing rules (docs/PLAN.md); 0.55 mm is OrcaSlicer 2.5.0's behaviour with the pinned profile | Fixed: `kind: tool_limit`, validation measured, bound to the slicer and profile in the notes |
| C.3 | Important (Claude) | The traced-rim test could not fail on the wiring | Fixed: asserts `widened_px > 0` and the plan's line index and edge width reach `clean_rim`; `top.png` equals the no-hole build away from the hole |
| 4.1 | Medium | The nearest-kept search was bounded by the window: a rim pixel could take a farther color, or cleanup silently did nothing | Fixed: the window grows until every removed pixel's nearest kept pixel is provably inside; tests compare with the whole map on Codex's cases |
| 4.2 | Medium | The rim's pixel widths were not bound to their mm values | Fixed: `identity.params.hole.rim` records the plan's scale and supersample; `_check_rim` binds every pixel width and formula |
| 5.1 | Medium | One opening plus nearest-kept filling can reconnect regions through a sub-opening neck (0.50 mm line to 0.20 mm) | Repeating the pass did not settle (crept 35 passes, or oscillated); replaced by a local method: only thin pieces touching the hole are cut, a removed pixel takes another color that stays or a kept pixel of its own color, one halo pass |
| 6.1 | Medium | The local fill can still create necks and isolated sub-opening pieces on adversarial stripe maps | Fixed by a postcondition, not by more cases: `hole_rim.check_thin` compares each color's pieces before and after near the hole under a `flat.sliver.opening_width` opening, and the build stops ("the cleanup around the hanging hole would leave a color piece too thin to print, at (x, y) mm; try another hole diameter") for a new removed or split piece; `hole.rim.checked` recorded and required. Codex's maps are refused; the owner's job passes. It also caught a widening that jumped a groove (fixed). Cost on the job: `clean_rim` about 243 s (was 4.6 s) |
| 6.2 | Low | Docs described the earlier method | Fixed in the guide, design/flat, geometry-flat, color-multi, the skill, the evidence addendum and the hanging-hole design addendum |

On a scratch copy of the owner's job after the last fix: face up PRINTABLE
(`F3.edge_coverage` worst gap 0.172 mm), face down NOT CERTIFIED on the first layer only
(it would need about 0.70 mm). `ruff` clean; full suite 4,365 passed, 16 skipped;
`-m slicer` 10 passed; `compare_drop_keep_bytes.py c7c72b2` 213 files, 0 differ.
