"""Guided demo of DEMO_MAGNET.md with live charts: watch this computer work while each step runs.

    scripts/demo_magnet.sh                 full-screen dashboard (urwid); Enter/n = next step
    scripts/demo_magnet.sh --no-pause      run every step, advancing automatically
    scripts/demo_magnet.sh --rich          scrolling output with rich live charts (also used when not a terminal)
    scripts/demo_magnet.sh --only E4,E5    just these steps;   --from D1   start there;   --list

Dashboard (urwid):
    steps        ✓ done · ▶ running · ✗ failed · · to do
    now          the step's question, intent and exact command
    live charts  cores busy, memory, memory bandwidth, qubits being simulated: sampled every 0.5 s from
                 the step's own processes (ps) and its output (bandwidth / spin counts it reports)
    output       what the step prints, as it prints it
    result       a chart drawn from the data the step saved (results/magnet/<experiment>-*/table.csv,
                 findmax climb.csv) and the step's insight
Keys: Enter/n next · space pause/resume auto-advance · s skip the running step · q quit.
"""
from __future__ import annotations

import argparse
import csv
import glob
import math
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PP = ".venv/bin/pennypound"
MAG = ".venv/bin/python scripts/magnet.py"
ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")


@dataclass
class Chart:
    """A results chart: newest file matching `glob`, bar per row: label -> value."""
    glob: str
    label: str
    value: str
    title: str
    unit: str = ""
    log: bool = False
    where: str = ""  # optional "column=value" row filter


@dataclass
class Step:
    id: str
    title: str
    intent: str
    cmd: str
    chart: Chart | None = None
    status: str = "todo"  # todo | running | done | failed | skipped
    seconds: float = 0.0
    insight: list[str] = field(default_factory=list)


STEPS = [
    Step("A1", "Is everything installed and wired?",
         "13 component checks without compiling anything: versions, compiler, decoders, simulators, limits.",
         f"{PP} doctor"),
    Step("A2", "Validate the study without compiling",
         "Catch typos in seconds: options fit the circuit, the simulator builds, arguments fit.",
         f"{PP} inputs/usecase/*.toml --dry-run -q"),
    Step("A3", "First run: an 8-spin quench, checked against exact physics",
         "The whole loop once: arguments -> device -> compile -> run -> check against the exact answer.",
         f"{PP} circuits/usecase/ising_quench.py 1.0 1.5 30 -o n=8 --expect '[0.180, 0.480]' --tol 0.01 --no-monitor"),
    Step("B1", "How small must the time step be?",
         "The circuit chops time into steps; the error should fall ~4x each time the step halves.",
         f"{MAG} trotter", Chart("trotter-*", "steps", "|error|", "error vs Trotter steps (log scale)", log=True)),
    Step("B2", "Can the checks catch a wrong answer?",
         "A ramp 4x too fast for 12 spins must FAIL: a check that can't fail proves nothing.",
         f"{PP} scenarios/fixtures/usecase_fast_ramp.toml --no-monitor || echo '(failed as intended: the check caught it)'"),
    Step("C1", "How many spins does the question need?",
         "Small rings give confident but wrong answers at long times; find the size where the answer settles.",
         f"{MAG} size", Chart("size-*", "spins", "t=4.0", "<Z0> at t = 4 by ring size (the 8-spin spike is a finite-size echo)")),
    Step("C2", "What does the magnetisation do over time?",
         "Weak field: stays magnetised. Critical: decays to ~0. Strong: swings past zero.",
         f"{MAG} timeseries", Chart("timeseries-*", "field h", "late-time mean", "late-time <Z0> by field strength")),
    Step("D1", "How slowly must the ground state be prepared?",
         "The ramp must be slow; bigger rings need slower ramps (the gap shrinks with size).",
         f"{MAG} ramp", Chart("ramp-*", "steps", "|error|", "ramp error vs ramp steps, 12 spins (log scale)", log=True, where="spins=12")),
    Step("D2", "Map the phase transition (weak-field points will fail: read the insight)",
         "Order across the ring collapses near h = 1; the insight explains the failing points.",
         f"{MAG} phase", Chart("phase-*", "field h", "12 spins sim", "order across the ring vs field (12 spins)")),
    Step("D3", "Refine with the slower ramps the insight suggested",
         "Measure, find where the method breaks, fix it, verify: every point should pass.",
         f"{MAG} phase --ramp-steps 8:160,12:320", Chart("phase-*", "field h", "12 spins sim", "order vs field, slower ramp (12 spins)")),
    Step("E1", "What does each extra spin cost on this Mac?",
         "Each spin doubles memory and roughly doubles time: the wall, measured.",
         f"{MAG} cost", Chart("cost-*", "spins", "per call s", "seconds per call by spins (log scale)", "s", log=True)),
    Step("E2", "Same physics on every simulator?",
         "The circuit file never changes, only where it runs; the answer must not.",
         f"{MAG} devices", Chart("devices-*", "device", "per call ms", "ms per call by simulator", "ms")),
    Step("E3", "Hit the wall: 26 spins with a 30 s limit",
         "The guard forecasts, stops, measures smaller sizes in this run, and writes QUANTUM-REQUIRED.txt.",
         f"{PP} circuits/usecase/ising_quench.py 1.0 2.0 40 -o n=26 --max-call-s 30 -q --no-monitor; "
         f"echo '(exit 3 = quantum required)'; sed -n '1,/^1\\. THIS COMPUTER/p' results/QUANTUM-REQUIRED.txt"),
    Step("E4", "Push it: 20 -> 24 qubits, 1 and 4 parallel workers",
         "Watch the cores chart jump to 4 and the bandwidth chart hit the chip's limit.",
         f"{MAG} push --sizes 20,22,24 --workers 1,4",
         Chart("push-*", "qubits", "agg GB/s", "GB/s moved (bars: size x workers)")),
    Step("E5", "Find the max: climb one spin at a time until 10 s per call",
         "No sizes chosen by you: the hardware's conditions decide where to stop.",
         f"{PP} findmax --threshold-s 10 --start 16",
         Chart("findmax-*", "spins", "measured_s", "seconds per call as the climb goes (log scale)", "s", log=True)),
    Step("E6", "Find the max with 4 simulations at once (5 s each)",
         "Parallel workers share memory bandwidth: fewer spins each, and a cache cliff along the way.",
         f"{PP} findmax --threshold-s 5 --start 18 --workers 4",
         Chart("findmax-*", "spins", "bandwidth_gbs", "GB/s moved by 4 workers as the climb goes")),
    Step("F1", "The whole study as one checked lifecycle",
         "Doctor -> validate -> quench 4-20 -> phase -> negative -> guard -> artifacts -> report.",
         "scripts/lifecycle.sh usecase"),
]


# --- data from the step: processes, output, saved results -----------------------------------------

class Telemetry:
    """Samples for the live charts: the step's process tree via ps, numbers it reports in its output."""

    def __init__(self):
        from app import hardware

        self.prof = hardware.profile()
        self.cores: list[float] = []
        self.mem: list[float] = []
        self.bw: list[float] = []
        self.qubits: list[float] = []
        self._bw_now = 0.0
        self._q_now = 0.0

    def reset(self):
        self.cores, self.mem, self.bw, self.qubits = [], [], [], []
        self._bw_now = self._q_now = 0.0

    def sample(self, pid: int | None):
        from app.monitor import _ps_tree

        rows = _ps_tree(pid) if pid else []
        self.cores.append(sum(r["cpu"] for r in rows) / 100)
        self.mem.append(sum(r["rss"] for r in rows) / 2**30)
        self.bw.append(self._bw_now)
        self.qubits.append(self._q_now)
        for series in (self.cores, self.mem, self.bw, self.qubits):
            del series[:-600]

    def feed(self, line: str):
        """Numbers the step reports: bandwidth (GB/s) and the size being simulated."""
        m = re.search(r"(?:bandwidth=|moved |bandwidth )\"?(\d+(?:\.\d+)?) GB/s", line)
        if m:
            self._bw_now = float(m.group(1))
        m = (re.search(r"\b(\d{1,2}) spins\b", line) or re.search(r"\bwires=(\d{1,2})\b", line)
             or re.search(r"\b(\d{1,2}) qubits\b", line) or re.search(r"n=(\d{1,2})\b", line))
        if m and 1 <= int(m.group(1)) <= 40:
            self._q_now = float(m.group(1))


def load_chart(chart: Chart, since: float) -> tuple[list[tuple[str, float]], str] | None:
    """Rows (label, value) from the newest results file for this chart written during the step."""
    dirs = [d for d in glob.glob(str(ROOT / "results" / "magnet" / chart.glob)) if os.path.getmtime(d) >= since - 1]
    if not dirs:
        return None
    d = max(dirs, key=os.path.getmtime)
    f = Path(d) / ("climb.csv" if "findmax" in chart.glob else "table.csv")
    if not f.is_file():
        return None
    rows = []
    with open(f) as fh:
        for r in csv.DictReader(fh):
            if chart.where:
                k, v = chart.where.split("=")
                if r.get(k, "").strip() != v:
                    continue
            try:
                val = float(r.get(chart.value, "") or "nan")
            except ValueError:
                continue
            if math.isnan(val):
                continue
            label = r.get(chart.label, "?")
            if chart.glob.startswith("push") and "workers" in r:
                label = f"{r['qubits']}q x{r['workers']}"
            rows.append((label, val))
    return (rows, str(Path(d).relative_to(ROOT))) if rows else None


def bar_lines(rows: list[tuple[str, float]], width: int, log: bool, unit: str) -> list[tuple[str, str, str]]:
    """(label, bar, value) per row, scaled to width."""
    vals = [v for _, v in rows]
    if log:
        pos = [v for v in vals if v > 0] or [1]
        lo, hi = math.log10(min(pos)), math.log10(max(pos))
        frac = [((math.log10(v) - lo) / (hi - lo) if hi > lo else 1) if v > 0 else 0 for v in vals]
        frac = [0.05 + 0.95 * f for f in frac]
    else:
        lo = min(0.0, min(vals))
        hi = max(vals) if max(vals) != lo else lo + 1
        frac = [(v - lo) / (hi - lo) for v in vals]
    out = []
    for (label, v), f in zip(rows, frac):
        n = max(0, round(f * width))
        shown = f"{v:.3g}{unit}" if abs(v) >= 1e-3 or v == 0 else f"{v:.1e}{unit}"
        out.append((str(label)[:10], "█" * n, shown))
    return out


def insight_from(output: list[str]) -> list[str]:
    """The step's own conclusion: magnet.py insight bullets, findmax ANSWER, PASS/FAIL lines."""
    text = [ANSI.sub("", ln) for ln in output]
    for i, ln in enumerate(text):
        if ln.strip() == "insight:":
            return [x.strip().lstrip("- ").strip() for x in text[i + 1:i + 6] if x.strip().startswith("- ")]
    for i, ln in enumerate(text):
        if ln.strip() == "ANSWER":
            return [x.strip() for x in text[i + 2:i + 9] if x.strip() and not x.startswith("─")]
    picks = [ln.strip() for ln in text if re.match(r"\s*(PASS|FAIL|QUANTUM-REQUIRED|VALID|INVALID)\b", ln)
             or "ok, " in ln and "fail" in ln or ln.strip().startswith(("Couldn't do", "Completed", "→ stopped by"))]
    return picks[-6:]


# --- full-screen dashboard (urwid) -----------------------------------------------------------------

def run_urwid(steps: list[Step], auto: bool) -> int:
    import urwid

    tel = Telemetry()
    palette = [
        ("header", "black", "dark cyan"), ("footer", "white", "dark gray"), ("title", "light cyan,bold", ""),
        ("dim", "dark gray", ""), ("cmd", "light green", ""), ("done", "light green", ""), ("run", "yellow,bold", ""),
        ("fail", "light red", ""), ("todo", "dark gray", ""), ("c_cores", "light green", ""), ("c_mem", "light blue", ""),
        ("c_bw", "yellow", ""), ("c_q", "light magenta", ""), ("bar", "light cyan", ""), ("insight", "white", ""),
        ("box", "light gray", ""),
    ]

    class LiveChart(urwid.Widget):
        """Area chart of a series, drawn with eighth-block characters to fit the pane."""
        _sizing = frozenset([urwid.BOX])

        def __init__(self, title: str, series_fn, attr: str, unit: str, cap=None):
            super().__init__()
            self.title, self.series_fn, self.attr, self.unit, self.cap = title, series_fn, attr, unit, cap

        def render(self, size, focus=False):
            cols, rows = size
            data = self.series_fn()[-(cols - 1):] if cols > 1 else []
            top = self.cap() if callable(self.cap) else (max(data) if data else 1)
            top = max(top or 1, max(data) if data else 0, 1e-9)
            plot_rows = max(1, rows - 2)
            lines = []
            blocks = " ▁▂▃▄▅▆▇█"
            for r in range(plot_rows):
                lo = (plot_rows - r - 1) / plot_rows * top
                row = []
                for v in data:
                    fill = (v - lo) / (top / plot_rows)
                    row.append(blocks[8] if fill >= 1 else blocks[max(0, int(fill * 8))] if fill > 0 else " ")
                lines.append("".join(row).ljust(cols)[:cols])
            now = data[-1] if data else 0
            peak = max(data) if data else 0
            head = f"{self.title}: {now:.3g}{self.unit} (peak {peak:.3g}, scale {top:.3g}{self.unit})"
            markup = [("dim", head[:cols].ljust(cols) + "\n")] + [(self.attr, "\n".join(lines))]
            return urwid.Filler(urwid.Text(markup, wrap="clip"), "top").render((cols, rows))

    prof = tel.prof
    cpus = prof.get("logical_cpus") or 10
    ram_gb = (prof.get("memory_bytes") or 0) / 2**30
    bw_all = prof.get("memory_bandwidth_all_gbs") or prof.get("memory_bandwidth_gbs") or 100
    charts = urwid.Columns([
        urwid.LineBox(LiveChart("cores busy", lambda: tel.cores, "c_cores", "", cap=lambda: cpus), title=f"cores (of {cpus})"),
        urwid.LineBox(LiveChart("memory", lambda: tel.mem, "c_mem", " GiB"), title=f"memory (GiB, of {ram_gb:.0f})"),
        urwid.LineBox(LiveChart("bandwidth", lambda: tel.bw, "c_bw", " GB/s", cap=lambda: bw_all), title=f"bandwidth (GB/s, chip max {bw_all:.0f})"),
        urwid.LineBox(LiveChart("qubits", lambda: tel.qubits, "c_q", "", cap=lambda: 30), title="qubits being simulated"),
    ])
    steps_walker = urwid.SimpleFocusListWalker([])
    now_text = urwid.Text("")
    out_walker = urwid.SimpleFocusListWalker([urwid.Text(("dim", "output appears here"))])
    result_text = urwid.Text(("dim", "the step's results chart and insight appear here when it finishes"))
    header = urwid.Text("")
    footer = urwid.Text("")

    right = urwid.Pile([
        (urwid.PACK, urwid.LineBox(now_text, title="now", title_align="left")),
        (12, charts),
        (urwid.WEIGHT, 3, urwid.LineBox(urwid.ListBox(out_walker), title="output", title_align="left")),
        (urwid.WEIGHT, 2, urwid.LineBox(urwid.Filler(result_text, "top"), title="result", title_align="left")),
    ])
    body = urwid.Columns([(34, urwid.LineBox(urwid.ListBox(steps_walker), title="steps", title_align="left")), right])
    frame = urwid.Frame(body, header=urwid.AttrMap(header, "header"), footer=urwid.AttrMap(footer, "footer"))

    state = {"i": 0, "proc": None, "buf": b"", "t0": 0.0, "auto": auto, "waiting": False, "next_at": None, "out": []}

    def mark(s: Step):
        return {"done": ("done", "✓"), "running": ("run", "▶"), "failed": ("fail", "✗"), "skipped": ("dim", "–")}.get(s.status, ("todo", "·"))

    def refresh_steps():
        items = []
        for s in steps:
            attr, sym = mark(s)
            t = f" {s.seconds:.0f}s" if s.status in ("done", "failed") else ""
            items.append(urwid.Text([(attr, f"{sym} {s.id} "), ("todo" if s.status == "todo" else "insight", s.title[:24]), ("dim", t)]))
        steps_walker[:] = items
        if 0 <= state["i"] < len(steps):
            steps_walker.set_focus(state["i"])

    def set_header():
        done = sum(s.status in ("done", "failed", "skipped") for s in steps)
        header.set_text(f" pennypound demo · what does a quantum magnet do?   step {min(state['i'] + 1, len(steps))}/{len(steps)} · "
                        f"{done} done   ·   {prof.get('chip')} · {prof.get('p_cores')}P+{prof.get('e_cores')}E · {ram_gb:.0f} GB · "
                        f"{prof.get('memory_bandwidth_gbs')}/{bw_all} GB/s ")

    def set_footer(extra=""):
        mode = "auto-advance ON" if state["auto"] else "paused: Enter/n for the next step"
        footer.set_text(f" Enter/n next · space auto-advance on/off · s skip step · q quit   ·   {mode}   {extra}")

    def start_step():
        if state["i"] >= len(steps):
            footer.set_text(" all steps done · results: results/magnet/, results/usecase/report.md, results/QUANTUM-REQUIRED.txt · q quit")
            set_header()
            return
        s = steps[state["i"]]
        s.status = "running"
        tel.reset()
        state["out"] = []
        out_walker[:] = [urwid.Text(("cmd", f"$ {s.cmd}"))]
        now_text.set_text([("title", f"{s.id} · {s.title}\n"), ("insight", f"{s.intent}\n"), ("cmd", f"$ {s.cmd}")])
        result_text.set_text(("dim", "running … the results chart appears when the step finishes"))
        refresh_steps()
        set_header()
        set_footer()
        fd = loop.watch_pipe(on_output)
        env = {**os.environ, "PP_PLAIN": "1", "NO_COLOR": "1", "PYTHONUNBUFFERED": "1", "COLUMNS": "120"}
        state["proc"] = subprocess.Popen(["bash", "-c", s.cmd], stdout=fd, stderr=subprocess.STDOUT, cwd=ROOT, env=env,
                                         start_new_session=True)
        os.close(fd)
        state["t0"] = time.time()
        state["buf"] = b""

    def on_output(data: bytes):
        state["buf"] += data
        *lines, state["buf"] = state["buf"].split(b"\n")
        for raw in lines:
            ln = ANSI.sub("", raw.decode(errors="replace")).rstrip()
            if not ln or ln.startswith("ld: warning"):
                continue
            state["out"].append(ln)
            tel.feed(ln)
            attr = "fail" if re.search(r"\b(ERROR|FAIL|✗)", ln) else "done" if re.search(r"\b(PASS|✓|ok)\b", ln) else "box"
            out_walker.append(urwid.Text((attr, ln)))
        del out_walker[:-400]
        if out_walker:
            out_walker.set_focus(len(out_walker) - 1)
        return bool(data)

    def finish_step():
        s = steps[state["i"]]
        code = state["proc"].returncode if state["proc"] else 0
        state["proc"] = None
        s.seconds = time.time() - state["t0"]
        if s.status == "running":
            s.status = "done" if code == 0 else "failed"
        s.insight = insight_from(state["out"])
        markup = []
        if s.chart:
            loaded = load_chart(s.chart, state["t0"])
            if loaded:
                rows, where = loaded
                markup.append(("title", f"{s.chart.title}\n"))
                for label, bar, val in bar_lines(rows, 44, s.chart.log, s.chart.unit):
                    markup += [("dim", f"{label:>10} "), ("bar", bar), ("insight", f" {val}\n")]
                markup.append(("dim", f"from {where}\n"))
        if s.insight:
            markup.append(("title", "insight\n"))
            markup += [("insight", f"• {x}\n") for x in s.insight]
        if not markup:
            markup = [("dim", f"exit code {code} in {s.seconds:.1f} s")]
        result_text.set_text(markup)
        refresh_steps()
        state["i"] += 1
        set_header()
        if state["auto"]:
            state["next_at"] = time.time() + 4
            set_footer("next step in 4 s")
        else:
            state["waiting"] = True
            set_footer("step finished")

    def tick(*_):
        loop.set_alarm_in(0.5, tick)
        p = state["proc"]
        if p is not None:
            tel.sample(p.pid)
            if p.poll() is not None:
                finish_step()
            else:
                set_footer(f"{steps[state['i']].id} running {time.time() - state['t0']:.0f} s")
        elif state["next_at"] and time.time() >= state["next_at"]:
            state["next_at"] = None
            start_step()

    def keys(key):
        if key in ("q", "Q", "f10"):
            if state["proc"] and state["proc"].poll() is None:
                os.killpg(state["proc"].pid, signal.SIGTERM)
            raise urwid.ExitMainLoop()
        if key in ("enter", "n") and state["proc"] is None:
            state["waiting"], state["next_at"] = False, None
            start_step()
        elif key == " ":
            state["auto"] = not state["auto"]
            if state["auto"] and state["proc"] is None and state["i"] < len(steps):
                state["next_at"] = time.time() + 1
            set_footer()
        elif key == "s" and state["proc"] and state["proc"].poll() is None:
            steps[state["i"]].status = "skipped"
            os.killpg(state["proc"].pid, signal.SIGTERM)

    loop = urwid.MainLoop(frame, palette, unhandled_input=keys, handle_mouse=False)
    loop.screen.set_terminal_properties(colors=256)
    refresh_steps()
    set_header()
    set_footer()
    loop.set_alarm_in(0.2, lambda *_: start_step())
    loop.set_alarm_in(0.5, tick)
    loop.run()
    return 0 if all(s.status in ("done", "skipped") for s in steps) else 1


# --- scrolling mode with live charts (rich) ----------------------------------------------------------

def run_rich(steps: list[Step], auto: bool) -> int:
    from rich.console import Console, Group
    from rich.live import Live
    from rich.panel import Panel
    from rich.rule import Rule
    from rich.table import Table
    from rich.text import Text

    con = Console()
    plain = not con.is_terminal
    tel = Telemetry()
    prof = tel.prof
    cpus = prof.get("logical_cpus") or 10
    bw_all = prof.get("memory_bandwidth_all_gbs") or 100
    spark = " ▁▂▃▄▅▆▇█"

    def sparkline(series, cap, width=50):
        data = series[-width:]
        top = max(cap or 0, max(data) if data else 0, 1e-9)
        return "".join(spark[min(8, int(v / top * 8))] for v in data).ljust(width)

    def footer(s: Step):
        t = Table.grid(padding=(0, 1))
        t.add_column(style="dim", width=10)
        t.add_column()
        t.add_column(style="dim")
        last = lambda xs: xs[-1] if xs else 0  # noqa: E731
        t.add_row("cores", Text(sparkline(tel.cores, cpus), style="green"), f"{last(tel.cores):.1f} of {cpus}")
        t.add_row("memory", Text(sparkline(tel.mem, None), style="blue"), f"{last(tel.mem):.2f} GiB")
        t.add_row("bandwidth", Text(sparkline(tel.bw, bw_all), style="yellow"), f"{last(tel.bw):.0f} GB/s of {bw_all:.0f}")
        t.add_row("qubits", Text(sparkline(tel.qubits, 30), style="magenta"), f"{last(tel.qubits):.0f}")
        return Panel(t, title=f"▶ {s.id} · live hardware", title_align="left", border_style="cyan",
                     subtitle=f"{time.time() - s._t0:.0f} s", subtitle_align="right")

    con.print(Panel(Text.assemble(("What does a quantum magnet do?\n", "bold"),
                                  (f"{prof.get('chip')} · {prof.get('p_cores')}P+{prof.get('e_cores')}E · "
                                   f"{(prof.get('memory_bytes') or 0) / 2**30:.0f} GB · {prof.get('memory_bandwidth_gbs')}/{bw_all} GB/s", "dim")),
                    border_style="cyan"))
    for s in steps:
        con.print(Rule(f"[bold]{s.id}[/] · {s.title}", align="left", style="cyan"))
        con.print(Text(s.intent, style="italic"))
        con.print(Text(f"$ {s.cmd}", style="green"))
        tel.reset()
        s._t0 = time.time()
        env = {**os.environ, "PP_PLAIN": "1", "NO_COLOR": "1", "PYTHONUNBUFFERED": "1"}
        proc = subprocess.Popen(["bash", "-c", s.cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=ROOT,
                                env=env, text=True, bufsize=1, start_new_session=True)
        out: list[str] = []
        import threading

        def reader():
            for ln in proc.stdout:
                out.append(ln.rstrip("\n"))

        th = threading.Thread(target=reader, daemon=True)
        th.start()
        shown = 0
        with Live(footer(s), console=con, refresh_per_second=4, transient=True, auto_refresh=not plain) as live:
            while proc.poll() is None or shown < len(out) or th.is_alive():
                tel.sample(proc.pid if proc.poll() is None else None)
                while shown < len(out):
                    ln = ANSI.sub("", out[shown])
                    shown += 1
                    if ln and not ln.startswith("ld: warning"):
                        tel.feed(ln)
                        live.console.print(Text(ln, style="red" if re.search(r"\b(ERROR|FAIL)\b", ln) else "dim"))
                if not plain:
                    live.update(footer(s))
                time.sleep(0.5)
                if proc.poll() is not None and not th.is_alive():
                    break
        s.seconds = time.time() - s._t0
        s.status = "done" if proc.returncode == 0 else "failed"
        s.insight = insight_from(out)
        parts = []
        if s.chart and (loaded := load_chart(s.chart, s._t0)):
            rows, where = loaded
            ct = Table.grid(padding=(0, 1))
            ct.add_column(justify="right", style="dim")
            ct.add_column()
            ct.add_column()
            for label, bar, val in bar_lines(rows, 40, s.chart.log, s.chart.unit):
                ct.add_row(label, Text(bar, style="cyan"), val)
            parts += [Text(s.chart.title, style="bold"), ct, Text(f"from {where}", style="dim")]
        hw = Text(f"cores peak {max(tel.cores or [0]):.1f} of {cpus} · memory peak {max(tel.mem or [0]):.2f} GiB"
                  + (f" · bandwidth peak {max(tel.bw):.0f} GB/s" if tel.bw and max(tel.bw) else ""), style="dim")
        parts.append(hw)
        if s.insight:
            parts.append(Text("\n".join("• " + x for x in s.insight)))
        con.print(Panel(Group(*parts), title=f"{'✓' if s.status == 'done' else '✗'} {s.id} · {s.seconds:.0f} s",
                        title_align="left", border_style="green" if s.status == "done" else "red"))
        if not auto and con.is_terminal:
            con.input("[dim]Enter for the next step[/] ")
    ok = sum(s.status == "done" for s in steps)
    con.print(Panel(f"{ok}/{len(steps)} steps done · results: results/magnet/, results/usecase/report.md, results/QUANTUM-REQUIRED.txt",
                    border_style="green" if ok == len(steps) else "yellow"))
    return 0 if ok == len(steps) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=__doc__.split("\n\n", 1)[1],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-pause", action="store_true", help="advance automatically")
    ap.add_argument("--rich", action="store_true", help="scrolling output with rich charts instead of the full-screen dashboard")
    ap.add_argument("--only", help="comma list of step ids, e.g. E4,E5")
    ap.add_argument("--from", dest="start", help="start at this step id (or number)")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    steps = STEPS
    if a.list:
        for s in steps:
            print(f"{s.id:<3} {s.title}")
        return 0
    if a.only:
        want = {x.strip().upper() for x in a.only.split(",")}
        steps = [s for s in steps if s.id in want]
    if a.start:
        ids = [s.id for s in steps]
        k = int(a.start) - 1 if a.start.isdigit() else ids.index(a.start.upper()) if a.start.upper() in ids else 0
        steps = steps[k:]
    os.chdir(ROOT)
    if not a.rich and sys.stdout.isatty():
        try:
            import urwid  # noqa: F401

            return run_urwid(steps, auto=a.no_pause)
        except ImportError:
            pass
    return run_rich(steps, auto=a.no_pause or not sys.stdout.isatty())


if __name__ == "__main__":
    sys.exit(main())
