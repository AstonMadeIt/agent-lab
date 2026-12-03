# NFL week rehearsal — PR evidence

**Status: awaiting cross-family review (R26). Do not merge.**

REHEARSAL of Labs 1–2, not a production job and not LIVE. Lab 0 is still the production milestone. The captured 2024 scores were known after the games; they are not pre-kickoff features.

## Versions and source pin

- nflverse `games.csv` at commit `93649e1ed75abfe9b8459693a43880ad486c0a3a`
- SHA-256 `546a16014fd12ef69bc0bcf8dc07e266741a42646b6c3fc1ae243e7e0009b0c1`
- DuckDB Python `2.0.1`
- DuckLake catalog `1.1`, extension `08089b16dc`
- Recorded in `docs/decisions/tool-versions.md` and in each NFL receipt's `meta`

## What the two NFL receipts prove

Each invocation attaches a new DuckLake catalog. Snapshot 1 is that run's baseline. Snapshot 2 is the synthetic correction. The two runs are not a retry against an already-corrected catalog.

| Receipt | Commit recorded | What matches the other run |
|---|---|---|
| [First fresh catalog](../receipts/rehearsal/nfl-week-slice__20261203T043105.752572+0000.json) | `152a01fd6eb7707f05ed3f7361bbbc1f4b97dcf8`, `git_dirty: false` | 16-row Parquet hashes and the report hash |
| [Second fresh catalog](../receipts/rehearsal/nfl-week-slice__20261203T043106.051151+0000.json) | same clean SHA | same three hashes |

`restatement.json` (hash `744d4ac5e82f`, full hash in the receipts): v1 has 16 games and 733 points; v2 has 16 games and 734 points; amended 1, added 0, removed 0, repriced 0, unchanged 15. The Kansas City home score changes from 27 to the fixture value 28. Baltimore stays at 20. The corrected row has `value_origin = rehearsal-fixture`. This is not an nflverse revision.

`tools/receipt.py verify` returned ok for both receipts on this machine. The output paths are relative and the Parquet files are under gitignored `data/rehearsal/`, so another machine must rerun and compare hashes. It cannot rehash these paths.

## H1

[Skipped](../receipts/rehearsal/h1-skipped.txt) flags `MISSING nfl-week-slice` when neither the mirror nor the crew receipt directory contains the job. [Restored](../receipts/rehearsal/h1-restored.txt) does not flag it once the two receipts are in the mirror. The other nine jobs are missing because this rehearsal did not run them. `nfl-week-slice` has no schedule. Merging its `expected_jobs.json` row into a live H1 will false-alarm every day until a schedule exists or the row is removed.

## New York governor baseline

Race key: `2026|general|governor|NY|statewide|not-applicable`. Margin convention: margin = D − R, using candidate totals across ballot lines.

[Receipt](../receipts/rehearsal/ny-governor-baseline__20261203T043213.612315+0000.json), clean SHA `0b9acab729786eacc984b3818725447a88c336a2`. Inputs are the saved state page and the saved FutureBallot page. Outputs are the parsed unofficial count and the hand-recorded topline. The forecast file is marked `captured_after_election: true` and `point_in_time: false`. Terms are unverified. Redistribution is unknown. Do not publish these files.

The state page displayed `11/25/2026 3:15:48 PM` and 13,105 of 13,187 districts, and it says Westchester emergency ballots are still excluded. The displayed candidate totals are Hochul / Adams 3,639,311 and Blakeman / Hood 2,427,097. No forecast error is scored against this unofficial count. The state canvass meeting is listed for December 10, 2026, and has not been observed. Certification is not inferred from that listing.

## Tests

`python3 -m unittest discover -s tests -v` — 23 tests, ok, before these receipts were committed. CI has not run on this branch yet.

## What is not done

- No remote CI result, no cross-family review, no merge.
- Not a machine identity. Receipts name this laptop.
- nflverse and state-page terms are unverified.
- No quarantine path, no scheduler, no object lock, no Lab 0 acceptance.
- Repricing covers a home-moneyline-only change. Any other field change, including a schema change, is an amendment.
