"""DEMO cleaning: duplicates, null caseids, retracted cases (see docs/mess_log.md)."""

import sys

import duckdb

from faers.clean import clean_parquet


def test_clean_demo(tmp_path, monkeypatch):
    parquet_dir = tmp_path / "parquet"
    quarter_dir = parquet_dir / "2015Q1"
    quarter_dir.mkdir(parents=True)
    cleansed_dir = tmp_path / "cleansed"

    # demo: (caseid, primaryid)
    duckdb.execute(f"""
        COPY (
            SELECT * FROM (VALUES
                ('1', '10'),
                ('1', '10'),   -- exact duplicate row
                (NULL, '20'),  -- no caseid: can't dedup or retract
                ('3', '30')    -- on the deleted-cases list
            ) AS t(caseid, primaryid)
        ) TO '{quarter_dir}/demo.parquet'
    """)
    duckdb.execute(f"""
        COPY (SELECT '3' AS caseid) TO '{quarter_dir}/deleted.parquet'
    """)
    for table in ["drug", "reac", "indi", "outc", "rpsr", "ther"]:
        duckdb.execute(f"""
            COPY (SELECT '10' AS primaryid) TO '{quarter_dir}/{table}.parquet'
        """)

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "clean",
            "2015Q1",
            "--parquet_dir",
            str(parquet_dir),
            "--cleansed_dir",
            str(cleansed_dir),
        ],
    )
    clean_parquet()

    rows = duckdb.execute(f"""
        SELECT caseid, primaryid FROM read_parquet('{cleansed_dir}/2015Q1/demo.parquet')
    """).fetchall()
    assert rows == [("1", "10")]
