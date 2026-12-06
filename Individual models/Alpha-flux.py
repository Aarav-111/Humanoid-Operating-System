#!/usr/bin/env python3
"""Alpha-Flux - open a webcam (you pick which one) and see, for every object
on the board, whether it is FLAT, SLIGHTLY NOT FLAT or NOT FLAT.

Run (from the repo's "Individual models" folder):
       python Alpha-flux.py                              # window, pick a camera
       python Alpha-flux.py --image photo.png            # a photo instead
       python Alpha-flux.py --image photo.png --no-window [--out marked.png]
       python Alpha-flux.py --camera 0 --no-window       # one camera frame
If an Other/.venv exists next to this file it restarts in that Python,
otherwise it runs in the Python that started it.

Data dir = $HOS_DATA_DIR, else <this folder>/Other/S1-data, else
<this folder>/../Other/S1-data (same search as Vision-AI.py). Models:
  <data dir>/Depth AI/Depth-Anything-V2-Base-hf   (Hugging Face
      depth-anything/Depth-Anything-V2-Base-hf)
  <data dir>/Vision AI/FastSAM-s.pt               (ultralytics FastSAM-s.pt)
Either one is downloaded once into those folders when missing.
No OpenAI key is used. (The other standalone files read it from
<data dir>/openai.txt first, then $OPENAI_API_KEY, as HOS X does.)

How it decides (the same test as HOS X's Alpha-Flux, S(x)-SRC.py):
  1. Depth Anything V2 Base (Other/S1-data/Depth AI) turns the picture into heights.
  2. The board's own tilt (a plane through everything that is not an object) is
     taken out.
  3. Each object's middle (its rim left out) has its own plane taken out too.
     relief = how far its top bumps above its median, as a share of its height
     tilt   = how much that plane rises across the object, same share
  Drag a square on the picture to judge only that part ("Whole board" or a
  right-click goes back to everything).
  4. FLAT                 relief < 0.07 and tilt < 0.30
     SLIGHTLY NOT FLAT    relief < 0.10 and tilt < 0.45
     NOT FLAT             anything more
Objects come from HOS X's Vision AI model (FastSAM, in Other/S1-data/Vision AI).
"""
import argparse
import os
import sys

# Always run inside HOS's own Python environment (it has torch, transformers,
# opencv): if this was started with another Python (the IDE's Run button, say),
# start again with Other/.venv.
_VENV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Other", ".venv", "bin", "python")
if (__name__ == "__main__" and os.path.exists(_VENV) and not os.environ.get("ALPHAFLUX_NO_VENV")
        and os.path.realpath(sys.prefix) != os.path.realpath(os.path.dirname(os.path.dirname(_VENV)))):
    os.execv(_VENV, [_VENV, os.path.abspath(__file__)] + sys.argv[1:])

import threading
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))


def find_data_dir():
    env = os.environ.get("HOS_DATA_DIR", "").strip()
    if env:
        return env
    for cand in (os.path.join(HERE, "Other", "S1-data"),
                 os.path.join(HERE, "..", "Other", "S1-data")):
        if os.path.isdir(cand):
            return os.path.normpath(cand)
    return os.path.normpath(os.path.join(HERE, "..", "Other", "S1-data"))


DATA_DIR = find_data_dir()
DEPTH_REPO = "depth-anything/Depth-Anything-V2-Base-hf"
MODEL_DIR = os.path.join(DATA_DIR, "Depth AI", "Depth-Anything-V2-Base-hf")

FLAT_RELIEF, FLAT_TILT = 0.07, 0.30
SLIGHT_RELIEF, SLIGHT_TILT = 0.10, 0.45
EDGE_PX = 7
LOCAL_PX = 9
HEAT_TILT = 0.12             # how much an object's tilt warms its colour
HEAT_MAX = 0.20              # unevenness drawn as the hottest red
REF_SIDE = 1400
MIN_AREA = 0.003            # of the picture; smaller blobs are specks

FLAT, SLIGHT, NOT_FLAT = "FLAT", "SLIGHTLY NOT FLAT", "NOT FLAT"
COLOURS = {FLAT: (76, 199, 100), SLIGHT: (40, 200, 240), NOT_FLAT: (80, 80, 240)}  # BGR


# ------------------------------------------------------------------ the test
def find_masks_colour(bgr):
    """Objects = what differs in colour from the board, as one whole piece:
    - the board's colour is the middle of the picture (robust median);
    - anything off that colour is a candidate; holes are filled (a plate's
      silver middle is part of the plate);
    - pieces touching the picture's edge are the room, the gantry, the
      rails -- not objects; so are tiny specks and giant areas."""
    h, w = bgr.shape[:2]
    lab = cv2.GaussianBlur(cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32), (0, 0), 3)
    mid = lab[int(h * .2):int(h * .8), int(w * .25):int(w * .65)].reshape(-1, 3)
    board = np.median(mid, axis=0)
    wgt = np.array([0.6, 1.0, 1.0], np.float32)          # colour counts more than light
    dist = np.sqrt((((lab - board) * wgt) ** 2).sum(axis=2))
    dmid = np.sqrt((((mid - board) * wgt) ** 2).sum(axis=1))
    mad = float(np.median(np.abs(dmid - np.median(dmid)))) * 1.4826
    thr = max(10.0, float(np.median(dmid)) + 6 * mad)
    binary = (dist > thr).astype(np.uint8) * 255
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN,
                              cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE,
                              cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21)))
    cnts, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    masks = []
    for c in cnts:
        area = cv2.contourArea(c)
        x, y, bw, bh = cv2.boundingRect(c)
        if area < MIN_AREA * h * w or area > 0.4 * h * w:
            continue
        if x <= 2 or y <= 2 or x + bw >= w - 2 or y + bh >= h - 2:
            continue                                     # touches the edge: not an object
        m = np.zeros((h, w), np.uint8)
        cv2.drawContours(m, [c], -1, 255, thickness=cv2.FILLED)
        masks.append(m)
    return masks


FASTSAM_PATH = os.path.join(DATA_DIR, "Vision AI", "FastSAM-s.pt")
_SEG = {}


def ensure_fastsam(weights=FASTSAM_PATH):
    """FastSAM-s.pt at `weights`, downloaded there first when missing."""
    if os.path.exists(weights):
        return weights
    os.makedirs(os.path.dirname(os.path.abspath(weights)), exist_ok=True)
    print(f"[alphaflux] FastSAM-s.pt not found - downloading it to {weights}")
    from ultralytics.utils.downloads import attempt_download_asset
    got = attempt_download_asset("FastSAM-s.pt")
    if os.path.abspath(got) != os.path.abspath(weights):
        import shutil
        shutil.move(got, weights)
    return weights


def ensure_depth_model(model_dir=MODEL_DIR):
    """Depth Anything V2 Base in `model_dir`, downloaded there when missing."""
    if os.path.isfile(os.path.join(model_dir, "model.safetensors")):
        return model_dir
    os.makedirs(model_dir, exist_ok=True)
    print(f"[alphaflux] Depth Anything V2 Base not found - downloading {DEPTH_REPO} "
          f"to {model_dir}")
    from huggingface_hub import snapshot_download
    snapshot_download(DEPTH_REPO, local_dir=model_dir)
    if not os.path.isfile(os.path.join(model_dir, "model.safetensors")):
        raise SystemExit(f"Depth model download failed: nothing in {model_dir}")
    return model_dir


def find_masks(bgr):
    """The objects, found the way HOS X's Vision AI finds them (FastSAM): every
    outline, minus what touches the picture's edge (room, gantry, rails),
    specks, giant areas, and pieces that lie inside a bigger object (its
    parts). Falls back to the colour finder when FastSAM is not available."""
    h, w = bgr.shape[:2]
    try:
        if "model" not in _SEG:
            from ultralytics import FastSAM
            _SEG["model"] = FastSAM(ensure_fastsam())
        out = _SEG["model"](bgr, imgsz=640, conf=0.25, iou=0.7, retina_masks=True,
                            verbose=False)[0]
        raw = out.masks.data.cpu().numpy() if out.masks is not None else []
    except Exception as e:
        print(f"[alphaflux] FastSAM unavailable ({e}); using colour")
        return find_masks_colour(bgr)
    cand = []
    for m in raw:
        m = cv2.resize((m > 0.5).astype(np.uint8) * 255, (w, h), interpolation=cv2.INTER_NEAREST)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not cnts:
            continue
        c = max(cnts, key=cv2.contourArea)
        area = cv2.contourArea(c)
        x, y, bw, bh = cv2.boundingRect(c)
        if area < MIN_AREA * h * w or area > 0.25 * h * w:
            continue
        if x <= 3 or y <= 3 or x + bw >= w - 3 or y + bh >= h - 3:
            continue                                     # touches the edge: not an object
        f = np.zeros((h, w), np.uint8)
        cv2.drawContours(f, [c], -1, 255, thickness=cv2.FILLED)
        cand.append((area, f))
    # the board's own area: two long upright rails (the gantry frame) mark its
    # left and right sides; the robot's carriage and braces sit in the top and
    # bottom margins. Without rails the whole picture counts.
    rails_l, rails_r, rails = [], [], []
    for area, f in cand:
        x, y, bw, bh = cv2.boundingRect(f)
        if bh > 0.5 * h and bh > 5 * bw:
            rails.append(f)
            (rails_l if x + bw / 2 < w / 2 else rails_r).append((x, x + bw))
    x_lo = max((r1 for _, r1 in rails_l), default=0)
    x_hi = min((r0 for r0, _ in rails_r), default=w)
    if rails_l and rails_r:
        cand = [(a_, f) for a_, f in cand if not any(f is r for r in rails)]
    inside = []
    for area, f in cand:
        x, y, bw, bh = cv2.boundingRect(f)
        if x < x_lo or x + bw > x_hi or y < 0.08 * h or y + bh > 0.92 * h:
            continue
        inside.append((area, f))
    cand = inside
    cand.sort(key=lambda t: -t[0])
    keep = []
    for area, f in cand:
        if any(cv2.countNonZero(cv2.bitwise_and(f, k)) > 0.7 * area for k in keep):
            continue                                     # a part of a bigger object
        keep.append(f)
    return keep


def verdict_word(relief, tilt):
    if relief < FLAT_RELIEF and tilt < FLAT_TILT:
        return FLAT
    if relief < SLIGHT_RELIEF and tilt < SLIGHT_TILT:
        return SLIGHT
    return NOT_FLAT


def judge(depth, masks, exclude=()):
    """-> [{"word", "relief", "tilt", "inside": (x, y) in the picture's pixels}]"""
    depth = np.asarray(depth, np.float32)
    h0, w0 = depth.shape[:2]
    f = REF_SIDE / float(max(h0, w0))
    size = (max(8, int(round(w0 * f))), max(8, int(round(h0 * f))))
    depth = cv2.resize(depth, size, interpolation=cv2.INTER_CUBIC)
    masks = [cv2.resize(m, size, interpolation=cv2.INTER_NEAREST) for m in masks]
    h, w = depth.shape
    allm = np.zeros((h, w), np.uint8)
    for m in list(masks) + [cv2.resize(e, size, interpolation=cv2.INTER_NEAREST) for e in exclude]:
        allm |= m
    ys, xs = np.where(cv2.dilate(allm, np.ones((25, 25), np.uint8)) == 0)
    sigma = 0.0
    if len(xs) < 100:
        height = depth - float(depth.min())
    else:
        # the board's plane, robustly: rails, the room and anything else that is
        # not the board are outliers and are dropped, a few rounds over
        step = max(1, len(xs) // 20000)
        xs, ys = xs[::step], ys[::step]
        A0 = np.c_[xs, ys, np.ones_like(xs)].astype(np.float32)
        z = depth[ys, xs]
        keep = np.ones(len(z), bool)
        for _ in range(5):
            coef = np.linalg.lstsq(A0[keep], z[keep], rcond=None)[0]
            res0 = z - A0 @ coef
            mad = float(np.median(np.abs(res0[keep] - np.median(res0[keep])))) * 1.4826 + 1e-9
            nk = np.abs(res0) < 2.5 * mad
            if nk.sum() < 100:
                break
            keep = nk
        gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
        height = depth - (coef[0] * gx + coef[1] * gy + coef[2])
        sigma = mad
    height = cv2.GaussianBlur(height, (0, 0), 3)
    k = np.ones((2 * EDGE_PX + 1, 2 * EDGE_PX + 1), np.uint8)
    lk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (LOCAL_PX, LOCAL_PX))
    hs = cv2.GaussianBlur(height, (0, 0), 6)
    gx_ = cv2.Sobel(hs, cv2.CV_32F, 1, 0, ksize=3) / 8.0
    gy_ = cv2.Sobel(hs, cv2.CV_32F, 0, 1, ksize=3) / 8.0
    local_range = np.hypot(gx_, gy_) * LOCAL_PX      # slope x window: noise-steady
    out = []
    num = np.zeros((h, w), np.float32)      # thermal picture: unevenness x weight
    den = np.zeros((h, w), np.float32)
    inmask = np.zeros((h, w), np.uint8)
    for m in masks:
        core = cv2.erode(m, k)
        if cv2.countNonZero(core) < 50:
            core = m
        yy, xx = np.where(core > 0)
        if len(xx) < 10:
            out.append({"word": FLAT, "relief": 0.0, "tilt": 0.0, "inside": (0, 0)})
            continue
        v = height[yy, xx]
        # (a square on the bare board has ~0 height: floor it, so it reads as noise-free)
        base = max(abs(float(np.percentile(v, 50))), 3 * sigma, 1e-6)
        A = np.c_[xx, yy, np.ones_like(xx)].astype(np.float32)
        s = max(1, len(v) // 50000)
        coef = np.linalg.lstsq(A[::s], v[::s], rcond=None)[0]
        plane = A @ coef
        tilt = float((np.percentile(plane, 97) - np.percentile(plane, 3)) / base)
        relief = float((np.percentile(v - plane, 97) - np.percentile(v - plane, 50)) / base)
        # per pixel: how far it sits from its object's own plane, plus the
        # plane's own tilt (the model smears edges: the outer 3 px are left out)
        px = cv2.erode(m, np.ones((7, 7), np.uint8))
        py, pxx = np.where(px > 0)
        # local flatness: a pixel is flat when its small neighbourhood is level,
        # whatever its height (a plate's floor and its rim are both flat; only
        # the slope between them is not)
        hv = local_range[py, pxx] / base
        num[py, pxx] = hv
        den[py, pxx] = 1.0
        inmask |= px
        n = max(1, len(hv))
        share = {FLAT: float((hv < FLAT_RELIEF).sum()) / n,
                 SLIGHT: float(((hv >= FLAT_RELIEF) & (hv < SLIGHT_RELIEF)).sum()) / n,
                 NOT_FLAT: float((hv >= SLIGHT_RELIEF).sum()) / n}
        _, _, _, inside = cv2.minMaxLoc(cv2.distanceTransform(m, cv2.DIST_L2, 5))
        out.append({"word": verdict_word(relief, tilt), "relief": relief, "tilt": tilt,
                    "share": share,
                    "bare": abs(float(np.percentile(v, 50))) < 3 * sigma,
                    "inside": (inside[0] / f, inside[1] / f)})
    heat = cv2.GaussianBlur(num, (0, 0), 3.0)       # pixel by pixel; just de-noised
    heat = cv2.resize(heat, (w0, h0), interpolation=cv2.INTER_LINEAR)
    inm = cv2.resize(inmask, (w0, h0), interpolation=cv2.INTER_NEAREST)
    for r in out:
        r["heat_all"] = (heat, inm)
    return out


# ------------------------------------------------------------------ the model
class DepthModel:
    def __init__(self):
        import torch
        from transformers import AutoImageProcessor, AutoModelForDepthEstimation
        ensure_depth_model()
        self.torch = torch
        self.processor = AutoImageProcessor.from_pretrained(MODEL_DIR, local_files_only=True)
        self.model = AutoModelForDepthEstimation.from_pretrained(
            MODEL_DIR, local_files_only=True).eval()
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"
        self.model.to(self.device)

    def __call__(self, bgr):
        from PIL import Image
        rgb = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
        try:
            inputs = self.processor(images=rgb, return_tensors="pt").to(self.device)
            with self.torch.no_grad():
                out = self.model(**inputs).predicted_depth
        except Exception:
            if self.device == "cpu":
                raise
            self.device = "cpu"
            self.model.to("cpu")
            return self(bgr)
        d = out.squeeze().float().cpu().numpy().astype(np.float32)
        return cv2.resize(d, (bgr.shape[1], bgr.shape[0]), interpolation=cv2.INTER_CUBIC)


def analyse(model, bgr, roi=None):
    """Whole board, or only the square `roi` = (x0, y0, x1, y1) in picture
    pixels: then just that square is judged (as one patch of whatever lies
    there), with the other objects kept out of the board's tilt."""
    others = find_masks(bgr)
    if roi is not None:
        x0, y0, x1, y1 = roi
        m = np.zeros(bgr.shape[:2], np.uint8)
        m[y0:y1, x0:x1] = 255
        res = judge(model(bgr), [m], exclude=others)
        cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        res[0]["contour"] = cnts[0]
        res[0]["n"] = 1
        res[0]["square"] = True
        res[0]["inside"] = ((x0 + x1) / 2, (y0 + y1) / 2)
        return res
    masks = others
    if not masks:
        return []
    res = judge(model(bgr), masks)
    for r, m in zip(res, masks):
        cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        r["contour"] = max(cnts, key=cv2.contourArea)     # only used for ordering
    res.sort(key=lambda r: r["inside"][0])
    for i, r in enumerate(res, 1):
        r["n"] = i
    return res


def draw(bgr, results, classes=False):
    """Thermal-camera style: no outlines. The board is dimmed grey; each
    object glows by how uneven it is: blue/green = flat, yellow/orange =
    slightly not flat, red = not flat. Labels give the verdict in words."""
    grey = cv2.cvtColor(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    img = (grey * 0.55).astype(np.uint8)
    if results:
        heat, inm = results[0]["heat_all"]
        if classes:      # three colours, one per pixel: flat / slightly / not flat
            thermal = np.empty(bgr.shape, np.uint8)
            thermal[:] = COLOURS[NOT_FLAT]
            thermal[heat < SLIGHT_RELIEF] = COLOURS[SLIGHT]
            thermal[heat < FLAT_RELIEF] = COLOURS[FLAT]
        else:            # thermal: 0.35 = the FLAT limit (0.07), 0.5 = the SLIGHT limit (0.10)
            scaled = np.clip(heat / HEAT_MAX, 0, 1)
            thermal = cv2.applyColorMap((scaled * 255).astype(np.uint8), cv2.COLORMAP_TURBO)
        soft = (inm > 0).astype(np.float32)[..., None] * 0.9
        img = (thermal * soft + img * (1 - soft)).astype(np.uint8)
    for r in results:
        col = COLOURS[r["word"]]
        x, y = int(r["inside"][0]), int(r["inside"][1])
        for text, dy in ((("SQUARE " if r.get("square") else f"#{r['n']} ") + r["word"]
                          + ("  (bare board?)" if r.get("bare") else ""), 0),
                         (f"{r['share'][FLAT]:.0%} flat  {r['share'][SLIGHT]:.0%} slight  "
                          f"{r['share'][NOT_FLAT]:.0%} not", 22)):
            (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
            x0 = max(0, min(img.shape[1] - tw - 6, x - tw // 2))
            y0 = max(th + 6, min(img.shape[0] - 6, y + dy))
            cv2.rectangle(img, (x0 - 3, y0 - th - 4), (x0 + tw + 3, y0 + 4), (20, 20, 20), -1)
            cv2.putText(img, text, (x0, y0), cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 2, cv2.LINE_AA)
    # the colour scale
    bar_h, bar_w = 14, min(260, img.shape[1] // 3)
    ramp = cv2.applyColorMap(np.tile(np.linspace(0, 255, bar_w).astype(np.uint8), (bar_h, 1)),
                             cv2.COLORMAP_TURBO)
    if classes:
        cut = np.array([FLAT_RELIEF, SLIGHT_RELIEF]) / HEAT_MAX * bar_w
        ramp[:] = COLOURS[NOT_FLAT]
        ramp[:, :int(cut[1])] = COLOURS[SLIGHT]
        ramp[:, :int(cut[0])] = COLOURS[FLAT]
    y1 = img.shape[0] - 24
    img[y1 - bar_h:y1, 10:10 + bar_w] = ramp
    cv2.putText(img, "flat", (10, y1 + 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.putText(img, "not flat", (10 + bar_w - 52, y1 + 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                (255, 255, 255), 1, cv2.LINE_AA)
    return img


# ------------------------------------------------------------------ cameras
def list_cameras(limit=6):
    found = []
    for i in range(limit):
        cap = cv2.VideoCapture(i)
        ok = cap.isOpened() and cap.read()[0]
        cap.release()
        if ok:
            found.append(i)
    return found


# ------------------------------------------------------------------ the window
def run_window(image_path=None):
    import tkinter as tk
    from tkinter import ttk

    from PIL import Image, ImageTk

    root = tk.Tk()
    root.title("Alpha-Flux - is it flat?")
    root.geometry("1100x760")
    status = tk.StringVar(value="Opening the depth model...")
    top = ttk.Frame(root, padding=6)
    top.pack(fill="x")
    ttk.Label(top, text="Camera").pack(side="left")
    cam_var = tk.StringVar()
    combo = ttk.Combobox(top, textvariable=cam_var, width=14, state="readonly")
    combo.pack(side="left", padx=6)
    live_var = tk.BooleanVar(value=True)
    ttk.Checkbutton(top, text="Live (keep measuring)", variable=live_var).pack(side="left", padx=8)
    measure_btn = ttk.Button(top, text="Measure now")
    measure_btn.pack(side="left", padx=4)
    classes_var = tk.BooleanVar(value=False)
    ttk.Checkbutton(top, text="3 colours", variable=classes_var).pack(side="left", padx=8)
    freeze_var = tk.BooleanVar(value=False)
    ttk.Checkbutton(top, text="Freeze picture", variable=freeze_var).pack(side="left", padx=8)
    clear_btn = ttk.Button(top, text="Whole board")
    clear_btn.pack(side="left", padx=4)
    save_btn = ttk.Button(top, text="Save picture")
    save_btn.pack(side="left", padx=4)
    ttk.Label(top, textvariable=status).pack(side="right")
    canvas = tk.Label(root, bg="#111")
    canvas.pack(fill="both", expand=True)
    verdicts = tk.Text(root, height=6, font=("Menlo", 13), state="disabled")
    verdicts.pack(fill="x")
    for word, col in ((FLAT, "#2f9e44"), (SLIGHT, "#d9a400"), (NOT_FLAT, "#e03131")):
        verdicts.tag_config(word, foreground=col)

    S = {"roi": None, "drag": None, "map": (0, 0, 1.0), "cap": None, "frame": None, "model": None, "busy": False, "latest": None,
         "shown": None, "still": None}
    if image_path:
        S["still"] = cv2.imread(image_path)
        if S["still"] is None:
            raise SystemExit(f"Cannot read {image_path}")
        combo["values"] = ["(photo)"]
        combo.current(0)
    else:
        cams = list_cameras()
        combo["values"] = [f"Camera {i}" for i in cams] or ["(none found)"]
        combo.current(0)

    def open_camera(_=None):
        if S["cap"] is not None:
            S["cap"].release()
            S["cap"] = None
        if image_path or not cam_var.get().startswith("Camera "):
            return
        cap = cv2.VideoCapture(int(cam_var.get().split()[1]))
        S["cap"] = cap if cap.isOpened() else None
        S["latest"] = None

    combo.bind("<<ComboboxSelected>>", open_camera)

    def load_model():
        try:
            S["model"] = DepthModel()
            status.set(f"Ready ({S['model'].device}). Pick a camera and press Measure.")
        except BaseException as e:
            status.set(f"Depth model failed: {e}")

    threading.Thread(target=load_model, daemon=True).start()

    def measure():
        if S["busy"] or S["model"] is None or S["frame"] is None:
            return
        S["busy"] = True
        frame = S["frame"].copy()
        roi = S["roi"]

        def work():
            t = time.time()
            try:
                res = analyse(S["model"], frame, roi)
                S["latest"] = (frame, res)
                status.set(f"Measured {len(res)} object(s) in {time.time() - t:.1f} s")
            except Exception as e:
                status.set(f"Could not measure: {e}")
            S["busy"] = False

        threading.Thread(target=work, daemon=True).start()

    measure_btn.config(command=measure)

    def to_frame(ev):
        ox, oy, sc = S["map"]
        fr = S["frame"]
        if fr is None:
            return None
        x = int(min(max((ev.x - ox) / sc, 0), fr.shape[1] - 1))
        y = int(min(max((ev.y - oy) / sc, 0), fr.shape[0] - 1))
        return x, y

    def press(ev):
        S["drag"] = to_frame(ev)

    def drag(ev):
        p = to_frame(ev)
        if S["drag"] is not None and p is not None:
            x0, y0 = S["drag"]
            S["roi"] = (min(x0, p[0]), min(y0, p[1]), max(x0, p[0]) + 1, max(y0, p[1]) + 1)

    def release(ev):
        r = S["roi"]
        S["drag"] = None
        if r is not None and (r[2] - r[0] < 12 or r[3] - r[1] < 12):
            S["roi"] = None                      # a click, not a square
        S["latest"] = None
        measure()

    def whole(_=None):
        S["roi"], S["latest"] = None, None
        measure()

    canvas.bind("<ButtonPress-1>", press)
    canvas.bind("<B1-Motion>", drag)
    canvas.bind("<ButtonRelease-1>", release)
    canvas.bind("<Button-2>", whole)
    canvas.bind("<Button-3>", whole)
    clear_btn.config(command=whole)

    def save():
        if S["shown"] is not None:
            path = os.path.join(HERE, f"alphaflux-{time.strftime('%Y%m%d-%H%M%S')}.png")
            cv2.imwrite(path, S["shown"])
            status.set(f"Saved {path}")

    save_btn.config(command=save)

    def fill_list(res):
        verdicts.config(state="normal")
        verdicts.delete("1.0", "end")
        for r in res:
            verdicts.insert("end", f"#{r['n']}  {r['word']:<18} {r['share'][FLAT]:.0%} flat "
                                   f"{r['share'][SLIGHT]:.0%} slight {r['share'][NOT_FLAT]:.0%} not\n", r["word"])
        if not res:
            verdicts.insert("end", "No object found on the board.")
        verdicts.config(state="disabled")

    last = {"res": None}

    def tick():
        if S["still"] is not None:
            S["frame"] = S["still"]
        elif S["cap"] is not None and not freeze_var.get():
            ok, f = S["cap"].read()
            if ok:
                S["frame"] = f
        frame = S["frame"]
        if frame is not None:
            lat = S["latest"]
            if lat is not None and lat[1] is not last["res"]:
                last["res"] = lat[1]
                fill_list(lat[1])
            if lat is not None and (freeze_var.get() or S["still"] is not None
                                    or (lat[0].shape == frame.shape and not live_var.get())):
                shown = draw(lat[0], lat[1], classes_var.get())
            elif lat is not None:
                shown = draw(frame, lat[1], classes_var.get())      # outlines stay until the next reading
            else:
                shown = frame
            if S["roi"] is not None:
                x0, y0, x1, y1 = S["roi"]
                shown = shown.copy()
                cv2.rectangle(shown, (x0, y0), (x1 - 1, y1 - 1), (255, 255, 255), 2)
            S["shown"] = shown
            h, w = shown.shape[:2]
            cw, ch = max(canvas.winfo_width(), 200), max(canvas.winfo_height(), 200)
            sc = min(cw / w, ch / h)
            small = cv2.resize(shown, (int(w * sc), int(h * sc)), interpolation=cv2.INTER_AREA)
            photo = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(small, cv2.COLOR_BGR2RGB)))
            canvas.configure(image=photo)
            canvas.image = photo
            S["map"] = ((cw - small.shape[1]) / 2, (ch - small.shape[0]) / 2, sc)
            if live_var.get() and not freeze_var.get() and S["still"] is None:
                measure()
        root.after(30, tick)

    open_camera()
    tick()
    if image_path:
        root.after(500, lambda: S["model"] and measure())
        root.after(2000, lambda: None)
    root.mainloop()


def main():
    ap = argparse.ArgumentParser(description="Alpha-Flux: flat / slightly not flat / not flat")
    ap.add_argument("--image", help="judge a photo instead of a camera")
    ap.add_argument("--camera", type=int, help="with --no-window: judge one frame from this camera")
    ap.add_argument("--no-window", action="store_true", help="print the verdicts and exit (needs --image or --camera)")
    ap.add_argument("--out", help="with --no-window: save the marked picture here")
    a = ap.parse_args()
    if a.no_window:
        img = cv2.imread(a.image) if a.image else None
        if img is None and a.camera is not None:
            cap = cv2.VideoCapture(a.camera)
            ok = False
            for _ in range(10):          # let exposure settle
                ok, frame = cap.read()
            cap.release()
            if not ok:
                sys.exit(f"camera {a.camera} gave no frame (busy or missing?)")
            img = frame
        if img is None:
            sys.exit("--no-window needs --image <readable photo> or --camera N")
        res = analyse(DepthModel(), img)
        for r in res:
            print(f"#{r['n']} {r['word']:<18} relief {r['relief']:.3f}  tilt {r['tilt']:.3f}")
        if a.out:
            cv2.imwrite(a.out, draw(img, res))
        return
    run_window(a.image)


if __name__ == "__main__":
    main()
