"""Column renames across FAERS schema eras (see docs/mess_log.md)."""

from faers.schema import canonical_rename_map


def test_legacy_quarter_renames_identity_and_sex():
    # Pre-2012q4 (AERS): ISR/CASE/FOLL_SEQ identity columns, GNDR_COD for sex
    assert canonical_rename_map("demo", "2012Q3") == {
        "ISR": "primaryid",
        "CASE": "caseid",
        "FOLL_SEQ": "caseversion",
        "I_F_COD": "i_f_code",
        "GNDR_COD": "sex",
    }


def test_gap_quarter_renames_sex_only():
    # 2012q4-2014q2: identity already modern, but gndr_cod -> sex not yet
    assert canonical_rename_map("demo", "2013Q1") == {"GNDR_COD": "sex"}


def test_modern_quarter_needs_no_renames():
    assert canonical_rename_map("demo", "2015Q1") == {}


def test_2012q4_misspelled_columns():
    # One-off typos in 2012q4: outc_code, lot_nbr
    assert canonical_rename_map("outc", "2012q4")["outc_code"] == "outc_cod"
    assert canonical_rename_map("drug", "2012q4")["lot_nbr"] == "lot_num"
