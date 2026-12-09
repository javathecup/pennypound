"""Watch this computer while a simulation runs: live meters in the CLI, samples on disk.

    with Monitor(label="quench n=26") as mon:      # a background thread samples every 0.5 s
        run_jobs(...)
    mon.summary()                                   # peaks, averages, cores used, effective bandwidth

What it samples (no extra dependencies):
    this run      CPU% and resident memory of this process and every process it started (isolated
                  and parallel workers), via `ps`; CPU% / 100 = cores kept busy
    system        memory in use and load average (app/hardware.live)
    the call      published by jobs.run_job through PROGRESS: which call, qubits, gates, start time,
                  and the forecast time for this call. After each call: the effective memory
                  bandwidth it achieved = gates x (read + write of the 2^n x 16 B state) / time

On a terminal with rich: a live panel above the logs (meters for cores, memory, bandwidth, call
progress, per-worker rows). Otherwise: one "telemetry" log line every 5 s. Samples go to a
telemetry.jsonl file when `path` is given.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from .obs import get

log = get("monitor")

# Published by jobs.run_job (in-process runs); read by the monitor thread.
PROGRESS: dict[str, Any] = {}


def publish(**fields) -> None:
    PROGRESS.update(fields)


def _ps_tree(root: int) -> list[dict]:
    """CPU% and memory of `root` and every process it started (isolated / parallel workers), via `ps`."""
    try:
        out = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,rss=,%cpu=,comm="], capture_output=True, text=True, timeout=2).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    procs, children = {}, {}
    for ln in out.splitlines():
        parts = ln.split(None, 4)
        if len(parts) != 5:
            continue
        try:
            pid, ppid = int(parts[0]), int(parts[1])
            comm = parts[4].strip()
            if comm.rsplit("/", 1)[-1] == "ps":  # the sampler itself
                continue
            procs[pid] = {"pid": pid, "rss": float(parts[2]) * 1024, "cpu": float(parts[3].replace(",", ".")),
                          "comm": comm.rsplit("/", 1)[-1]}
        except ValueError:
            continue
        children.setdefault(ppid, []).append(pid)
    tree, todo = [], [root]
    while todo:
        pid = todo.pop()
        if pid in procs:
            tree.append(procs[pid])
        todo += children.get(pid, [])
    return tree


class Monitor:
    def __init__(self, label: str = "", interval: float = 0.5, path: Path | None = None, live: bool | None = None):
        from . import hardware, ui

        self.label, self.interval, self.path = label, interval, path
        self.prof = hardware.profile()
        self.samples: list[dict] = []
        self.calls: list[dict] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="pp-monitor", daemon=True)
        from . import obs
        import sys

        self.use_live = ui.enabled(obs._CONSOLE or sys.stderr) if live is None else live
        self._live = None
        self._last_log = 0.0
        self._seen_call = None
        self.t0 = time.time()

    # --- lifecycle ---
    def __enter__(self) -> "Monitor":
        PROGRESS.clear()
        PROGRESS["active"] = True  # tells jobs.run_job to publish per-call progress and forecasts
        if self.use_live:
            from rich.live import Live

            from . import ui

            self._live = Live(self._render(), console=ui.err_console(), refresh_per_second=4, transient=False)
            self._live.__enter__()
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        PROGRESS["active"] = False
        self._stop.set()
        self._thread.join(timeout=3)
        self._sample()  # final state
        if self._live is not None:
            self._live.update(self._render(final=True))
            self._live.__exit__(None, None, None)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "w") as f:
                for smp in self.samples:
                    f.write(json.dumps(smp) + "\n")

    # --- sampling ---
    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            self._sample()
            if self._live is not None:
                self._live.update(self._render())
            elif time.time() - self._last_log >= 5:
                self._last_log = time.time()
                s = self.samples[-1] if self.samples else None
                if s:
                    log.info("telemetry", cores_busy=round(s["cpu"] / 100, 2), run_rss=_h(s["rss"]),
                             system_mem=_h(s["sys_mem"]), workers=s["procs"],
                             call=PROGRESS.get("label", "-"), elapsed_s=round(time.time() - self.t0))

    def _sample(self) -> None:
        from . import hardware

        rows = _ps_tree(os.getpid())
        live = hardware.live()
        smp = {"t": round(time.time() - self.t0, 2), "cpu": sum(r["cpu"] for r in rows), "rss": sum(r["rss"] for r in rows),
               "procs": len(rows), "per_proc": [{"pid": r["pid"], "cpu": r["cpu"], "rss": r["rss"]} for r in rows],
               "sys_mem": live.get("memory_used_bytes") or 0, "load": live["load"][0],
               "call": PROGRESS.get("label"), "n": PROGRESS.get("n")}
        self.samples.append(smp)
        done = PROGRESS.get("last_done")
        if done and done is not self._seen_call:
            self._seen_call = done
            self.calls.append(dict(done))

    # --- rendering ---
    def _render(self, final: bool = False):
        from rich.console import Group
        from rich.panel import Panel
        from rich.table import Table
        from rich.text import Text

        p = self.prof
        s = self.samples[-1] if self.samples else {"cpu": 0, "rss": 0, "procs": 0, "per_proc": [], "sys_mem": 0, "load": 0}
        cpus = p.get("logical_cpus") or 1
        ram = p.get("memory_bytes") or 1
        bw_peak = (p.get("memory_bandwidth_gbs") or 0) * 1e9
        t = Table.grid(padding=(0, 1))
        t.add_column(style="dim", width=10)
        t.add_column(width=32)
        t.add_column()
        cores = s["cpu"] / 100
        t.add_row("cores", _meter(cores / cpus), f"{cores:.1f} of {cpus} busy ({s['cpu']:.0f}% CPU) · {p.get('p_cores')} perf + {p.get('e_cores')} eff")
        if s["procs"] > 1 and p.get("memory_bandwidth_all_gbs"):
            bw_peak = p["memory_bandwidth_all_gbs"] * 1e9  # parallel workers share the chip's total bandwidth
        t.add_row("memory", _meter(s["rss"] / ram), f"{_h(s['rss'])} this run · system {_h(s['sys_mem'])} of {_h(ram)}")
        last = self.calls[-1] if self.calls else None
        if last and last.get("bandwidth") and bw_peak:
            t.add_row("bandwidth", _meter(last["bandwidth"] / bw_peak),
                      f"{last['bandwidth'] / 1e9:.0f} GB/s moved by the last call · measured peak {bw_peak / 1e9:.0f} GB/s (one core)")
        cur = PROGRESS
        if cur.get("label") and not final:
            el = time.time() - cur.get("t_call", time.time())
            fc = cur.get("forecast_s")
            frac = el / fc if fc else 0
            eta = f" · forecast {_t(fc)}, ~{_t(max(fc - el, 0))} left" if fc else ""
            t.add_row("call", _meter(min(frac, 1.0), good="cyan"),
                      f"{cur.get('i', 0) + 1}/{cur.get('total', 1)} {cur.get('label')} · {_t(el)} elapsed{eta}")
            if cur.get("n"):
                t.add_row("state", Text(""), f"2^{cur['n']} = {2 ** cur['n']:,} amplitudes · {_h(2 ** cur['n'] * 16)} · "
                                             f"{cur.get('gates') or '?':,} gates per call · {cur.get('device', '')}")
        if s["procs"] > 1:
            for r in s["per_proc"][:8]:
                t.add_row(f"  pid {r['pid']}", _meter(min(r["cpu"] / 100, 1.0), width=16), f"{r['cpu']:.0f}% CPU · {_h(r['rss'])}")
        title = Text.assemble(("⚙ " if not final else "✓ ", "bold"), (self.label or "running", "bold"),
                              (f"  · {p.get('chip')} · {p.get('p_cores')}P+{p.get('e_cores')}E · {_h(ram)} · "
                               f"{p.get('memory_bandwidth_gbs')}/{p.get('memory_bandwidth_all_gbs', '?')} GB/s (1 core/all)", "dim"))
        return Panel(Group(t), title=title, title_align="left", border_style="green" if final else "cyan",
                     subtitle=Text(f"{_t(time.time() - self.t0)} elapsed · sampling every {self.interval:g} s", style="dim"),
                     subtitle_align="right")

    # --- results ---
    def summary(self) -> dict:
        if not self.samples:
            return {}
        cpu = [x["cpu"] for x in self.samples]
        bws = [c["bandwidth"] for c in self.calls if c.get("bandwidth")]
        return {"duration_s": round(self.samples[-1]["t"], 2), "samples": len(self.samples),
                "peak_cores_busy": round(max(cpu) / 100, 2), "avg_cores_busy": round(sum(cpu) / len(cpu) / 100, 2),
                "peak_run_rss_bytes": max(x["rss"] for x in self.samples),
                "peak_system_mem_bytes": max(x["sys_mem"] for x in self.samples),
                "peak_workers": max(x["procs"] for x in self.samples), "max_load": max(x["load"] for x in self.samples),
                "calls": self.calls, "best_call_bandwidth_gbs": round(max(bws) / 1e9, 1) if bws else None,
                "measured_peak_bandwidth_gbs": self.prof.get("memory_bandwidth_gbs"),
                "measured_all_core_bandwidth_gbs": self.prof.get("memory_bandwidth_all_gbs")}


def _meter(frac: float, width: int = 30, good: str = "green"):
    from rich.text import Text

    frac = max(0.0, min(frac, 1.0))
    k = round(frac * width)
    style = good if frac < 0.6 else "yellow" if frac < 0.85 else "red"
    return Text.assemble(("█" * k, style), ("░" * (width - k), "grey35"))


def _h(b: float) -> str:
    from .limits import human_bytes

    return human_bytes(b)


def _t(s: float | None) -> str:
    from .limits import human_time

    return human_time(s) if s else "-"
