"""Raw $-delimited parsing edge cases (see docs/mess_log.md)."""

import zipfile

import polars as pl
import pytest

from faers.parse import parse_quarter, parse_table


def test_clean_file():
    raw = b"primaryid$drugname$role_cod\r\n1$ASPIRIN$PS\r\n2$TYLENOL$SS\r\n"
    df = parse_table(raw, "DRUG", "2015Q1")
    assert df.columns == ["primaryid", "drugname", "role_cod"]
    assert df["drugname"].to_list() == ["ASPIRIN", "TYLENOL"]


def test_unescaped_quote_is_kept_literally():
    # 2012q4 DRUG: "VITAMINS" (NOS) broke CSV quote handling
    raw = b'primaryid$drugname\r\n1$"VITAMINS" (NOS)\r\n'
    df = parse_table(raw, "DRUG", "2012Q4")
    assert df["drugname"].to_list() == ['"VITAMINS" (NOS)']


def test_leading_space_in_column_name_is_stripped():
    # 2012q4 DEMO: ' rept_dt'
    raw = b"primaryid$ rept_dt\r\n1$20121001\r\n"
    df = parse_table(raw, "DEMO", "2012Q4")
    assert df.columns == ["primaryid", "rept_dt"]


def test_undeclared_trailing_field():
    # Pre-2013: one extra empty field per row after a trailing $
    raw = b"primaryid$drugname\r\n1$ASPIRIN$\r\n2$TYLENOL$\r\n"
    df = parse_table(raw, "DRUG", "2008Q1")
    assert df.shape == (2, 2)


def test_two_records_glued_by_missing_crlf():
    # 2011q2 DRUG: two records on one line, second with trailing blank field
    raw = b"primaryid$drugname$role_cod\r\n1$ASPIRIN$PS$2$TYLENOL$SS$\r\n"
    df = parse_table(raw, "DRUG", "2011Q2")
    assert df["primaryid"].to_list() == ["1", "2"]
    assert df["drugname"].to_list() == ["ASPIRIN", "TYLENOL"]


def test_known_embedded_dollar_fix():
    # 2012q1 DEMO case 8129732: MFR_NUM contains a literal $
    header = b"$".join(f"c{i}".encode() for i in range(11))
    row = b"8129732$a$b$c$d$e$f$g$h$JP-CUBIST-$E2B0000000182$z"
    df = parse_table(header + b"\r\n" + row + b"\r\n", "DEMO", "2012Q1")
    assert df["c9"].to_list() == ["JP-CUBIST-＄E2B0000000182"]
    assert df["c10"].to_list() == ["z"]


def test_bare_lf_line_endings():
    # 2017q4: \n only, no \r anywhere
    raw = b"primaryid$drugname\n1$ASPIRIN\n2$TYLENOL\n"
    df = parse_table(raw, "DRUG", "2017Q4")
    assert df.shape == (2, 2)


def test_mixed_line_endings_raise():
    raw = b"primaryid$drugname\r\n1$ASPIRIN\n"
    with pytest.raises(ValueError):
        parse_table(raw, "DRUG", "2015Q1")


def test_unrepairable_row_raises():
    raw = b"primaryid$drugname$role_cod\r\n1$ASPIRIN$PS$X$Y\r\n"
    with pytest.raises(ValueError):
        parse_table(raw, "DRUG", "2015Q1")


def test_short_line_is_padded_with_null():
    raw = b"primaryid$drugname$role_cod\r\n1$ASPIRIN\r\n"
    df = parse_table(raw, "DRUG", "2015Q1")
    assert df.rows() == [("1", "ASPIRIN", None)]


def test_blank_line_mid_file_is_dropped():
    raw = b"primaryid$drugname\r\n1$ASPIRIN\r\n\r\n2$TYLENOL\r\n"
    df = parse_table(raw, "DRUG", "2015Q1")
    assert df["primaryid"].to_list() == ["1", "2"]


def test_split_with_oversized_leftover_raises():
    # 8 fields, 3 columns: splits into 3 + 5, and 5 is too long for one record
    raw = b"primaryid$drugname$role_cod\r\n1$ASPIRIN$PS$2$TYLENOL$SS$X$Y\r\n"
    with pytest.raises(ValueError, match="split record"):
        parse_table(raw, "DRUG", "2015Q1")


# === parse_quarter, run on small zips in tmp_path ===

TABLES = ["DEMO", "DRUG", "REAC", "OUTC", "RPSR", "THER", "INDI"]


def make_zip(tmp_path, quarter, extra=None, tables=None):
    # tables: replacement file contents for some tables, e.g. {"DRUG": "..."}
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir(exist_ok=True)
    contents = dict.fromkeys(TABLES, "primaryid$x\r\n1$a\r\n") | (tables or {})
    with zipfile.ZipFile(raw_dir / f"{quarter}.zip", "w") as zf:
        for table, text in contents.items():
            zf.writestr(f"ascii/{table}{quarter[2:]}.txt", text)
        for name, text in (extra or {}).items():
            zf.writestr(name, text)


def run(tmp_path, quarter):
    raw_dir, out = tmp_path / "raw", tmp_path / "landed"
    raw_dir.mkdir(exist_ok=True)
    fails = parse_quarter([quarter], raw_dir, out)
    return out, fails


def test_missing_zip_is_reported_and_leaves_no_folder(tmp_path, caplog):
    out, fails = run(tmp_path, "2031Q1")
    assert list(fails) == ["2031Q1"]
    assert not out.exists()
    assert "2031Q1: No zip file found" in caplog.text


@pytest.mark.parametrize("name", ["demo", "deleted"])
def test_crash_mid_write_is_redone_next_run(tmp_path, monkeypatch, name):
    make_zip(tmp_path, "2024Q4", {"deleted/DELETE24Q4.txt": "11\r\n"})
    real_write = pl.DataFrame.write_parquet

    def crashing_write(self, dest):
        if dest.parent.name == name:
            dest.write_bytes(b"partial")
            raise RuntimeError("killed")
        real_write(self, dest)

    with monkeypatch.context() as m:
        m.setattr(pl.DataFrame, "write_parquet", crashing_write)
        with pytest.raises(RuntimeError):
            run(tmp_path, "2024Q4")
    dest = tmp_path / "landed" / name / "2024Q4.parquet"
    assert not dest.exists()

    run(tmp_path, "2024Q4")
    assert pl.read_parquet(dest).height == 1


def test_existing_parquet_is_not_rewritten(tmp_path):
    make_zip(tmp_path, "2024Q4", {"deleted/DELETE24Q4.txt": "11\r\n"})
    for name in ["demo", "deleted"]:
        folder = tmp_path / "landed" / name
        folder.mkdir(parents=True)
        (folder / "2024Q4.parquet").write_bytes(b"marker")

    out, _ = run(tmp_path, "2024Q4")
    assert (out / "demo" / "2024Q4.parquet").read_bytes() == b"marker"
    assert (out / "deleted" / "2024Q4.parquet").read_bytes() == b"marker"
    assert (out / "drug" / "2024Q4.parquet").exists()


def test_deleted_list_is_distinct_across_members(tmp_path):
    extra = {
        "deleted/DELETE24Q4_1.txt": "11\r\n12\r\n",
        "deleted/DELETE24Q4_2.txt": "12\r\n13\r\n",
    }
    make_zip(tmp_path, "2024Q4", extra)
    out, _ = run(tmp_path, "2024Q4")
    df = pl.read_parquet(out / "deleted" / "2024Q4.parquet")
    assert sorted(df["caseid"].to_list()) == ["11", "12", "13"]


def test_deleted_list_has_source_quarter(tmp_path):
    make_zip(tmp_path, "2024Q4", {"deleted/DELETE24Q4.txt": "11\r\n"})
    out, _ = run(tmp_path, "2024Q4")
    df = pl.read_parquet(out / "deleted" / "2024Q4.parquet")
    assert df.to_dicts() == [{"caseid": "11", "source_quarter": "2024Q4"}]


@pytest.mark.parametrize(("quarter", "warns"), [("2018Q4", False), ("2019Q1", True)])
def test_missing_deleted_list_fails_from_2019q1(tmp_path, caplog, quarter, warns):
    make_zip(tmp_path, quarter)
    out, fails = run(tmp_path, quarter)
    assert ("no deleted list found" in caplog.text) == warns
    assert (quarter in fails) == warns
    assert not (out / "deleted" / f"{quarter}.parquet").exists()


def test_member_must_end_in_txt(tmp_path, caplog):
    make_zip(tmp_path, "2024Q4", {"ascii/DEMO24Q4.TXT.bak": "primaryid$x\r\n9$z\r\n"})
    out, _ = run(tmp_path, "2024Q4")
    df = pl.read_parquet(out / "demo" / "2024Q4.parquet")
    assert df["primaryid"].to_list() == ["1"]
    assert "unrecognized zip members: ['ascii/DEMO24Q4.TXT.bak']" in caplog.text


def test_bad_table_is_recorded_and_others_still_written(tmp_path):
    # DRUG has one row with 4 fields for 3 columns
    make_zip(tmp_path, "2018Q4", tables={"DRUG": "primaryid$x$y\r\n1$a$b$c\r\n"})
    out, fails = run(tmp_path, "2018Q4")

    assert list(fails) == ["2018Q4"]
    assert len(fails["2018Q4"]) == 1
    assert fails["2018Q4"][0].startswith("DRUG: ")
    written = {p.parent.name for p in out.rglob("*.parquet")}
    assert written == {"demo", "reac", "outc", "rpsr", "ther", "indi"}


def test_corrupt_zip_is_recorded(tmp_path):
    (tmp_path / "raw").mkdir()
    (tmp_path / "raw" / "2018Q4.zip").write_bytes(b"<html>not a zip</html>")
    out, fails = run(tmp_path, "2018Q4")
    assert list(fails) == ["2018Q4"]
    assert "Corrupt zip" in fails["2018Q4"][0]
    assert not out.exists()


# === column renames in the landed files ===


def test_legacy_columns_are_renamed(tmp_path):
    # before 2012Q4: uppercase names, ISR/CASE identity columns
    tables = {
        "DEMO": "ISR$CASE$I_F_COD$FOLL_SEQ$GNDR_COD$AGE\r\n1$2$I$3$M$40\r\n",
        "DRUG": "ISR$DRUG_SEQ$DRUGNAME\r\n1$7$ASPIRIN\r\n",
        "REAC": "ISR$PT\r\n1$NAUSEA\r\n",
        "OUTC": "ISR$OUTC_COD\r\n1$DE\r\n",
        "RPSR": "ISR$RPSR_COD\r\n1$HP\r\n",
        "THER": "ISR$DRUG_SEQ$DUR\r\n1$7$5\r\n",
        "INDI": "ISR$DRUG_SEQ$INDI_PT\r\n1$7$PAIN\r\n",
    }
    make_zip(tmp_path, "2012Q3", tables=tables)
    out, fails = run(tmp_path, "2012Q3")
    assert fails == {}

    def row(table):
        return pl.read_parquet(out / table / "2012Q3.parquet").to_dicts()[0]

    assert row("demo") == {
        "primaryid": "1",
        "caseid": "2",
        "i_f_code": "I",
        "caseversion": "3",
        "sex": "M",
        "age": "40",
        "source_quarter": "2012Q3",
    }
    # DRUG_SEQ gets a different name in each table that has it
    assert list(row("drug")) == ["primaryid", "drug_seq", "drugname", "source_quarter"]
    assert list(row("ther")) == ["primaryid", "dsg_drug_seq", "dur", "source_quarter"]
    assert list(row("indi")) == [
        "primaryid",
        "indi_drug_seq",
        "indi_pt",
        "source_quarter",
    ]


def test_2012q4_columns_are_renamed(tmp_path):
    # lowercase gndr_cod, plus two misspelled columns only this quarter has
    tables = {
        "DEMO": "primaryid$gndr_cod\r\n1$F\r\n",
        "DRUG": "primaryid$lot_nbr\r\n1$A1\r\n",
        "OUTC": "primaryid$outc_code\r\n1$HO\r\n",
    }
    make_zip(tmp_path, "2012Q4", tables=tables)
    out, _ = run(tmp_path, "2012Q4")

    def columns(table):
        return pl.read_parquet(out / table / "2012Q4.parquet").columns

    assert columns("demo") == ["primaryid", "sex", "source_quarter"]
    assert columns("drug") == ["primaryid", "lot_num", "source_quarter"]
    assert columns("outc") == ["primaryid", "outc_cod", "source_quarter"]
