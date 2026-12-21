---
name: faers-schema-eras
description: Maps FAERS raw column names across schema eras (2004-present) to one canonical set, and documents where the era boundaries actually fall. Use when working on schema.py, parse.py, the clean or land step, dedup (Python or dbt), or any task involving FAERS column names, case identity columns, primaryid, caseid, caseversion, ISR, CASE, or FOLL_SEQ.
---

# FAERS schema eras

## The one boundary that matters for dedup

There is exactly **one** identity-column boundary affecting case grouping, and it
coincides exactly with the filename-prefix cutover:

| Era | Identity columns | Filename prefix |
|---|---|---|
| pre-2012q4 | `ISR`, `CASE`, `FOLL_SEQ` | `aers_ascii_` |
| 2012q4 onward | `primaryid`, `caseid`, `caseversion` | `faers_ascii_` |

The 2012q4 layout is unchanged through 2024q4.

The boundary is 2012q3 -> 2012q4, mid-year, not 2013q1. The filename cutover and the
identity-column rename land at the same point.

## The 2014q3 changes do not affect case identity

2014q3 renames `GNDR_COD` to `SEX` and adds `AUTH_NUM`, `LIT_REF`, `AGE_GRP`, `PROD_AI`,
and `DRUG_REC_ACT`. `schema.py` maps `gndr_cod` to `sex` for every quarter before 2014q3,
including 2012q4-2014q2, where the identity columns are already modern.

These are descriptive columns. They must not be treated as a second identity-column
boundary.

## Verification basis

The single-boundary finding was verified against these real downloaded quarters:
2004q1, 2008q1, 2012q3, 2012q4, 2013q1, 2014q2, 2019q1, 2024q4.

If a new era claim comes up, verify it against actual downloaded quarters before
encoding it. Do not infer era behavior from FDA documentation alone.

## Division of responsibility

These hold before and after the v1.1 pipeline move:

- `parse.py` writes Parquet with raw, per-era column names. It never renames across eras.
- `schema.py` is the only place that maps per-era names to the canonical set.
- One Python step applies that crosswalk. Everything after it, dbt included, sees only
  canonical names.

If you find yourself adding era-specific column naming to `parse.py` or to a dbt model,
that is the wrong file. Repairs to malformed lines do belong in `parse.py`, even when they
apply to a single quarter.

v1.1 changes which files do the work. Check `docs/v1.1_plan.md` section 1 and the code to
see which chain is live before relying on a file name here:

```
v1.0:  parse.py -> clean.py (crosswalk + row drops) -> merge.py -> dedup.py -> load.py
v1.1:  parse.py -> land (crosswalk + merge, every row kept) -> R2 -> dbt (row drops + dedup)
```

## Dedup identity assumptions

Case-version dedup identifies cases purely by `primaryid`/`caseid`/`caseversion`, treated
as global across all of FAERS rather than per-quarter. This applies to `dedup.py` and to
the dbt models that replace it.

Dedup runs on all quarters merged together. A case's initial report and its follow-up
routinely land in different quarterly extracts, so never group, partition, or filter
case-version dedup by quarter.

The v1.1 landed files carry a `source_quarter` column. It records where a row came from
and is not part of case identity.

## Related

Per-quarter data quality horrors are logged in `docs/mess_log.md` with examples.
Check there before assuming a column anomaly is new.