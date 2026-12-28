"""download_quarter, with httpx.stream faked so nothing touches the network."""

import io
import zipfile
from contextlib import contextmanager
from datetime import datetime

import httpx
import pytest

from faers import download
from faers.download import download_quarter


def zip_bytes():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("ascii/DEMO24Q4.txt", "primaryid$x\r\n1$a\r\n")
    return buf.getvalue()


def fake_fda(monkeypatch, status=200, body=b"", error=None):
    """Answer every request the same way; returns the list of requested urls."""
    urls = []

    @contextmanager
    def stream(method, url, **kwargs):
        urls.append(url)
        if error:
            raise error
        yield httpx.Response(status, content=body, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "stream", stream)
    return urls


def set_today(monkeypatch, year, month):
    class FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(year, month, 15, tzinfo=tz)

    monkeypatch.setattr(download, "datetime", FakeDatetime)


def test_good_zip_is_saved(tmp_path, monkeypatch):
    fake_fda(monkeypatch, body=zip_bytes())
    assert download_quarter(["2024q4"], tmp_path) == {}
    assert [p.name for p in tmp_path.iterdir()] == ["2024Q4.zip"]


def test_existing_zip_is_not_downloaded_again(tmp_path, monkeypatch):
    urls = fake_fda(monkeypatch, body=zip_bytes())
    (tmp_path / "2024Q4.zip").write_bytes(b"marker")
    assert download_quarter(["2024Q4"], tmp_path) == {}
    assert urls == []
    assert (tmp_path / "2024Q4.zip").read_bytes() == b"marker"


def test_html_page_is_recorded_and_not_saved(tmp_path, monkeypatch):
    # an error page served with status 200
    fake_fda(monkeypatch, body=b"<html>Sorry</html>")
    fails = download_quarter(["2024Q4"], tmp_path)
    assert list(fails) == ["2024Q4"]
    assert list(tmp_path.iterdir()) == []


def test_dropped_connection_is_recorded(tmp_path, monkeypatch):
    fake_fda(monkeypatch, error=httpx.ReadTimeout("too slow"))
    assert download_quarter(["2024Q4"], tmp_path) == {"2024Q4": ["too slow"]}
    assert list(tmp_path.iterdir()) == []


def test_404_on_named_quarter_is_a_failure(tmp_path, monkeypatch):
    # 2026Q3 would be excused in the default list, but here it was asked for
    set_today(monkeypatch, 2026, 12)
    fake_fda(monkeypatch, status=404)
    assert list(download_quarter(["2026Q3"], tmp_path)) == ["2026Q3"]


def test_404_in_default_list_is_excused_only_for_last_two(tmp_path, monkeypatch):
    set_today(monkeypatch, 2026, 12)
    fake_fda(monkeypatch, status=404)
    fails = download_quarter([], tmp_path)
    assert "2026Q1" in fails
    assert "2026Q2" not in fails
    assert "2026Q3" not in fails


@pytest.mark.parametrize(
    ("year", "month", "last"), [(2026, 12, "2026Q3"), (2027, 1, "2026Q4")]
)
def test_default_list_stops_at_last_ended_quarter(
    tmp_path, monkeypatch, year, month, last
):
    set_today(monkeypatch, year, month)
    urls = fake_fda(monkeypatch, body=zip_bytes())
    download_quarter([], tmp_path)
    assert urls[0].endswith("/aers_ascii_2004Q1.zip")
    assert urls[-1].endswith(f"/faers_ascii_{last}.zip")


def test_callers_list_is_not_changed(tmp_path, monkeypatch):
    fake_fda(monkeypatch, body=zip_bytes())
    quarters = []
    download_quarter(quarters, tmp_path)
    assert quarters == []
