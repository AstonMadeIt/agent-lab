# BUILD_ORDER — Agent Lab, lab by lab

Run each lab in its own T3 Code thread (`lab-N/<task>`) with OpenCode's `builder` agent. Start with `/lab-next`; end with `/handoff`. Open a `review/...` thread on Grok Build for every PR (R26) and an `audit/lab-N` thread with `lab-auditor` before you mark a lab done.

**Gate rule:** a lab starts only when the previous lab's acceptance is PROVEN in its vault note (`agent-lab-vault/10-labs/lab-N.md`). Calendar dates come from `docs/plan-v3.md` §9; if a gate slips, the affected track runs in rehearsal mode and the proof page says so.

Each prompt below is ready to paste after `/lab-next`. They assume AGENTS.md, the retrieval ladder and the skills are loaded.

---

## Lab 0 — Foundation and Git  · skills: lab-foundation, git-workflow, bot-onboarding

**Prompt**
> Lab 0. Read plan-v3 §2, §2b, §5 and Lab 0. Produce, for my review before anything is applied: (1) the OpenTofu plan for budget alarm, bucket with versioning + object lock at creation, per-job roles (prod, rehearsal, Hermes read-only receipts + write-only crew/), the VM, notification topic and kill-switch flag; (2) a monthly cost estimate; (3) pinned versions for DuckDB + spatial, DuckLake, Dagster, dlt, splink, OpenTofu into docs/decisions/tool-versions.md; (4) the `gh` commands to create the three private repos, apply labels from .github/labels.json, and protect `main` (owner review + CI required) on all three; (5) a filled source-terms table for every card in contracts/sources/ (read each source's terms yourself; mark unclear ones forbidden). Then implement `just whoami`, `just off`/`just on`, and the nightly catalog backup + restore test. Do not run `tofu apply` or any `gh` write until I approve.

**Acceptance**
- [ ] `just whoami` shows the machine role on the VM and the rehearsal role on the mini; rehearsal role denied a prod-prefix write
- [ ] lock-test object refuses deletion
- [ ] catalog restore from backup succeeded (receipt)
- [ ] `just off` → a job refuses with "paused"
- [ ] a bot token's push/merge to `main` is rejected by GitHub (screenshot or CLI output in the vault)
- [ ] `just skills` passes (validate + drift)

## Lab 1 — Bronze: everything to Parquet · skills: csv-to-parquet-ingest

**Prompt**
> Lab 1. Build one adapter per source in this order: nflverse, FEC bulk, MEDSL/OpenElections, NYT polls, Kalshi/Polymarket market snapshots, TIGER boundaries → GeoParquet. Each adapter reads its card in contracts/sources/, applies an explicit schema, field allowlist and PII masking, adds license/attribution columns, and uses write-audit-publish with quarantine. Every run writes a receipt (row counts, content hashes) and reads outputs back. Add the jobs to bots/hermes/expected_jobs.json as rehearsal_ok. Implement `just receipts`.

**Acceptance**
- [ ] same-date rerun reproduces content hashes
- [ ] contract violation quarantines with a readable reason
- [ ] no PII column reaches bronze; every row carries license + attribution
- [ ] chaos: new column, bad encoding, quoted delimiter, truncated file, invalid geometry → each quarantines

## Lab 2 — Snapshots and restatements (certification season, live) · skills: snapshot-and-restatement, signal-triage

**Prompt**
> Lab 2. Daily full snapshots for results (unofficial → certified per state), FEC filings, market listings, injury reports, poll tables, rating changes. Build SCD2 from snapshots, DuckLake time-travel queries, restatement reports (amended/added/removed/repriced), dual numbers (as-reported vs net) for FEC and results. Poll rows carry fieldwork, release and observed timestamps. Wire the `/signal-triage` flow: a signal issue triggers a rehearsal snapshot of the named source.

**Acceptance**
- [ ] a past day's results table rebuilds exactly from snapshots
- [ ] a state certification appears as an itemized restatement
- [ ] an amended FEC filing shows both numbers
- [ ] a closed market is queryable as of the day before it closed
- [ ] skipped snapshot day is reported, not interpolated

## Lab 3 — Race model and map versions · skills: conformed-race-model, versioned-geography

**Prompt**
> Lab 3. Build dim_race, xwalk_race_source with deterministic crosswalks and an unmatched quarantine + daily report, and publish model/unmatched_markets.csv for Scout G4. Build dim_district_version as SCD2 (pre-2025 maps, every 2025–26 mid-decade enactment, court substitutions) and bridge_precinct_district with weight_method and interpolated flags. Deliver map.counterfactual_seats for one state end to end.

**Acceptance**
- [ ] every 2026 House race → exactly one race_key
- [ ] every market resolves or is quarantined with a reason
- [ ] one state's precinct results re-aggregate onto old and new maps; the seat difference reproduces from receipts
- [ ] chaos: same district number on two maps, a special, two FEC IDs, a renamed ticker, a split precinct

## Lab 4 — The freeze · skills: period-freeze

**Prompt**
> Lab 4. Implement one freeze pattern used three ways: NFL playoff forecasts frozen before each round's first kickoff (cutoff from the nflverse schedule, America/New_York), a monthly FEC freeze with a tie gate, and a per-state certified-results freeze. Conditional create, object lock, cutoff guard, catch-up, orphan sweep, restatement re-runs at +1 and +5 days.

**Acceptance**
- [ ] exactly one freeze per period/event across overlapping attempts
- [ ] pre-cutoff run refuses; flexed kickoff re-freezes with the original preserved
- [ ] chaos: simultaneous invocations, kill between rows and receipt, DST/year rollover, laptop TZ = Tokyo

## Lab 5 — Zero-human operations (gate before Wild Card weekend) · skills: scheduled-job-go-live, alarm-hygiene

**Prompt**
> Lab 5. Schedules for every job, retries and DLQ, on-failure destinations, fail-closed reads, alarms with cadence-correct missing-data semantics and OK actions, the outside watchdog (deadline per job + heartbeat), the 07:00 digest, red/green/resolved mail. Then help me run the 48-hour test (MacBook closed, Mac mini powered off) and the chaos week. Start the crew in shadow mode (Lab 14) once the 48-hour test passes.

**Acceptance**
- [ ] 48h hands-off: every receipt lands; watchdog reports the mini down without paging on production
- [ ] 5 consecutive clean nights before the first Wild Card kickoff (or the playoff track is marked rehearsal on the proof page)
- [ ] each chaos fault has a receipt; every alarm back to OK

## Lab 6 — Gold and the analyst skill · skills: gold-only-answers, neutral-copy-lint

**Prompt**
> Lab 6. Implement gold/catalog.yaml metrics with SQL, owner, grain, sign convention and citation; gold rows carry metric_id, value, grain, as_of, sources, sql sha256, receipt key, cutoff, freshness and certification coverage. Implement `just ask` as a three-line gold-only answer and a golden question set graded on values.

**Acceptance**
- [ ] golden set passes on real gold
- [ ] stale or partially certified answers are labeled
- [ ] undefined metrics return "not defined" naming the owed decision

## Lab 7 — Forecast bakeoff · skills: forecast-bakeoff, point-in-time-features

**Prompt**
> Lab 7. Shared scorer (Brier, log loss, calibration bins, directional accuracy) over fact_forecast_snapshot. NFL: win-probability model frozen before every playoff game, scored against the closing line, reporting n and the season-long result next to playoff-only. Forecast Ledger: score every recorded 2026 forecaster at 90/30/7/1 days and polls-close against certified results, with poll.signed_error for every cycle in the lake (both directions). Pre-registered bars in git, leakage tests, pinned model bundle.

**Acceptance**
- [ ] only pre-event frozen forecasts are scored
- [ ] champion vs closing line reported honestly (beats it or says it does not)
- [ ] mismatched calibrator fails the bundle check
- [ ] scoreboard reproduces from receipts; neutrality lint passes on its caption

## Lab 8 — Runtime agents · skills: governor-rules, explain-dont-compute, neutral-copy-lint

**Prompt**
> Lab 8. Governor (deterministic rules → items → LLM brief, empty action allowlist), Quant (explains from receipts, never computes), Desk (Gridiron recap; Ballot Ledger brief that must pass tools/neutrality_lint.py). Golden sets and scorers for each.

**Acceptance**
- [ ] seeded certification restatement fires a Governor item
- [ ] every number in Quant's brief cites a receipt key
- [ ] injected instructions in poll notes / market descriptions are flagged, not followed
- [ ] a slanted Desk draft fails the lint

## Lab 9 — Builder fleet from T3 Code · skills: agent-fleet-ops, independent-audit, t3code-cockpit

**Prompt**
> Lab 9. From a plan/ thread, use the T3 Code MCP to start one OpenCode implementation thread and one Grok Build review thread on a real task, with worktrees; keep a session log per thread in the vault; then run the same task once via agent-manager over SSH with T3 Code stopped.

**Acceptance**
- [ ] two harnesses in parallel, no collisions, within the mini's memory
- [ ] the cross-family reviewer caught at least one overclaim
- [ ] fallback path completed one task

## Lab 10 — Proof page and benchmark · skills: evidence-based-status

**Prompt**
> Lab 10. Build the proof page from evidence (outputs + last-modified, receipt bodies, alarm and schedule state), a 5-night grid, the human-dependencies count, and the weekly three-lens benchmark using the lake-benchmark scorer. No hardcoded numbers. Implement `just proof`.

**Acceptance**
- [ ] breaking one job turns its row red from evidence alone
- [ ] every benchmark point cites a receipt

## Lab 11 — AWS twin (DEA-C01) · skills: aws-twin, alarm-hygiene

**Prompt**
> Lab 11. In infra-aws-twin/ with its own state and a cost cap, rebuild the Forecast Ledger on S3 (Object Lock), Glue Catalog (one crawler, one explicit schema), Glue ETL for one adapter, Glue Data Quality mirroring Lab 1 contracts, Athena gold, Lake Formation tag-based PII hiding, EventBridge Scheduler + Step Functions for the freeze, Firehose for one market stream, CloudWatch alarms. Show me the plan and cost first.

**Acceptance**
- [ ] tie gate passes on forecast.brier and poll.signed_error
- [ ] analyst role cannot read masked columns
- [ ] forced Step Functions failure lands where the runbook says
- [ ] spend under cap, with a receipt

## Lab 12 — Publish lane · skills: publish-from-gold, neutral-copy-lint

**Prompt**
> Lab 12. Release builder (Parquet + CSV from gold, data dictionary from catalog.yaml, attribution and licenses, receipt keys, methodology page) that refuses forbidden or unknown-redistribution sources; post drafts in publish/drafts/ with a reviewer checklist; a consulting proof pack. First candidate: the 2026 Forecast Scoreboard (partial certification labeled). Label the PR `publish` so Red Team reviews it. I publish.

**Acceptance**
- [ ] release builds from gold with zero manual numbers
- [ ] a forbidden source fails the build
- [ ] Red Team review has no high findings; owner published (agents never)

## Lab 13 — Skills harvest (continuous) · skills: skill-authoring

After each lab: `/skill-propose <name>`, PR into `agent-lab-skills/incoming/`, owner promotes. Replace each seeded draft skill with what actually worked.

## Lab 14 — Maintenance crew go-live · skills: crew-maintenance, signal-triage, bot-onboarding

**Prompt**
> Lab 14. Help me graduate the crew job by job. For Hermes: verify the current Hermes docs, install profiles (SOUL files), link skills (`skillctl link --target hermes`), set crew.env, install cron jobs (`bash bots/hermes/cron/install.sh caretaker` dry run, then I apply), add a crew-receipt upload to the bucket's crew/ prefix and a watchdog deadline for H1. For Grok Bot: check that the teammate briefs and routines match the current app, and list the exact token scopes I should create. Track each job in ADR-0004. Do not grant any token or role yourself.

**Acceptance**
- [ ] 5 clean nights per job before PR mode (ADR-0004 filled)
- [ ] seeded missing receipt → exactly one H1 finding
- [ ] seeded fake "certified" post → signal issue; pipeline refuses until the primary source confirms
- [ ] Hermes-authored skill lands in incoming/; promote refused for the bot
- [ ] Red Team flags a deliberately slanted draft
- [ ] `just bots-off` → next tick writes a paused receipt
- [ ] chaos: revoked token fails loudly; usage cap hit is reported; planted instruction quoted, not followed; mini powered off → watchdog reports Hermes missing
