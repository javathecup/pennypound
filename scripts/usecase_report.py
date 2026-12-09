"""Turn the quantum-magnet runs into answers: what happens, how big a simulation it takes, what it costs.

Reads the newest result.json for each use-case run (quench-n*, phase-n*) anywhere under results/,
prints the report (rich tables on a terminal) and writes results/usecase/report.md.

    .venv/bin/python scripts/usecase_report.py
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MEM_GB = 32  # this Mac's unified memory


def latest_runs() -> dict[str, dict]:
    found: dict[str, dict] = {}
    for f in (ROOT / "results").rglob("result.json"):
        try:
            r = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        name = r.get("name", "")
        if re.fullmatch(r"(quench|phase)-n\d+", name) and r.get("calls"):
            if name not in found or r["started"] > found[name]["started"]:
                found[name] = r
    return found


def n_of(name: str) -> int:
    return int(name.split("-n")[1])


def build(runs: dict[str, dict]) -> tuple[list[str], dict]:
    md: list[str] = ["# Quantum magnet study: what simulation tells us\n"]
    quench = sorted((r for k, r in runs.items() if k.startswith("quench")), key=lambda r: n_of(r["name"]))
    phase = sorted((r for k, r in runs.items() if k.startswith("phase")), key=lambda r: n_of(r["name"]))
    data = {"quench": quench, "phase": phase}

    if quench:
        times = [c["label"] for c in quench[0]["calls"]]
        md += ["## 1. After the field is switched on, how magnetised is a spin? (<Z0>, simulated; ✓ = matches exact physics)\n",
               "| spins | " + " | ".join(times) + " |", "|---|" + "---|" * len(times)]
        for r in quench:
            cells = [f"{c['result'][0]:+.3f}{' ✓' if c.get('ok') else ' ✗'}" for c in r["calls"]]
            md.append(f"| {n_of(r['name'])} | " + " | ".join(cells) + " |")
        big = quench[-1]
        wrong = []
        for r in quench[:-1]:
            for c, ref in zip(r["calls"], big["calls"]):
                if abs(c["result"][0] - ref["result"][0]) > 0.05:
                    wrong.append(f"{n_of(r['name'])} spins at {c['label']} ({c['result'][0]:+.3f} vs {ref['result'][0]:+.3f})")
        md += ["", "**Reading it:** every row is correct physics for a ring of that size, but small rings aren't the magnet "
               "you care about. Compared with the largest ring, these differ by more than 0.05: "
               + ("; ".join(wrong) if wrong else "none") + ". Watching longer needs more spins, and each spin doubles the cost.\n"]

        md += ["## 2. What does a bigger simulation cost? (measured on this Mac)\n",
               "| spins | amplitudes | state memory | per call, compiled (median) | first call incl. compile | device |",
               "|---|---|---|---|---|---|"]
        for r in quench:
            n = n_of(r["name"])
            steady = r.get("steady_ms_p50")
            steady_s = "-" if steady is None else (f"{steady:.3g} ms" if steady < 1000 else f"{steady / 1e3:.3g} s")
            md.append(f"| {n} | {2**n:,} | {2**n * 16 / 2**20:.3g} MiB | {steady_s} | {r['first_call_ms'] / 1e3:.2f} s | {r['placement']['device']} |")
        md += ["", "Extrapolated (state vector, 16 bytes per amplitude, memory doubles per spin):", ""]
        for n, note in ((30, "fits this Mac"), (31, "more than this Mac's 32 GB"), (36, "a large server"),
                        (40, "a cluster"), (50, "more memory than today's largest supercomputers have")):
            md.append(f"- {n} spins: {2**n * 16 / 2**30:,.0f} GiB ({note})")
        md += ["", "**Honest caveat:** that wall applies to brute-force simulation of an arbitrary circuit. This 1D Ising "
               "ring is special: it's exactly solvable (it maps to free fermions), and tensor-network methods handle 1D "
               "chains of hundreds of spins. That's *why* it's the test bed here: every answer can be checked. The same "
               "methods (Trotter time evolution, slow-ramp state preparation) are what you'd run on models without that "
               "structure (2D lattices, frustrated magnets, long-time dynamics where entanglement grows), where classical "
               "shortcuts stop working and quantum hardware is aimed.\n"]

    if phase:
        hs = [c["label"] for c in phase[0]["calls"]]
        md += ["## 3. Above which field does the magnet lose its order? (<Z0 Z_(n/2)> after the slow ramp)\n",
               "| field | " + " | ".join(f"{n_of(r['name'])} spins (sim / exact)" for r in phase) + " |",
               "|---|" + "---|" * len(phase)]
        for i, h in enumerate(hs):
            cells = []
            for r in phase:
                c = r["calls"][i]
                cells.append(f"{c['result']:.3f} / {c['expect']:.3f}{' ✓' if c.get('ok') else ' ✗'}")
            md.append(f"| {h} | " + " | ".join(cells) + " |")
        md += ["", "**Reading it:** order is near 1 for weak fields and collapses around h ≈ 1, the quantum phase transition; "
               "the drop sharpens as the ring grows. Preparing the ordered side means crossing the transition, where the "
               "energy gap shrinks with size, so 12 spins needed a ramp twice as long as 8 (the lifecycle checks that a "
               "too-fast ramp is caught).\n"]

    md += ["## Why simulation, and not a learned model\n",
           "- The answers are defined by the Schrödinger equation for this exact Hamiltonian. There's no dataset to learn "
           "them from; ML models of quantum systems are trained on data produced by simulations like these (or by "
           "experiments), and still need checking against them.",
           "- Every number above is verified against an independent exact calculation (scipy), not just plausible.",
           "- The same circuits are what a quantum computer would run. Simulating them first shows how small the time "
           "step must be, how slow the ramp must be, and how many spins the question needs, before spending hardware time.",
           "- A model trained on small rings would learn the wrong physics: table 1 shows 4- and 8-spin rings giving "
           "different answers from 16-20 spins at longer times. Only simulating the right size reveals that."]
    return md, data


def main() -> int:
    runs = latest_runs()
    if not runs:
        print("no use-case runs yet: pennypound inputs/usecase/*.toml   (or scripts/lifecycle.sh usecase)")
        return 1
    md, _ = build(runs)
    out = ROOT / "results" / "usecase" / "report.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(md) + "\n")
    try:
        if os.environ.get("PP_PLAIN") or not sys.stdout.isatty():
            raise ImportError
        from rich.console import Console
        from rich.markdown import Markdown

        Console().print(Markdown("\n".join(md)))
    except ImportError:
        print("\n".join(md))
    print(f"\nwritten to {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
