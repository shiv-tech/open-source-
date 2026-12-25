import csv
import gzip
import io
import json
from datetime import timedelta

import pytest
from typer.testing import CliRunner

from sensorflow.analytics.aggregate import summarize
from sensorflow.cli import cli
from sensorflow.domain import Quality, Reading, SensorEvent, utcnow
from sensorflow.storage.export import encode, safe_cell, selection


@pytest.mark.parametrize("fmt", ["csv", "json"])
def test_live_export_and_replay(paused_api, fmt):
    api = paused_api
    resp = api.get(f"/api/v1/export?format={fmt}&sensor_id=motor-temp&limit=7")
    assert resp.status_code == 200
    assert resp.headers["X-Row-Count"] == "7"
    if fmt == "csv":
        rows = list(csv.DictReader(io.StringIO(resp.text)))
        assert len(rows) == 7
        assert SensorEvent.model_validate_json(rows[0]["raw_event"]).sensor_id == "motor-temp"
    else:
        assert len(resp.json()) == 7
        assert Reading.model_validate(resp.json()[0]).raw.sensor_id == "motor-temp"
    replay = api.post(f"/api/v1/replay?format={fmt}", content=resp.content)
    assert replay.json()["duplicates"] == 7
    compressed = api.get(f"/api/v1/export?format={fmt}&sensor_id=motor-temp&limit=7&compress=true")
    assert gzip.decompress(compressed.content) == resp.content


def test_upload_bounds_and_invalid_files(api):
    for bad in [b"[1]", b"{", b"[]", b"\xff"]:
        assert api.post("/api/v1/replay?format=json", content=bad).status_code == 422
    assert api.post("/api/v1/replay?format=csv", content=b"bad\ninvalid").status_code == 422
    assert api.post("/api/v1/replay?format=../../no", content=b"0").status_code == 422
    assert api.post("/api/v1/replay?format=json", content=b" " * 4_194_305).status_code == 413
    assert api.get("/api/v1/export?format=parquet&compress=true").status_code == 422


def test_summary_and_pipeline(api):
    summary = api.get("/api/v1/analytics?sensor_id=motor-temp&seconds=10").json()
    assert summary["total"] >= 61
    assert sum(b["count"] for b in summary["buckets"]) == summary["quality"]["good"]
    assert not api.get("/api/v1/pipelines").json()
    config = {"sensor_id": "motor-temp", "target_unit": "K", "smoothing": "median"}
    result = api.post("/api/v1/pipelines", json=config)
    assert result.json()["revision"] == 1
    assert api.get("/api/v1/pipelines").json() == [result.json()]
    assert api.post("/api/v1/pipelines", json=config).status_code == 422
    api.post("/api/v1/simulator/reset")
    latest = api.get("/api/v1/measurements?sensor_id=motor-temp&limit=1").json()[0]
    assert latest["unit"] == "K"
    assert latest["raw"]["unit"] == "°C"
    assert latest["value"] == pytest.approx(latest["raw"]["value"] + 273.15)


@pytest.mark.optional
def test_parquet(api):
    parquet = pytest.importorskip("pyarrow.parquet")
    response = api.get("/api/v1/export?format=parquet&limit=50")
    table = parquet.read_table(io.BytesIO(response.content))
    assert table.num_rows == 50
    row = table.to_pylist()[0]
    raw = SensorEvent.model_validate_json(row["raw_event"])
    assert raw.value == row["value"] and raw.timestamp == row["timestamp"]


def test_quality_and_csv_formula_boundaries(db, event):
    invalid = event.model_copy(update={"value": None, "quality": Quality.MISSING})
    report = summarize([Reading(raw=invalid, value=None, unit="C", late=True)])
    assert report.total == report.late == 1 and not report.buckets
    assert safe_cell(" =OPEN()") == "' =OPEN()"
    assert safe_cell(-42) == -42
    buf = io.BytesIO()
    assert encode([], buf, "csv") == 0
    assert buf.getvalue().startswith(b"event_id,")
    with pytest.raises(ValueError):
        summarize([], 0)
    with pytest.raises(ValueError):
        list(selection(db, "local", start=utcnow(), end=utcnow() - timedelta(hours=1)))
    with pytest.raises(ValueError):
        encode([], buf, "other")


def test_cli_archives_and_retention(tmp_path, monkeypatch):
    monkeypatch.setenv("SENSORFLOW_HOME", str(tmp_path))
    runner = CliRunner()

    def run(*args):
        result = runner.invoke(cli, list(args))
        assert result.exit_code == 0, result.exception
        return result.stdout

    run("simulate", "--seconds", "3")
    path = str(tmp_path / "data.json")
    assert "48" in run("export", "--format", "json", "--output", path)
    assert "Added 0" in run("replay", path)
    assert json.loads(run("journal"))["pending"] == 0
    now = utcnow().isoformat()
    assert runner.invoke(cli, ["retention", now]).exit_code != 0
    assert "Expired 48" in run("retention", now, "--confirm")
    assert "Added 48" in run("replay", path)
    assert runner.invoke(cli, ["export", "--start", "2026-01-01", "-o", path + "x"]).exit_code != 0


def test_archive_upload_stops_after_one_record_over_the_limit(tmp_path, event, monkeypatch):
    from sensorflow.api import data

    closed = []

    def records(_path):
        try:
            for _ in range(5001):
                yield event
            pytest.fail("the archive limit was already exceeded")
        finally:
            closed.append(True)

    monkeypatch.setattr(data, "read_events", records)
    with pytest.raises(ValueError, match="5000"):
        data.parse_archive(bytearray(), "jsonl", tmp_path)
    assert closed == [True] and not list(tmp_path.iterdir())


def test_failed_archive_export_and_summary_release_the_selection(db, event, monkeypatch):
    from types import SimpleNamespace

    from sensorflow.api import data
    from sensorflow.core import Settings

    db.commit("local", [event], Settings())
    ctx = SimpleNamespace(runtime=SimpleNamespace(db=db), org="local")
    rows = []

    def fail(selection, *_args):
        rows.append(selection)
        assert next(selection).raw == event
        raise OSError("destination failed")

    monkeypatch.setattr(data, "encode", fail)
    monkeypatch.setattr(data, "summarize", fail)
    for call in [lambda: data.export(ctx, io.BytesIO()), lambda: data.analytics(ctx)]:
        with pytest.raises(OSError, match="destination failed"):
            call()
        assert db.engine.pool.checkedout() == 0
        assert next(rows[-1], None) is None


@pytest.mark.parametrize("fmt", ["csv", "json", "parquet"])
def test_empty_archive_keeps_the_caller_owned_file_open(fmt):
    if fmt == "parquet":
        pq = pytest.importorskip("pyarrow.parquet")
    buffer = io.BytesIO()
    assert encode([], buffer, fmt) == 0 and not buffer.closed
    if fmt == "parquet":
        buffer.seek(0)
        assert pq.read_table(buffer).num_rows == 0
    elif fmt == "json":
        assert buffer.getvalue() == b"[]\n"
    else:
        assert list(csv.DictReader(io.StringIO(buffer.getvalue().decode()))) == []
