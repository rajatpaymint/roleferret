"""Publish the fetched jobs as compact JSON shards plus manifest.json (spec §3.3, §4.2).

data/india.json, data/remote.json: JSON arrays of compact records (pipeline.features), newest first.
data/manifest.json: {generated_at, version, vocab_hash, shards: {india|remote: {file, count, bytes}}, totals}

Drop guard: when the previous manifest is known and today's total is under half of its total, nothing is
written and GuardTripped is raised (the CLI exits 3 so the workflow redeploys yesterday's data).
Only a 404 or a missing local file counts as "no previous manifest" (first run, no guard); any other
failure to read it makes the CLI exit 4 without writing anything.

CLI: python -m pipeline.publish --in state/jobs.jsonl [--out-dir data] [--prev-manifest URL_or_path]
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

import httpx

from pipeline import features, registry_io

SHARDS = (("india", "in"), ("remote", "rm"))
GUARD_RATIO = 0.5
GUARD_EXIT = 3
PREV_UNREADABLE_EXIT = 4


class GuardTripped(RuntimeError):
    def __init__(self, total: int, prev_total: int):
        super().__init__(f"published total {total} is below {GUARD_RATIO:.0%} of the previous {prev_total}")
        self.total = total
        self.prev_total = prev_total


def _dumps(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _prev_total(prev_manifest: Optional[Dict]) -> Optional[int]:
    try:
        return int(((prev_manifest or {}).get("totals") or {})["jobs"])
    except (KeyError, TypeError, ValueError):
        return None


def publish(jobs: Iterable[Dict[str, Any]], out_dir: str = "data", prev_manifest: Optional[Dict] = None,
            vocab: Optional[Sequence[str]] = None, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Write the shards and manifest; returns the manifest. Raises GuardTripped (writing nothing) when the
    new total is below half of prev_manifest's total."""
    vocab = list(vocab) if vocab is not None else features.load_vocab()
    records = [features.extract(j, vocab) for j in jobs]
    by_shard: Dict[str, List[Dict[str, Any]]] = {name: [] for name, _ in SHARDS}
    code_to_shard = {code: name for name, code in SHARDS}
    for r in records:
        by_shard[code_to_shard[r["g"]]].append(r)
    total = sum(len(v) for v in by_shard.values())

    prev = _prev_total(prev_manifest)
    if prev is not None and total < GUARD_RATIO * prev:
        raise GuardTripped(total, prev)

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    payloads: Dict[str, bytes] = {}
    shards: Dict[str, Dict[str, Any]] = {}
    for name, _ in SHARDS:
        recs = sorted(by_shard[name], key=lambda r: r["d"], reverse=True)  # stable: fetch order within a day
        data = _dumps(recs)
        payloads[f"{name}.json"] = data
        shards[name] = {"file": f"{name}.json", "count": len(recs), "bytes": len(data)}
    manifest = {
        "generated_at": (now or datetime.now(timezone.utc)).replace(microsecond=0).isoformat(),
        "version": registry_io.load_version(),
        "vocab_hash": features.vocab_hash(vocab),
        "shards": shards,
        "totals": {"jobs": total, **{name: len(by_shard[name]) for name, _ in SHARDS},
                   "vc_board": sum(1 for r in records if r["s"] == "v")},
    }
    payloads["manifest.json"] = _dumps(manifest)
    for fname, data in payloads.items():  # shards first, manifest last; each replaced atomically
        tmp = out / (fname + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, out / fname)
    return manifest


def read_jsonl(path: str) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class PrevManifestError(RuntimeError):
    """The previous manifest exists (or may exist) but could not be read; the drop guard cannot run."""


def load_prev_manifest(src: Optional[str]) -> Optional[Dict]:
    """The previous manifest from a URL or a path; None only for a first run (no source, HTTP 404, or a
    missing local file). Any other failure (network error, other non-200 status, bad JSON, unreadable
    file) raises PrevManifestError: switching the drop guard off then would defeat it."""
    if not src:
        return None
    try:
        if src.startswith(("http://", "https://")):
            r = httpx.get(src, timeout=30, follow_redirects=True)
            if r.status_code == 404:
                return None
            if r.status_code != 200:
                raise PrevManifestError(f"previous manifest {src}: HTTP {r.status_code}")
            data = r.json()
        else:
            p = Path(src)
            if not p.exists():
                return None
            data = json.loads(p.read_text(encoding="utf-8"))
    except (httpx.HTTPError, ValueError, OSError) as e:
        raise PrevManifestError(f"previous manifest {src}: {type(e).__name__}: {e}") from e
    if not isinstance(data, dict):
        raise PrevManifestError(f"previous manifest {src}: not a JSON object")
    return data


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pipeline.publish", description=__doc__.splitlines()[0])
    ap.add_argument("--in", dest="inp", required=True, help="jobs JSONL from pipeline.fetch")
    ap.add_argument("--out-dir", default="data")
    ap.add_argument("--prev-manifest", default=None, help="URL or path of the previous manifest.json")
    args = ap.parse_args(argv)

    try:
        prev = load_prev_manifest(args.prev_manifest)
    except PrevManifestError as e:
        print(f"{e}; nothing written", file=sys.stderr)
        return PREV_UNREADABLE_EXIT
    try:
        manifest = publish(read_jsonl(args.inp), args.out_dir, prev)
    except GuardTripped as e:
        print(f"guard tripped: {e}; nothing written", file=sys.stderr)
        return GUARD_EXIT
    print(json.dumps(manifest, indent=2))
    for name, info in manifest["shards"].items():
        raw = (Path(args.out_dir) / info["file"]).read_bytes()
        gz = len(gzip.compress(raw, 9))
        per = info["bytes"] / info["count"] if info["count"] else 0
        print(f"{name}: {info['count']} jobs, {info['bytes']} bytes raw, {gz} gzipped, {per:.0f} bytes/job")
    return 0


if __name__ == "__main__":
    sys.exit(main())
