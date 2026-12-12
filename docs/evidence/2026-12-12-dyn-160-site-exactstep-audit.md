# dyn-160: audit of exact STEP and homepage figures

Date: 2026-12-12  
Scope: read-only audit of `site/exact-step.html` and `site/index.html` against committed dyn-125 evidence, fitness reports, and Issue #83 Wave 6 evidence. `site/` was not edited. Held-out v2 artifacts were not inspected.

The line-by-line claim register is [`data/dyn-160-site-exactstep-audit.csv`](data/dyn-160-site-exactstep-audit.csv). It groups figures appearing together in a sentence/table row and records the page line, supporting artifact and line/key, and audit result. `OUTSIDE_REQUESTED_EVIDENCE` means the figure was not substantiated by the three evidence families in scope; these claims need a separate evidence audit before being treated as verified.

## Findings

- The exact STEP headline on `site/exact-step.html:30` matches dyn-125: 530/1,381 = 38.3780%; Wave 5 is 502/1,381 = 36.3505%, correctly identified as observational. The tolerance details also match the dyn-125 note and volume-strata CSV: max applied tolerance 8.617412, and 335 rows have relative volume error above 1e-4.
- The record-set figures at `site/exact-step.html:31` match the dyn-81 note: 92/92 candidates and 2 controls, all 94 rows exact-valid, with 984 emitted faces. They remain historical and were not rerun.
- The Issue #83 verdict at `site/exact-step.html:32` matches Wave 6: 0 of 9 STEP files exceed 50%; target is at least 5 of 9. The latest Wave 6 totals are 14,019 strict and 14,098 half-cylinder matched faces out of 442,668 oracle faces (3.1669% and 3.1848% respectively).
- The current L1/L2/L3 homepage figures are consistent with the latest accepted report `fitness/reports/20261212T020324Z-9a461f.json`: L1 1,745/1,751 (99.66%), L2 1,280/1,381 (92.69%), held-out L2 61/61 (100%), and L3 14 decoded + 3 documented-negative + 6 documented-open out of 23.
- Run provenance on the L2 quality breakdown (`site/index.html:102`) is older than the current L2 headline: the quality table names accepted run `20261212T003327Z-00bbf7`, which recorded 1,277/1,381 (92.47%). The current headline is 1,280/1,381 (92.69%) from later accepted run `20261212T020324Z-9a461f`. The table is correctly attributed to its older run, but the surrounding “current” wording can make readers assume its category counts describe the current run.
- `site/fitness.js` embeds `null`; therefore the chart on this checkout renders its “Trend pending” placeholder, not a trend or dynamic numeric labels. The visible 92.69% is the fixed HTML text.
- The homepage also contains assembly, version-band, external-reference, baseline-B, and historical phase figures. Those are individually listed in the CSV, but are outside the requested dyn-125 / fitness report / Wave 6 evidence families. Baseline B is explicitly left unaudited because it is held-out v2; no held-out v2 artifacts were read.

## Audit method and limits

I read the committed HTML, evidence CSVs/notes, relevant accepted fitness report summaries, and Wave 6 summary. The audit records figures by their rendered claim group rather than treating HTML line numbers, issue identifiers, CSS geometry, or numeric syntax in JavaScript as independent evidence claims. It does not evaluate live shields, GitHub badges, external pages, or image assets. The CSV captures the status for every visible numeric claim group in the two pages, including claims without a counterpart in the scoped sources.

No site content was changed. No build/test gate was needed for this documentation-only evidence audit.
