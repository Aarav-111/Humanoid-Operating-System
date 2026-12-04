"""Keeps an official LIBERO-PRO run going until all its episodes are in, restarting it if it stops.

  setsid nohup python watchdog_official.py RUN_DIR [TOTAL] < /dev/null > /dev/null 2>&1 &

RUN_DIR is the frozen code folder with run_official.sh. Every 30 s: if the results file holds TOTAL episodes, stop; if
the run's process is gone, start run_official.sh again (it resumes; whole tasks are the unit, a task cut off is rerun
from episode 0). If the run is there but nothing has been written for K9D_STALL_S seconds (default 1200: a stuck
worker), it is stopped and started again the same way. Every restart is written with its time to RUN_DIR/results_official/watchdog.log (for the write-up).
A workspace restart stops this script too: the scheduled check-ins start it again."""
import os, sys, time, subprocess, datetime

RUN = os.path.abspath(sys.argv[1])
TOTAL = int(sys.argv[2]) if len(sys.argv) > 2 else 10000
RES = os.path.join(RUN, "results_official")
OUT = os.path.join(RES, "official_eval.jsonl")
PID = os.path.join(RES, "run.pid")
LOG = os.path.join(RES, "watchdog.log")
EPLOG = os.path.join(RES, "episode_logs")
STALL = int(os.environ.get("K9D_STALL_S", "1200"))
os.makedirs(RES, exist_ok=True)


def note(msg):
    with open(LOG, "a") as f:
        f.write(f"{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S %Z')} {msg}\n")


def episodes():
    try:
        with open(OUT) as f:
            return sum(1 for _ in f)
    except FileNotFoundError:
        return 0


def alive():
    try:
        pid = int(open(PID).read().strip())
        os.kill(pid, 0)
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return b"official_eval" in f.read()
    except Exception:
        return False


def last_write():
    t = 0.0
    files = [OUT]
    if os.path.isdir(EPLOG):
        files += [os.path.join(EPLOG, f) for f in os.listdir(EPLOG)]
    for p in files:
        try:
            t = max(t, os.path.getmtime(p))
        except OSError:
            pass
    return t


def stop_run():
    try:
        pid = int(open(PID).read().strip())
        g = os.getpgid(pid)
        os.killpg(g, 15)
        time.sleep(10)
        os.killpg(g, 9)
    except Exception:
        pass


START = time.time()
note(f"watchdog up ({episodes()} episodes in)")
while True:
    n = episodes()
    if n >= TOTAL and not alive():
        note(f"done: {n} episodes")
        break
    if alive() and n < TOTAL and time.time() - max(last_write(), START) > STALL:
        note(f"no output for {STALL} s at {n} episodes (stuck worker): stopping the run")
        stop_run()
        time.sleep(5)
    if not alive() and n < TOTAL:
        note(f"run not running at {n} episodes: starting run_official.sh")
        subprocess.run(["bash", os.path.join(RUN, "run_official.sh")], cwd=RUN)
    time.sleep(30)
