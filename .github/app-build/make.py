"""Builds the HOS Pro app for the system this runs on: the Windows installer or the Linux package.
Run from the top of the repository by the "Build the HOS Pro apps" workflow. The app carries its
own Python, the packages HOS Pro needs, the Windows and Linux copy of S-Pro-SRC.py (see port.py)
and the HOS Pro data files."""
import glob, hashlib, os, re, shutil, subprocess, sys

win = sys.platform == "win32"
here = os.path.dirname(os.path.abspath(__file__))
app, py = "app", "app/python"
LIMIT = 99 * 1024 * 1024
DATA = "Software/Data Files/HOS Pro data"
MODEL = "FastSAM-s_640.onnx"
PACKAGES = ["opencv-contrib-python==5.0.0.93", "numpy==2.3.5", "openai==2.44.0", "pillow==12.3.0",
            "fonttools", "certifi", "httpx", "onnxruntime", "sounddevice", "pyserial"]
build = dict(line.split(":", 1) for line in open(os.path.join(here, "BUILD"), encoding="utf-8") if ":" in line)
VERSION, DATE = build["version"].strip(), build["date"].strip()

shutil.rmtree(app, ignore_errors=True)
os.makedirs(app)
skip = {"__pycache__", "test", "idlelib", "turtledemo", "ensurepip", "site-packages", "include", "Scripts",
        "Doc", "libs", "share", "pkgconfig"}
shutil.copytree(sys.base_prefix, py, symlinks=True,
                ignore=lambda d, n: [x for x in n if x in skip or x.startswith("config-3") or x.endswith((".a", ".pdb"))])
site = py + ("/Lib/site-packages" if win else "/lib/python3.13/site-packages")
subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "--no-compile", "--target", site] + PACKAGES)
for d, dirs, names in os.walk(site):
    for x in list(dirs):
        if x in ("tests", "test", "__pycache__", "sympy", "mpmath") or re.match(r"(sympy|mpmath)-", x):
            shutil.rmtree(os.path.join(d, x))
            dirs.remove(x)
shutil.copytree(DATA, app + "/data", ignore=shutil.ignore_patterns(".coreml_cache", "*.pt", "Depth AI", ".DS_Store"))
model = app + "/data/Vision AI/" + MODEL
assert os.path.exists(model), "the outline model is not in the data files"
subprocess.check_call([sys.executable, here + "/port.py", "Software/S-Pro-SRC.py", app + "/S-Pro-SRC.py"])
shutil.copy(here + "/start.py", app)
mark = hashlib.sha256(open(app + "/S-Pro-SRC.py", "rb").read()).hexdigest()[:10]
open(app + "/version.txt", "w").write(f"{VERSION} {DATE} {mark}")
print("version", VERSION, DATE, mark)

exe = py + ("/python.exe" if win else "/bin/python3.13")
env = dict(os.environ) if win else dict(os.environ, PYTHONHOME=os.path.abspath(py), LD_LIBRARY_PATH=os.path.abspath(py + "/lib"))
env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1", PYTHONUTF8="1")


def engine():
    return subprocess.run([exe, "-c", "import sys, onnxruntime as o, PIL.ImageFont, cv2; o.InferenceSession(sys.argv[1]); "
                           "print('engine ok')", model], env=env).returncode == 0


assert engine(), "the app's Python cannot open the outline model"
for f in (glob.glob(site + "/onnxruntime/capi/libonnxruntime.so*") + glob.glob(site + "/onnxruntime/capi/onnxruntime.dll")
          + glob.glob(site + "/pillow.libs/libavif*") + glob.glob(site + "/PIL/_avif*") + glob.glob(py + "/python-3*.exe")
          + glob.glob(site + "/onnxruntime/transformers")):
    os.rename(f, "kept")
    ok = engine()
    print("left out" if ok else "needed", f)
    if not ok:
        os.rename("kept", f)
    elif os.path.isdir("kept"):
        shutil.rmtree("kept")
    else:
        os.remove("kept")
if win:
    sys.path.insert(0, here)
    from pe_needs import survey
    have, asked = survey(app)
    system = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    for n in sorted(asked):
        if n not in have and re.fullmatch(r"(msvcp140|vcruntime140|concrt140|vcomp140|vccorlib140)(_\w+)?\.dll", n):
            shutil.copy(os.path.join(system, n), py)
            print("brought along", n, "from Microsoft's C++ runtime: asked for by", len(asked[n]), "of the app's files")
    have, asked = survey(app)
    print("left to Windows itself:", " ".join(sorted(n for n in asked if n not in have
                                                      and not n.startswith(("api-ms-", "ext-ms-")))))
else:
    for d, _, names in os.walk(py):
        for x in names:
            if ".so" in x and not os.path.islink(os.path.join(d, x)) and ".libs" not in d:
                subprocess.run(["strip", "--strip-unneeded", os.path.join(d, x)], stderr=subprocess.DEVNULL)
assert engine(), "the app's Python no longer opens the outline model after the trimming"
probe = subprocess.run([exe, here + "/probe.py", os.path.abspath(app)], env=env)
assert probe.returncode == 0, "HOS Pro did not pass the start probe in the app's own Python"

from PIL import Image
im = Image.open(app + "/data/HOS Pro logo.png").convert("RGBA")
im.resize((256, 256), Image.LANCZOS).save(app + "/icon.png")
im.resize((256, 256), Image.LANCZOS).save(app + "/icon.ico", sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
os.makedirs("out", exist_ok=True)


def package():
    if win:
        subprocess.check_call([r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe", "/Q", "/DVersion=" + VERSION,
                               "/O" + os.path.abspath("out"), shutil.copy(here + "/app.iss", "app.iss")])
        return "out/HOS-Pro-Setup.exe"
    d = "deb"
    shutil.rmtree(d, ignore_errors=True)
    for folder in ("/DEBIAN", "/opt", "/usr/bin", "/usr/share/applications"):
        os.makedirs(d + folder)
    shutil.copytree(app, d + "/opt/hos-pro", symlinks=True)
    run = d + "/usr/bin/hos-pro"
    open(run, "w").write('#!/bin/sh\nexport PYTHONHOME=/opt/hos-pro/python '
                         'LD_LIBRARY_PATH="/opt/hos-pro/python/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"\n'
                         'exec /opt/hos-pro/python/bin/python3.13 /opt/hos-pro/start.py\n')
    os.chmod(run, 0o755)
    open(d + "/usr/share/applications/hos-pro.desktop", "w").write(
        "[Desktop Entry]\nType=Application\nName=HOS Pro\nComment=Robot control by Prolabs Robotics\n"
        "Exec=/usr/bin/hos-pro\nIcon=/opt/hos-pro/icon.png\nCategories=Science;Robotics;\nTerminal=false\n")
    open(d + "/DEBIAN/control", "w").write(
        f"Package: hos-pro\nVersion: {VERSION}\nArchitecture: amd64\n"
        "Maintainer: Prolabs Robotics <prolabsrobotics@gmail.com>\n"
        "Depends: libc6 (>= 2.35), libgl1, libglib2.0-0 | libglib2.0-0t64, libportaudio2, libtk8.6, "
        "libssl3 | libssl3t64, libsqlite3-0, libffi8, libxcb-cursor0, fonts-liberation, fonts-dejavu-core, "
        "xclip, xdg-utils\n"
        "Description: HOS Pro, the Humanoid Operating System\n"
        " Tells a small gantry robot what to do in plain words.\n")
    subprocess.check_call(["dpkg-deb", "--root-owner-group", "-Zxz", "-z9", "-Sextreme", "--build", d, "out/HOS-Pro.deb"])
    return "out/HOS-Pro.deb"


if not win:
    print("the Linux package goes without the outline model (with it, it is over GitHub's size limit): "
          "the app gets the model at its first start")
    os.remove(model)
made = package()
if os.path.getsize(made) > LIMIT and os.path.exists(model):
    print(made, os.path.getsize(made), "is over GitHub's size limit with the outline model inside: "
          "building it again without; the app gets the model at its first start")
    os.remove(model)
    made = package()
for f in os.listdir("out"):
    print(f, os.path.getsize("out/" + f), "outline model inside:", os.path.exists(model))
assert os.path.getsize(made) <= LIMIT, "the package is over GitHub's size limit"
