from datetime import date

from pipeline import logos

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 20


def test_manual_logo_wins_and_skips_fetch(tmp_path):
    manual = tmp_path / "manual"
    manual.mkdir()
    (manual / "acme.png").write_bytes(PNG)
    (manual / "bad.png").write_bytes(b"not an image")

    class NoNet:
        def stream(self, *a, **k):
            raise AssertionError("manual logos must not be fetched")

    got = logos.fetch_logos([{"k": "acme", "dom": "acme.com"}, {"k": "bad", "dom": None}],
                            str(tmp_path / "cache"), str(tmp_path / "out"), client=NoNet(),
                            manual_dir=str(manual))
    assert got == {"acme": "logos/acme.png"}
    assert (tmp_path / "out" / "logos" / "acme.png").read_bytes() == PNG


def test_misses_expire_sooner_than_hits(tmp_path):
    (tmp_path / "a.png").write_bytes(PNG)
    today = date(2027, 1, 10)
    old = {"dom": "a.com", "date": "2027-01-01"}
    assert logos._fresh({**old, "file": "a.png"}, "a.com", tmp_path, today)
    assert not logos._fresh({**old, "file": None, "v": logos.FETCHER}, "a.com", tmp_path, today)
    recent = {"dom": "a.com", "date": "2027-01-08", "file": None}
    assert logos._fresh({**recent, "v": logos.FETCHER}, "a.com", tmp_path, today)
    assert not logos._fresh(recent, "a.com", tmp_path, today)  # a miss from an older fetcher
