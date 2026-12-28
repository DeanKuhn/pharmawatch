"""Parse a downloaded report into a parquet file."""

import argparse
import io
import logging
import re
import sys
import zipfile
from pathlib import Path

import polars as pl

from faers.schema import canonical_rename_map

log = logging.getLogger(__name__)


QUARTER_RE = re.compile(r"^\d{4}q[1-4]$", re.IGNORECASE)
KNOWN_FIXES = {
    ("2012Q1", "DEMO", "8129732"): (9, 10),
}


def parse_table(raw: bytes, table: str, quarter: str) -> pl.DataFrame:
    # === CHECK LINE ENDINGS ===
    cr_count = raw.count(b"\r")
    if cr_count > 0:
        crlf_count = raw.count(b"\r\n")
        lf_count = raw.count(b"\n")
        if crlf_count != cr_count or crlf_count != lf_count:
            raise ValueError(
                f"{table}: bare \\r or \\n found - "
                f"cr={cr_count} crlf={crlf_count} lf={lf_count}"
            )

    # === SPLIT BY NEWLINES, lines IS A LIST OF RAW BYTES ===
    lines = raw.split(b"\n")
    header = lines[0]
    data_lines = lines[1:]
    expected = header.count(b"$") + 1

    # === COUNT EVERY KIND OF LINE, CHECKED AGAINST THE TABLE AT THE END ===
    # split_lines: joined lines found, split_rows: records they became
    counts = {
        "blank": 0,
        "normal": 0,
        "short": 0,
        "trailing": 0,
        "split_lines": 0,
        "split_rows": 0,
        "fixed": 0,
    }

    repaired_lines = []
    for line in data_lines:
        # === SKIP BLANK LINES ===
        if not line or line == b"\r":
            counts["blank"] += 1
            continue

        # === COUNT FIELDS, COMPARE WITH EXPECTED ===
        fields = line.rstrip(b"\r").split(b"$")
        actual = len(fields)
        if actual == expected:
            counts["normal"] += 1
            repaired_lines.append(line)
            continue

        # === SHORT LINE ===
        # fewer fields than the header; polars pads the missing ones with null
        if actual < expected:
            counts["short"] += 1
            repaired_lines.append(line)
            continue

        # === LEGACY TRAILING $, COMMON OCCURRENCE ===
        # warned about once per file after the loop, not per line
        if actual == expected + 1 and not fields[-1].strip():
            counts["trailing"] += 1
            repaired_lines.append(line)
            continue

        # === REPAIR 1, SPLIT MERGED RECORDS ===
        records = []
        i = 0
        n = len(fields)
        while n - i > expected:
            remaining = n - i
            if remaining >= 2 * expected:
                records.append(fields[i : i + expected])
                i += expected
            elif remaining in (expected, expected + 1):
                records.append(fields[i:])
                i = n
            else:
                break
        if i < n:
            records.append(fields[i:])
        if len(records) > 1:
            # check every split record is a valid length
            for record in records:
                if len(record) > expected + 1:
                    raise ValueError(
                        f"{table}: split record starting {record[0]!r} "
                        f"has {len(record)} fields, expected {expected + 1}"
                    )
            counts["split_lines"] += 1
            counts["split_rows"] += len(records)
            repaired_lines.extend([b"$".join(r) + b"\r" for r in records])
            continue

        # === REPAIR 2, TRY FIXING EMBEDDED DELIMITER ===
        first_field = fields[0].decode(errors="replace")
        fix = KNOWN_FIXES.get((quarter.upper(), table, first_field))
        if fix is not None:
            i, j = fix
            fields[i] = fields[i] + b"\xef\xbc\x84" + fields[j]
            fields = fields[:j] + fields[j + 1 :]
            counts["fixed"] += 1
            repaired_lines.extend([b"$".join(fields) + b"\r"])
            continue

        # === FUTURE EDGE CASES GO HERE ===

        # === NO REPAIR MATCHED ===
        raise ValueError(
            f"{table}: line has {len(fields)} fields, "
            f"expected {expected}, no repair matched"
        )

    cleansed = header + b"\n" + b"\n".join(repaired_lines)
    df = pl.read_csv(
        io.BytesIO(cleansed),
        separator="$",
        infer_schema=False,
        truncate_ragged_lines=True,
        quote_char=None,
        encoding="utf8-lossy",
    )

    df = df.rename({c: c.strip() for c in df.columns if c != c.strip()})

    # === CHECK EVERY KEPT LINE BECAME EXACTLY ONE ROW ===
    # splits add rows: one joined line counts as split_rows rows, not one
    expected_rows = (
        counts["normal"]
        + counts["short"]
        + counts["trailing"]
        + counts["split_rows"]
        + counts["fixed"]
    )
    if df.height != expected_rows:
        raise ValueError(
            f"{table}: table has {df.height} rows, "
            f"lines account for {expected_rows} {counts}"
        )

    # === ONE SUMMARY LINE PER FILE ===
    log.info(f"{table} {quarter}: {df.height} rows {counts}")
    if counts["trailing"] and (int(quarter[:4]), int(quarter[-1])) >= (2012, 4):
        log.warning(
            f"{table} {quarter}: {counts['trailing']} unexpected trailing empty fields"
        )
    return df


def parse_quarter(quarters, download_dir, parquet_dest):
    if not quarters:
        quarters = [p.stem for p in sorted(download_dir.glob("*.zip"))]

    if not download_dir.exists():
        raise FileNotFoundError(
            f"Cannot find where report downloads are kept, "
            f"attempted to look in {download_dir}"
        )

    fails: dict[str, list[str]] = {}
    for quarter in quarters:
        quarter = quarter.upper()
        if not QUARTER_RE.match(quarter):
            log.warning(f"Quarter {quarter} does not match regex validation.")
            fails.setdefault(quarter, []).append("Failed regex validation")
            continue

        zip_path = download_dir / f"{quarter}.zip"
        if not zip_path.exists():
            fails.setdefault(quarter, []).append(
                f"No zip file found for {quarter} in {download_dir}"
            )
            continue

        tables = ["DEMO", "DRUG", "REAC", "OUTC", "RPSR", "THER", "INDI"]
        try:
            with zipfile.ZipFile(zip_path) as zf:
                claimed = set()
                for table in tables:
                    (parquet_dest / table.lower()).mkdir(parents=True, exist_ok=True)
                    # === FIND TABLE MEMBERS ===
                    # FDA zip files can contain multiple files for the same table
                    # e.g. DEMO24Q1_1.txt and DEMO24Q1_2.txt
                    year_short = quarter[2:4]
                    quarter_code = quarter[-2:].upper()
                    pattern = re.compile(
                        rf"{table}{year_short}{quarter_code}.*\.TXT$", re.IGNORECASE
                    )

                    members = [m for m in zf.namelist() if pattern.search(m)]
                    if not members:
                        fails.setdefault(quarter, []).append(
                            f"{table}: no members found"
                        )
                        continue
                    claimed.update(members)

                    dest = parquet_dest / table.lower() / f"{quarter}.parquet"
                    if dest.exists():
                        log.info(f"Skipping {table} {quarter}, already parsed")
                        continue
                    part = dest.with_suffix(".part")

                    # === JOIN TOGETHER MEMBERS INTO ONE DF ===
                    try:
                        frames = [
                            parse_table(zf.read(m), table, quarter)
                            for m in members
                        ]
                    except ValueError as e:
                        fails.setdefault(quarter, []).append(str(e))
                        continue
                    df = pl.concat(frames) if len(frames) > 1 else frames[0]
                    df = df.rename(lambda col: col.lower())
                    renames = canonical_rename_map(table.lower(), quarter)
                    rename = {
                        old.lower(): new for old, new 
                        in renames.items()
                    }
                    df = df.rename(rename)
                    df = df.with_columns(
                        pl.lit(quarter).alias("source_quarter")
                    )
                    df.write_parquet(part)
                    part.replace(dest)
                    log.info(f"Wrote {dest} ({df.height} rows)")

                # === SEPARATE CHECK FOR DELETED TABLE, SPELLING VARIES ===
                (parquet_dest / "deleted").mkdir(parents=True, exist_ok=True)
                deleted_dest = parquet_dest / "deleted" / f"{quarter}.parquet"
                deleted_part = deleted_dest.with_suffix(".part")
                deleted_members = [
                    m
                    for m in zf.namelist()
                    if "delet" in m.lower() and m.lower().endswith(".txt")
                ]
                claimed.update(deleted_members)

                year = int(quarter[:4])
                if not deleted_members:
                    if year >= 2019:
                        log.warning(
                            f"{quarter}: no deleted list found, expected from 2019Q1+"
                        )
                        fails.setdefault(quarter, []).append(
                            "DELETED: no deleted list found, expected from 2019Q1+"
                        )        
                elif deleted_dest.exists():
                    log.info(f"Skipping deleted {quarter}, already parsed")
                else:
                    # frames is a list of DataFrames
                    frames = []            
                    if deleted_members:
                        for m in deleted_members:
                            lines = zf.read(m).split(b"\n")
                            caseids = []
                            for line in lines:
                                val = line.strip()
                                if val:
                                    caseids.append(val.decode(errors="replace"))
                            deleted_ids = pl.DataFrame({"caseid": caseids})
                            frames.append(deleted_ids)

                        deleted_df = pl.concat(frames).unique()
                        deleted_df = deleted_df.with_columns(
                            pl.lit(quarter).alias("source_quarter")
                        )
                        deleted_df.write_parquet(deleted_part)
                        deleted_part.replace(deleted_dest)
                        log.info(
                            f"Wrote {deleted_dest} "
                            f"({deleted_df.height} retracted caseids)"
                        )

                # === LOG UNEXPECTED TABLE NAMES ===
                unmatched = [
                    m
                    for m in zf.namelist()
                    if m not in claimed
                    and not m.endswith("/")
                    and not m.lower().endswith((".pdf", ".doc", ".docx"))
                ]

                if unmatched:
                    log.warning(f"{quarter}: unrecognized zip members: {unmatched}")
        except zipfile.BadZipFile as e:
            fails.setdefault(quarter, []).append(
                f"Corrupt zip, delete and re-download: {e}"
            )
    if fails:
        log.warning("=== Failures in quarters and table parsing ===")
        for value, reasons in fails.items():
            for reason in reasons:
                log.warning(f"    {value}: {reason}")
    return fails


if __name__ == "__main__":
    log_path = Path("logs/land_reports.log")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        handlers=[
            logging.FileHandler(log_path),
            logging.StreamHandler(),
        ],
    )
    parser = argparse.ArgumentParser(description="Parse downloaded AEMS reports.")
    parser.add_argument("quarters", nargs="*", help="e.g. 2024q4 2020q1")
    parser.add_argument(
        "--download_dir", default="data/raw", help="location of downloaded reports"
    )
    parser.add_argument(
        "--parquet_dest", default="data/landed", help="location of parsed reports"
    )
    args = parser.parse_args()

    quarters = args.quarters
    download_dir = Path(args.download_dir)
    parquet_dest = Path(args.parquet_dest)

    fails = parse_quarter(quarters, download_dir, parquet_dest)
    if fails:
        sys.exit(1)
