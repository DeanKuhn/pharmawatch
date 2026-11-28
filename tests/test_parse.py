"""Raw $-delimited parsing edge cases (see docs/mess_log.md)."""

import pytest

from faers.parse import parse_table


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
