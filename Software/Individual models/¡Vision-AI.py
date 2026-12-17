#!/usr/bin/env python3
"""Vision-AI.py - HOS X's Vision AI as a standalone program.

Vision AI outlines every object in a top-down photo of the robot's board
with FastSAM, finds which outlines are PARTS of a bigger one (a logo on a
notebook, a handle on a brush), numbers them, and - when asked - names them
with the same OpenAI vision call HOS X uses.

It is extracted from HOS X (S(x)-SRC.py) and does not need it: no HOS file
is imported or launched. Same FastSAM settings as HOS X (imgsz 640, conf
0.25, iou 0.7, max area 0.5 of the frame, letterbox with grey 114 padding,
OpenCV NMS, masks cut from FastSAM's prototypes) and the same post-filters
that do not need the AprilTag/grid (the board's own surface is dropped, parts
are found by containment).

Needs:  pip install ultralytics opencv-python numpy pillow  (+ openai to name;
        coremltools optional - with it and HOS X's compiled Core ML model the
        exact HOS X model runs, else the same FastSAM graph runs in PyTorch)
Model:  <data dir>/Vision AI/FastSAM-s.pt
        data dir = $HOS_DATA_DIR, else <this folder>/Other/S1-data,
        else <this folder>/../Other/S1-data   (or pass --weights PATH)
        If it is missing it is downloaded once (ultralytics' FastSAM-s.pt)
        and kept there.
Key:    only for naming - <data dir>/openai.txt first, then $OPENAI_API_KEY
        (--key-file PATH overrides both; same order as HOS X). Naming is a
        paid call.

Run (from the repo's "Individual models" folder; data in Other/S1-data next
to it or one folder up, or set HOS_DATA_DIR):
    python Vision-AI.py                         # window (open an image / camera)
    python Vision-AI.py --image board.jpg       # window with that photo
    python Vision-AI.py --image board.jpg --no-window --out outlined.png
    python Vision-AI.py --image board.jpg --no-window --name   # + names (paid)
    python Vision-AI.py --camera 0              # live camera in the window
    python Vision-AI.py --image board.jpg --json result.json --no-window
"""

import argparse
import base64
import json
import os
import re
import sys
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
VISION_AI_DIR = (os.environ.get("HOSX_VISION_AI_DIR", "").strip()
                 or os.path.join(DATA_DIR, "Vision AI"))
OPENAI_KEY_FILE = os.path.join(DATA_DIR, "openai.txt")

# ---- settings, as in HOS X ------------------------------------------------
FASTSAM_IMGSZ = 640
FASTSAM_WEIGHTS = os.path.join(VISION_AI_DIR, "FastSAM-s.pt")
FASTSAM_MODEL_PATH = os.path.join(VISION_AI_DIR, ".coreml_cache",
                                  f"FastSAM-s_{FASTSAM_IMGSZ}.mlmodelc")
VISION_CONF = 0.25
VISION_IOU = 0.7
VISION_MAX_AREA = 0.5
VISION_OUTLINE_PX = 2
VISION_SCENE_HINT = (
    "The photo shows the work area of a small gantry robot, so it may hold "
    "parts of the robot itself (aluminium frame rails, lead screws, smooth "
    "rods, stepper motors, belts, pulleys, a gripper, cables) as well as "
    "everyday objects.")
REGION_BACKGROUND_SHARE = 0.75
COMPONENT_CONTAINMENT = 0.90
COMPONENT_INSIDE = 0.8
NAMER_MODEL = "gpt-6-luna"
NAMER_MAX_TOKENS = 4000
NAMER_REASONING = ("none", "low")
NAMER_MAX_SIDE = 1600
NAMING_MAX_SIDE = 896
API_TIMEOUT_S = 90.0


# ---- FastSAM ----------------------------------------------------------------
def ensure_fastsam(weights):
    """Return a path to FastSAM-s.pt, downloading it into `weights` (its
    folder is created) when it is not there yet."""
    if os.path.exists(weights):
        return weights
    os.makedirs(os.path.dirname(os.path.abspath(weights)), exist_ok=True)
    print(f"[vision] FastSAM-s.pt not found - downloading it to {weights}")
    from ultralytics.utils.downloads import attempt_download_asset
    got = attempt_download_asset("FastSAM-s.pt")
    if os.path.abspath(got) != os.path.abspath(weights):
        import shutil
        shutil.move(got, weights)
    return weights


def fastsam_letterbox(frame):
    h, w = frame.shape[:2]
    r = min(FASTSAM_IMGSZ / h, FASTSAM_IMGSZ / w)
    nw, nh = round(w * r), round(h * r)
    top = round((FASTSAM_IMGSZ - nh) / 2 - 0.1)
    left = round((FASTSAM_IMGSZ - nw) / 2 - 0.1)
    padded = cv2.copyMakeBorder(
        cv2.resize(frame, (nw, nh)), top, FASTSAM_IMGSZ - nh - top, left,
        FASTSAM_IMGSZ - nw - left, cv2.BORDER_CONSTANT, value=(114, 114, 114))
    return cv2.cvtColor(padded, cv2.COLOR_BGR2RGB), r, left, top


class FastSAMSegmenter:
    """FastSAM's raw (preds, protos) -> one list of contours per object.

    backend "coreml" runs HOS X's compiled Core ML model (when present),
    "torch" runs the same exported graph in PyTorch; "auto" picks Core ML
    when it can."""

    def __init__(self, conf=VISION_CONF, iou=VISION_IOU, max_area=VISION_MAX_AREA,
                 weights=FASTSAM_WEIGHTS, backend="auto"):
        self.conf, self.iou, self.max_area = conf, iou, max_area
        self.backend = None
        if backend in ("auto", "coreml") and os.path.exists(FASTSAM_MODEL_PATH):
            try:
                import coremltools as ct
                self.model = ct.models.CompiledMLModel(
                    FASTSAM_MODEL_PATH, compute_units=ct.ComputeUnit.ALL)
                self.backend = "coreml"
            except Exception as e:
                if backend == "coreml":
                    raise
                print(f"[vision] Core ML unavailable ({e}); using PyTorch")
        if self.backend is None:
            weights = ensure_fastsam(weights)
            import torch
            from ultralytics import FastSAM
            net = FastSAM(weights).model.eval().float().cpu().fuse()
            for m in net.modules():          # same export mode HOS X converts
                if hasattr(m, "export"):
                    m.export = True
                if hasattr(m, "format"):
                    m.format = "coreml"
            self.net, self.torch = net, torch
            self.backend = "torch"

    def _predict(self, rgb):
        if self.backend == "coreml":
            from PIL import Image
            out = self.model.predict({"image": Image.fromarray(rgb)})
            return out["preds"][0], out["protos"][0]
        x = self.torch.from_numpy(rgb).permute(2, 0, 1)[None].float() / 255.0
        with self.torch.no_grad():
            preds, protos = self.net(x)
        return preds[0].numpy(), protos[0].numpy()

    def outline_letterboxed(self, rgb, r, left, top, w, h, max_pixels=None):
        preds, protos = self._predict(rgb)
        conf, iou = self.conf, self.iou
        keep = preds[4] > conf
        cx, cy, bw, bh = preds[:4, keep]
        xywh = np.stack([cx - bw / 2, cy - bh / 2, bw, bh], 1)
        idx = np.array(cv2.dnn.NMSBoxes(xywh.tolist(), preds[4, keep].tolist(),
                                        conf, iou), dtype=int).flatten()[:300]
        if not len(idx):
            return []
        limit = max_pixels if max_pixels is not None else self.max_area * w * h
        regions, selected = [], []
        for i, (x, y, bw_, bh_) in enumerate(xywh[idx]):
            x1, y1 = max(0, int((x - left) / r)), max(0, int((y - top) / r))
            x2 = min(w, int(np.ceil((x + bw_ - left) / r)))
            y2 = min(h, int(np.ceil((y + bh_ - top) / r)))
            if x2 <= x1 or y2 <= y1 or (x2 - x1) * (y2 - y1) > limit:
                continue
            selected.append(i)
            regions.append((x1, y1, x2, y2))
        if not selected:
            return []
        idx = idx[selected]
        n_proto, ph, pw = protos.shape
        logits = (preds[5:, keep].T[idx] @ protos.reshape(n_proto, -1)).reshape(
            len(idx), ph, pw).astype(np.float32)
        k = FASTSAM_IMGSZ / pw
        s = r / k
        objects = []
        for m, (x1, y1, x2, y2) in zip(logits, regions):
            M = np.float32([[s, 0, (x1 + 0.5) * s + left / k - 0.5],
                            [0, s, (y1 + 0.5) * s + top / k - 0.5]])
            patch = cv2.warpAffine(m, M, (x2 - x1, y2 - y1),
                                   flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
            contours, _ = cv2.findContours((patch > 0).astype(np.uint8),
                                           cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            contours = [c + (x1, y1) for c in contours if cv2.contourArea(c) > 4]
            if contours:
                objects.append(contours)
        return objects


# ---- outline geometry and post-filters ------------------------------------
def object_bbox(contours):
    xs = np.concatenate([c[:, 0, 0] for c in contours])
    ys = np.concatenate([c[:, 0, 1] for c in contours])
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def object_area(contours):
    return sum(cv2.contourArea(c) for c in contours)


def _inside_share(child, parent):
    x1, y1, x2, y2 = object_bbox(child)
    k = max(1, int(max(x2 - x1, y2 - y1) // 96))
    w, h = (x2 - x1) // k + 2, (y2 - y1) // k + 2
    cm = np.zeros((h, w), np.uint8)
    pm = np.zeros((h, w), np.uint8)
    cv2.drawContours(cm, [((c - (x1, y1)) // k).astype(np.int32) for c in child], -1, 1, -1)
    cv2.drawContours(pm, [((c - (x1, y1)) // k).astype(np.int32) for c in parent], -1, 1, -1)
    area = int(cm.sum())
    return 1.0 if area == 0 else float(np.count_nonzero(cm & pm)) / area


def find_parents(objects):
    """For each object, the index of the smallest bigger object it sits mostly
    inside (it is a part of that one), or None."""
    n = len(objects)
    boxes = [object_bbox(c) for c in objects]
    areas = [object_area(c) for c in objects]
    parents = [None] * n
    by_area = sorted(range(n), key=lambda j: (areas[j], j))
    for i in range(n):
        xi1, yi1, xi2, yi2 = boxes[i]
        box_area_i = max(1, (xi2 - xi1) * (yi2 - yi1))
        for j in by_area:
            if areas[i] >= areas[j]:
                continue
            xj1, yj1, xj2, yj2 = boxes[j]
            inter = max(0, min(xi2, xj2) - max(xi1, xj1)) * max(0, min(yi2, yj2) - max(yi1, yj1))
            if (inter / box_area_i >= COMPONENT_CONTAINMENT
                    and _inside_share(objects[i], objects[j]) >= COMPONENT_INSIDE):
                parents[i] = j
                break
    return parents


def keep_on_board(objects, box):
    """Drops objects whose centre is off the box, and the board's own surface
    (one shape covering most of the box)."""
    x0, y0, x1, y1 = box
    background = REGION_BACKGROUND_SHARE * max(1.0, (x1 - x0) * (y1 - y0))
    kept = []
    for contours in objects:
        bx1, by1, bx2, by2 = object_bbox(contours)
        cx, cy = (bx1 + bx2) / 2, (by1 + by2) / 2
        if x0 <= cx <= x1 and y0 <= cy <= y1 and object_area(contours) < background:
            kept.append(contours)
    return kept


def board_crop(frame, box):
    h, w = frame.shape[:2]
    ix0, iy0 = max(0, int(box[0])), max(0, int(box[1]))
    ix1, iy1 = min(w, int(np.ceil(box[2]))), min(h, int(np.ceil(box[3])))
    if ix1 - ix0 < 8 or iy1 - iy0 < 8:
        return None, (0, 0)
    return frame[iy0:iy1, ix0:ix1], (ix0, iy0)


def label_points(objects, parents):
    """A spot well inside each object for its number (away from its parts)."""
    points = []
    for i, contours in enumerate(objects):
        x1, y1, x2, y2 = object_bbox(contours)
        mask = np.zeros((y2 - y1 + 1, x2 - x1 + 1), np.uint8)
        cv2.drawContours(mask, [c - (x1, y1) for c in contours], -1, 255, -1)
        for j, p in enumerate(parents):
            if p == i:
                cv2.drawContours(mask, [c - (x1, y1) for c in objects[j]], -1, 0, -1)
        dist = cv2.distanceTransform(mask, cv2.DIST_L2, 3)
        y, x = np.unravel_index(int(np.argmax(dist)), dist.shape)
        points.append((x1 + int(x), y1 + int(y)))
    return points


def outline_image(frame, box=None, segmenter=None):
    """HOS X's per-frame Vision AI step (LiveVision._feed without the tag and
    tracker): crop to `box` (whole frame when None), letterbox, FastSAM,
    keep_on_board, find_parents. Returns {"objects", "parents", "box"}."""
    h, w = frame.shape[:2]
    box = tuple(float(v) for v in (box or (0, 0, w, h)))
    crop, (ox, oy) = board_crop(frame, box)
    if crop is None:
        return {"objects": [], "parents": [], "box": box}
    rgb, r, left, top = fastsam_letterbox(crop)
    objects = segmenter.outline_letterboxed(
        rgb, r, left, top, crop.shape[1], crop.shape[0],
        max_pixels=VISION_MAX_AREA * h * w)
    objects = [[c + (ox, oy) for c in cs] for cs in objects]
    objects = keep_on_board(objects, box)
    return {"objects": objects, "parents": find_parents(objects), "box": box}


def draw_outlines(frame, objects, parents, names=None, px=VISION_OUTLINE_PX):
    """Green outlines for objects, red for parts, a white numbered label each
    (plus its name when known)."""
    out = frame.copy()
    for contours, p in zip(objects, parents):
        cv2.drawContours(out, contours, -1, (0, 0, 255) if p is not None else (0, 255, 0), px)
    k = max(1.0, max(frame.shape[:2]) / 1000)
    fs, ft = 0.6 * k, max(1, round(2 * k))
    for n, (x, y) in enumerate(label_points(objects, parents), 1):
        text = str(n) + (f" {names[n]}" if names and n in names else "")
        (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, fs, ft)
        pad = round(4 * k)
        cv2.rectangle(out, (x - tw // 2 - pad, y - th // 2 - pad),
                      (x + tw // 2 + pad, y + th // 2 + pad), (255, 255, 255), -1)
        cv2.rectangle(out, (x - tw // 2 - pad, y - th // 2 - pad),
                      (x + tw // 2 + pad, y + th // 2 + pad), (0, 0, 0), 1)
        cv2.putText(out, text, (x - tw // 2, y + th // 2), cv2.FONT_HERSHEY_SIMPLEX,
                    fs, (0, 0, 0), ft)
    return out


# ---- naming (OpenAI, paid) ------------------------------------------------
def read_key_file(path=None):
    try:
        with open(path or OPENAI_KEY_FILE, encoding="utf-8-sig") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return ""
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        line = re.sub(r"^(?:export\s+)?OPENAI_API_KEY\s*[=:]\s*", "", line)
        line = line.strip().strip("'\"").strip()
        if line:
            return line
    return ""


def resolve_api_key():
    """S1-data/openai.txt first, then $OPENAI_API_KEY (HOS X's order)."""
    return read_key_file() or os.environ.get("OPENAI_API_KEY", "").strip()


def naming_images(frame, objects, parents, box, is_part=None, max_side=None):
    """Two JPEGs cropped to the board: the plain view and one with the
    outlines drawn and numbered 1..n."""
    view = frame
    if box is not None:
        crop, _ = board_crop(frame, box)
        view = crop if crop is not None else frame
    scale = min(1.0, (max_side or NAMER_MAX_SIDE) / max(view.shape[:2]))
    k = 1.0 / scale
    line, fs, ft = max(2, round(2 * k)), 0.7 * k, max(2, round(2 * k))
    px, py, edge = round(4 * k), round(5 * k), max(1, round(k))
    marked = frame.copy()
    for j, (contours, p) in enumerate(zip(objects, parents)):
        part = is_part[j] if is_part is not None else p is not None
        cv2.drawContours(marked, contours, -1, (0, 0, 255) if part else (0, 255, 0), line)
    for n, (x, y) in enumerate(label_points(objects, parents), 1):
        (tw, th), _ = cv2.getTextSize(str(n), cv2.FONT_HERSHEY_SIMPLEX, fs, ft)
        cv2.rectangle(marked, (x - tw // 2 - px, y - th // 2 - py), (x + tw // 2 + px, y + th // 2 + py), (255, 255, 255), -1)
        cv2.rectangle(marked, (x - tw // 2 - px, y - th // 2 - py), (x + tw // 2 + px, y + th // 2 + py), (0, 0, 0), edge)
        cv2.putText(marked, str(n), (x - tw // 2, y + th // 2), cv2.FONT_HERSHEY_SIMPLEX, fs, (0, 0, 0), ft)
    images = []
    for img in (frame, marked):
        if box is not None:
            crop, _ = board_crop(img, box)
            img = crop if crop is not None else img
        if scale < 1:
            img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        images.append(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes())
    return images


def naming_prompt_fast(n, part_of, scene_hint, facts=()):
    """HOS X's naming question (fast form: one line per number)."""
    parts = "; ".join(f"{k + 1} is part of {p}" for k, p in enumerate(part_of) if p)
    measured = "\n".join(facts)
    return (
        f"Two top-down photos of a small gantry robot's board. {scene_hint.strip()} "
        f"First plain, second the same with outlines numbered 1-{n} (red = part of a "
        f"bigger object: {parts or 'none'}). Name what lies inside each outline, judged "
        "in the plain photo.\n"
        + (f"Measured sizes:\n{measured}\n" if measured else "")
        + "Reply ONLY one line per number, no other text:\n"
        "n|name|colour|look (max 8 words)|flags|thing\n"
        "name: everyday 1-3 lowercase words, the plain general word if unsure; bare "
        "board, shadow or reflection = surface; a person's hand = hand. A kitchen "
        "scouring block is a sponge; a flat stiff matte brown-grey sheet is cardboard; "
        "a dustpan's inside is its tray, a brush's end its bristles; a whole object "
        "with red parts inside is named for the whole.\n"
        "flags: R = the robot's own machinery or anything fixed to it (frame, rails "
        "along the board edges and everything on them, rods, motors, belts, carriage, "
        "gripper, its pads, wires, circuit boards); L = a red part that is a separate "
        "thing lying on the bigger one and could be lifted off; - otherwise. Loose "
        "things on the board are not the robot.\n"
        "thing: only when the outline is one piece of a larger thing split across "
        "numbers, that thing's name; otherwise -."
    )


def naming_line_entries(text):
    entries = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("`").split("|")]
        if len(cells) < 2 or not cells[0].isdigit():
            continue
        cells += [""] * (6 - len(cells))
        n, name, colour, desc, flags, thing = cells[:6]
        if thing.upper() in ("R", "L"):
            flags, thing = flags + thing, ""
        # A short line (no colour or no look) shifts the flag letter left
        # into the colour/look cell, where it was printed as a stray "L"/"R":
        # a bare flag there is a flag, not a word.
        if re.fullmatch(r"[RL]{1,2}", desc.upper()):
            flags, desc = flags + desc, ""
        if re.fullmatch(r"[RL]{1,2}", colour.upper()):
            flags, colour = flags + colour, ""
        entries.append({"n": n, "name": name, "color": colour.strip("-"),
                        "desc": desc.strip("-"), "robot": "R" in flags.upper(),
                        "loose": "L" in flags.upper(), "thing": thing.strip("-")})
    return entries


def parse_naming_reply(text, n):
    """{number: {"name", "color", "desc", "robot", "loose", "thing"}}."""
    lines = [] if "{" in text else naming_line_entries(text)
    if lines:
        entries = lines
    elif "{" not in text:
        raise ValueError(f"no JSON in the reply: {text[:60]!r}")
    else:
        data = json.loads(text[text.index("{"):text.rindex("}") + 1])
        entries = data.get("objects", []) if isinstance(data, dict) else []
    names = {}
    for item in entries if isinstance(entries, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            num = int(item.get("n", 0))
        except (TypeError, ValueError):
            continue
        name = str(item.get("name", "")).strip().lower()
        thing = str(item.get("thing") or "").strip().lower()
        if not re.search(r"[a-z]{2}", thing):
            thing = ""
        if 1 <= num <= n and name and name != "unknown":
            names[num] = {"name": name,
                          "color": str(item.get("color") or "").strip().lower(),
                          "desc": str(item.get("desc") or "").strip(),
                          "robot": item.get("robot") is True,
                          "loose": item.get("loose") is True,
                          "thing": thing}
    return names


def name_objects(frame, objects, parents, box=None, model=NAMER_MODEL):
    """ONE OpenAI vision call naming every outline (paid). Returns
    {number: entry}. Raises RuntimeError without a key."""
    key = resolve_api_key()
    if not key:
        raise RuntimeError(f"No OpenAI key: put it in {OPENAI_KEY_FILE} or set "
                           "OPENAI_API_KEY")
    from openai import OpenAI
    client = OpenAI(api_key=key, timeout=API_TIMEOUT_S)
    n = len(objects)
    if n == 0:
        return {}
    part_of = [None if p is None else str(p + 1) for p in parents]
    images = naming_images(frame, objects, parents, box, max_side=NAMING_MAX_SIDE)
    content = [{"type": "text", "text": naming_prompt_fast(n, part_of, VISION_SCENE_HINT)}]
    for jpeg in images:
        content.append({"type": "image_url", "image_url": {
            "url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode(),
            "detail": "high"}})
    messages = [{"role": "user", "content": content}]
    efforts = list(NAMER_REASONING)
    while True:
        kwargs = {"reasoning_effort": efforts[0]} if efforts else {}
        try:
            resp = client.chat.completions.create(
                model=model, messages=messages,
                max_completion_tokens=NAMER_MAX_TOKENS, **kwargs)
            break
        except Exception as e:
            low = str(e).lower()
            if efforts and "reasoning" in low:   # refused effort: next one
                efforts.pop(0)
                continue
            raise
    text = (resp.choices[0].message.content or "").strip()
    return parse_naming_reply(text, n)


# ---- window ---------------------------------------------------------------
class VisionWindow:
    """Small bench window: open an image or a camera, outline, name, save."""

    def __init__(self, segmenter, image=None, camera=None, close_after=None,
                 name_on_open=False):
        import tkinter as tk
        from tkinter import filedialog
        from PIL import Image, ImageTk
        self.tk, self.fd, self.Image, self.ImageTk = tk, filedialog, Image, ImageTk
        self.seg = segmenter
        self.frame = self.result = None
        self.names = {}
        self.cap = None
        self.busy = False
        self.root = tk.Tk()
        self.root.title("HOS X Vision AI (standalone)")
        bar = tk.Frame(self.root)
        bar.pack(fill="x")
        for text, cmd in (("Open image", self.open_image), ("Camera", self.toggle_camera),
                          ("Outline", self.outline), ("Name (paid)", self.name),
                          ("Save", self.save)):
            tk.Button(bar, text=text, command=cmd).pack(side="left", padx=2, pady=2)
        self.cam_var = tk.StringVar(value=str(camera if camera is not None else 0))
        tk.Label(bar, text="cam #").pack(side="left")
        tk.Entry(bar, textvariable=self.cam_var, width=3).pack(side="left")
        self.status = tk.StringVar(value=f"FastSAM ({segmenter.backend}) ready")
        tk.Label(self.root, textvariable=self.status, anchor="w").pack(fill="x")
        self.canvas = tk.Label(self.root)
        self.canvas.pack()
        self.listing = tk.Text(self.root, height=8, width=90)
        self.listing.pack(fill="x")
        if image is not None:
            self.set_frame(image)
            self.outline()
            if name_on_open:
                self.name()
        elif camera is not None:
            self.toggle_camera()
        if close_after:
            self.root.after(int(close_after * 1000), self.close)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def set_frame(self, frame):
        self.frame, self.result, self.names = frame, None, {}
        self.show()

    def show(self):
        if self.frame is None:
            return
        img = self.frame
        if self.result is not None:
            img = draw_outlines(img, self.result["objects"], self.result["parents"],
                                {n: e["name"] for n, e in self.names.items()})
        s = min(1.0, 900 / max(img.shape[:2]))
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else img
        photo = self.ImageTk.PhotoImage(self.Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
        self.canvas.configure(image=photo)
        self.canvas.image = photo
        self.listing.delete("1.0", "end")
        if self.result is not None:
            self.listing.insert("end", describe(self.result, self.names))

    def open_image(self):
        path = self.fd.askopenfilename(filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp")])
        if path:
            frame = cv2.imread(path)
            if frame is not None:
                self.set_frame(frame)
                self.outline()

    def outline(self):
        if self.frame is None:
            return
        t0 = time.time()
        self.result = outline_image(self.frame, None, self.seg)
        self.status.set(f"{len(self.result['objects'])} outlines in {time.time() - t0:.2f} s")
        self.show()

    def name(self):
        if self.result is None or self.busy:
            return
        self.busy = True
        self.status.set("Naming (one OpenAI call)...")
        frame, res = self.frame, self.result

        def run():
            try:
                names = name_objects(frame, res["objects"], res["parents"], res["box"])
                msg = f"Named {len(names)} of {len(res['objects'])}"
            except Exception as e:
                names, msg = {}, f"Naming failed: {str(e)[:120]}"

            def done():
                self.busy = False
                if res is self.result:
                    self.names = names
                self.status.set(msg)
                self.show()
            self.root.after(0, done)
        threading.Thread(target=run, daemon=True).start()

    def save(self):
        if self.frame is None:
            return
        path = self.fd.asksaveasfilename(defaultextension=".png")
        if path and self.result is not None:
            cv2.imwrite(path, draw_outlines(self.frame, self.result["objects"],
                                            self.result["parents"],
                                            {n: e["name"] for n, e in self.names.items()}))

    def toggle_camera(self):
        if self.cap is not None:
            self.cap.release()
            self.cap = None
            self.status.set("Camera off")
            return
        self.cap = cv2.VideoCapture(int(self.cam_var.get() or 0))
        if not self.cap.isOpened():
            self.cap = None
            self.status.set("Camera did not open")
            return
        self.tick()

    def tick(self):
        if self.cap is None:
            return
        ok, frame = self.cap.read()
        if ok:
            self.frame, self.names = frame, {}
            self.outline()
        self.root.after(30, self.tick)

    def close(self):
        if self.cap is not None:
            self.cap.release()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def describe(result, names=None):
    lines = []
    for n, (cs, p) in enumerate(zip(result["objects"], result["parents"]), 1):
        x1, y1, x2, y2 = object_bbox(cs)
        e = (names or {}).get(n)
        who = f"  {e['name']} ({e['color']}) {e['desc']}" if e else ""
        part = f"  part of {p + 1}" if p is not None else ""
        lines.append(f"{n}: box ({x1},{y1})-({x2},{y2}) area {object_area(cs):.0f}{part}{who}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    global FASTSAM_MODEL_PATH, OPENAI_KEY_FILE
    ap = argparse.ArgumentParser(description="HOS X Vision AI, standalone")
    ap.add_argument("--image", help="photo to outline")
    ap.add_argument("--camera", type=int, help="camera index (live, window)")
    ap.add_argument("--no-window", action="store_true", help="print and save only")
    ap.add_argument("--out", help="save the outlined picture here")
    ap.add_argument("--json", help="save outlines/parents/names as JSON here")
    ap.add_argument("--name", action="store_true", help="name the objects (one paid OpenAI call)")
    ap.add_argument("--model", default=NAMER_MODEL, help="naming model")
    ap.add_argument("--box", help="board box x0,y0,x1,y1 in pixels (default: whole image)")
    ap.add_argument("--weights", default=FASTSAM_WEIGHTS)
    ap.add_argument("--data-dir", help="override the data dir (Vision AI/, openai.txt)")
    ap.add_argument("--key-file", help="read the OpenAI key from this file first")
    ap.add_argument("--backend", choices=("auto", "torch", "coreml"), default="auto")
    ap.add_argument("--close-after", type=float, help=argparse.SUPPRESS)  # test hook
    a = ap.parse_args(argv)
    weights = a.weights
    if a.data_dir:
        vdir = os.path.join(a.data_dir, "Vision AI")
        FASTSAM_MODEL_PATH = os.path.join(vdir, ".coreml_cache", os.path.basename(FASTSAM_MODEL_PATH))
        OPENAI_KEY_FILE = os.path.join(a.data_dir, "openai.txt")
        if a.weights == FASTSAM_WEIGHTS:
            weights = os.path.join(vdir, "FastSAM-s.pt")
    if a.key_file:
        OPENAI_KEY_FILE = a.key_file

    t0 = time.time()
    seg = FastSAMSegmenter(weights=weights, backend=a.backend)
    print(f"[vision] FastSAM ({seg.backend}) loaded in {time.time() - t0:.1f} s")
    frame = None
    if a.image:
        frame = cv2.imread(a.image)
        if frame is None:
            sys.exit(f"could not read {a.image}")

    if not a.no_window:
        VisionWindow(seg, image=frame, camera=a.camera, close_after=a.close_after,
                     name_on_open=a.name).run()
        return 0

    if frame is None and a.camera is not None:
        cap = cv2.VideoCapture(a.camera)
        for _ in range(10):          # let exposure settle
            ok, frame = cap.read()
        cap.release()
        if not ok:
            sys.exit("camera gave no frame")
    if frame is None:
        sys.exit("--no-window needs --image or --camera")
    box = tuple(float(v) for v in a.box.split(",")) if a.box else None
    t0 = time.time()
    res = outline_image(frame, box, seg)
    print(f"[vision] {len(res['objects'])} outlines in {time.time() - t0:.2f} s")
    names = {}
    if a.name:
        t0 = time.time()
        names = name_objects(frame, res["objects"], res["parents"], res["box"], a.model)
        print(f"[vision] named {len(names)} in {time.time() - t0:.1f} s")
    print(describe(res, names), end="")
    if a.out:
        cv2.imwrite(a.out, draw_outlines(frame, res["objects"], res["parents"],
                                         {n: e["name"] for n, e in names.items()}))
        print(f"[vision] saved {a.out}")
    if a.json:
        with open(a.json, "w") as fh:
            json.dump({"box": res["box"], "parents": res["parents"], "names": names,
                       "objects": [[c.reshape(-1, 2).tolist() for c in cs]
                                   for cs in res["objects"]]}, fh)
    return 0


if __name__ == "__main__":
    sys.exit(main())
