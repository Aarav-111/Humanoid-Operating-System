"""Watchdog (asked for by AJ: "every 5 mins, make sure the benchmark is running"): keeps the benchmark run, and the
development rounds queued before it, running. Every K9D_WD_EVERY seconds (300 = 5 minutes) it checks the current job:

  * its process is alive and making progress (more finished items than at the last check, within stall_min minutes);
  * a job that died or stalled is stopped and started again (every job resumes where it stopped: finished items are
    not run again);
  * a job that finished (its done-marker appears in its output) is followed by the next job of the queue.

  python watchdog.py QUEUE.json

QUEUE.json: {"jobs": [{"name": "x2", "cmd": "bash /tmp/run_x2.sh", "cwd": "/tmp", "out": "/tmp/exp_x2.out",
                       "done": "X2_DONE", "progress": "/tmp/exp_x2/*/*.result.json", "stall_min": 40,
                       "max_restarts": 6}, ...]}
The queue file is read again at every check, so jobs can be added (appended) while the watchdog runs. A job's state is
kept in QUEUE.state.json; the log is QUEUE.log (one line per check). Nothing secret goes into these files: a job that
needs the API key reads it from its own file inside its command.
"""
import os, sys, json, glob, time, signal, subprocess

EVERY = float(os.environ.get("K9D_WD_EVERY", "300"))


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


class Watchdog:
    def __init__(self, qfile):
        self.qfile = qfile
        base = qfile[:-5] if qfile.endswith(".json") else qfile
        self.sfile = base + ".state.json"
        self.lfile = base + ".log"
        self.state = json.load(open(self.sfile)) if os.path.exists(self.sfile) else {}
        self.proc = {}

    def log(self, msg):
        line = f"[{now()}] {msg}"
        with open(self.lfile, "a") as f:
            f.write(line + "\n")
        print(line, flush=True)

    def save(self):
        tmp = self.sfile + ".tmp"
        json.dump(self.state, open(tmp, "w"), indent=1)
        os.replace(tmp, self.sfile)

    def jobs(self):
        try:
            return json.load(open(self.qfile)).get("jobs", [])
        except Exception as ex:
            self.log(f"queue unreadable ({ex}); keeping the last one")
            return getattr(self, "_last_jobs", [])

    @staticmethod
    def done(job):
        out = job.get("out")
        if not out or not os.path.exists(out):
            return False
        try:
            with open(out, "rb") as f:
                f.seek(max(0, os.path.getsize(out) - 4096))
                return job["done"].encode() in f.read()
        except Exception:
            return False

    @staticmethod
    def progress(job):
        g = job.get("progress")
        n = len(glob.glob(g)) if g else 0
        if job.get("progress_lines") and job.get("out") and os.path.exists(job["out"]):
            n += sum(1 for _ in open(job["out"], errors="ignore"))
        return n

    def alive(self, st):
        pid = st.get("pid")
        if not pid:
            return False
        p = self.proc.get(pid)
        if p is not None:
            return p.poll() is None
        try:
            os.kill(pid, 0)
            with open(f"/proc/{pid}/stat") as f:
                return f.read().split()[2] != "Z"
        except Exception:
            return False

    def kill(self, st):
        pid = st.get("pid")
        if not pid:
            return
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
            time.sleep(5)
            os.killpg(os.getpgid(pid), signal.SIGKILL)
        except Exception:
            pass
        p = self.proc.pop(pid, None)
        if p is not None:
            try:
                p.wait(timeout=10)
            except Exception:
                pass

    def start(self, job, st):
        logf = open(job.get("log", (job.get("out") or f"/tmp/wd_{job['name']}") + ".wd.log"), "a")
        logf.write(f"\n[{now()}] watchdog: starting {job['name']} (start {st.get('starts', 0) + 1})\n")
        logf.flush()
        p = subprocess.Popen(["bash", "-c", job["cmd"]], cwd=job.get("cwd") or None, stdout=logf, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, start_new_session=True)
        self.proc[p.pid] = p
        st.update(pid=p.pid, status="running", started=now(), starts=st.get("starts", 0) + 1,
                  last_progress=self.progress(job), last_change=time.time())
        self.log(f"{job['name']}: started (pid {p.pid}, start {st['starts']})")

    def check(self):
        jobs = self.jobs()
        self._last_jobs = jobs
        running = None
        for job in jobs:
            st = self.state.setdefault(job["name"], {"status": "pending"})
            if st["status"] in ("done", "failed", "skipped"):
                continue
            if self.done(job):
                if self.alive(st):
                    continue                        # writing its last lines
                st["status"] = "done"
                st["finished"] = now()
                self.log(f"{job['name']}: done ({self.progress(job)} items)")
                continue
            running = (job, st)
            break
        if running is None:
            self.log("queue finished: nothing left to run")
            self.save()
            return False
        job, st = running
        if st["status"] == "pending" or not self.alive(st):
            if st["status"] == "running":
                why = "its process is gone"
                if st.get("starts", 0) > int(job.get("max_restarts", 6)):
                    st["status"] = "failed"
                    self.log(f"{job['name']}: {why} and it was restarted {st['starts'] - 1} times already: giving up")
                    self.save()
                    return True
                self.log(f"{job['name']}: {why} (not finished, {self.progress(job)} items): restarting")
            self.start(job, st)
            self.save()
            return True
        pr = self.progress(job)
        if pr != st.get("last_progress"):
            st["last_progress"], st["last_change"] = pr, time.time()
            self.log(f"{job['name']}: running, {pr} items done")
        else:
            idle = (time.time() - st.get("last_change", time.time())) / 60.0
            if idle > float(job.get("stall_min", 40)):
                self.log(f"{job['name']}: no new item for {idle:.0f} min: stopping and restarting it")
                self.kill(st)
                self.start(job, st)
            else:
                self.log(f"{job['name']}: running, {pr} items done (none new for {idle:.0f} min)")
        self.save()
        return True

    def run(self):
        self.log(f"watchdog started: checking every {EVERY:.0f} s")
        while True:
            try:
                more = self.check()
            except Exception as ex:
                self.log(f"check failed: {type(ex).__name__}: {ex}")
                more = True
            if not more and os.environ.get("K9D_WD_STAY", "1") != "1":
                break
            time.sleep(EVERY)


if __name__ == "__main__":
    Watchdog(sys.argv[1]).run()
