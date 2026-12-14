"""Freeze the v1.0 srv_signals table locally and on R2 for later comparisons."""

from pathlib import Path

import duckdb

from faers.r2 import configure_duckdb_r2, load_r2_config, upload_parquet


def load():
    table = "srv_signals"
    prod_db = Path("dbt") / "pharmawatch_prod.duckdb"
    out = Path("data") / "baseline" / "v1.0" / f"{table}.parquet"
    key = f"faers/baseline/v1.0/{table}.parquet"

    # Baseline is frozen: never overwrite it
    if out.exists():
        raise FileExistsError(f"{out} already exists; baseline is write-once.")
    out.parent.mkdir(parents=True, exist_ok=True)

    config = load_r2_config()
    con = duckdb.connect(str(prod_db), read_only=True)
    configure_duckdb_r2(con, config)

    rel = con.table(table)
    row_count = rel.count("*").fetchall()[0][0]

    rel.write_parquet(str(out), compression="zstd")
    print(f"Wrote {table}: {row_count} rows -> {out}")

    # Upload the local file so R2 and disk hold the same bytes
    upload_parquet(con.read_parquet(str(out)), key, config)
    print(f"Uploaded {table} -> s3://{config.bucket}/{key}")

    local_count = con.execute(f"SELECT count(*) FROM read_parquet('{out}')").fetchall()[
        0
    ][0]
    r2_count = con.execute(
        f"SELECT count(*) FROM read_parquet('s3://{config.bucket}/{key}')"
    ).fetchall()[0][0]
    if not (row_count == local_count == r2_count):
        raise ValueError(
            f"Row count mismatch for {table}: "
            f"prod {row_count}, local {local_count}, r2 {r2_count}"
        )
    print(f"Verified {table}: {row_count} rows in prod, local and r2")


if __name__ == "__main__":
    load()
