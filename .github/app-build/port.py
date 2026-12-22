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


_WINDOWS_CLIPBOARD = {}


def windows_clipboard(text=None):
    """Windows: the clipboard itself, asked the way every Windows program asks. With
    `text` puts it there; without, gives the text that is there ("" when it holds none).
    OSError when another program keeps the clipboard or it does not take the text."""
    import ctypes
    from ctypes import wintypes
    w = _WINDOWS_CLIPBOARD
    if not w:
        user, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
        for lib, name, gives, takes in (
                (user, "OpenClipboard", wintypes.BOOL, [wintypes.HWND]),
                (user, "CloseClipboard", wintypes.BOOL, []),
                (user, "EmptyClipboard", wintypes.BOOL, []),
                (user, "GetClipboardData", ctypes.c_void_p, [wintypes.UINT]),
                (user, "SetClipboardData", ctypes.c_void_p, [wintypes.UINT, ctypes.c_void_p]),
                (user, "CreateWindowExW", wintypes.HWND,
                 [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                  ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                  wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]),
                (user, "DestroyWindow", wintypes.BOOL, [wintypes.HWND]),
                (kernel, "GlobalAlloc", ctypes.c_void_p, [wintypes.UINT, ctypes.c_size_t]),
                (kernel, "GlobalLock", ctypes.c_void_p, [ctypes.c_void_p]),
                (kernel, "GlobalUnlock", wintypes.BOOL, [ctypes.c_void_p]),
                (kernel, "GlobalSize", ctypes.c_size_t, [ctypes.c_void_p]),
                (kernel, "GlobalFree", ctypes.c_void_p, [ctypes.c_void_p])):
            call = getattr(lib, name)
            call.restype, call.argtypes = gives, takes
            w[name] = call

    def opened(owner):
        end = time.time() + 1.0
        while not w["OpenClipboard"](owner):
            if time.time() > end:
                raise OSError("another program is using the clipboard")
            time.sleep(0.02)

    if text is None:
        opened(None)
        try:
            held = w["GetClipboardData"](13)
            at = w["GlobalLock"](held) if held else None
            if not at:
                return ""
            try:
                raw = ctypes.string_at(at, w["GlobalSize"](held))
            finally:
                w["GlobalUnlock"](held)
        finally:
            w["CloseClipboard"]()
        return raw[:len(raw) // 2 * 2].decode("utf-16-le", "replace").split("\\0", 1)[0]
    data = str(text).encode("utf-16-le", "replace") + b"\\0\\0"
    owner = w["CreateWindowExW"](0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
    try:
        opened(owner)
        try:
            w["EmptyClipboard"]()
            held = w["GlobalAlloc"](2, len(data))
            at = w["GlobalLock"](held) if held else None
            if not at:
                if held:
                    w["GlobalFree"](held)
                raise OSError("no memory for the clipboard")
            ctypes.memmove(at, data, len(data))
            w["GlobalUnlock"](held)
            if not w["SetClipboardData"](13, held):
                w["GlobalFree"](held)
                raise OSError("the clipboard did not take the text")
        finally:
            w["CloseClipboard"]()
    finally:
        if owner:
            w["DestroyWindow"](owner)
    return True


def clipboard_text() -> str:
    """What was copied last, as text ("" when nothing can be read): line ends as the
    app writes them, and without the unseen mark some programs put in front."""
    try:
        if sys.platform == "win32":
            text = windows_clipboard()
        else:
            text = subprocess.run(["pbpaste"] if sys.platform == "darwin"
                                  else ["xclip", "-selection", "clipboard", "-o"],
                                  capture_output=True, encoding="utf-8", errors="replace",
                                  timeout=6).stdout
    except Exception as e:
        print(f"[app] could not read the clipboard: {e}")
        return ""
    return text.replace("\\r\\n", "\\n").replace("\\r", "\\n").lstrip("\\ufeff")


def copy_to_clipboard(text) -> bool:
    """Put `text` on the clipboard off macOS -> whether it worked."""
    try:
        if sys.platform == "win32":
            windows_clipboard(str(text).replace("\\r\\n", "\\n").replace("\\n", "\\r\\n"))
        else:
            subprocess.run(["xclip", "-selection", "clipboard", "-i"],
                           input=str(text).encode("utf-8"), timeout=3, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception as e:
        print(f"[app] could not copy: {e}")
        return False


_WINDOWS_KEYS = {}


def windows_keys_first():
    """Windows: the keys typed with Ctrl that never reached the app, or reached it wrong.

    OpenCV's window keeps Ctrl+C (it copies a picture of the window) and Ctrl+S (it opens
    a window to save one) to itself. Windows turns Ctrl with a digit or a sign into no key
    at all, or into another one (Ctrl+[ arrives as Esc). So copying text, saving with
    Ctrl+S and shortcuts such as Ctrl+1 or Ctrl+= did not work. This listens, on the app's
    own thread only, for these key presses in an OpenCV window, keeps each from that window
    and notes it as a key typed with Ctrl (windows_keys_heard hands them to the app). The
    key is noted here and not posted to the window as a typed sign: on its way there
    Windows reads the upper half of the sign's code as a second sign, so no mark for Ctrl
    can ride on it (1 with such a mark arrived as 1073). It hears no other program's keys."""
    if _WINDOWS_KEYS:
        return
    _WINDOWS_KEYS.update(hook=None, typed=[])
    try:
        import atexit
        import ctypes
        from ctypes import wintypes
        user, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
        result = ctypes.c_ssize_t
        kind = ctypes.WINFUNCTYPE(result, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        for call, gives, takes in (
                (user.SetWindowsHookExW, ctypes.c_void_p,
                 [ctypes.c_int, kind, ctypes.c_void_p, wintypes.DWORD]),
                (user.UnhookWindowsHookEx, wintypes.BOOL, [ctypes.c_void_p]),
                (user.CallNextHookEx, result,
                 [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]),
                (user.GetKeyState, ctypes.c_short, [ctypes.c_int]),
                (user.MapVirtualKeyW, wintypes.UINT, [wintypes.UINT, wintypes.UINT]),
                (user.GetFocus, wintypes.HWND, []),
                (user.GetClassNameW, ctypes.c_int, [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]),
                (kernel.GetCurrentThreadId, wintypes.DWORD, [])):
            call.restype, call.argtypes = gives, takes

        def heard(code, key, flags):
            try:
                if (code == 0 and not flags & 0x80000000
                        and user.GetKeyState(0x11) < 0 and user.GetKeyState(0x12) >= 0):
                    sign = user.MapVirtualKeyW(key, 2)
                    typed = (key + 0x20 if key in (0x43, 0x53)
                             else sign if 33 <= sign <= 126 and not 65 <= sign <= 90
                             else 0)
                    at, name = user.GetFocus(), ctypes.create_unicode_buffer(64)
                    if (typed and at and user.GetClassNameW(at, name, 64)
                            and "HighGUI" in name.value):
                        _WINDOWS_KEYS["typed"].append((typed, CHAT_CMD_MASK | (
                            CHAT_SHIFT_MASK if user.GetKeyState(0x10) < 0 else 0)))
                        return 1
            except Exception:
                pass
            return user.CallNextHookEx(None, code, key, flags)

        _WINDOWS_KEYS["heard"] = kind(heard)
        hook = user.SetWindowsHookExW(2, _WINDOWS_KEYS["heard"], None, kernel.GetCurrentThreadId())
        if not hook:
            raise OSError("Windows did not take the key listener")
        _WINDOWS_KEYS["hook"] = hook
        atexit.register(lambda: user.UnhookWindowsHookEx(hook))
    except Exception as e:
        print(f"[app] Ctrl+C, Ctrl+S and Ctrl with a digit or sign are not heard: {e}")


def windows_keys_heard() -> list:
    """Windows: the keys the listener kept from OpenCV's window since the last look, as
    (key, modifiers) in the Mac's codes, oldest first. [] anywhere else."""
    typed = _WINDOWS_KEYS.get("typed")
    if not typed:
        return []
    heard = typed[:]
    del typed[:len(heard)]
    return heard


def key_is_down(vk) -> bool:
    """Windows: whether that key was down when the key just read was typed."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        return bool(ctypes.windll.user32.GetKeyState(vk) & 0x8000)
    except Exception:
        return False


def held_modifiers() -> int:
    """Windows: Shift, Ctrl (the Mac's Cmd) and Alt as they were when the key just read
    was typed, in the Mac's flags. Ctrl with Alt is AltGr, which types a sign: no flag.
    0 on Linux, where OpenCV's key codes carry no modifiers (see X11Keys)."""
    shift, ctrl, alt = key_is_down(0x10), key_is_down(0x11), key_is_down(0x12)
    return ((CHAT_SHIFT_MASK if shift else 0) | (CHAT_CMD_MASK if ctrl and not alt else 0)
            | ((1 << 19) if alt and not ctrl else 0))


def portable_key(key):
    """(key, modifiers) of one cv2.waitKeyEx answer off macOS, in the codes the app
    knows from the Mac: the arrows, Ctrl with a letter as Cmd, Shift. None for a key
    the app has no use for, such as Home, F5 or a Shift pressed alone."""
    arrows = {2490368: 63232, 2621440: 63233, 2424832: 63234, 2555904: 63235,
              65362: 63232, 65364: 63233, 65361: 63234, 65363: 63235}
    held = held_modifiers()
    if key in arrows:
        return arrows[key], held
    if key >= 0x10000 and not key & 0xFFFF:
        return None
    ctrl, low = bool(key & 0x40000), key & 0xFFFF
    if low in arrows:
        return arrows[low], held
    named = {65288: 8, 65293: 13, 65307: 27, 65421: 13, 65289: 9}
    if low in named:
        return named[low], held
    if low >= 0xFE00 or low == 0 or 28 <= low <= 31:
        return None
    if 1 <= low <= 26:
        real = {8: 0x08, 9: 0x09, 10: 0x0D, 13: 0x0D}.get(low)
        if real is None or (held & CHAT_CMD_MASK and not key_is_down(real)):
            return low + 96, held | CHAT_CMD_MASK
        return (13 if low == 10 else low), held
    if low == 127 and held & CHAT_CMD_MASK:
        return 8, held
    if ctrl:
        return low, held | CHAT_CMD_MASK
    return low, (held & ~CHAT_CMD_MASK) if low >= 32 else held


class X11Keys:
    """Linux: the keys typed in the app's window, read from the X server with Shift and Ctrl.

    OpenCV's window there hands on no key that is pressed together with Ctrl, and gives
    every letter as a small one, so Ctrl+V and capital letters never arrived. This asks
    the X server, on a connection of its own, for the key presses of the app's own
    window (same process, same title) and gives them as (key, modifiers) in the codes
    the app knows from the Mac. It never asks for the keys of another program's window."""

    SPECIAL = {0xFF52: 63232, 0xFF54: 63233, 0xFF51: 63234, 0xFF53: 63235,
               0xFF97: 63232, 0xFF99: 63233, 0xFF96: 63234, 0xFF98: 63235,
               0xFF0D: 13, 0xFF8D: 13, 0xFF08: 8, 0xFF1B: 27, 0xFF09: 9, 0xFE20: 9}

    def __init__(self, title):
        import atexit
        import ctypes
        from ctypes import POINTER, c_char_p, c_int, c_long, c_ubyte, c_uint, c_ulong, c_void_p
        self.ct, self.title, self.heard = ctypes, title, False
        self.tops, self.look_at, self.everywhere_at = [], 0.0, 0.0

        class KeyEvent(ctypes.Structure):
            _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int),
                        ("display", c_void_p), ("window", c_ulong), ("root", c_ulong),
                        ("subwindow", c_ulong), ("time", c_ulong), ("x", c_int), ("y", c_int),
                        ("x_root", c_int), ("y_root", c_int), ("state", c_uint),
                        ("keycode", c_uint), ("same_screen", c_int)]

        class Event(ctypes.Union):
            _fields_ = [("type", c_int), ("key", KeyEvent), ("pad", c_long * 24)]

        handler = ctypes.CFUNCTYPE(c_int, c_void_p, c_void_p)
        x = self.x = ctypes.CDLL("libX11.so.6")
        for name, result, args in (
                ("XInitThreads", c_int, []),
                ("XOpenDisplay", c_void_p, [c_char_p]),
                ("XDefaultRootWindow", c_ulong, [c_void_p]),
                ("XInternAtom", c_ulong, [c_void_p, c_char_p, c_int]),
                ("XGetWindowProperty", c_int, [c_void_p, c_ulong, c_ulong, c_long, c_long, c_int,
                                               c_ulong, POINTER(c_ulong), POINTER(c_int),
                                               POINTER(c_ulong), POINTER(c_ulong), POINTER(c_void_p)]),
                ("XQueryTree", c_int, [c_void_p, c_ulong, POINTER(c_ulong), POINTER(c_ulong),
                                       POINTER(c_void_p), POINTER(c_uint)]),
                ("XFree", c_int, [c_void_p]),
                ("XSelectInput", c_int, [c_void_p, c_ulong, c_long]),
                ("XPending", c_int, [c_void_p]),
                ("XNextEvent", c_int, [c_void_p, POINTER(Event)]),
                ("XLookupString", c_int, [POINTER(KeyEvent), c_char_p, c_int, POINTER(c_ulong),
                                          c_void_p]),
                ("XRefreshKeyboardMapping", c_int, [POINTER(Event)]),
                ("XkbKeycodeToKeysym", c_ulong, [c_void_p, c_ubyte, c_int, c_int]),
                ("XSetErrorHandler", c_void_p, [c_void_p])):
            fn = getattr(x, name)
            fn.restype, fn.argtypes = result, args
        x.XInitThreads()
        self.d = x.XOpenDisplay(None)
        if not self.d:
            raise OSError("no X display to read keys from")
        self.root = x.XDefaultRootWindow(self.d)
        self.wm_pid = x.XInternAtom(self.d, b"_NET_WM_PID", 0)
        self.net_name = x.XInternAtom(self.d, b"_NET_WM_NAME", 0)
        self.client_list = x.XInternAtom(self.d, b"_NET_CLIENT_LIST", 0)
        self.event = Event()

        def quiet(display, event):
            if display == self.d or self.before is None:
                return 0
            return self.before(display, event)

        self.before = None
        self.quiet = handler(quiet)
        self.before_at = x.XSetErrorHandler(ctypes.cast(self.quiet, c_void_p))
        self.before = handler(self.before_at) if self.before_at else None
        atexit.register(lambda: x.XSetErrorHandler(self.before_at))

    def _prop(self, w, atom, length=1024):
        """A window property: a list of numbers, bytes, or None when there is none."""
        ct = self.ct
        kind, fmt, n, left, data = ct.c_ulong(), ct.c_int(), ct.c_ulong(), ct.c_ulong(), ct.c_void_p()
        if self.x.XGetWindowProperty(self.d, w, atom, 0, length, 0, 0, ct.byref(kind), ct.byref(fmt),
                                     ct.byref(n), ct.byref(left), ct.byref(data)) != 0 or not data.value:
            return None
        try:
            if fmt.value == 32:
                return [int(v) for v in ct.cast(data, ct.POINTER(ct.c_ulong))[:n.value]]
            if fmt.value == 8:
                return ct.string_at(data, n.value)
            return None
        finally:
            self.x.XFree(data)

    def _inside(self, w):
        """The windows directly inside `w`; None when `w` is gone."""
        ct = self.ct
        root, parent, kids, n = ct.c_ulong(), ct.c_ulong(), ct.c_void_p(), ct.c_uint()
        if not self.x.XQueryTree(self.d, w, ct.byref(root), ct.byref(parent), ct.byref(kids),
                                 ct.byref(n)):
            return None
        if not kids.value:
            return []
        try:
            return [int(v) for v in ct.cast(kids, ct.POINTER(ct.c_ulong))[:n.value]]
        finally:
            self.x.XFree(kids)

    def _title(self, w) -> str:
        for atom in (self.net_name, 39):
            got = self._prop(w, atom)
            if isinstance(got, bytes) and got:
                return got.decode("utf-8", "replace")
        return ""

    def _look(self, everywhere):
        """Find the app's own windows and ask for the key presses in them and in
        everything inside them."""
        if everywhere:
            listed = self._prop(self.root, self.client_list, 4096)
            if not isinstance(listed, list) or not listed:
                listed = []
                for w in self._inside(self.root) or []:
                    listed.append(w)
                    listed.extend(self._inside(w) or [])
            me = os.getpid()
            self.tops = [w for w in listed
                         if self._prop(w, self.wm_pid) == [me] and self._title(w) == self.title]
        alive = []
        for top in self.tops:
            pending, seen = [(top, 0)], set()
            while pending:
                w, depth = pending.pop()
                kids = None if w in seen else self._inside(w)
                if kids is None:
                    continue
                seen.add(w)
                self.x.XSelectInput(self.d, w, 1)
                if depth < 6:
                    pending.extend((k, depth + 1) for k in kids)
            if top in seen:
                alive.append(top)
        self.tops = alive
        if not alive:
            self.heard = False

    def _key(self, e):
        ct = self.ct
        text, sym = ct.create_string_buffer(8), ct.c_ulong()
        n = self.x.XLookupString(ct.byref(e), text, 8, ct.byref(sym), None)
        ks, state = int(sym.value), int(e.state)
        ctrl, alt = bool(state & 4), bool(state & 8)
        mods = ((CHAT_SHIFT_MASK if state & 1 else 0) | (CHAT_CMD_MASK if ctrl else 0)
                | ((1 << 19) if alt else 0))
        if ks in self.SPECIAL:
            return self.SPECIAL[ks], mods
        if ctrl:
            if not 32 <= ks < 127:
                ks = next((k for k in (int(self.x.XkbKeycodeToKeysym(self.d, e.keycode, group, 0))
                                       for group in range(4)) if 32 <= k < 127), 0)
            return (ord(chr(ks).lower()), mods) if 32 <= ks < 127 else None
        if n == 1 and 32 <= text.raw[0] < 127:
            return text.raw[0], mods
        return None

    def read(self):
        """The keys typed since the last call; None as long as no key press has been
        heard this way (the app then goes by OpenCV's keys, as before)."""
        now = time.time()
        if now >= self.look_at:
            everywhere = not self.tops or now >= self.everywhere_at
            if everywhere:
                self.everywhere_at = now + 10.0
            self._look(everywhere)
            self.look_at = now + (2.0 if self.tops else 1.0)
        ct, out = self.ct, []
        while self.x.XPending(self.d) > 0:
            self.x.XNextEvent(self.d, ct.byref(self.event))
            if self.event.type == 34:
                self.x.XRefreshKeyboardMapping(ct.byref(self.event))
            elif self.event.type == 2:
                self.heard = True
                key = self._key(self.event.key)
                if key is not None:
                    out.append(key)
        return out if self.heard and self.tops else None


_X11_KEYS = {"tried": False, "reader": None, "late": (-1, 0.0)}


def linux_keys(title, own):
    """The keys of this round on Linux: the X server's (see X11Keys) once a key has been
    heard that way, else OpenCV's `own`."""
    box = _X11_KEYS
    if not box["tried"]:
        box["tried"] = True
        try:
            box["reader"] = X11Keys(title)
        except Exception as e:
            print(f"[app] keys are read from the window only: {e}")
    reader = box["reader"]
    if reader is None:
        return own
    try:
        typed = reader.read()
    except Exception as e:
        print(f"[app] keys are read from the window only from now on: {e}")
        box["reader"] = None
        return own
    now = time.time()
    if typed is None:
        if own:
            box["late"] = (own[-1][0], now)
        return own
    same = lambda k: k + 32 if 65 <= k <= 90 else k
    last, at = box["late"]
    if typed and now - at < 0.3 and same(typed[0][0]) == same(last):
        typed = typed[1:]
    box["late"] = (-1, 0.0)
    return typed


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

edit("keys", '''        k = cv2.waitKeyEx(max(1, int(timeout * 1000)))
        while k not in (-1, 255):
            keys.append((k, current_modifiers()))
            k = poll_key()
        return {NSEVENT_TYPE_KEYDOWN} if keys else set()
''', '''        if sys.platform == "win32" and not _WINDOWS_KEYS:
            windows_keys_first()
        k = cv2.waitKeyEx(max(1, int(timeout * 1000)))
        own = windows_keys_heard()
        while k not in (-1, 255):
            got = (k, current_modifiers()) if sys.platform == "darwin" else portable_key(k)
            if got is not None:
                own.append(got)
            k = poll_key()
            own.extend(windows_keys_heard())
        keys.extend(linux_keys(WINDOW_NAME, own) if sys.platform.startswith("linux") else own)
        return {NSEVENT_TYPE_KEYDOWN} if keys else set()
''')

edit("the key field's hint", '''                             "Paste the API key here (Cmd+V), then Save key", mouse)
''', '''                             "Paste the API key here (Cmd+V), then Save key" if sys.platform == "darwin"
                             else "Paste the API key here (Ctrl+V), then Save key", mouse)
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
