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
| download | `src/faers/download.py` | [ ] | [ ] | [ ] |
| parse | `src/faers/parse.py` (+ `schema.py`) | [ ] | [ ] | [ ] |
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
