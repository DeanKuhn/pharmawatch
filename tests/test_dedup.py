"""Case-version dedup keep list (see docs/mess_log.md: FOLL_SEQ, ties)."""

import duckdb

from faers.dedup import _build_keep_list


def test_keep_list(tmp_path):
    con = duckdb.connect()

    # demo: (caseid, primaryid, caseversion, sex)
    con.execute(f"""
        COPY (
            SELECT * FROM (VALUES
                ('A', '10', NULL, 'F'),  -- blank FOLL_SEQ = initial report
                ('B', '20', '1',  'F'),
                ('B', '21', '2',  'F'),  -- higher version wins
                ('C', '30', '#1', 'F'),  -- unparseable -> 0
                ('C', '31', '1',  'F'),
                ('D', '40', '1',  'F'),  -- tie: richer demo row...
                ('D', '41', '1',  NULL), -- ...but more child rows wins
                ('E', '50', '1',  NULL), -- tie, no child rows:
                ('E', '51', '1',  'M')   -- more non-null fields wins
            ) AS t(caseid, primaryid, caseversion, sex)
        ) TO '{tmp_path}/demo.parquet'
    """)
    con.execute(f"""
        COPY (
            SELECT * FROM (VALUES ('40'), ('41'), ('41'), ('41')) AS t(primaryid)
        ) TO '{tmp_path}/drug.parquet'
    """)
    for table in ["reac", "indi", "outc", "rpsr", "ther"]:
        con.execute(f"""
            COPY (SELECT NULL::VARCHAR AS primaryid WHERE false)
            TO '{tmp_path}/{table}.parquet'
        """)

    _build_keep_list(tmp_path, con)
    kept = dict(con.execute("SELECT caseid, primaryid FROM keep").fetchall())

    assert kept == {"A": "10", "B": "21", "C": "31", "D": "41", "E": "51"}
