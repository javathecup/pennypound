"""TUI smoke test (lifecycle step; --quantum: check the QUANTUM-REQUIRED dialog). Drive `pennypound tui` in a real pseudo-terminal: run a circuit with ^R, wait for it, open F2, quit with F10."""
import json, os, pty, select, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent; INDEX = ROOT / "results/runs/index.jsonl"
QUANTUM = "--quantum" in sys.argv
before = len(INDEX.read_text().splitlines())
pid, fd = pty.fork()
if pid == 0:
    os.environ.update(TERM="xterm-256color", COLUMNS="140", LINES="45")
    os.environ.update(PP_REPORT_LATEST="0", PP_CALIBRATE="0")  # a test: never overwrite the real report
    if QUANTUM:  # a tiny classical limit: any run must stop and pop the QUANTUM-REQUIRED dialog
        os.environ["PP_MAX_CALL_S"] = "0.0001"
    os.execv(str(ROOT / ".venv/bin/pennypound"), ["pennypound", "tui", "circuits/quickstart/basic.py"])
import fcntl, struct, termios
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 45, 140, 0, 0))
screen = b""
def pump(sec):
    global screen
    end = time.time() + sec
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            try: screen += os.read(fd, 65536)
            except OSError: return
pump(5)                                   # startup + the background capacity estimate
capacity_shown = "will it fit on this computer" in screen.decode(errors="replace") and (
    "runs here" in screen.decode(errors="replace") or "would stop" in screen.decode(errors="replace"))
os.write(fd, b"\x1bOS")                   # F4: this computer
pump(2)
machine_shown = "WHAT THIS COMPUTER IS" in screen.decode(errors="replace")
os.write(fd, b"\x1bOP")                   # F1: back to the run tab
pump(1)
os.write(fd, b"\x12")                     # ^R: run
t0 = time.time()
while time.time() - t0 < 60 and len(INDEX.read_text().splitlines()) == before:
    pump(0.5)
pump(1.5)
ran = len(INDEX.read_text().splitlines()) > before
last = json.loads(INDEX.read_text().splitlines()[-1])
dialog = "quantum hardware required" in screen.decode(errors="replace")
if QUANTUM:
    os.write(fd, b"\x1b")                 # Esc: close the dialog
    pump(1.0)
os.write(fd, b"\x1bOQ")                   # F2: runs view
pump(1.5)
os.write(fd, b"\x1b[21~")                 # F10: quit
pump(2)
_, status = os.waitpid(pid, 0)
text = screen.decode(errors="replace")
print("new run recorded:", ran, "| last:", last["name"], "PASS" if last["passed"] else "FAIL", last["run_dir"])
print("screen showed PASS status:", "PASS  qs_basic" in text, "| runs view:", "runs (newest first)" in text)
print("traceback on screen:", "Traceback" in text, "| tui exit status:", os.waitstatus_to_exitcode(status))
print("capacity panel:", capacity_shown, "| machine tab:", machine_shown)
if QUANTUM:
    print("quantum dialog shown:", dialog, "| run status:", last.get("status"))
    ok = ran and last.get("status") == "quantum-required" and dialog and "Traceback" not in text and os.waitstatus_to_exitcode(status) == 0
else:
    ok = ran and last["passed"] and "Traceback" not in text and os.waitstatus_to_exitcode(status) == 0
ok = ok and capacity_shown and machine_shown
print("TUI smoke:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
