"""Fetch quarterly data from FAERS into data/raw directory."""

import argparse
import logging
import re
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import httpx

log = logging.getLogger(__name__)


FAERS_URL = "https://fis.fda.gov/content/Exports/{prefix}{quarter}.zip"
QUARTER_RE = re.compile(r"^\d{4}q[1-4]$", re.IGNORECASE)


def download_quarter(quarters, dest) -> dict[str, list[str]]:
    dest.mkdir(parents=True, exist_ok=True)
    recent = []
    now = datetime.now(tz=UTC)
    current_year, current_quarter = now.year, (now.month - 1) // 3 + 1
    if not quarters:
        quarters = []
        for y in range(2004, current_year + 1):
            if y == current_year:
                for q in range(1, current_quarter):
                    quarters.append(f"{y}Q{q}")
            else:
                for q in range(1, 5):
                    quarters.append(f"{y}Q{q}")
        recent = quarters[-2:]

    failures: dict[str, list[str]] = {}
    for quarter in quarters:
        quarter = quarter.upper()
        if not QUARTER_RE.match(quarter):
            log.warning(f"Quarter {quarter} does not match regex validation.")
            failures.setdefault(quarter, []).append("Failed regex validation")
            continue

        out = dest / f"{quarter}.zip"
        if out.exists():
            log.info(f"Skipping {quarter}, already exists locally.")
            continue

        year = int(quarter[:4])
        q = int(quarter[5])
        prefix = "aers_ascii_" if (year, q) <= (2012, 3) else "faers_ascii_"
        url = FAERS_URL.format(prefix=prefix, quarter=quarter)

        partial = out.with_suffix(".part")
        try:
            with httpx.stream(
                "GET", url, follow_redirects=True, timeout=httpx.Timeout(10, read=300)
            ) as r:
                r.raise_for_status()
                with open(partial, "wb") as f:
                    f.writelines(r.iter_bytes())
            if zipfile.is_zipfile(partial):
                partial.rename(out)
            else:
                log.warning(f"File {partial} not a zip file.")
                failures.setdefault(quarter, []).append(
                    f"File {partial} not a zip file."
                )
                partial.unlink(missing_ok=True)
                continue

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404 and quarter in recent:
                log.info(f"Possibly not released yet: {quarter}")
            else:
                failures.setdefault(quarter, []).append(str(e))
                log.warning(f"Failed to download {quarter}: {e}")
            partial.unlink(missing_ok=True)
            continue

        except httpx.HTTPError as e:
            failures.setdefault(quarter, []).append(str(e))
            log.warning(f"Failed to download {quarter}: {e}")
            partial.unlink(missing_ok=True)
            continue

        log.info(f"Downloaded {quarter} successfully.")

    log.info("Download complete!")
    if failures:
        log.info("Quarters not downloaded:")
        for quarter, reasons in failures.items():
            for reason in reasons:
                log.info(f"    {quarter}: {reason}")
    return failures


if __name__ == "__main__":
    log_path = Path("logs/download_reports.log")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        handlers=[
            logging.FileHandler(log_path),
            logging.StreamHandler(),
        ],
    )

    parser = argparse.ArgumentParser(
        description="Download the FDA AEMS quarterly reports."
    )
    parser.add_argument(
        "quarters", nargs="*", help="e.g. 2024q4 2020q1, default all not in dest dir"
    )
    parser.add_argument("--dest", default="data/raw", help="download destination")
    args = parser.parse_args()
    quarters = args.quarters
    dest = Path(args.dest)
    fails = download_quarter(quarters, dest)
    if fails:
        sys.exit(1)
