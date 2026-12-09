"""Observability: one logging setup for the API, demos and e2e runner.

Console:  12:01:02.345 INFO  backline   decode round trip measured        p50_ns=850 rounds=100000

Debug for chosen components only:  PP_DEBUG=decoders,placement  (or PP_DEBUG=all, or --debug on the CLI)
JSONL:    {"ts": ..., "level": "INFO", "component": "backline", "msg": ..., "run_id": ..., "p50_ns": 850}

    from app.obs import setup, get, span
    setup(level="INFO", json_path="results/e2e/log.jsonl")
    log = get("compile")
    log.info("lowering to native code", backend="lightning.qubit")
    with span(log, "compile", program="corrected") as s:
        ...
        s["ir_lines"] = 1234          # fields added inside are logged on completion
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
import uuid
from contextlib import contextmanager
from typing import Any

RUN_ID = os.environ.get("PP_RUN_ID") or uuid.uuid4().hex[:8]
_CONSOLE = None  # duplicated stderr stream used by the console handler (see setup)

_COLORS = {"DEBUG": "\033[2m", "INFO": "\033[36m", "WARNING": "\033[33m", "ERROR": "\033[31m"}
_RESET = "\033[0m"


def _fmt_val(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:.0f}" if abs(v) >= 100 else f"{v:.3g}"
    s = str(v)
    return f'"{s}"' if " " in s else s


class _Console(logging.Formatter):
    def __init__(self, color: bool):
        super().__init__()
        self.color = color

    def format(self, r: logging.LogRecord) -> str:
        ts = time.strftime("%H:%M:%S", time.localtime(r.created)) + f".{int(r.msecs):03d}"
        lvl = r.levelname
        if self.color:
            lvl = f"{_COLORS.get(lvl, '')}{lvl:<5}{_RESET}"
        else:
            lvl = f"{lvl:<5}"
        kv = getattr(r, "kv", {}) or {}
        tail = "  " + " ".join(f"{k}={_fmt_val(v)}" for k, v in kv.items()) if kv else ""
        line = f"{ts} {lvl} {r.name.removeprefix('pp.'):<10} {r.getMessage():<44}{tail}"
        if r.exc_info:
            line += "\n" + self.formatException(r.exc_info)
        return line


class _Json(logging.Formatter):
    def format(self, r: logging.LogRecord) -> str:
        rec = {"ts": round(r.created, 6), "level": r.levelname, "component": r.name.removeprefix("pp."),
               "msg": r.getMessage(), "run_id": RUN_ID}
        rec.update(getattr(r, "kv", {}) or {})
        if r.exc_info:
            rec["exc"] = self.formatException(r.exc_info)
        return json.dumps(rec, default=str)


class _Adapter(logging.LoggerAdapter):
    """log.info("msg", key=value, ...) -> key/values become structured fields."""

    def _log_kv(self, level, msg, args, kw):
        exc_info = kw.pop("exc_info", None)
        self.logger.log(level, msg, *args, extra={"kv": kw}, exc_info=exc_info, stacklevel=3)

    def debug(self, msg, *a, **kw): self._log_kv(logging.DEBUG, msg, a, kw)
    def info(self, msg, *a, **kw): self._log_kv(logging.INFO, msg, a, kw)
    def warning(self, msg, *a, **kw): self._log_kv(logging.WARNING, msg, a, kw)
    def error(self, msg, *a, **kw): self._log_kv(logging.ERROR, msg, a, kw)


COMPONENTS = {
    "cli": "command line parsing and dispatch",
    "jobs": "circuit/input files -> run directories",
    "programs": "compile cache and runs for the HTTP API",
    "decoders": "which decoder library, which symbol, does it load",
    "placement": "controller / coprocessor / transport construction",
    "circuit": "program construction and Catalyst compile options",
    "doctor": "component health checks (no compile)",
    "lifecycle": "end-to-end scenario steps",
    "runtime": "Catalyst process middleware: isolation, timeouts, parallelism, native stderr",
    "limits": "classical-resource guard: memory/time limits, QUANTUM-REQUIRED report",
    "monitor": "live hardware telemetry: cores, memory, bandwidth, per-call progress",
    "findmax": "automatic climb to the most spins within a performance threshold",
    "api": "HTTP requests",
}


def setup(level: str | None = None, json_path: str | None = None, debug: str | None = None) -> None:
    """Configure logging once per process.

    level   overall level (env PP_LOG_LEVEL, default INFO)
    debug   comma-separated components to log at DEBUG while the rest stay at `level`,
            or "all" (env PP_DEBUG). Components: see COMPONENTS.
    """
    root = logging.getLogger("pp")
    root.handlers.clear()
    root.setLevel((level or (os.environ.get("PP_LOG_LEVEL") or "INFO")).upper())
    debug = debug if debug is not None else os.environ.get("PP_DEBUG", "")
    names = list(COMPONENTS) if debug.strip() == "all" else [d.strip() for d in debug.split(",") if d.strip()]
    for name in COMPONENTS:  # reset, then enable the chosen ones
        logging.getLogger(f"pp.{name}").setLevel(logging.NOTSET)
    for name in names:
        logging.getLogger(f"pp.{name}").setLevel(logging.DEBUG)
    if names:
        root.setLevel(min(root.level, logging.DEBUG))
        for name in set(COMPONENTS) - set(names):
            logging.getLogger(f"pp.{name}").setLevel((level or (os.environ.get("PP_LOG_LEVEL") or "INFO")).upper())
    root.propagate = False
    # Log to a duplicate of stderr, so the runtime middleware can redirect native stderr (fd 2: Catalyst,
    # the linker, C libraries) into a file without swallowing our own console output.
    global _CONSOLE
    if _CONSOLE is None:
        try:
            _CONSOLE = os.fdopen(os.dup(sys.stderr.fileno()), "w", buffering=1)
        except (OSError, ValueError, AttributeError):  # no real fd (e.g. some test runners)
            _CONSOLE = sys.stderr
    con = None
    try:  # rich rendering when available and on a terminal (app/ui.py); plain text otherwise
        from .ui import log_handler

        con = log_handler(_CONSOLE)
    except Exception:  # noqa: BLE001 - logging setup must never fail
        con = None
    if con is None:
        con = logging.StreamHandler(_CONSOLE)
        con.setFormatter(_Console(color=_CONSOLE.isatty() and not os.environ.get("NO_COLOR")))
    root.addHandler(con)
    json_path = json_path or os.environ.get("PP_LOG_JSON")
    if json_path:
        os.makedirs(os.path.dirname(os.path.abspath(json_path)), exist_ok=True)
        fh = logging.FileHandler(json_path)
        fh.setFormatter(_Json())
        root.addHandler(fh)


@contextmanager
def json_sink(path: str):
    """Also write every log record to `path` (JSONL) while the block runs; used for one log file per run."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    fh = logging.FileHandler(path)
    fh.setFormatter(_Json())
    root = logging.getLogger("pp")
    root.addHandler(fh)
    try:
        yield
    finally:
        root.removeHandler(fh)
        fh.close()


def get(component: str) -> _Adapter:
    return _Adapter(logging.getLogger(f"pp.{component}"), {})


@contextmanager
def span(log: _Adapter, name: str, level: str = "INFO", **fields):
    """Time a block. Logs 'start' at DEBUG, then 'done' (with duration + added fields) or 'failed'."""
    log.debug(f"{name}: start", **fields)
    extra: dict[str, Any] = {}
    t = time.perf_counter()
    try:
        yield extra
    except Exception:
        log.error(f"{name}: failed", ms=(time.perf_counter() - t) * 1e3, **fields, **extra, exc_info=True)
        raise
    ms = (time.perf_counter() - t) * 1e3
    extra["ms"] = ms
    getattr(log, level.lower())(f"{name}: done", **fields, **extra)
