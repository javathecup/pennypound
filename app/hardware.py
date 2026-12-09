"""This computer, described and measured: what it is, what it can do, and what it's doing right now.

    profile()          static specs + a 1-2 s self-benchmark, cached in results/hardware.json for a day
                       chip, model, performance/efficiency cores, GPU cores + Metal, RAM, caches, OS,
                       measured memory bandwidth (GB/s) and compute (GFLOP/s, float64 matrix multiply)
    live()             load average and memory in use right now
    proc(pid)          resident memory and CPU% of one process (the running simulation)
    capacity(prof)     for each qubit count: state size, whether it fits, and the fastest a gate could
                       possibly be on this machine (a state-vector gate must stream the whole state
                       through memory: 2 x 16 B x 2^n / bandwidth)

macOS uses sysctl / system_profiler / vm_stat / ps; Linux uses /proc. Missing values become None.
"""
from __future__ import annotations

import json
import os
import platform
import subprocess
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "results" / "hardware.json"
CACHE_MAX_AGE_S = 24 * 3600


def _run(cmd: list[str], timeout: float = 5) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _sysctl(key: str) -> str:
    return _run(["sysctl", "-n", key], 2)


def _int(s: str) -> int | None:
    try:
        return int(s)
    except (TypeError, ValueError):
        return None


def _static() -> dict[str, Any]:
    d: dict[str, Any] = {"os": f"{platform.system()} {platform.release()}", "arch": platform.machine(),
                         "python": platform.python_version()}
    if platform.system() == "Darwin":
        d.update(chip=_sysctl("machdep.cpu.brand_string") or "Apple silicon", model=_sysctl("hw.model"),
                 macos=_run(["sw_vers", "-productVersion"], 2),
                 p_cores=_int(_sysctl("hw.perflevel0.physicalcpu")), e_cores=_int(_sysctl("hw.perflevel1.physicalcpu")),
                 logical_cpus=_int(_sysctl("hw.logicalcpu")), memory_bytes=_int(_sysctl("hw.memsize")),
                 l2_bytes=_int(_sysctl("hw.perflevel0.l2cachesize")), cacheline_bytes=_int(_sysctl("hw.cachelinesize")),
                 page_bytes=_int(_sysctl("hw.pagesize")))
        try:
            gpu = json.loads(_run(["system_profiler", "SPDisplaysDataType", "-json"], 8) or "{}").get("SPDisplaysDataType", [{}])[0]
            d.update(gpu=gpu.get("sppci_model"), gpu_cores=_int(gpu.get("sppci_cores")),
                     metal=(gpu.get("spdisplays_mtlgpufamilysupport") or "").replace("spdisplays_", "").replace("metal", "Metal "))
        except (ValueError, IndexError):
            pass
    else:
        cpuinfo = Path("/proc/cpuinfo").read_text() if Path("/proc/cpuinfo").exists() else ""
        model = next((ln.split(":", 1)[1].strip() for ln in cpuinfo.splitlines() if ln.lower().startswith(("model name", "cpu model"))), None)
        d.update(chip=model or platform.processor() or platform.machine(), logical_cpus=os.cpu_count(),
                 memory_bytes=os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"),
                 container=Path("/.dockerenv").exists())
    return d


def _bench() -> dict[str, Any]:
    """Two quick measurements of what this machine can sustain (best of several runs)."""
    import numpy as np

    out: dict[str, Any] = {}
    a = np.ones(2**24, dtype=np.complex128)  # 256 MiB: bigger than any cache
    b = np.empty_like(a)
    best = min(_timed(lambda: np.copyto(b, a)) for _ in range(5))
    out["memory_bandwidth_gbs"] = round(2 * a.nbytes / best / 1e9, 1)  # read + write, one core
    # all cores at once: one copy per CPU in parallel threads (numpy releases the GIL for big copies)
    import threading

    k = os.cpu_count() or 4
    srcs = [np.ones(2**22, dtype=np.complex128) for _ in range(k)]
    dsts = [np.empty_like(x) for x in srcs]

    def all_cores():
        ts = [threading.Thread(target=np.copyto, args=(d, s_)) for d, s_ in zip(dsts, srcs)]
        for t_ in ts:
            t_.start()
        for t_ in ts:
            t_.join()

    best_all = min(_timed(all_cores) for _ in range(5))
    out["memory_bandwidth_all_gbs"] = round(2 * sum(x.nbytes for x in srcs) / best_all / 1e9, 1)
    del srcs, dsts
    n = 1536
    x = np.random.default_rng(0).random((n, n))
    best = min(_timed(lambda: x @ x) for _ in range(3))
    out["compute_gflops"] = round(2 * n**3 / best / 1e9)
    out["measured_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    del a, b, x
    return out


def _timed(fn) -> float:
    t = time.perf_counter()
    fn()
    return time.perf_counter() - t


def profile(refresh: bool = False) -> dict[str, Any]:
    if not refresh and CACHE.is_file():
        try:
            cached = json.loads(CACHE.read_text())
            if time.time() - cached.get("_saved", 0) < CACHE_MAX_AGE_S and cached.get("arch") == platform.machine() \
                    and cached.get("os") == f"{platform.system()} {platform.release()}":
                return cached
        except (OSError, ValueError):
            pass
    prof = {**_static(), **_bench(), "_saved": time.time()}
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(prof, indent=2))
    except OSError:
        pass
    return prof


def live() -> dict[str, Any]:
    d: dict[str, Any] = {"load": os.getloadavg()}
    if platform.system() == "Darwin":
        vm = _run(["vm_stat"], 2)
        page = _int(_sysctl("hw.pagesize")) or 16384
        pages = {}
        for ln in vm.splitlines()[1:]:
            k, _, v = ln.partition(":")
            pages[k.strip()] = _int(v.strip().rstrip(".")) or 0
        used = (pages.get("Pages active", 0) + pages.get("Pages wired down", 0)
                + pages.get("Pages occupied by compressor", 0)) * page
        d["memory_used_bytes"] = used
    elif Path("/proc/meminfo").exists():
        info = {ln.split(":")[0]: int(ln.split()[1]) * 1024 for ln in Path("/proc/meminfo").read_text().splitlines() if ln.split()[1:2]}
        d["memory_used_bytes"] = info.get("MemTotal", 0) - info.get("MemAvailable", 0)
    return d


def proc(pid: int) -> dict[str, Any] | None:
    """Resident memory and CPU% of a process and its children (the simulation runs in a child)."""
    out = _run(["ps", "-o", "rss=,%cpu=", "-g", str(os.getpgid(pid))] if hasattr(os, "getpgid") else ["ps", "-o", "rss=,%cpu=", "-p", str(pid)], 2)
    rss = cpu = 0.0
    for ln in out.splitlines():
        parts = ln.split()
        if len(parts) == 2:
            rss += float(parts[0]) * 1024
            cpu += float(parts[1].replace(",", "."))
    return {"rss_bytes": rss, "cpu_percent": cpu} if out else None


def capacity(prof: dict[str, Any], budget_bytes: float, sizes=range(4, 41, 2)) -> list[dict[str, Any]]:
    from .limits import BYTES_PER_AMPLITUDE, WORKSPACE_OVERHEAD

    bw = (prof.get("memory_bandwidth_gbs") or 50) * 1e9
    rows = []
    for n in sizes:
        state = 2**n * BYTES_PER_AMPLITUDE
        need = state * WORKSPACE_OVERHEAD
        rows.append({"qubits": n, "state_bytes": state, "need_bytes": need,
                     "fits_budget": need <= budget_bytes, "fits_ram": need <= (prof.get("memory_bytes") or 0),
                     "min_gate_s": 2 * state / bw})
    return rows


def summary_lines(prof: dict[str, Any]) -> list[str]:
    """Human-readable description, shared by the report, the CLI and the TUI."""
    from .limits import human_bytes

    cores = (f"{prof.get('p_cores')} performance + {prof.get('e_cores')} efficiency cores"
             if prof.get("p_cores") else f"{prof.get('logical_cpus')} CPUs")
    lines = [f"{prof.get('chip')} ({prof.get('model') or prof.get('arch')}) · {cores}"]
    if prof.get("gpu"):
        lines.append(f"GPU: {prof.get('gpu')}, {prof.get('gpu_cores')} cores, {prof.get('metal') or ''}".rstrip(", "))
    lines.append(f"memory: {human_bytes(prof.get('memory_bytes') or 0)} "
                 + ("unified (CPU and GPU share it)" if prof.get("gpu") and "Apple" in str(prof.get("chip")) else ""))
    if prof.get("l2_bytes"):
        lines.append(f"caches: {human_bytes(prof['l2_bytes'])} L2 per performance cluster · {prof.get('cacheline_bytes')} B lines")
    lines.append(f"measured: memory bandwidth {prof.get('memory_bandwidth_gbs')} GB/s one core, "
                 f"{prof.get('memory_bandwidth_all_gbs', '?')} GB/s all cores · compute {prof.get('compute_gflops')} GFLOP/s (float64)")
    lines.append(f"os: {prof.get('macos') and 'macOS ' + prof['macos'] or prof.get('os')} · Python {prof.get('python')}")
    return lines
