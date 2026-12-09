"""Rich rendering for the CLI: coloured live logs, a spinner while Catalyst compiles, result tables.

Optional: everything here degrades to the plain text output when rich isn't installed, stdout/stderr
isn't a terminal, NO_COLOR is set, or PP_PLAIN=1 / --plain is given. Nothing else imports rich.

    enabled()                 is rich output on for this process
    log_handler()             logging.Handler that renders pennypound log records with rich
    status(msg)               spinner context manager (no-op when disabled)
    print_run(r), print_runs(rows), print_doctor(checks), print_lifecycle(reports), print_show(r, d)
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from contextlib import contextmanager, nullcontext
from typing import Any

try:
    from rich.console import Console, Group
    from rich.markup import escape
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text

    HAVE_RICH = True
except ImportError:  # pragma: no cover - rich is optional
    HAVE_RICH = False

_ERR: Any = None  # Console on the logging stream (stderr dup)
_OUT: Any = None  # Console on stdout (results)

COMPONENT_STYLE = {
    "cli": "bright_white", "jobs": "cyan", "programs": "cyan", "runtime": "magenta", "decoders": "yellow",
    "placement": "green", "circuit": "blue", "doctor": "bright_cyan", "lifecycle": "bright_magenta", "api": "white",
}
LEVEL_STYLE = {"DEBUG": "dim", "INFO": "cyan", "WARNING": "bold yellow", "ERROR": "bold red"}


def enabled(stream=None) -> bool:
    if not HAVE_RICH or os.environ.get("PP_PLAIN") or os.environ.get("NO_COLOR"):
        return False
    s = stream or sys.stdout
    return bool(getattr(s, "isatty", lambda: False)())


def err_console(stream=None):
    """The console the log handler and spinner share, so log lines print above the spinner."""
    global _ERR
    if _ERR is None or (stream is not None and _ERR.file is not stream):
        _ERR = Console(file=stream or sys.stderr, highlight=False, soft_wrap=False)
    return _ERR


def out_console():
    global _OUT
    if _OUT is None:
        _OUT = Console(file=sys.stdout, highlight=False)
    return _OUT


# --- logging -------------------------------------------------------------------------------------

def _val(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:.0f}" if abs(v) >= 100 else f"{v:.3g}"
    return str(v)


class RichLogHandler(logging.Handler):
    """time  LEVEL  component  message  key=value ...  (keys dim, values bright)"""

    def __init__(self, stream):
        super().__init__()
        self.console = err_console(stream)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            t = Text()
            t.append(time.strftime("%H:%M:%S", time.localtime(record.created)) + f".{int(record.msecs):03d} ", style="dim")
            t.append(f"{record.levelname:<5} ", style=LEVEL_STYLE.get(record.levelname, ""))
            comp = record.name.removeprefix("pp.")
            t.append(f"{comp:<10} ", style=COMPONENT_STYLE.get(comp, "white"))
            msg = record.getMessage()
            style = "bold red" if record.levelno >= logging.ERROR else "bold yellow" if record.levelno >= logging.WARNING else ""
            t.append(f"{msg:<42}", style=style)
            for k, v in (getattr(record, "kv", {}) or {}).items():
                t.append(f" {k}=", style="dim")
                t.append(_val(v), style="green" if v is True else "red" if v is False else "")
            self.console.print(t, overflow="fold")
            if record.exc_info:
                self.console.print_exception(show_locals=False) if sys.exc_info()[0] else self.console.print(
                    logging.Formatter().formatException(record.exc_info), style="red")
        except Exception:  # noqa: BLE001 - logging must never raise
            self.handleError(record)


def log_handler(stream) -> logging.Handler | None:
    return RichLogHandler(stream) if enabled(stream) else None


@contextmanager
def status(message: str, stream=None):
    """Spinner while a compile/run is in flight; log lines keep printing above it."""
    if not enabled(stream or sys.stderr):
        with nullcontext():
            yield
        return
    with err_console(stream).status(f"[bold cyan]{escape(message)}", spinner="dots"):
        yield


# --- results -------------------------------------------------------------------------------------

def _ms(v) -> str:
    if v is None:
        return "-"
    return f"{v / 1e3:.2f} s" if v >= 1000 else f"{v:.2f} ms" if v >= 1 else f"{v * 1e3:.0f} µs"


def _short_json(v: Any, width: int = 60) -> str:
    s = json.dumps(v, default=str)
    return s if len(s) <= width else s[: width - 1] + "…"


def run_panel(r: dict, short=lambda p: p):
    calls = r.get("calls", [])
    checked = [c for c in calls if c.get("ok") is not None]
    passed = r.get("passed")
    pl = r.get("placement") or {}
    quantum = r.get("status") == "quantum-required"
    title = Text.assemble(("QUANTUM-REQUIRED " if quantum else "PASS " if passed else "FAIL ",
                           "bold black on yellow" if quantum else "bold green" if passed else "bold red"), (str(r.get("name")), "bold"))
    if checked:
        title.append(f"  {sum(c['ok'] for c in checked)}/{len(checked)} checks", style="dim")
    sub = f"device={pl.get('device', '?')}" + (f"  backline decoder={pl.get('decoder')}" if pl.get("backline") else "")
    body = []
    if r.get("error"):
        body.append(Text(f"error: {r['error']}", style="red"))
    if calls:
        t = Table(box=None, show_header=True, header_style="dim", pad_edge=False, expand=False)
        t.add_column("", width=2)
        t.add_column("call", style="bold")
        t.add_column("result")
        t.add_column("expected", style="dim")
        t.add_column("time", justify="right", style="dim")
        for c in calls:
            mark = {True: ("✓", "green"), False: ("✗", "red"), None: ("·", "dim")}[c.get("ok")]
            t.add_row(Text(mark[0], style=mark[1]), escape(c["label"]), escape(_short_json(c["result"])),
                      escape(_short_json(c["expect"], 30)) if "expect" in c and c.get("expect") is not None else "",
                      _ms(c.get("ms_p50")))
        body.append(t)
        timing = Text(f"build {_ms(r.get('build_ms'))} · first call {_ms(r.get('first_call_ms'))} (includes compile)", style="dim")
        if r.get("steady_ms_p50") is not None:
            timing.append(f" · then {_ms(r['steady_ms_p50'])} per call", style="dim")
        body.append(timing)
    ns = r.get("native_stderr") or {}
    if ns.get("other"):
        body.append(Text(f"native stderr: {ns['other']} unrecognised line(s): {ns['other_tail'][-1][:80]}", style="yellow"))
    if r.get("run_dir"):
        body.append(Text.assemble(("run dir ", "dim"), (short(r["run_dir"]), "underline"),
                                  ("   logs: ", "dim"), (f"pennypound logs {r.get('name')}", "bold")))
    return Panel(Group(*body) if body else Text(""), title=title, subtitle=Text(sub, style="dim"),
                 title_align="left", subtitle_align="right",
                 border_style="yellow" if quantum else "green" if passed else "red", expand=False)


def print_runs_results(results: list[dict], short=lambda p: p) -> None:
    con = out_console()
    con.print()
    for r in results:
        con.print(run_panel(r, short))


def print_show(r: dict, files: list[str], short=lambda p: p) -> None:
    con = out_console()
    con.print(run_panel(r, short))
    meta = Table(box=None, show_header=False, pad_edge=False)
    meta.add_column(style="dim")
    meta.add_column()
    meta.add_row("input", escape(str(r.get("input"))))
    meta.add_row("circuit", escape(short(r.get("circuit") or "")))
    if r.get("command"):
        meta.add_row("command", escape(r["command"]))
    meta.add_row("versions", ", ".join(f"{k} {v}" for k, v in r.get("versions", {}).items()))
    meta.add_row("host", f"{r.get('host', {}).get('system')}/{r.get('host', {}).get('machine')}")
    ns = r.get("native_stderr") or {}
    if ns:
        known = ", ".join(f"{n}× {k}" for k, n in ns.get("known", {}).items()) or "none"
        meta.add_row("native stderr", f"{ns.get('lines', 0)} line(s); known: {escape(known)}; other: {ns.get('other', 0)}")
    meta.add_row("files", ", ".join(files))
    con.print(meta)


def print_runs(rows: list[dict], short=lambda p: p) -> None:
    t = Table(title="runs", title_justify="left", header_style="dim", box=None, pad_edge=False)
    for col, kw in (("started", {"style": "dim"}), ("", {}), ("checks", {"justify": "right"}), ("host", {"style": "dim"}),
                    ("name", {"style": "bold"}), ("run dir", {"style": "dim"})):
        t.add_column(col, **kw)
    for r in rows:
        ok = r["passed"]
        t.add_row(r["started"], Text("PASS" if ok else "FAIL", style="green" if ok else "bold red"), r["checks"],
                  r.get("host", "?"), r["name"], escape(short(r["run_dir"])) if r.get("run_dir") else escape(r.get("error") or ""))
    out_console().print(t)


def print_doctor(checks: list) -> None:
    style = {"ok": ("ok", "green"), "warn": ("WARN", "yellow"), "fail": ("FAIL", "bold red"), "skip": ("skip", "dim")}
    t = Table(title="doctor", title_justify="left", header_style="dim", box=None, pad_edge=False)
    t.add_column("")
    t.add_column("check", style="bold")
    t.add_column("detail", overflow="fold")
    t.add_column("time", justify="right", style="dim")
    for c in checks:
        label, st = style[c.status]
        t.add_row(Text(label, style=st), c.name, escape(c.detail), _ms(c.ms))
    counts = {s: sum(c.status == s for c in checks) for s in style}
    out_console().print(t)
    out_console().print(Text(f"{counts['ok']} ok · {counts['warn']} warn · {counts['fail']} fail · {counts['skip']} skip",
                             style="bold red" if counts["fail"] else "green"))


def print_lifecycle(reports: list[dict], short=lambda p: p) -> None:
    con = out_console()
    for r in reports:
        t = Table(box=None, show_header=False, pad_edge=False)
        t.add_column("")
        t.add_column("", justify="right", style="dim")
        t.add_column("step", style="bold")
        t.add_column("detail", overflow="fold")
        t.add_column("", justify="right", style="dim")
        for st in r["steps"]:
            s = st["status"]
            t.add_row(Text(s.upper(), style={"pass": "green", "fail": "bold red", "skip": "dim"}[s]), f"{st['index']}.",
                      escape(st["title"]), escape(st["detail"]), f"{st['ms'] / 1e3:.1f}s")
        ok = r["passed"]
        title = Text.assemble(("PASS " if ok else "FAIL ", "bold green" if ok else "bold red"), (r["scenario"], "bold"),
                              (" (dry run)" if r["dry_run"] else "", "dim"))
        con.print(Panel(t, title=title, subtitle=Text(short(r["out"]) + "/report.json", style="dim"),
                        title_align="left", subtitle_align="right", border_style="green" if ok else "red"))
