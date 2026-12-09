"""`pennypound tui`: pick a circuit, set its arguments and device, run it, watch the logs, browse past runs.

    ┌ pennypound ── F1 run · F2 runs · F3 doctor · F4 machine ─────────────────── F10 quit ┐
    │ files                    │ details: docstring, placement, program(...) signature      │
    │  circuits/qec13.py       │ args     [0.7            ]   expect [0.0      ]            │
    │  circuits/quickstart/... │ options  [k=v k=v        ]   timeout [        ] s          │
    │  inputs/...              │ device   (•) auto ( ) lightning.qubit ( ) kokkos ...      │
    │                          │ [ ] backline  [ ] isolate  [ ] verbose                     │
    │                          │ < Run ^R >  < Dry run ^D >  < Stop ^K >                    │
    │                          │ $ pennypound circuits/... 0.7 --expect 0.0 -d auto         │
    ├──────────────────────────┴────────────────────────────────────────────────────────────┤
    │ live log of the run (the same lines the CLI prints)                                   │
    └ status ───────────────────────────────────────────────────────────────────────────────┘

Every run is the CLI in a child process (`python -m app run ... --plain --json`), streamed into the
log pane: a native crash or hang can't freeze the TUI, and the command shown is exactly what ran.
Circuit files are read with `ast` (never imported) so browsing can't execute them.
"""
from __future__ import annotations

import ast
import json
import os
import shlex
import signal
import subprocess
import sys
import time
import tomllib
from importlib.metadata import entry_points
from pathlib import Path

import urwid

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "results" / "runs"

PALETTE = [
    ("header", "black", "dark cyan"),
    ("footer", "white", "dark gray"),
    ("tab", "light gray", "dark gray"),
    ("tab_on", "black", "light cyan"),
    ("title", "light cyan,bold", ""),
    ("dim", "dark gray", ""),
    ("key", "light cyan", ""),
    ("file", "", ""),
    ("file_focus", "black", "light gray"),
    ("group", "yellow,bold", ""),
    ("debug", "dark gray", ""),
    ("info", "", ""),
    ("warn", "yellow", ""),
    ("error", "light red", ""),
    ("pass", "light green,bold", ""),
    ("fail", "light red,bold", ""),
    ("cmd", "light green", ""),
    ("edit", "white", "dark blue"),
    ("edit_focus", "black", "light cyan"),
    ("button", "", ""),
    ("button_focus", "black", "light cyan"),
    ("quantum", "black", "yellow"),
    ("meter_ok", "light green", ""),
    ("meter_warn", "yellow", ""),
    ("meter_bad", "light red", ""),
    ("meter_bg", "dark gray", ""),
    ("section", "light cyan,bold", ""),
    ("quantum_text", "yellow", ""),
]


# --- reading files without importing them ---------------------------------------------------------

def circuit_info(path: Path) -> dict:
    """Docstring, NAME, PLACEMENT and program() parameters, via ast."""
    info = {"path": path, "kind": "circuit", "doc": "", "name": path.stem, "placement": {}, "params": [], "error": None}
    try:
        tree = ast.parse(path.read_text())
    except (OSError, SyntaxError) as e:
        info["error"] = str(e)
        return info
    info["doc"] = ast.get_docstring(tree) or ""
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            key = node.targets[0].id
            if key in ("NAME", "PLACEMENT", "COMPILES_ON_BUILD"):
                try:
                    info[key.lower()] = ast.literal_eval(node.value)
                except ValueError:
                    pass
        if isinstance(node, ast.FunctionDef) and node.name == "program":
            args = node.args.args[1:]  # skip dev
            defaults = [None] * (len(args) - len(node.args.defaults)) + list(node.args.defaults)
            info["params"] = [f"{a.arg}={ast.unparse(d)}" if d is not None else a.arg for a, d in zip(args, defaults)]
    return info


def input_info(path: Path) -> dict:
    info = {"path": path, "kind": "input", "doc": "", "name": path.stem, "calls": [], "error": None, "raw": {}}
    try:
        raw = tomllib.loads(path.read_text()) if path.suffix == ".toml" else json.loads(path.read_text())
    except (OSError, ValueError) as e:
        info["error"] = str(e)
        return info
    info["raw"] = raw
    info["name"] = raw.get("name", path.stem)
    info["calls"] = raw.get("calls", [])
    comments = [ln[1:].strip() for ln in path.read_text().splitlines() if ln.startswith("#")]
    info["doc"] = " ".join(comments)
    info["circuit"] = (path.parent / raw.get("circuit", "")).resolve()
    return info


def discover() -> tuple[list[dict], list[dict]]:
    circuits = [circuit_info(p) for p in sorted((ROOT / "circuits").rglob("*.py")) if "__pycache__" not in p.parts]
    inputs = [input_info(p) for p in sorted([*(ROOT / "inputs").rglob("*.toml"), *(ROOT / "inputs").rglob("*.json")])]
    # Prefill a circuit's arguments from the first input file that calls it.
    for c in circuits:
        for i in inputs:
            if i.get("circuit") == c["path"].resolve() and i["calls"]:
                call = i["calls"][0]
                c["example_args"] = " ".join(json.dumps(a) for a in call.get("args", []))
                if "expect" in call:
                    c["example_expect"] = json.dumps(call["expect"])
                c["example_options"] = " ".join(f"{k}={json.dumps(v)}" for k, v in i["raw"].get("options", {}).items())
                break
    return circuits, inputs


def reflow(doc: str) -> str:
    """Join hard-wrapped docstring lines into paragraphs; keep indented blocks as they are."""
    out, para = [], []
    for ln in doc.strip().splitlines():
        if not ln.strip() or ln.startswith("    "):
            if para:
                out.append(" ".join(para))
                para = []
            out.append(ln)
        else:
            para.append(ln.strip())
    if para:
        out.append(" ".join(para))
    return "\n".join(out)


def installed_devices() -> list[str]:
    """Catalyst-capable devices without importing PennyLane (entry points only)."""
    names = {ep.name for ep in entry_points(group="pennylane.plugins")}
    order = ["lightning.qubit", "lightning.kokkos", "null.qubit"]
    return ["auto"] + [d for d in order if d in names]


def rel(p: Path | str) -> str:
    try:
        return str(Path(p).resolve().relative_to(ROOT))
    except ValueError:
        return str(p)


def line_attr(line: str) -> str:
    parts = line.split(None, 2)
    level = parts[1] if len(parts) > 1 else ""
    if line.startswith("{"):
        return "cmd"
    return {"DEBUG": "debug", "INFO": "info", "WARNING": "warn", "ERROR": "error"}.get(level, "info")


# --- widgets -------------------------------------------------------------------------------------

class FileItem(urwid.WidgetWrap):
    def __init__(self, info: dict, on_select):
        self.info = info
        base = ROOT / ("circuits" if info["kind"] == "circuit" else "inputs")
        try:
            label = str(info["path"].relative_to(base))
        except ValueError:
            label = rel(info["path"])
        if info.get("error"):
            label += "  (unreadable)"
        self._text = urwid.SelectableIcon(label, 0)
        super().__init__(urwid.AttrMap(self._text, "file", "file_focus"))
        self._on_select = on_select

    def keypress(self, size, key):
        if key == "enter":
            self._on_select(self.info, move=True)
            return None
        return key


def labeled_edit(caption: str, text: str = "", width: int = 9):
    e = urwid.Edit(edit_text=text)
    w = urwid.Columns([(width, urwid.Text(("dim", caption))), urwid.AttrMap(e, "edit", "edit_focus")], dividechars=1)
    return e, w


def button(label: str, cb):
    b = urwid.Button(label)
    urwid.connect_signal(b, "click", lambda _b: cb())
    return urwid.AttrMap(b, "button", "button_focus")


class App:
    def __init__(self, start: str | None = None):
        self.circuits, self.inputs = discover()
        self.devices = installed_devices()
        self.selected: dict | None = None
        self.proc: subprocess.Popen | None = None
        self.started = 0.0
        self.buf = b""
        self.last_result: dict | None = None
        self.loop: urwid.MainLoop | None = None

        # files
        items: list[urwid.Widget] = [urwid.Text(("group", "circuits"))]
        items += [FileItem(c, self.select) for c in self.circuits]
        items += [urwid.Divider(), urwid.Text(("group", "inputs"))]
        items += [FileItem(i, self.select) for i in self.inputs]
        self.files_walker = urwid.SimpleFocusListWalker(items)
        urwid.connect_signal(self.files_walker, "modified", self._file_focus_changed)
        files = urwid.LineBox(urwid.ListBox(self.files_walker), title="files", title_align="left")

        # form
        self.details = urwid.Text("")
        self.args, args_w = labeled_edit("args")
        self.expect, expect_w = labeled_edit("expect", width=7)
        self.options, options_w = labeled_edit("options")
        self.timeout, timeout_w = labeled_edit("timeout s", width=10)
        self.limit, limit_w = labeled_edit("limit s", width=8)
        self.device_group: list[urwid.RadioButton] = []
        radios = [urwid.RadioButton(self.device_group, d, state=(d == "auto"), on_state_change=self._refresh_cmd) for d in self.devices]
        self.backline = urwid.CheckBox("backline", on_state_change=self._refresh_cmd)
        self.isolate = urwid.CheckBox("isolate", on_state_change=self._refresh_cmd)
        self.verbose = urwid.CheckBox("verbose", on_state_change=self._refresh_cmd)
        for e in (self.args, self.expect, self.options, self.timeout, self.limit):
            urwid.connect_signal(e, "postchange", lambda *_: self._refresh_cmd())
        self.cmd_text = urwid.Text("")
        self.capacity_text = urwid.Text(("dim", "select a circuit to see whether it fits on this computer"))
        self.capacity_proc: subprocess.Popen | None = None
        self.capacity_due = 0.0
        self.capacity_key = None
        form = urwid.Pile([
            self.details,
            urwid.Divider("─"),
            urwid.Columns([(urwid.WEIGHT, 3, args_w), (urwid.WEIGHT, 2, expect_w)], dividechars=2),
            urwid.Columns([(urwid.WEIGHT, 3, options_w), (urwid.WEIGHT, 1, timeout_w), (urwid.WEIGHT, 1, limit_w)], dividechars=2),
            urwid.Columns([(8, urwid.Text(("dim", "device"))), urwid.GridFlow(radios, 20, 1, 0, "left")], dividechars=1),
            urwid.GridFlow([self.backline, self.isolate, self.verbose], 14, 1, 0, "left"),
            urwid.Divider(),
            urwid.GridFlow([button("Run  ^R", self.run), button("Dry run  ^D", lambda: self.run(dry=True)),
                            button("Stop  ^K", self.stop), button("Show last run", self.show_last)], 18, 2, 0, "left"),
            urwid.Divider(),
            self.cmd_text,
        ])
        right = urwid.Pile([
            (urwid.WEIGHT, 1, urwid.LineBox(urwid.ListBox(urwid.SimpleFocusListWalker([form])), title="run", title_align="left")),
            (urwid.PACK, urwid.LineBox(self.capacity_text, title="will it fit on this computer? (updates as you type)",
                                       title_align="left")),
        ])
        top = urwid.Columns([(urwid.WEIGHT, 2, files), (urwid.WEIGHT, 5, right)])

        # log
        self.log_walker = urwid.SimpleFocusListWalker([urwid.Text(("dim", "logs of the current run appear here"))])
        self.log_box = urwid.ListBox(self.log_walker)
        log = urwid.LineBox(self.log_box, title="log", title_align="left")
        self.run_view = urwid.Pile([(urwid.WEIGHT, 3, top), (urwid.WEIGHT, 2, log)])

        # runs view
        self.runs_walker = urwid.SimpleFocusListWalker([])
        urwid.connect_signal(self.runs_walker, "modified", self._run_focus_changed)
        self.run_detail_walker = urwid.SimpleFocusListWalker([])
        self.runs_view = urwid.Columns([
            (urwid.WEIGHT, 2, urwid.LineBox(urwid.ListBox(self.runs_walker), title="runs (newest first)", title_align="left")),
            (urwid.WEIGHT, 5, urwid.LineBox(urwid.ListBox(self.run_detail_walker), title="result + log", title_align="left")),
        ])

        # doctor view
        self.doctor_walker = urwid.SimpleFocusListWalker([urwid.Text(("dim", "F3 again or Enter: run the component checks (no compile, ~1 s)"))])
        self.doctor_view = urwid.LineBox(urwid.ListBox(self.doctor_walker), title="doctor", title_align="left")

        # machine view: what this computer is, what it can do, what it's doing now
        self.machine_walker = urwid.SimpleFocusListWalker([urwid.Text(("dim", "measuring this computer …"))])
        self.machine_view = urwid.LineBox(urwid.ListBox(self.machine_walker), title="this computer", title_align="left")
        self.profile = None
        self.machine_lines: list = []

        self.tabs = urwid.Text("")
        self.status = urwid.Text("")
        self.frame = urwid.Frame(self.run_view, header=urwid.AttrMap(self.tabs, "header"),
                                 footer=urwid.AttrMap(self.status, "footer"))
        self.view = "run"
        self._set_tabs()
        self.set_status("select a file (↑↓, Enter) · fill args · ^R run · ^D dry run · F2 past runs · F10 quit")

        if start:
            target = Path(start).resolve()
            for i, w in enumerate(self.files_walker):
                if isinstance(w, FileItem) and w.info["path"].resolve() == target:
                    self.files_walker.set_focus(i)
                    break
        first = next((w for w in self.files_walker if isinstance(w, FileItem)), None)
        focused = self.files_walker.get_focus()[0]
        self.select((focused if isinstance(focused, FileItem) else first).info)

    # --- selection / command ---
    def _file_focus_changed(self):
        w, _ = self.files_walker.get_focus()
        if isinstance(w, FileItem) and w.info is not self.selected:
            self.select(w.info)

    def select(self, info: dict, move: bool = False):
        self.selected = info
        lines: list = []
        if info["kind"] == "circuit":
            pl = info.get("placement") or {}
            lines += [("title", f"{info.get('name')}  "), ("dim", rel(info["path"])), "\n"]
            lines += [reflow(info["doc"]) or "(no docstring)", "\n\n"]
            lines += [("dim", "program(dev"), ("dim", "".join(f", {p}" for p in info["params"])), ("dim", ")   placement "),
                      json.dumps(pl)]
            if info.get("compiles_on_build"):
                lines += ["\n", ("warn", "compiles when built (AOT): dry run stops before building")]
            self.args.set_edit_text(info.get("example_args", ""))
            self.expect.set_edit_text(info.get("example_expect", ""))
            self.options.set_edit_text(info.get("example_options", ""))
            self.backline.set_state(bool(pl.get("backline")), do_callback=False)
        else:
            lines += [("title", f"{info.get('name')}  "), ("dim", rel(info["path"])), "\n"]
            lines += [info["doc"] or "", "\n\n", ("dim", f"circuit {rel(info.get('circuit', ''))}\n")]
            for c in info["calls"][:8]:
                lines += [("key", f"  {c.get('label', '?')}: "), f"args {json.dumps(c.get('args', []))}",
                          ("dim", f"  expect {json.dumps(c['expect'])}" if "expect" in c else ""), "\n"]
            lines += [("dim", "args/expect come from the file's [[calls]]")]
            for e in (self.args, self.expect):
                e.set_edit_text("")
            self.options.set_edit_text(" ".join(f"{k}={json.dumps(v)}" for k, v in info["raw"].get("options", {}).items()))
            self.backline.set_state(bool(info["raw"].get("placement", {}).get("backline")), do_callback=False)
        if info.get("error"):
            lines += ["\n", ("error", f"can't read: {info['error']}")]
        self.details.set_text(lines)
        self._refresh_cmd()
        if move:
            self.frame.focus_position = "body"
            self.run_view.focus_position = 0
            self.run_view.contents[0][0].focus_position = 1

    def device(self) -> str:
        return next((r.label for r in self.device_group if r.state), "auto")

    def command(self, dry: bool = False) -> list[str]:
        info = self.selected
        cmd = ["run", rel(info["path"])]
        if info["kind"] == "circuit":
            cmd += shlex.split(self.args.edit_text)
            if self.expect.edit_text.strip():
                cmd += ["--expect", self.expect.edit_text.strip()]
        for kv in shlex.split(self.options.edit_text):
            cmd += ["-o", kv]
        cmd += ["-d", self.device()]
        pl_backline = bool((info.get("placement") or info.get("raw", {}).get("placement") or {}).get("backline"))
        if self.backline.get_state() != pl_backline:
            cmd += ["--backline" if self.backline.get_state() else "--no-backline"]
        if self.isolate.get_state():
            cmd += ["--isolate"]
        if self.timeout.edit_text.strip():
            cmd += ["--timeout", self.timeout.edit_text.strip()]
        if self.limit.edit_text.strip():  # classical limit: past it, QUANTUM-REQUIRED.txt instead of a run
            cmd += ["--max-call-s", self.limit.edit_text.strip()]
        if self.verbose.get_state():
            cmd += ["-v"]
        if dry:
            cmd += ["--dry-run"]
        return cmd

    def _refresh_cmd(self, *_):
        if not self.selected:
            return
        self.capacity_due = time.time() + 0.8  # debounce: estimate once typing pauses
        try:
            shown = "pennypound " + shlex.join(self.command()[1:])
        except ValueError as e:  # unbalanced quotes while typing
            shown = f"(args: {e})"
        self.cmd_text.set_text([("dim", "$ "), ("cmd", shown)])

    # --- running ---
    def run(self, dry: bool = False):
        if self.proc and self.proc.poll() is None:
            self.set_status("a run is already in progress (^K to stop it)", "warn")
            return
        try:
            argv = self.command(dry)
        except ValueError as e:
            self.set_status(f"can't parse args: {e}", "error")
            return
        self.log_walker[:] = [urwid.Text([("dim", "$ "), ("cmd", "pennypound " + shlex.join(argv[1:]))])]
        env = {**os.environ, "PP_PLAIN": "1", "NO_COLOR": "1", "PYTHONUNBUFFERED": "1"}
        fd = self.loop.watch_pipe(self._on_output)
        self.buf = b""
        self.last_result = None
        self.proc = subprocess.Popen([sys.executable, "-m", "app", *argv, "--plain", *([] if dry else ["--json"])],
                                     stdout=fd, stderr=subprocess.STDOUT, cwd=ROOT, env=env, start_new_session=True)
        os.close(fd)
        self.started = time.time()
        self.set_status(f"{'validating' if dry else 'running'} {self.selected['name']} (pid {self.proc.pid}) … "
                        "Catalyst compiles on the first call", "warn")
        self.loop.set_alarm_in(0.5, self._tick)

    def _on_output(self, data: bytes):
        self.buf += data
        *lines, self.buf = self.buf.split(b"\n")
        for raw in lines:
            line = raw.decode(errors="replace").rstrip()
            if not line or line.startswith("ld: warning"):
                continue
            if line.startswith('{"name"'):
                try:
                    self.last_result = json.loads(line)
                except json.JSONDecodeError:
                    pass
            self.log_walker.append(urwid.Text((line_attr(line), line)))
        if len(self.log_walker) > 1:
            self.log_walker.set_focus(len(self.log_walker) - 1)
        return bool(data)

    def _tick(self, *_):
        if not self.proc:
            return
        code = self.proc.poll()
        if code is None:
            from . import hardware
            from .limits import human_bytes

            st = hardware.proc(self.proc.pid)
            live = f"  ·  simulation using {human_bytes(st['rss_bytes'])} RAM, {st['cpu_percent']:.0f}% CPU" if st else ""
            self.run_stats = st
            self.set_status(f"running {self.selected['name']} … {time.time() - self.started:.0f} s{live}  (^K stop)", "warn")
            self.loop.set_alarm_in(0.5, self._tick)
            return
        took = time.time() - self.started
        r = self.last_result
        if r is not None and r.get("status") == "quantum-required":
            self.set_status(f"QUANTUM REQUIRED  {r.get('name')}: {r.get('error', '')[:90]}   (report open; Esc closes)", "quantum")
            self.show_quantum(Path(r["quantum_required"]))
        elif r is not None:
            ok = r.get("passed")
            self.set_status(f"{'PASS' if ok else 'FAIL'}  {r.get('name')}  in {took:.1f} s   "
                            f"results: {json.dumps(r.get('results'))[:80]}   (F2: run details)", "pass" if ok else "fail")
        else:
            self.set_status(f"{'done' if code == 0 else 'failed'} (exit {code}) in {took:.1f} s", "pass" if code == 0 else "fail")
        self.proc = None
        self.refresh_runs()

    def show_quantum(self, path: Path):
        """Pop the QUANTUM-REQUIRED report over the screen."""
        text = path.read_text() if path.is_file() else f"report not found: {path}"
        lines = []
        for ln in text.splitlines():
            attr = ("quantum" if ln.startswith("QUANTUM REQUIRED") else "section" if (ln[:2].rstrip(".").isdigit() and ln[1:3] == ". ")
                    or ln.startswith(("IN ONE MINUTE", "GLOSSARY")) else "fail" if ln.lstrip().startswith(("Couldn't do", "reason"))
                    else "pass" if ln.lstrip().startswith(("Completed", "→")) else "dim" if ln.startswith(("─", "═")) else "info")
            lines.append(urwid.Text((attr, ln)))
        ok = urwid.Button("OK  (Enter / Esc)")
        urwid.connect_signal(ok, "click", lambda _b: self.close_dialog())
        lines += [urwid.Divider(), urwid.Text(("dim", f"saved: {rel(path)}  and results/QUANTUM-REQUIRED.txt")),
                  urwid.AttrMap(ok, "button", "button_focus")]
        walker = urwid.SimpleFocusListWalker(lines)
        walker.set_focus(len(lines) - 1)
        box = urwid.LineBox(urwid.ListBox(walker), title=" classical limit reached: quantum hardware required ",
                            title_align="left")
        self.loop.widget = urwid.Overlay(urwid.AttrMap(box, "quantum_text"), self.frame, "center", ("relative", 90),
                                         "middle", ("relative", 85))
        self.dialog_open = True

    def close_dialog(self):
        self.loop.widget = self.frame
        self.dialog_open = False

    def stop(self):
        if self.proc and self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGTERM)
            self.log_walker.append(urwid.Text(("warn", "stopped by user (SIGTERM to the run's process group)")))
            self.set_status("stopping …", "warn")
        else:
            self.set_status("nothing is running")

    def show_last(self):
        self.switch("runs")

    # --- runs view ---
    def refresh_runs(self):
        index = RUNS / "index.jsonl"
        rows = [json.loads(ln) for ln in index.read_text().splitlines() if ln.strip()] if index.is_file() else []
        rows = [r for r in rows if r.get("run_dir")][::-1][:200]
        items = []
        for r in rows:
            mark = (("quantum", "QREQ") if r.get("status") == "quantum-required"
                    else ("pass", "PASS") if r["passed"] else ("fail", "FAIL"))
            icon = urwid.SelectableIcon([mark, f" {r['started'][9:]}  {r['name']}"], 0)
            w = urwid.AttrMap(icon, "file", "file_focus")
            w.row = r
            items.append(w)
        self.runs_walker[:] = items or [urwid.Text(("dim", "no runs yet"))]
        if items:
            self.runs_walker.set_focus(0)
            self._run_focus_changed()

    def _run_focus_changed(self):
        w, _ = self.runs_walker.get_focus()
        row = getattr(w, "row", None)
        if not row:
            return
        d = Path(row["run_dir"])
        d = d if d.is_absolute() else ROOT / d
        out: list[urwid.Widget] = []
        try:
            r = json.loads((d / "result.json").read_text())
        except (OSError, ValueError) as e:
            self.run_detail_walker[:] = [urwid.Text(("error", str(e)))]
            return
        ok = r.get("passed")
        pl = r.get("placement") or {}
        out.append(urwid.Text([("pass" if ok else "fail", "PASS " if ok else "FAIL "), ("title", r.get("name", "")),
                               ("dim", f"   device={pl.get('device')}" + (f" backline decoder={pl.get('decoder')}" if pl.get("backline") else ""))]))
        if r.get("error"):
            out.append(urwid.Text(("error", r["error"])))
        report = d / "QUANTUM-REQUIRED.txt"
        if report.is_file():
            out.append(urwid.Text(("quantum", " QUANTUM REQUIRED report ")))
            out += [urwid.Text(("quantum_text", ln)) for ln in report.read_text().splitlines()]
            out.append(urwid.Divider("─"))
        for c in r.get("calls", []):
            mark = {True: ("pass", "✓"), False: ("fail", "✗"), None: ("dim", "·")}[c.get("ok")]
            exp = f"   expected {json.dumps(c.get('expect'))[:40]}" if c.get("ok") is False else ""
            out.append(urwid.Text([mark, f" {c['label']}  → {json.dumps(c['result'])[:90]}", ("fail", exp)]))
        timing = f"build {r.get('build_ms') or 0:.0f} ms · first call {r.get('first_call_ms') or 0:.0f} ms (includes compile)"
        if r.get("steady_ms_p50") is not None:
            timing += f" · then {r['steady_ms_p50']:.2f} ms per call"
        out += [urwid.Text(("dim", timing)), urwid.Text(("dim", f"{rel(d)}   command: {r.get('command', '-')}")), urwid.Divider("─")]
        log = d / "log.jsonl"
        if log.is_file():
            for ln in log.read_text().splitlines():
                rec = json.loads(ln)
                ts = time.strftime("%H:%M:%S", time.localtime(rec["ts"]))
                extra = " ".join(f"{k}={v}" for k, v in rec.items() if k not in ("ts", "level", "component", "msg", "run_id", "exc"))
                text = f"{ts} {rec['level']:<5} {rec['component']:<10} {rec['msg']}  {extra}"
                out.append(urwid.Text((line_attr(f"x {rec['level']}"), text)))
        self.run_detail_walker[:] = out

    # --- doctor view ---
    def run_doctor(self):
        self.doctor_walker[:] = [urwid.Text(("warn", "running checks …"))]
        self.loop.draw_screen()
        p = subprocess.run([sys.executable, "-m", "app", "doctor", "--json", "--plain", "-q"], cwd=ROOT,
                           capture_output=True, text=True, env={**os.environ, "PP_PLAIN": "1"})
        try:
            checks = json.loads(p.stdout)
        except json.JSONDecodeError:
            self.doctor_walker[:] = [urwid.Text(("error", p.stdout + p.stderr))]
            return
        style = {"ok": "pass", "warn": "warn", "fail": "fail", "skip": "dim"}
        self.doctor_walker[:] = [urwid.Text([(style[c["status"]], f"{c['status']:<5}"), ("title", f"{c['name']:<11}"), c["detail"]])
                                 for c in checks] + [urwid.Divider(), urwid.Text(("dim", "Enter or F3: run again"))]

    # --- frame ---
    def switch(self, view: str):
        self.view = view
        if view == "runs":
            self.refresh_runs()
        if view == "machine":
            self.refresh_machine(full=True)
        self.frame.body = {"run": self.run_view, "runs": self.runs_view, "doctor": self.doctor_view,
                           "machine": self.machine_view}[view]
        self._set_tabs()

    def _set_tabs(self):
        parts = [("header", " pennypound  ")]
        for key, name in (("F1", "run"), ("F2", "runs"), ("F3", "doctor"), ("F4", "machine")):
            parts.append(("tab_on" if self.view == name else "tab", f" {key} {name} "))
            parts.append(("header", " "))
        parts.append(("header", "   ^R run · ^D dry run · ^K stop · F10 quit"))
        if self.profile:
            parts.append(("header", f"   ·  {self.profile.get('chip')} · {self.profile.get('p_cores')}P+{self.profile.get('e_cores')}E"
                                    f" · {round((self.profile.get('memory_bytes') or 0) / 2**30)} GB "))
        self.tabs.set_text(parts)

    def set_status(self, text: str, attr: str = "footer"):
        self.status.set_text((attr if attr != "footer" else "footer", f" {text}"))

    def unhandled(self, key):
        if getattr(self, "dialog_open", False) and key in ("esc", "enter", "q"):
            self.close_dialog()
            return
        if key in ("f10", "ctrl q") or (key == "q" and self.view != "run"):
            if self.proc and self.proc.poll() is None:
                os.killpg(self.proc.pid, signal.SIGTERM)
            raise urwid.ExitMainLoop()
        if key == "f1":
            self.switch("run")
        elif key == "f2":
            self.switch("runs")
        elif key == "f4":
            self.switch("machine")
        elif key == "f3":
            if self.view == "doctor":
                self.run_doctor()
            else:
                self.switch("doctor")
        elif key == "enter" and self.view == "doctor":
            self.run_doctor()
        elif key == "ctrl r":
            self.run()
        elif key == "ctrl d":
            self.run(dry=True)
        elif key == "ctrl k":
            self.stop()

    # --- capacity: would this run fit here? (pennypound capacity --json, in a child process) ---
    def _capacity_tick(self, *_):
        self.loop.set_alarm_in(0.4, self._capacity_tick)
        if self.capacity_proc is not None:
            if self.capacity_proc.poll() is None:
                return
            out = self.capacity_proc.stdout.read() if self.capacity_proc.stdout else ""
            self.capacity_proc = None
            line = next((ln for ln in out.splitlines() if ln.startswith("{")), None)
            try:
                self.show_capacity(json.loads(line)) if line else self.capacity_text.set_text(("dim", "no estimate for this selection"))
            except json.JSONDecodeError:
                self.capacity_text.set_text(("dim", "no estimate for this selection"))
            return
        if not self.selected or time.time() < self.capacity_due or self.selected.get("kind") != "circuit":
            if self.selected and self.selected.get("kind") != "circuit":
                self.capacity_text.set_text(("dim", "pick a circuit file (not an input file) to estimate its size"))
            return
        try:
            argv = self.command()
        except ValueError:
            return
        key = tuple(argv)
        if key == self.capacity_key:
            return
        self.capacity_key = key
        cap_args = ["capacity", argv[1], *[a for a in argv[2:] if a not in ("--expect", "-v", "--isolate", "--backline", "--no-backline")]]
        # keep only what capacity understands: positional args, -o, -d, --max-call-s
        cleaned, skip = [], False
        for i, a in enumerate(cap_args):
            if skip:
                skip = False
                continue
            if a in ("--timeout",) or (i > 0 and cap_args[i - 1] == "--expect"):
                skip = a == "--timeout"
                continue
            cleaned.append(a)
        if "--expect" in argv:  # drop the expect value too
            ev = argv[argv.index("--expect") + 1]
            cleaned = [a for a in cleaned if a != ev]
        self.capacity_text.set_text(("dim", "estimating …"))
        self.capacity_proc = subprocess.Popen([sys.executable, "-m", "app", *cleaned, "--json", "--plain", "-q"], cwd=ROOT,
                                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                              env={**os.environ, "PP_PLAIN": "1"})

    def show_capacity(self, e: dict):
        from .limits import human_bytes, human_time

        def meter(frac, width=26):
            frac = max(0.0, min(frac, 1.0))
            k = round(frac * width)
            attr = "meter_ok" if frac < 0.6 else "meter_warn" if frac < 1.0 else "meter_bad"
            return [(attr, "█" * k), ("meter_bg", "░" * (width - k))]

        mem_frac = e["memory_bytes"] / e["budget_bytes"] if e["budget_bytes"] else 0
        parts = [("dim", f"{e['qubits']} qubits on {e['device']}: 2^{e['qubits']} = {2 ** e['qubits']:,} numbers to keep\n"),
                 ("dim", "memory  "), *meter(mem_frac), f"  {human_bytes(e['memory_bytes'])} of {human_bytes(e['budget_bytes'])} budget\n"]
        t = e.get("time_per_call_s")
        if t is not None:
            parts += [("dim", "time    "), *meter(t / e["max_call_s"]),
                      f"  ~{human_time(t)} per call, limit {e['max_call_s']:g} s"
                      + (f" (best possible here: {human_time(e['best_possible_s'])})" if e.get("best_possible_s") else "") + "\n"]
        else:
            parts += [("dim", "time    no forecast yet (run smaller sizes of this circuit first)\n")]
        if e.get("largest_measured"):
            parts += [("dim", f"this computer has run this circuit up to {e['largest_measured']} qubits; each extra qubit ×{e['scaling']:.2f} time\n")]
        try:
            from .findmax import lookup

            found = lookup(Path(str(self.selected.get("path", ""))).name)
        except Exception:  # noqa: BLE001
            found = []
        if found:
            best = ", ".join(f"{f['max_spins']} spins within {f['threshold_s']:g} s" for f in found[:3])
            parts += [("pass", " measured max "), f"  {best}  (pennypound findmax)\n"]
        else:
            parts += [("dim", "measured max: not yet (pennypound findmax --threshold-s 30 climbs until this computer says stop)\n")]
        if e["quantum_required"]:
            q = e.get("quantum", {}).get("fault_tolerant")
            parts += [("quantum", " would stop: QUANTUM REQUIRED "), ("quantum_text", f"  {e['reasons'][0][:90]}")]
            if q:
                parts += [("quantum_text", f"\n  a quantum computer: {e['qubits']} logical qubits (~{q['physical_qubits']:,} physical with error correction)")]
        else:
            parts += [("pass", " runs here "), ("dim", "  within this computer's limits")]
        self.capacity_text.set_text(parts)

    # --- machine view ---
    def refresh_machine(self, full: bool = False):
        from . import hardware
        from .limits import Limits, human_bytes, human_time

        if self.profile is None or full and not self.machine_lines:
            self.profile = hardware.profile()
            self._set_tabs()
        prof = self.profile
        lim = Limits.from_env()
        live = hardware.live()

        def meter(frac, width=30):
            frac = max(0.0, min(frac, 1.0))
            k = round(frac * width)
            attr = "meter_ok" if frac < 0.6 else "meter_warn" if frac < 0.85 else "meter_bad"
            return [(attr, "█" * k), ("meter_bg", "░" * (width - k))]

        out: list = [urwid.Text(("section", "WHAT THIS COMPUTER IS"))]
        out += [urwid.Text(f"  {ln}") for ln in hardware.summary_lines(prof)]
        out += [urwid.Divider(), urwid.Text(("section", "WHAT IT'S DOING RIGHT NOW (refreshes every 2 s)"))]
        cpus = prof.get("logical_cpus") or 1
        load = live["load"][0]
        out.append(urwid.Text([("dim", "  CPU load  "), *meter(load / cpus), f"  {load:.1f} of {cpus} CPUs busy (1-min average)"]))
        ram = prof.get("memory_bytes") or 1
        used = live.get("memory_used_bytes") or 0
        out.append(urwid.Text([("dim", "  memory    "), *meter(used / ram), f"  {human_bytes(used)} of {human_bytes(ram)} in use"]))
        st = getattr(self, "run_stats", None) if self.proc and self.proc.poll() is None else None
        if st:
            out.append(urwid.Text([("dim", "  this run  "), *meter(st["rss_bytes"] / ram),
                                   f"  simulation: {human_bytes(st['rss_bytes'])} RAM, {st['cpu_percent']:.0f}% CPU"]))
        else:
            out.append(urwid.Text(("dim", "  this run  nothing running (start one with ^R on the run tab)")))
        out += [urwid.Divider(), urwid.Text(("section", "WHAT IT CAN SIMULATE (state vector: 16 bytes x 2^n, x2 workspace)"))]
        out.append(urwid.Text(("dim", f"  budget {human_bytes(lim.mem_budget_bytes)} (--mem-budget-gb) · time limit {lim.max_call_s:g} s per call"
                                      f" (--max-call-s) · qubit cap {lim.max_wires or 'none'} (--max-wires)")))
        out.append(urwid.Text(("dim", f"  {'qubits':>6}  {'memory':>9}  {'fastest gate':>12}  share of RAM")))
        for row in hardware.capacity(prof, lim.mem_budget_bytes, sizes=range(10, 35, 2)):
            ok = row["fits_budget"] and (lim.max_wires is None or row["qubits"] <= lim.max_wires)
            tag = ("pass", "fits") if ok else ("quantum", " beyond this computer ")
            out.append(urwid.Text([f"  {row['qubits']:>6}  {human_bytes(row['need_bytes']):>9}  {human_time(row['min_gate_s']):>12}  ",
                                   *meter(row["need_bytes"] / ram, 20), "  ", tag]))
        out += [urwid.Divider(), urwid.Text(("dim",
                "  Why: every qubit doubles the numbers a normal computer must store and move. Memory decides how many qubits fit;"
                " memory bandwidth decides how fast each gate runs. A quantum computer holds the state in its qubits instead."))]
        self.machine_lines = out
        self.machine_walker[:] = out

    def _machine_tick(self, *_):
        self.loop.set_alarm_in(2.0, self._machine_tick)
        if self.view == "machine":
            self.refresh_machine()

    def main(self) -> int:
        self.loop = urwid.MainLoop(self.frame, PALETTE, unhandled_input=self.unhandled, handle_mouse=False)
        self.loop.screen.set_terminal_properties(colors=256)
        self.loop.set_alarm_in(0.4, self._capacity_tick)
        self.loop.set_alarm_in(2.0, self._machine_tick)
        try:  # cached after the first time (results/hardware.json); measures ~0.4 s otherwise
            from . import hardware

            self.profile = hardware.profile()
            self._set_tabs()
        except Exception:  # noqa: BLE001 - the TUI works without it
            pass
        self.loop.run()
        return 0


def run_tui(start: str | None = None) -> int:
    return App(start).main()
