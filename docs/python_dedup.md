# Deduplication: one report per patient case, out of 24.7M raw rows.

**Problem:** FAERS adds a new row for every follow-up to a case, so counting raw rows counts the same patient several times.

## Step 1: keep the latest version of each case

Every row gets a `caseid` and a `caseversion`, and only rows at the highest version for each case survive.

```python
con.execute(f"""
    CREATE TEMP TABLE raw AS (
        SELECT *, COALESCE(TRY_CAST(caseversion AS BIGINT), 0) AS caseversion_int
        FROM read_parquet('{merged}/demo.parquet')
    )
""")

con.execute("""
    CREATE TEMP TABLE max_ver AS (
        SELECT caseid, primaryid FROM raw
        QUALIFY caseversion_int = MAX(caseversion_int) OVER (PARTITION BY caseid)
    )
""")
```

**Why:** `TRY_CAST` with a default of 0 means a malformed version string still keeps its case instead of dropping it.

## Step 2: separate the clean cases from the ties

Taking the highest version alone wasn't enough: **595,952 cases** still had more than one row at their max version.

```python
con.execute("""
    CREATE TEMP TABLE untied AS (
        SELECT caseid, primaryid FROM max_ver
        QUALIFY COUNT(*) OVER (PARTITION BY caseid) = 1
    )
""")

con.execute("""
    CREATE TEMP TABLE tied AS (
        SELECT caseid, primaryid FROM max_ver
        QUALIFY COUNT(*) OVER (PARTITION BY caseid) > 1
    )
""")
```

**Why:** Splitting first means the costly tie-break below only runs on the 1.5M tied rows, not all 21.5M.

## Step 3: break ties by which report carries the most information

```python
con.execute("""
    CREATE TEMP TABLE tie_winners as (
        select caseid, primaryid
        from tied t
        left join child_counts c using (primaryid)
        left join richness r using (primaryid)
        qualify row_number() over (
            partition by caseid
            order by
                coalesce(c.n, 0) desc,
                coalesce(r.nonnull_fields, 0) desc,
                try_cast(t.primaryid as bigint) asc,
                primaryid asc
        ) = 1
    )
""")
```

**Why:** Ties are decided first by the number of linked child rows (drugs, reactions, outcomes...), then by the number of non-null fields, then by the lowest `primaryid`, so every rerun picks the same winner.

## Step 4: apply the keep list to all 7 tables

```python
con.execute(f"""
    COPY (
        SELECT DISTINCT *
        FROM read_parquet('{merged_dir}/{table}.parquet')
        SEMI JOIN keep USING (primaryid)
    ) TO '{deduped_dir}/{table}.parquet' (FORMAT PARQUET, COMPRESSION ZSTD)
""")
```

**Why:** The raw files are never modified; the deduplicated tables are written as new files, so the raw landing stays an audit trail.

## Design decisions

- **DuckDB over Polars:** the first Polars version held all 7 tables in memory and was killed for running out of memory (OOM).
- **Temp tables over a CTE chain:** materializing each step brought the runtime down from hours to minutes.

**Result:** 24,680,706 raw rows → 20,588,497 kept cases (19,992,545 untied + 595,952 tie winners).
