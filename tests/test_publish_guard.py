import json

import pytest

from pipeline import publish

VOCAB = ["fintech", "python"]


def jobs(n, region="india"):
    return [{"id": f"{region[:2]}{i:010d}", "title": "Product Manager", "company": f"Co {i}", "location": "Pune",
             "remote": False, "url": f"https://x.example/{region}/{i}", "source_type": "company", "via": "",
             "region": region, "first_seen": "2026-12-%02d" % (1 + i % 25), "description": "fintech"}
            for i in range(n)]


def prev(total):
    return {"totals": {"jobs": total}}


def test_writes_shards_and_manifest(tmp_path):
    m = publish.publish(jobs(6) + jobs(4, "remote"), str(tmp_path), None, vocab=VOCAB)
    india = json.loads((tmp_path / "india.json").read_text())
    assert [r["d"] for r in india] == sorted((r["d"] for r in india), reverse=True)
    assert m["shards"]["india"]["count"] == 6 and m["shards"]["remote"]["count"] == 4
    assert m["shards"]["india"]["bytes"] == (tmp_path / "india.json").stat().st_size
    assert m["totals"]["jobs"] == 10
    assert json.loads((tmp_path / "manifest.json").read_text()) == m


def test_guard_trips_below_half_and_writes_nothing(tmp_path):
    with pytest.raises(publish.GuardTripped):
        publish.publish(jobs(49), str(tmp_path), prev(100), vocab=VOCAB)
    assert list(tmp_path.iterdir()) == []


def test_guard_keeps_previous_files(tmp_path):
    publish.publish(jobs(100), str(tmp_path), None, vocab=VOCAB)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises(publish.GuardTripped):
        publish.publish(jobs(10), str(tmp_path), prev(100), vocab=VOCAB)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_guard_passes_at_half_and_without_previous(tmp_path):
    assert publish.publish(jobs(50), str(tmp_path / "a"), prev(100), vocab=VOCAB)["totals"]["jobs"] == 50
    assert publish.publish(jobs(1), str(tmp_path / "b"), None, vocab=VOCAB)["totals"]["jobs"] == 1
    assert publish.publish(jobs(1), str(tmp_path / "c"), {}, vocab=VOCAB)["totals"]["jobs"] == 1


def test_cli_exit_code_3(tmp_path):
    src = tmp_path / "jobs.jsonl"
    src.write_text("".join(json.dumps(j) + "\n" for j in jobs(3)))
    pm = tmp_path / "prev.json"
    pm.write_text(json.dumps(prev(100)))
    out = tmp_path / "data"
    assert publish.main(["--in", str(src), "--out-dir", str(out), "--prev-manifest", str(pm)]) == 3
    assert not out.exists()
    assert publish.main(["--in", str(src), "--out-dir", str(out), "--prev-manifest", str(tmp_path / "missing")]) == 0


def test_cli_unreadable_prev_manifest_exits_4(tmp_path, monkeypatch):
    src = tmp_path / "jobs.jsonl"
    src.write_text("".join(json.dumps(j) + "\n" for j in jobs(3)))
    out = tmp_path / "data"
    monkeypatch.setattr(publish.httpx, "get", lambda *a, **k: publish.httpx.Response(503, text="down"))
    assert publish.main(["--in", str(src), "--out-dir", str(out), "--prev-manifest", "https://x.example/m.json"]) == 4
    assert not out.exists()
    monkeypatch.setattr(publish.httpx, "get", lambda *a, **k: publish.httpx.Response(404, text="none"))
    assert publish.main(["--in", str(src), "--out-dir", str(out), "--prev-manifest", "https://x.example/m.json"]) == 0
