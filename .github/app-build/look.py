"""One start of the built app with a made-up camera picture: does its window come up and stay?"""
import os, subprocess, sys, time
from PIL import ImageGrab

cmd, out = sys.argv[1:-1], sys.argv[-1]
env = dict(os.environ, HOS_PRO_FAKE_CAMERA="1", PYTHONPATH=os.path.dirname(os.path.abspath(__file__)))


def hos_pro_runs():
    """Whether S-Pro-SRC.py itself is running (the launcher alone also stays, with an error box)."""
    if sys.platform == "win32":
        asked = ("(Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and "
                 "$_.CommandLine -like '*S-Pro-SRC.py*' } | Measure-Object).Count")
        seen = subprocess.run(["powershell", "-NoProfile", "-Command", asked], capture_output=True, text=True).stdout.strip()
        return seen.isdigit() and int(seen) > 0
    return subprocess.run(["pgrep", "-f", "S-Pro-SRC.py"], capture_output=True).returncode == 0


p = subprocess.Popen(cmd, env=env)
time.sleep(75)
running = p.poll() is None and hos_pro_runs()
print("still running:", running)
try:
    ImageGrab.grab().save(out)
except Exception as e:
    print("no picture of the screen:", e)
if sys.platform == "win32":
    subprocess.call(["taskkill", "/F", "/T", "/PID", str(p.pid)])
else:
    subprocess.call(["pkill", "-f", "S-Pro-SRC.py"])
sys.exit(0 if running else 1)
