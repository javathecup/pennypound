#!/usr/bin/env python3
"""Summarize demos/results/e2e/runs.jsonl across runs.

  scripts/summarize.py                     # all records
  scripts/summarize.py --prefix soak-2026  # only run_ids starting with this
  scripts/summarize.py --last 20
"""
import argparse
import json
from pathlib import Path

import numpy as np

p = argparse.ArgumentParser()
p.add_argument("--file", default=str(Path(__file__).resolve().parents[1] / "demos/results/e2e/runs.jsonl"))
p.add_argument("--prefix", default="")
p.add_argument("--last", type=int, default=0)
a = p.parse_args()

recs = [json.loads(l) for l in Path(a.file).read_text().splitlines() if l.strip()]
recs = [r for r in recs if r["run_id"].startswith(a.prefix)]
if a.last:
    recs = recs[-a.last:]
if not recs:
    raise SystemExit("no matching records")


def col(path):
    vals = []
    for r in recs:
        v = r
        for k in path:
            v = v.get(k) if isinstance(v, dict) else None
        if isinstance(v, (int, float)):
            vals.append(v)
    return np.array(vals)


passed = sum(r["passed"] for r in recs)
print(f"records: {len(recs)} | passed {passed} | failed {len(recs) - passed} | "
      f"processes {len({r['run_id'] for r in recs})}")
rows = [("control shot p50 (us)", ("stages", "B", "shot_us", "p50")),
        ("backline shot p50 (us)", ("stages", "C", "shot_us", "p50")),
        ("backline shot p99 (us)", ("stages", "C", "shot_us", "p99")),
        ("transport RTT p50 (ns)", ("stages", "R", "p50_ns")),
        ("decode share of shot (%)", ("budget", "decode_share"))]
print(f"{'metric':<26}{'n':>4}{'min':>12}{'median':>12}{'max':>12}")
for name, path in rows:
    v = col(path)
    if name.endswith("(%)"):
        v = v * 100
    if len(v):
        print(f"{name:<26}{len(v):>4}{v.min():>12.2f}{np.median(v):>12.2f}{v.max():>12.2f}")
fails = [(r["run_id"], r["run"], c) for r in recs for c in r["checks"] if not c["ok"]]
for rid, run, c in fails[:20]:
    print(f"FAILED {rid} run {run}: stage {c['stage']} error {c['error']}")
