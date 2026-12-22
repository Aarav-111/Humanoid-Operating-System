"""Real key presses, typed into a window named like HOS Pro's: do they reach the app's key pump
as the right keys, with Shift and Ctrl? Does the clipboard give back what the app copied, does
another program see exactly that, and does the app read what another program copied?
Run with the app's own Python, on a machine with a screen. Linux: needs xdotool; with xsel there,
it is the other program."""
import importlib.util, os, re, shutil, subprocess, sys, threading, time

app = os.path.abspath(sys.argv[1])
home = os.path.abspath("keys-home")
shutil.rmtree(home, ignore_errors=True)
os.makedirs(home)
shutil.copy(os.path.join(app, "S-Pro-SRC.py"), home)
shutil.copytree(os.path.join(app, "data"), os.path.join(home, "HOS Pro data"))
os.environ["HOS_PRO_NO_VENV"] = "1"
spec = importlib.util.spec_from_file_location("hos_pro", os.path.join(home, "S-Pro-SRC.py"))
m = importlib.util.module_from_spec(spec)
sys.modules["hos_pro"] = m
spec.loader.exec_module(m)
import cv2, numpy as np

CMD, SHIFT = m.CHAT_CMD_MASK, m.CHAT_SHIFT_MASK
win = sys.platform == "win32"
bad = []
stuck = threading.Timer(420, lambda: (print("KEYS: the check did not finish in 7 minutes", flush=True), os._exit(7)))
stuck.daemon = True
stuck.start()
cv2.namedWindow(m.WINDOW_NAME, cv2.WINDOW_NORMAL | cv2.WINDOW_FREERATIO | cv2.WINDOW_GUI_NORMAL)
cv2.resizeWindow(m.WINDOW_NAME, 900, 600)
cv2.imshow(m.WINDOW_NAME, np.full((600, 900, 3), 235, np.uint8))


def pump(seconds):
    got, end = [], time.time() + seconds
    while time.time() < end:
        m.pump_events(got, 0.02)
    return got


plain = []
if not win:
    kinds = os.path.join(os.path.dirname(cv2.__file__), "qt", "plugins", "platforms")
    print("window systems the Qt inside the app can use:",
          " ".join(sorted(os.listdir(kinds))) if os.path.isdir(kinds) else "none found in " + kinds)
    m._X11_KEYS.update(tried=True, reader=None)
    heard_by = m.linux_keys

    def listen(title, own):
        plain.extend(own)
        return heard_by(title, own)

    m.linux_keys = listen


def xdo(*args):
    try:
        done = subprocess.run(["xdotool", *args], capture_output=True, text=True, timeout=30)
        return done.stdout.strip() or done.stderr.strip()
    except subprocess.TimeoutExpired:
        return "(xdotool took too long)"


pump(3.0)
if win:
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    u.FindWindowW.restype = ctypes.c_void_p
    u.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    u.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.RECT)]
    u.GetForegroundWindow.restype = ctypes.c_void_p
    hwnd = u.FindWindowW(None, m.WINDOW_NAME)
    box = wintypes.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(box))
    u.SetCursorPos((box.left + box.right) // 2, (box.top + box.bottom) // 2)
    u.mouse_event(2, 0, 0, 0, 0)
    u.mouse_event(4, 0, 0, 0, 0)
    pump(1.0)
    print("window:", hwnd, (box.left, box.top, box.right, box.bottom), "| in front:", u.GetForegroundWindow() == hwnd)

    def press(vk, *held, extended=False):
        for h in held:
            u.keybd_event(h, 0, 0, 0)
        u.keybd_event(vk, 0, 1 if extended else 0, 0)
        u.keybd_event(vk, 0, (1 if extended else 0) | 2, 0)
        for h in reversed(held):
            u.keybd_event(h, 0, 2, 0)
        time.sleep(0.05)

    SH, CT = 0x10, 0x11
    own_windows = []

    def close_own_windows():
        """A save window of OpenCV would stop everything: note it and close it."""
        u.FindWindowExW.restype = ctypes.c_void_p
        u.FindWindowExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
        u.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
        u.PostMessageW.argtypes = [ctypes.c_void_p, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        while True:
            found = None
            while True:
                found = u.FindWindowExW(None, found, "#32770", None)
                if not found:
                    break
                owner = wintypes.DWORD()
                u.GetWindowThreadProcessId(found, ctypes.byref(owner))
                if owner.value == os.getpid():
                    if found in own_windows:
                        u.PostMessageW(found, 0x0111, 2, 0)
                    own_windows.append(found)
                    u.PostMessageW(found, 0x0010, 0, 0)
            time.sleep(0.3)

    threading.Thread(target=close_own_windows, daemon=True).start()

    def by_itself(seconds):
        got, end = [], time.time() + seconds
        while time.time() < end:
            k = cv2.waitKeyEx(20)
            while k not in (-1, 255):
                got.append(chr(k) if 32 <= k < 127 else str(k))
                k = cv2.pollKey()
        return " ".join(got) or "nothing"

    listener = m._WINDOWS_KEYS.get("hook")
    print("key listener for Ctrl+C and Ctrl+S:", "on" if listener else "NOT ON")
    if not listener:
        bad.append("the key listener is not on")
    else:
        u.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
        u.UnhookWindowsHookEx(listener)
        m.copy_to_clipboard("copied before")
        press(0x43, CT)
        arrived = by_itself(0.8)
        print("OpenCV's window by itself (no key listener, as in HOS X for Windows): Ctrl+C -> arrived:", arrived,
              "| text on the clipboard afterwards:", ascii(m.clipboard_text()))
        alone = []
        for name, vk in (("Ctrl+1", 0x31), ("Ctrl+=", 0xBB), ("Ctrl+[", 0xDB), ("Ctrl+a", 0x41)):
            press(vk, CT)
            alone.append(f"{name} -> {by_itself(0.5)}")
        print("OpenCV's window by itself, one key at a time:", "; ".join(alone))
        m._WINDOWS_KEYS.clear()
        pump(0.5)
        print("key listener back on:", bool(m._WINDOWS_KEYS.get("hook")))
    m.copy_to_clipboard("copied before")
    for ch in "Hello World!":
        if ch == "!":
            press(0x31, SH)
        elif ch == " ":
            press(0x20)
        elif ch.isupper():
            press(ord(ch), SH)
        else:
            press(ord(ch.upper()))
    press(0x56, CT)
    for vk in (0x26, 0x28, 0x25, 0x27):
        press(vk, extended=True)
    press(0x0D)
    press(0x0D, SH)
    press(0x08)
    press(0x1B)
    press(0x09)
    press(0x41, CT)
    press(0x56, CT, SH)
    press(0x2E, extended=True)
    press(0x24, extended=True)
    press(0x4A, CT)
    press(0x0D, CT)
    press(0x08, CT)
    press(0x43, CT)
    press(0x53, CT)
    press(0x31, CT)
    press(0xBB, CT)
    press(0xDB, CT)
    press(0x58)
    press(0xBD, CT)
    press(0x59)
else:
    ids = xdo("search", "--onlyvisible", "--name", "^" + m.WINDOW_NAME + "$").split()
    print("windows named", m.WINDOW_NAME + ":", ids, "| window manager:", xdo("getactivewindow") or "none")
    if ids:
        print("activate:", xdo("windowactivate", "--sync", ids[0]) or "done")
        xdo("windowfocus", ids[0])
        xdo("mousemove", "--window", ids[0], "200", "200")
    pump(1.0)

    def by_itself(seconds):
        """What OpenCV's window hands on with no key reader, read the way the app reads it."""
        got, end = [], time.time() + seconds
        while time.time() < end:
            k = cv2.waitKeyEx(20)
            while k not in (-1, 255):
                got.append(chr(k) if 32 <= k < 127 else str(k))
                k = cv2.pollKey()
        return " ".join(got) or "nothing"

    alone = []
    for name, keys in (("A", "shift+a"), ("b", "b"), ("1", "1"), ("!", "shift+1"), ("Ctrl+v", "ctrl+v"),
                       ("Enter", "Return"), ("Shift+Enter", "shift+Return"), ("Up", "Up")):
        xdo("key", keys)
        alone.append(f"{name} -> {by_itself(0.5)}")
    print("OpenCV's window by itself (no key reader, as in HOS X for Linux), one key at a time:", "; ".join(alone))
    xdo("type", "--delay", "60", "abc")
    print("OpenCV's window by itself, a b c typed before the app looks:", by_itself(0.6))
    del plain[:]
    m._X11_KEYS.update(tried=False, reader=None, late=(-1, 0.0))
    pump(3.0)
    m.copy_to_clipboard("copied before")
    xdo("type", "--delay", "60", "Hello World!")
    xdo("key", "--delay", "60", "ctrl+v", "Up", "Down", "Left", "Right", "Return", "shift+Return", "BackSpace",
        "Escape", "Tab", "ctrl+a", "ctrl+shift+v", "Delete", "Home", "ctrl+j", "ctrl+Return", "ctrl+BackSpace",
        "ctrl+c", "ctrl+s", "ctrl+1", "ctrl+equal", "ctrl+bracketleft", "x", "ctrl+minus", "y")
got = pump(2.5)
kept = m.clipboard_text()
print("text on the clipboard after Ctrl+C and Ctrl+S were typed:", ascii(kept), "OK" if kept == "copied before" else "PROBLEM")
if kept != "copied before":
    bad.append("the window changed the clipboard on Ctrl+C")
if win and own_windows:
    print("a window of OpenCV's own opened on Ctrl+S, and was closed:", len(set(own_windows)))
    bad.append("OpenCV's save window opened")
other_layout = None
if not win and shutil.which("setxkbmap"):
    said = subprocess.run(["setxkbmap", "-layout", "ru,us"], capture_output=True, text=True, timeout=30)
    pump(1.0)
    xdo("keydown", "Control_L")
    xdo("key", "55")
    xdo("keyup", "Control_L")
    other_layout = pump(1.5)
    subprocess.run(["setxkbmap", "-layout", "us"], capture_output=True, text=True, timeout=30)
    pump(0.5)
    print("Ctrl with the V key while the Russian layout is on:", " ".join(
        ("Ctrl+" if mods & CMD else "") + (chr(k) if 32 <= k < 127 else str(k)) for k, mods in other_layout) or "nothing",
        ("| setxkbmap: " + (said.stderr.strip() or said.stdout.strip())) if said.returncode else "")
    if said.returncode == 0 and [(k, bool(mods & CMD)) for k, mods in other_layout] != [(118, True)]:
        bad.append("Ctrl+V under another keyboard layout")
elif not win:
    print("setxkbmap is not installed: Ctrl+V under another keyboard layout was not tried")

want = [(ord(c), False, None) for c in "Hello World!"] + [
    (118, True, None), (63232, False, None), (63233, False, None), (63234, False, None), (63235, False, None),
    (13, False, False), (13, False, True), (8, False, None), (27, False, None), (9, False, None),
    (97, True, None), (118, True, None), (106, True, None), (13, True, None), (8, True, None),
    (99, True, None), (115, True, None), (49, True, None), (61, True, None), (91, True, None),
    (120, False, None), (45, True, None), (121, False, None)]
names = {63232: "Up", 63233: "Down", 63234: "Left", 63235: "Right", 13: "Enter", 8: "Backspace", 27: "Esc", 9: "Tab"}


def show(key, cmd, shift):
    return ("Ctrl+" if cmd else "") + ("Shift+" if shift else "") + (names.get(key) or (chr(key) if 32 <= key < 127 else str(key)))


seen = [(k, bool(mods & CMD), bool(mods & SHIFT)) for k, mods in got]
print("typed:  ", " ".join(show(k, c, s) for k, c, s in want))
print("arrived:", " ".join(show(k, c, s and not 32 <= k < 127) for k, c, s in seen))
same = len(seen) == len(want) and all(k == wk and c == wc and (ws is None or s == ws)
                                      for (k, c, s), (wk, wc, ws) in zip(seen, want))
if not same:
    bad.append("keys")
if not win:
    print("with the key reader on, OpenCV's window still passed on:", " ".join(show(k, bool(mods & CMD), bool(mods & SHIFT)) for k, mods in plain) or "nothing")
    reader = m._X11_KEYS["reader"]
    print("keys came from the X server itself:", bool(reader is not None and reader.heard),
          "| the app's windows found:", len(reader.tops) if reader is not None else 0)
    if reader is None or not reader.heard:
        bad.append("the X server's keys were not used")

QUIET = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
other = "PowerShell" if win else ("xsel" if shutil.which("xsel") else "")


def units(text):
    data = text.encode("utf-16-le")
    return [data[i] | data[i + 1] << 8 for i in range(0, len(data), 2)]


def other_sees():
    """The clipboard as another program finds it: UTF-16 numbers on Windows, text on Linux."""
    if win:
        done = subprocess.run(["powershell", "-NoProfile", "-Command",
                               "$t = Get-Clipboard -Raw; if ($null -ne $t) { [Console]::Out.Write((($t.ToCharArray() | "
                               "ForEach-Object { [int]$_ }) -join ' ')) }"], capture_output=True, text=True, timeout=120)
        return [int(n) for n in re.findall(r"\d+", done.stdout)]
    return subprocess.run(["xsel", "--clipboard", "--output"], capture_output=True, timeout=30).stdout.decode("utf-8", "replace")


def other_copies(text):
    if win:
        numbers = ",".join(str(n) for n in units(text.replace("\n", "\r\n")))
        subprocess.run(["powershell", "-NoProfile", "-Command", f"Set-Clipboard -Value (-join [char[]]({numbers}))"],
                       timeout=120, **QUIET)
    else:
        subprocess.run(["xsel", "--clipboard", "--input"], input=text.encode("utf-8"), timeout=30, **QUIET)


words = ("HOS Pro Key-Test 123", "Key_Test-0123456789abcXYZ", "Gr\u00fc\u00dfe \u2713 \u673a\u5668\u4eba", "two\nlines")
for word in words:
    took = m.copy_to_clipboard(word)
    time.sleep(0.6)
    back = m.clipboard_text()
    print("clipboard:", ascii(word), "->", ascii(back), "OK" if took and back == word else "PROBLEM")
    if not took or back != word:
        bad.append("clipboard")
    if other:
        seen, right = other_sees(), (units(word.replace("\n", "\r\n")) if win else word)
        print("   ", other, "sees:", "the same" if seen == right else f"{ascii(seen)} in place of {ascii(right)}")
        if seen != right:
            bad.append("what the app copied, seen by another program")
if other:
    for word in words:
        other_copies(word)
        time.sleep(0.6)
        back = m.clipboard_text()
        print("copied by", other + ":", ascii(word), "-> the app reads", ascii(back), "OK" if back == word else "PROBLEM")
        if back != word:
            bad.append("what another program copied")
else:
    print("no other program to compare the clipboard with (xsel is not installed)")
if win and m._WINDOWS_KEYS.get("hook"):
    u.SetCursorPos((box.left + box.right) // 2, (box.top + box.bottom) // 2)
    u.mouse_event(2, 0, 0, 0, 0)
    u.mouse_event(4, 0, 0, 0, 0)
    pump(1.0)
    if u.GetForegroundWindow() != hwnd:
        print("OpenCV's window by itself: Ctrl+S was not tried, the window is not in front any more")
    else:
        before = len(own_windows)
        give_up = threading.Timer(30, lambda: (
            print("OpenCV's window by itself (no key listener, as in HOS X for Windows): Ctrl+S -> a window opened "
                  "and did not close; the check ends here", flush=True),
            print("KEYS:", "ALL OK" if not bad else f"PROBLEMS {bad}", flush=True), os._exit(1 if bad else 0)))
        give_up.daemon = True
        give_up.start()
        u.UnhookWindowsHookEx(m._WINDOWS_KEYS["hook"])
        press(0x53, CT)
        arrived = by_itself(2.0)
        give_up.cancel()
        print("OpenCV's window by itself (no key listener, as in HOS X for Windows): Ctrl+S -> arrived:", arrived,
              "| a save window of OpenCV's own opened:", "yes, and was closed" if len(own_windows) > before else "no")
cv2.destroyAllWindows()
shutil.rmtree(home, ignore_errors=True)
print("KEYS:", "ALL OK" if not bad else f"PROBLEMS {bad}")
sys.exit(1 if bad else 0)
