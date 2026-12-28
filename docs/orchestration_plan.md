# Orchestration plan

Decisions and progress for replacing the unfinished `src/faers/run_pipeline.py` with
a Dagster orchestration, and for auditing every pipeline stage along the way.

## 1. Goal and scope

One manual command takes a new AEMS quarter all the way to the live site, with a
checkpoint after each stage:

download → parse → clean → merge → dedup → validate → load → R2 sync → dbt (with
RxNorm fetch for unmapped drugs) → export serving → deploy to Hetzner → restart
service.

Reruns skip work already done: existing `data/parquet` is used first, then
`data/raw`, and only missing quarters are downloaded.

Alongside the build, each stage's logic is audited: comments, documentation, logic
bugs and robustness.

## 2. Decisions made

- **2026-12-13: paused for v1.1 phase 1 (decision 015).** clean, merge, dedup and
  validate move into dbt; Python gains one `land` stage. Resume audit/wiring after the
  dbt parity check passes. See `docs/v1.1_plan.md`.
- **Orchestrator: Dagster.** Asset model matches the pipeline (each stage produces
  data); quarterly partitions; `dagster-dbt` exposes each dbt model as an asset, so the
  RxNorm fetch can sit between dbt layers as a plain dependency; blocking asset checks
  gate the deploy. Considered and rejected: Airflow (task-centric, heavy to run),
  Kestra (YAML flows, weaker fit for a Python + dbt codebase).
- **Runs locally.** DuckDB work stays on the dev machine; the Hetzner box lacks the RAM
  for dedup and only receives the serving file.
- **Manual trigger.** One command (materialize all, CLI or UI). No schedule: FDA has
  no fixed release date, and a local Dagster sensor only runs while the daemon does.
- **R2 sync is its own asset.** New raw Parquet is uploaded to R2, the source of truth.
- **Landed data is never overwritten** (hard rule 1). Reruns skip existing files; they
  never replace them.
- **Write to temp, then rename.** Outputs are written as `.tmp`, checked, then
  atomically renamed. Stages that currently write final files directly are fixed during
  their audit.
- **Safe deploy.** Upload the serving DuckDB under a temp name, rename into place, then
  `systemctl restart pharmawatch` over SSH (sudoers rule scoped to that one command).
- **Logic stays out of Dagster.** `src/faers/*` and `scripts/*` remain plain, testable
  Python. A thin package (e.g. `src/orchestration/`) holds assets, partitions, checks
  and resources (R2, SSH, dbt project) that call into them.
- **Stage-by-stage work.** Audit a stage, fix it, then wire it in as an asset before
  moving to the next.

## 3. Open decisions

- **Deploy gates.** Which checks block deploy vs. only warn (validation, RxNorm mapping
  coverage, row-count deltas between releases). Decide per stage as we go.
- **RxNorm API behaviour.** Rate limiting, reuse of already-resolved responses, and
  whether an API outage fails the run or proceeds with existing mappings.
- **Partitioning details.** Static vs. dynamic quarterly partitions, and how a new
  quarter gets added.

## 4. Asset map (draft, confirm during audit)

```
per quarter (partitioned)          cross-quarter (unpartitioned)
-------------------------          -----------------------------
raw zip   (download)
  → raw parquet (parse)  ───────→  R2 sync
  → cleaned (clean)
  → merged  (merge)      ───────→  deduped (dedup) → validate → loaded DuckDB (load)
                                     → dbt staging
                                     → RxNorm fetch (rxnav_fetch_rxcui, rxnav_fetch_related)
                                     → dbt intermediate → marts → serving
                                     → serving export (export_serving)
                                     → deploy (temp upload, rename, restart)
```

## 5. Stage tracker

Columns: audited / fixes applied / wired in as asset. Findings go under each stage.

| Stage | File | Audited | Fixed | Wired |
|---|---|---|---|---|
| download | `src/faers/download.py` | [x] | [x] | [ ] |
| parse | `src/faers/parse.py` (+ `schema.py`) | [x] | [x] | [ ] |
| clean | `src/faers/clean.py` | [ ] | [ ] | [ ] |
| merge | `src/faers/merge.py` | [ ] | [ ] | [ ] |
| dedup | `src/faers/dedup.py` | [ ] | [ ] | [ ] |
| validate | `src/faers/validate.py` | [ ] | [ ] | [ ] |
| load | `src/faers/load.py` | [ ] | [ ] | [ ] |
| R2 sync | `src/faers/r2.py` | [ ] | [ ] | [ ] |
| RxNorm rxcui | `scripts/rxnav_fetch_rxcui.py` | [ ] | [ ] | [ ] |
| RxNorm related | `scripts/rxnav_fetch_related.py` | [ ] | [ ] | [ ] |
| dbt staging | `dbt/models/staging/` | [ ] | [ ] | [ ] |
| dbt intermediate | `dbt/models/intermediate/` | [ ] | [ ] | [ ] |
| dbt marts | `dbt/models/marts/` | [ ] | [ ] | [ ] |
| dbt serving | `dbt/models/serving/` | [ ] | [ ] | [ ] |
| serving export | `scripts/export_serving.py` | [ ] | [ ] | [ ] |
| deploy | new | [ ] | [ ] | [ ] |

### Findings

(Per stage, added during audit.)

**download** (audited 2026-12-14, v1.1 phase 1.1a; reviewed by Dean 2026-12-15)

- *Fixed 2026-12-15:* logging moved under `__main__`; help text says default is every
  quarter not in the dest dir.
- *Fixed 2026-12-27 (1.1b):* plain function that returns failures, exit 1 from `__main__`;
  zip check before the rename; default list stops at the last ended quarter. Tests in
  `tests/test_download.py`. R2 zip upload moved to v1.1 plan 1.2.
  Items below marked *(fixed)* are kept for the record.

- Import side effects: `logging.basicConfig` + `FileHandler` run at module import. When
  Dagster or `main.py` imports several stages, only the first `basicConfig` takes effect.
- *(fixed)* No exit status: failures are logged but the function returns `None`, so a caller cannot
  tell a failed run from a successful one.
- *(fixed)* The default quarter list runs through Q4 of the current year, so future quarters 404 and
  are logged as failures on every run.
- *(fixed)* No check that the response is a zip (`zipfile.is_zipfile` before the rename). An HTML
  error page served with 200 would be saved as `{Q}.zip` and skipped forever.
- Good: `.part` then rename is already the temp-then-rename pattern.
- `data/raw/` no longer exists locally (zips deleted after parsing). "Skip quarters already
  done" in 1.1d has to key on `data/parquet/{Q}`, not on the zip.

**parse** (audited 2026-12-14, v1.1 phase 1.1a; reviewed by Dean 2026-12-25)

- *Fixed 2026-12-15 in `parse_table`:* logging moved under `__main__`; `claimed` set built
  before the skip; blank lines dropped; trailing-`$` warning uses (year, q) ≥ 2012Q4, once
  per file; split pieces checked ≤ expected+1; per-file counters + row-count check.
- *Fixed 2026-12-25 in `parse_quarter`:* failure summary moved after the quarter loop;
  `mkdir` after the zip check; temp-then-rename for all 8 files; existing `deleted.parquet`
  skipped; member pattern anchored with `$`; redundant `infer_schema_length` dropped.
- *Fixed 2026-12-27 (1.1b):* plain function that returns failures, exit 1 from `__main__`;
  one failure policy (see v1.1 plan 1.1b); corrupt zips recorded; missing deleted list from
  2019Q1 on is a failure; missing `download_dir` raises.
  Items below marked *(fixed)* are kept for the record. Unmarked ones are still open.

- *(fixed)* Bug: the failure summary (old lines 236–241) is indented inside the `with zipfile` block
  in the quarter loop. It reprints the accumulated failures after every quarter, prints the
  heading once per item, reuses the name `quarter`, and never prints failures recorded
  after the last successfully opened zip (e.g. a missing zip for the final quarter).
- *(fixed)* No exit status (same as download). A `ValueError` from `parse_table` aborts the whole
  run, while a missing zip or table is only logged: two failure policies.
- *(fixed)* `deleted.parquet` is rewritten on every run (no `exists()` skip), unlike the 7 tables.
  Breaks hard rule 1 in spirit; the hook may block it.
- *(fixed)* Table parquets are written directly to their final path. A crash mid-write leaves a file
  that later runs skip as "already parsed". Needs temp-then-rename.
- *(fixed)* `out_dir.mkdir` runs before the zip-exists check, leaving empty quarter folders.
- Era boundaries are written three ways: `quarter >= "2013Q1"` (string compare, and the
  wrong boundary: the era flips at 2012Q4), `(year > 2019) or (...)` for the deleted list,
  and tuple compares in `schema.py`. One helper should own it.
- `_handle_edge_cases` split rule: fires only at ≥ 2× expected fields, which matches two
  legacy records with trailing `$` joined by a lost newline (2e+1 fields). Sound for that
  era; fired twice (2011Q3, 2011Q4 DRUG). Gap: the last chunk isn't re-checked, so a
  leftover with too many fields would be silently truncated by `truncate_ragged_lines`.
- Short lines (`actual < expected`) pass through silently and are padded with nulls. In a
  CRLF file the CR/LF check catches embedded newlines, but an LF-only file would split a
  record into two short rows with no warning.
- `encoding="utf8-lossy"` replaces invalid bytes with U+FFFD without logging. Legacy files
  may be Latin-1, which would affect drugnames. Not yet sized.
- `KNOWN_FIXES` key reads `fields[0]` into `case_id`, but in legacy DEMO that field is ISR
  (primaryid). Naming only.
- *(fixed)* `infer_schema=False` and `infer_schema_length=0` are redundant; keep one.
- STAT/SIZE (2004–2012Q3) and `Thumbs.db` (2026Q1) warn as unrecognized members every
  run. Harmless but noisy.

**schema** (audited 2026-12-14, v1.1 phase 1.1a)

- *(fixed 2026-12-27)* Bug: `QUARTER_RENAME` is keyed `"2012q4"`, but callers pass `"2012Q4"`, so the 2012Q4
  renames never fire. `data/deduped` has both `outc_cod` and `outc_code` (170,476 OUTC
  rows) and both `lot_num` and `lot_nbr`. `stg_outc` / `stg_drug` paper over it with
  `coalesce`. No signal impact (outcomes and lot numbers don't feed IC). `mess_log.md`
  corrected 2026-12-25. Key changed to `"2012Q4"`. Still to do: drop the coalesces once
  landed data has a single column (existing files keep both columns).
- Checked across all 90 parsed quarters: after renaming, the column sets differ only where
  FAERS really added or dropped columns (legacy `confid`/`image`/`death_dt`; 2014Q3
  `age_grp`/`auth_num`/`lit_ref`/`prod_ai`/`drug_rec_act`; demo `reporter_country` from
  2005Q3). No other missed renames.
- `canonical_select_sql` returns DuckDB SQL. `land` can reuse `canonical_rename_map`
  directly.

## 6. Carried over from `run_pipeline.py`

The runner is untracked and gitignored (since 2026-10-13). Dagster replaces it; delete
the local file and its `.gitignore` line once the Dagster job runs end to end.

Its known bugs (undefined `steps_to_run`, missing `--quarters` arg, `subprocess.run`
outside the loop, timer ending before the step runs) die with it. One point carries
over: it omitted `validate`, which belongs after dedup and before load. The asset map
above includes it.

## 7. Future ideas

- **New-quarter sensor.** Poll the FDA download page and trigger a run when a new quarter
  appears. Needs an always-on Dagster daemon or an external job (cron / GitHub Actions);
  not worth it at one release per quarter.
