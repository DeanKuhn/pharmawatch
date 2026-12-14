# 015 — Row-dropping logic lives in dbt

**Date:** 2026-12-13

**Context:** Cleaning and dedup run in Python (`clean.py`, `dedup.py`, `validate.py`) before dbt, so dbt's sources are already deduplicated. The most important judgement in the pipeline, which reports count as cases, sits outside dbt's tests, docs and lineage. That code is already DuckDB SQL built from temp tables.

**Decision:** Python only turns bytes into tables: download, parse, per-era column rename, and merge into 7 landed parquets with every row kept. Every step that removes or chooses rows (exact duplicates, null caseids, deleted-case list, caseversion and tie-break dedup, and any later dedup rules) is a dbt model materialized as a table, with tests. The move is proven by exact parity with the v1.0 kept-case set before any logic changes.

**Rejected:** keeping dedup in Python and only orchestrating it (judgement stays invisible to dbt); moving parsing and era renames into dbt (per-file, per-era work on messy text is ingestion, not modeling).

**Consequences:** New landed set at `data/landed/` and R2 `faers/landed/`. `data/deduped/` and R2 `faers/canonical/` are frozen to reproduce v1.0. Full dbt builds rerun dedup (local only; Hetzner still gets just the serving file). The orchestration plan's clean/merge/dedup/validate stages are replaced by one `land` stage. Plan: `docs/v1.1_plan.md` phase 1.
