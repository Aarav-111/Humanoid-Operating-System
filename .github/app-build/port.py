"""Makes the copy of S-Pro-SRC.py that the HOS Pro apps carry.

clean_state() empties the saved state of run history, lessons, taught photos and camera ids.
port() gives the few Mac-only parts a second way for Windows and Linux: fonts, the camera list,
copy and paste, showing a folder, key codes, the window, and the outline model's engine (ONNX
instead of Core ML). On a Mac every changed line does what it did before.

Every change must fit exactly once: a new HOS Pro that moved one of these places stops the build
with the name of the change, instead of shipping half of it.

    python port.py S-Pro-SRC.py out.py          the Windows and Linux copy
    python port.py S-Pro-SRC.py out.py --mac    the Mac copy (saved state emptied, nothing else)
"""
import base64
import json
import re
import sys

STATE = re.compile(r'^HOS_PRO_EMBEDDED_STATE_B64 = "([A-Za-z0-9+/=]*)"', re.M)


def clean_state(src):
    found = STATE.search(src)
    if not found:
        raise SystemExit("port: the saved-state line is missing")
    state = json.loads(base64.b64decode(found.group(1)).decode("utf-8"))
    settings = state.get("settings", {})
    settings.get("behaviour", {}).pop("main_camera", None)
    settings.get("recording", {}).pop("camera", None)
    for key in list(state):
        if key != "settings":
            state[key] = type(state[key])()
    packed = base64.b64encode(json.dumps(state, separators=(",", ":")).encode("utf-8")).decode("ascii")
    return src[:found.start(1)] + packed + src[found.end(1):]


EDITS = []


def edit(name, old, new):
    EDITS.append((name, old, new))


edit("fonts: the files", '''UI_FONT_FILE = "/System/Library/Fonts/SFNS.ttf"
''', '''UI_FONT_FILE = "/System/Library/Fonts/SFNS.ttf"
UI_BOLD_FILE = ""
if sys.platform != "darwin":
    UI_FONT_FILE, UI_BOLD_FILE = next(
        (pair for pair in (("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/seguisb.ttf"),
                           ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
                            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
                           ("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
                            "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
                           ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"))
         if os.path.exists(pair[0])), (UI_FONT_FILE, ""))
''')

edit("fonts: bold", '''        f = ImageFont.truetype(UI_FONT_FILE, px * ss)
''', '''        f = ImageFont.truetype(UI_BOLD_FILE if weight >= 600 and os.path.exists(UI_BOLD_FILE)
                               else UI_FONT_FILE, px * ss)
''')

edit("helpers", '''_CAMERA_DEVICES = None
''', '''OTHER_CAMERAS = 6


def open_in_files(path, reveal=False):
    """Show a file or folder in Finder, Explorer or the Linux file manager."""
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path] if reveal else ["open", path])
        elif sys.platform == "win32":
            subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"' if reveal
                             else ["explorer", os.path.normpath(path)])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(path) if reveal else path])
    except OSError as e:
        print(f"[app] could not open {path}: {e}")


def clipboard_text() -> str:
    """What was copied last, as text ("" when nothing can be read)."""
    asked = {"darwin": ["pbpaste"],
             "win32": ["powershell", "-NoProfile", "-Command",
                       "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw"]}.get(
                 sys.platform, ["xclip", "-selection", "clipboard", "-o"])
    flags = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
    try:
        return subprocess.run(asked, capture_output=True, encoding="utf-8", errors="replace",
                              timeout=6, **flags).stdout
    except Exception:
        return ""


def copy_to_clipboard(text) -> bool:
    """Put `text` on the clipboard off macOS -> whether it worked."""
    try:
        if sys.platform == "win32":
            subprocess.run(["clip"], input=("\\ufeff" + text).encode("utf-16-le"), timeout=3,
                           creationflags=0x08000000)
        else:
            subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=text.encode("utf-8"),
                           timeout=3)
        return True
    except Exception as e:
        print(f"[app] could not copy: {e}")
        return False


def portable_key(key):
    """(key, modifiers) of one cv2.waitKeyEx answer off macOS, in the codes the
    app knows from the Mac: the arrows, and Ctrl with a letter as Cmd."""
    arrows = {2490368: 63232, 2621440: 63233, 2424832: 63234, 2555904: 63235,
              65362: 63232, 65364: 63233, 65361: 63234, 65363: 63235}
    if key in arrows:
        return arrows[key], 0
    ctrl, low = bool(key & 0x40000), key & 0xFFFF
    if low in arrows:
        return arrows[low], 0
    if low in (65288, 65293, 65307, 65421):
        return {65288: 8, 65293: 13, 65307: 27, 65421: 13}[low], 0
    if 1 <= low <= 26 and low not in (8, 9, 10, 13):
        return low + 96, CHAT_CMD_MASK
    return low, CHAT_CMD_MASK if ctrl else 0


_CAMERA_DEVICES = None
''')

edit("camera list", '''    found.sort(key=lambda d: d[1])
''', '''    if not found and slow_ok and sys.platform != "darwin":
        listed = len(_CAMERA_DEVICES or ())
        for k in range(OTHER_CAMERAS):
            cap = cv2.VideoCapture(k)
            there = cap.isOpened()
            cap.release()
            if not there and k >= listed:
                break
            found.append((f"Camera {k + 1}", f"camera-{k}"))
    found.sort(key=lambda d: d[1])
''')

edit("camera wait", '''CAMERA_ANSWER_S = 15.0
''', '''CAMERA_ANSWER_S = 15.0 if sys.platform == "darwin" else 90.0
''')

edit("outline model: the file", '''    return (os.path.join(VISION_AI_DIR, name + ".pt"),
            os.path.join(VISION_AI_DIR, ".coreml_cache", f"{name}_{FASTSAM_IMGSZ}.mlmodelc"))
''', '''    return (os.path.join(VISION_AI_DIR, name + ".pt"),
            os.path.join(VISION_AI_DIR, ".coreml_cache", f"{name}_{FASTSAM_IMGSZ}.mlmodelc")
            if sys.platform == "darwin" else
            os.path.join(VISION_AI_DIR, f"{name}_{FASTSAM_IMGSZ}.onnx"))
''')

edit("outline model: the engine", '''class FastSAMSegmenter:
    def __init__(self, conf, iou, max_area, model=None):
        import coremltools as ct

        self.size = fastsam_model(model)
        built = fastsam_files(self.size)[1]
''', '''class OnnxOutliner:
    """FastSAM off macOS: the same network as an ONNX file, run on the
    processor, with Core ML's predict()."""

    def __init__(self, path):
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, (os.cpu_count() or 4) // 2)
        self.net = ort.InferenceSession(path, options, providers=["CPUExecutionProvider"])

    def predict(self, inputs):
        x = np.asarray(inputs["image"], np.float32).transpose(2, 0, 1)[None] / 255.0
        preds, protos = self.net.run(["preds", "protos"], {"image": x})
        return {"preds": preds, "protos": protos}


class FastSAMSegmenter:
    def __init__(self, conf, iou, max_area, model=None):
        self.size = fastsam_model(model)
        built = fastsam_files(self.size)[1]
        if sys.platform != "darwin":
            self.model = OnnxOutliner(built)
            self.conf, self.iou, self.max_area = conf, iou, max_area
            self.outline_letterboxed(np.zeros((FASTSAM_IMGSZ, FASTSAM_IMGSZ, 3), np.uint8),
                                     1.0, 0, 0, FASTSAM_IMGSZ, FASTSAM_IMGSZ)
            return
        import coremltools as ct

''')

edit("paste into a settings box", '''            try:
                pasted = subprocess.run(["pbpaste"], capture_output=True, text=True,
                                        timeout=2).stdout
            except Exception:
                pasted = ""
''', '''            pasted = clipboard_text()
''')

edit("show the recordings folder", '''            subprocess.Popen(["open", recording_folder()])
''', '''            open_in_files(recording_folder())
''')

edit("show the script", '''                subprocess.Popen(["open", "-R", SCRIPT_PATH])
''', '''                open_in_files(SCRIPT_PATH, reveal=True)
''')

edit("show a folder", '''                subprocess.Popen(["open", folder])
''', '''                open_in_files(folder)
''')

edit("show the saved checks", '''            subprocess.run(["open", ERR_CHECKS_DIR], check=False)
''', '''            open_in_files(ERR_CHECKS_DIR)
''')

edit("copy the pin lines", '''                subprocess.run(["pbcopy"], input=sensor_pin_lines(), text=True, timeout=2)
''', '''                if sys.platform == "darwin":
                    subprocess.run(["pbcopy"], input=sensor_pin_lines(), text=True, timeout=2)
                elif not copy_to_clipboard(sensor_pin_lines()):
                    return self.say("Could not copy.")
''')

edit("prompt box fonts", '''    "lucida-bold": ("/System/Library/Fonts/LucidaGrande.ttc", 1),
}
''', '''    "lucida-bold": ("/System/Library/Fonts/LucidaGrande.ttc", 1),
}
if sys.platform != "darwin":
    def _first_font(*paths):
        return next((p for p in paths if os.path.exists(p)), paths[-1])

    _WIN_FONTS = os.path.join(os.environ.get("WINDIR", "C:\\\\Windows"), "Fonts")
    _TT = "/usr/share/fonts/truetype/"
    _a3_bold = _first_font(os.path.join(_WIN_FONTS, "segoeuib.ttf"),
                           _TT + "liberation/LiberationSans-Bold.ttf",
                           _TT + "dejavu/DejaVuSans-Bold.ttf")
    _a3_signs = _first_font(os.path.join(_WIN_FONTS, "seguisym.ttf"),
                            _TT + "dejavu/DejaVuSans-Bold.ttf")
    A3_FACES = {
        "avenir": (_first_font(os.path.join(_WIN_FONTS, "segoeui.ttf"),
                               _TT + "liberation/LiberationSans-Regular.ttf",
                               _TT + "dejavu/DejaVuSans.ttf"), 0),
        "helvetica-bold": (_a3_bold, 0),
        "menlo-bold": (_a3_signs, 0),
        "lucida-bold": (_a3_signs, 0),
    }
''')

edit("keys", '''            keys.append((k, current_modifiers()))
''', '''            keys.append(portable_key(k) if sys.platform != "darwin" else (k, current_modifiers()))
''')

edit("paste into the prompt box", '''def _pasteboard_get() -> str:
    if NSPasteboard is None:
        return ""
''', '''def _pasteboard_get() -> str:
    if NSPasteboard is None:
        return clipboard_text() if sys.platform != "darwin" else ""
''')

edit("copy from the chat", '''def _pasteboard_set(text: str):
    if NSPasteboard is None:
        return
''', '''def _pasteboard_set(text: str):
    if NSPasteboard is None:
        if sys.platform != "darwin":
            copy_to_clipboard(text)
        return
''')

edit("the window", '''    cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_NORMAL | cv2.WINDOW_KEEPRATIO)
''', '''    cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_NORMAL | (
        cv2.WINDOW_KEEPRATIO if sys.platform == "darwin"
        else cv2.WINDOW_FREERATIO | cv2.WINDOW_GUI_NORMAL))
''')

edit("show a recording", '''        self.reveal = lambda path: subprocess.Popen(["open", "-R", path])
''', '''        self.reveal = lambda path: open_in_files(path, reveal=True)
''')


def port(src):
    for name, old, new in EDITS:
        count = src.count(old)
        if count != 1:
            raise SystemExit(f"port: '{name}' fits {count} places in S-Pro-SRC.py, not 1 - "
                             "this HOS Pro changed there; update port.py")
        src = src.replace(old, new)
    return src


def main(argv):
    mac = "--mac" in argv
    source, target = [a for a in argv[1:] if not a.startswith("--")][:2]
    with open(source, encoding="utf-8", newline="") as f:
        src = f.read()
    crlf = "\r\n" in src
    if crlf:
        src = src.replace("\r\n", "\n")
    out = clean_state(src if mac else port(src))
    with open(target, "w", encoding="utf-8", newline="") as f:
        f.write(out.replace("\n", "\r\n") if crlf and mac else out)
    print(f"port: {target} written ({'Mac' if mac else 'Windows and Linux'} copy, {len(EDITS) if not mac else 0} changes)")


if __name__ == "__main__":
    main(sys.argv)
