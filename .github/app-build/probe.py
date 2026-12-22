"""Run by make.py with the built app's own Python: does the Windows and Linux copy of HOS Pro
load, find its fonts, draw text and outline a picture with the ONNX model? Opens no window."""
import importlib.util, os, shutil, sys, time

app = sys.argv[1]
home = os.path.abspath("probe-home")
shutil.rmtree(home, ignore_errors=True)
os.makedirs(home)
shutil.copy(os.path.join(app, "S-Pro-SRC.py"), home)
shutil.copytree(os.path.join(app, "data"), os.path.join(home, "HOS Pro data"))
os.environ["HOS_PRO_NO_VENV"] = "1"
bad = []
for name in ("cv2", "numpy", "onnxruntime", "PIL.Image", "PIL.ImageFont", "PIL.ImageTk", "openai", "sounddevice",
             "serial", "serial.tools.list_ports", "fontTools.ttLib", "certifi", "httpx", "tkinter", "ssl", "sqlite3"):
    try:
        importlib.import_module(name)
    except Exception as e:
        if name == "sounddevice":
            print("no sound on this machine (HOS Pro runs without it):", repr(e)[:160])
            continue
        bad.append(name)
        print("FAIL import", name, repr(e)[:200])
t0 = time.time()
spec = importlib.util.spec_from_file_location("hos_pro", os.path.join(home, "S-Pro-SRC.py"))
m = importlib.util.module_from_spec(spec)
sys.modules["hos_pro"] = m
spec.loader.exec_module(m)
print("HOS Pro loaded in", round(time.time() - t0, 1), "s on", sys.platform)
print("data folder:", m.DATA_DIR)
print("fonts:", m.UI_FONT_FILE, os.path.exists(m.UI_FONT_FILE), "| bold:", m.UI_BOLD_FILE, os.path.exists(m.UI_BOLD_FILE))
print("prompt box fonts:", {k: (v[0], os.path.exists(v[0])) for k, v in m.A3_FACES.items()})
print("text engine:", m._text_engine_ok(), "| serial:", m.serial is not None, "| sound:", m.sd is not None,
      "| OpenAI:", m.OpenAI is not None)
import cv2, numpy as np
strip = np.zeros((80, 700, 3), np.uint8)
m.draw_text(strip, "HOS Pro on this computer", (10, 52), 0.7, (255, 255, 255), 1, weight=600)
print("text drawn:", int((strip > 0).any(axis=2).sum()), "pixels")
print("keys:", m.portable_key(2490368), m.portable_key(65362), m.portable_key(22), m.portable_key(65293),
      m.portable_key(ord("a")), m.portable_key(0x40000 | ord("v")))
print("outline model:", m.fastsam_model(), m.fastsam_files(m.fastsam_model())[1])
pic = np.full((720, 1280, 3), (190, 205, 225), np.uint8)
cv2.circle(pic, (520, 330), 70, (60, 190, 90), -1)
cv2.rectangle(pic, (700, 300), (860, 460), (40, 60, 200), -1)
t1 = time.time()
seg = m.FastSAMSegmenter(m.VISION_CONF, m.VISION_IOU, m.VISION_MAX_AREA)
rgb, r, left, top = m.fastsam_letterbox(pic)
t2 = time.time()
outs = seg.outline_letterboxed(rgb, r, left, top, pic.shape[1], pic.shape[0])
print("outline model ready in", round(t2 - t1, 1), "s; one picture in", round(time.time() - t2, 2), "s; objects outlined:", len(outs))
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32")
    k.GetModuleHandleW.restype = wintypes.HMODULE
    k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    k.GetModuleFileNameW.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    inside = os.path.normcase(os.path.abspath(app))
    for name in ("msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        handle = k.GetModuleHandleW(name)
        if not handle:
            print("Microsoft's C++ runtime:", name, "is not in use")
            continue
        got = ctypes.create_unicode_buffer(1024)
        k.GetModuleFileNameW(handle, got, 1024)
        own = os.path.normcase(os.path.abspath(got.value)).startswith(inside)
        print("Microsoft's C++ runtime:", name, "from", got.value, "(the app's own)" if own else "(NOT the app's own)")
        if not own:
            bad.append(name + " comes from this machine, not from the app")
state = m.HOS_PRO_EMBEDDED_STATE
print("saved state:", {k: len(v) for k, v in state.items() if hasattr(v, "__len__")})
if not m._text_engine_ok():
    bad.append("text engine")
if int((strip > 0).any(axis=2).sum()) < 200:
    bad.append("text")
if len(outs) < 2:
    bad.append("outlines")
if any(len(v) for k, v in state.items() if k != "settings"):
    bad.append("saved state not empty")
shutil.rmtree(home, ignore_errors=True)
print("PROBE:", "ALL OK" if not bad else f"PROBLEMS {bad}")
sys.exit(1 if bad else 0)
