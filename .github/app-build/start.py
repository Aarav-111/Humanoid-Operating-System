"""Starts HOS Pro from the Windows or Linux app. Its files live in the user's own folder,
where HOS Pro can save settings and the API key; the app itself is never written to."""
import hashlib, os, re, shutil, ssl, subprocess, sys, urllib.request

RES = os.path.dirname(os.path.abspath(__file__))
BASE = (os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/AppData/Local") if sys.platform == "win32"
        else os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"))
HOME = os.path.join(BASE, "HOS Pro Files" if sys.platform == "win32" else "hos-pro")
DATA, SCRIPT = os.path.join(HOME, "HOS Pro data"), os.path.join(HOME, "S-Pro-SRC.py")
MODEL = os.path.join(DATA, "Vision AI", "FastSAM-s_640.onnx")
REPO = "https://raw.githubusercontent.com/Aarav-111/Humanoid-Operating-System/main/Software/Data%20Files/"
MODEL_URLS = tuple(REPO + place + "/Vision%20AI/FastSAM-s_640.onnx"
                   for place in ("HOS%20Pro%20data", "HOS%20X%20data", "Sx-SRC_data"))
MODEL_SHA = "c026af704fb59b96240e8cdc049e992e8ed381acd1ca0020481e06ca5bd39b1f"
STATE = re.compile(r'^HOS_PRO_EMBEDDED_STATE_B64 = "[A-Za-z0-9+/=]*"', re.M)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def install():
    os.makedirs(HOME, exist_ok=True)
    new, mark = read(os.path.join(RES, "S-Pro-SRC.py")), os.path.join(HOME, "version.txt")
    version = read(os.path.join(RES, "version.txt"))
    if os.path.exists(SCRIPT) and os.path.exists(mark) and read(mark) == version:
        return
    if os.path.exists(SCRIPT):
        kept = STATE.search(read(SCRIPT))
        if kept:
            new = STATE.sub(lambda _m: kept.group(0), new, count=1)
    for folder, _dirs, names in os.walk(os.path.join(RES, "data")):
        to = os.path.join(DATA, os.path.relpath(folder, os.path.join(RES, "data")))
        os.makedirs(to, exist_ok=True)
        for name in names:
            if name != "settings.json" or not os.path.exists(os.path.join(to, name)):
                shutil.copyfile(os.path.join(folder, name), os.path.join(to, name))
    with open(SCRIPT + ".new", "w", encoding="utf-8", newline="") as f:
        f.write(new)
    os.replace(SCRIPT + ".new", SCRIPT)
    with open(mark, "w", encoding="utf-8") as f:
        f.write(version)


def tell(text):
    try:
        import tkinter
        from tkinter import messagebox
        root = tkinter.Tk()
        root.withdraw()
        messagebox.showerror("HOS Pro", text)
        root.destroy()
    except Exception:
        print(text)


def fetch_model():
    """The outline model, about 24 MB, when the package came without it."""
    if os.path.exists(MODEL):
        return True
    import certifi
    why = ""
    for url in MODEL_URLS:
        try:
            os.makedirs(os.path.dirname(MODEL), exist_ok=True)
            with urllib.request.urlopen(url, timeout=60,
                                        context=ssl.create_default_context(cafile=certifi.where())) as web:
                data = web.read()
            if hashlib.sha256(data).hexdigest() != MODEL_SHA:
                raise OSError("the file arrived incomplete")
            with open(MODEL + ".part", "wb") as f:
                f.write(data)
            os.replace(MODEL + ".part", MODEL)
            return True
        except Exception as e:
            why = str(e)
    tell("HOS Pro needs the internet once, to get its outline model (24 MB). "
         f"Connect, then open HOS Pro again.\n\n{why}")
    return False


def window_system(env):
    """Linux: HOS Pro's window can only be an X11 one (on a Wayland desktop it goes through
    XWayland), because the Qt inside the app has no other kind. A desktop that tells Qt
    programs to use Wayland and nothing else would stop HOS Pro from opening, so that
    one setting is put back to X11 for HOS Pro alone."""
    if sys.platform.startswith("linux") and "xcb" not in env.get("QT_QPA_PLATFORM", "xcb"):
        env["QT_QPA_PLATFORM"] = "xcb"
    return env


def main():
    install()
    if not fetch_model():
        return
    env = window_system(dict(os.environ, HOS_PRO_NO_VENV="1", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1",
                             PYTHONNOUSERSITE="1"))
    python, flags = sys.executable, {}
    if sys.platform == "win32":
        env.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")
        python = os.path.join(os.path.dirname(sys.executable), "python.exe")
        flags["creationflags"] = 0x08000000
    log = os.path.join(HOME, "last-run.txt")
    with open(log, "w", encoding="utf-8") as out:
        code = subprocess.call([python, SCRIPT], cwd=HOME, env=env, stdin=subprocess.DEVNULL,
                               stdout=out, stderr=subprocess.STDOUT, **flags)
    if code:
        lines = [x for x in open(log, encoding="utf-8", errors="replace").read().splitlines() if x.strip()]
        why = next((x for x in reversed(lines) if x.startswith("ERROR")), lines[-1] if lines else "")
        if "camera" in why.lower():
            why += "\n\nConnect the camera over the board, close other apps that use it, then open HOS Pro again."
        tell(f"HOS Pro closed.\n\n{why}\n\nDetails: {log}")


if __name__ == "__main__":
    main()
