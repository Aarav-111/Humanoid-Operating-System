#!/usr/bin/env python3
"""Task-planner.py - HOS X's task planner as a standalone individual model.

What it does (the same pipeline HOS X runs for a task, on one picture):
  1. Vision AI: FastSAM outlines every object in the picture.
     (or skip it with --objects FILE.json - a ready object list, see below)
  2. Naming: one gpt-6-luna call names the outlines (HOS X's own fast naming
     prompt, the plain photo + the numbered-outline photo).
  3. HOS X builds the planner's input exactly as it does in the app: the
     OBJECT LIST, the task-kind note, and the recipes it measures itself
     (FOLD RECIPE, SWEEP RECIPE, PLATE CONTACT AREA, DUST AREA, PLACEMENTS).
  4. The planner call: HOS X's real system prompt (A3_TERRA_SYSTEM, resized
     to the grid) with gpt-6-luna at reasoning effort "low", one retry when
     the plan has no actions (as in HOS X).
  5. The plan is printed with its summary and parsed commands; a window shows
     the picture with the grid, the object names and the plan.

The whole picture is the board, cut into HOS X's default 20 x 20 grid
(columns A-T, rows 1-20).

Run (from the repo root; this file is in "Individual models/"):
  python "Individual models/Task-planner.py" --image board.jpg --task "put the book on the cloth"
  python "Individual models/Task-planner.py" --camera 0 --task "wipe the plate with the sponge"
  python "Individual models/Task-planner.py" --image board.jpg --task "..." --dry-run --no-window
        # no paid calls: prints the exact planner input (naming is skipped,
        # outlines are numbered "object 1..n", unless --objects gives names)
  python "Individual models/Task-planner.py"   # opens the window (pick a picture, type a task)
  With --image/--camera and --task the window plans straight away.
Options: --no-window, --out PLAN.txt (also writes PLAN.png with the overlay),
  --objects FILE.json, --grid COLSxROWS, --model, --effort, --data-dir,
  --weights, --key-file, --no-alpha-flux, --close-after N (window closes after N s).

Alpha-Flux: as in HOS X, after Vision AI the depth model grades every
object's cells (FLAT / A LITTLE INCLINE / TOO MUCH INCLINE, FLAT / NOT FLAT
per object) and the planner gets that SURFACE GRADES block; an object the
task holds to press with ("using the sponge") is marked THE TOOL, whose own
flatness does not matter. It is local (no paid call), so --dry-run shows it
too. Left out from HOS X: the press re-check / revise loop after the plan,
OUT OF REACH and saved lessons (they need the live robot).

--objects FILE.json: a list of planner objects as HOS X builds them, e.g.
  [{"name": "book", "center": "E6", "touches": "D5,E5,D6,E6", "color": "blue",
    "size": "medium", "desc": "about 6.0 x 8.0 in",
    "polygon": [[3.1, 4.2], [6.0, 4.2], [6.0, 7.9], [3.1, 7.9]]}]
  (polygon in grid units: column A spans 0-1, row 1 spans 0-1). Every file
  this tool writes with --out also saves the object list as PLAN.objects.json,
  which can be fed back with --objects. (No picture: Alpha-Flux is skipped.)

Needs: pip install numpy opencv-python openai pillow ultralytics torch
transformers huggingface_hub. Data folder: --data-dir, else $HOS_DATA_DIR,
else Other/S1-data next to this file, else ../Other/S1-data (the repo's
Other/S1-data). Models are not in the repo; a missing one is downloaded once
into the data folder: "Vision AI/FastSAM-s.pt" (ultralytics release) and
"Depth AI/Depth-Anything-V2-Base-hf" (Hugging Face
depth-anything/Depth-Anything-V2-Base-hf).
OpenAI key (same order as HOS X and every individual model): <data
folder>/openai.txt first (or --key-file), then the OPENAI_API_KEY environment
variable. No key is stored in this file.

Everything between the "EXTRACTED FROM HOS X" markers is copied verbatim from
HOS X (S(x)-SRC.py); only the glue at the bottom is new.
"""
from __future__ import annotations

import argparse
import base64
import json
import math
import os
import re
import sys
import threading
import time

import cv2
import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))


def find_data_dir(override=None):
    """The S1-data folder: --data-dir, $HOS_DATA_DIR, <here>/Other/S1-data,
    <here>/../Other/S1-data (the first that exists; the last one otherwise)."""
    cands = [override, os.environ.get("HOS_DATA_DIR", "").strip() or None,
             os.path.join(_HERE, "Other", "S1-data"),
             os.path.join(_HERE, "..", "Other", "S1-data")]
    for c in cands:
        if c and os.path.isdir(c):
            return os.path.abspath(c)
    return os.path.abspath(cands[-1])


DATA_DIR = find_data_dir()
OPENAI_KEY_FILE = os.path.join(DATA_DIR, "openai.txt")

# ============================ EXTRACTED FROM HOS X ============================
DEFAULT_N_COLS = 20


DEFAULT_N_ROWS = 20


ALPHABET = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ")


class GridConfig:
    """Mutable grid dimensions. Labels are derived, so changing n_cols /
    n_rows at runtime immediately changes the coordinate namespace."""

    def __init__(self, n_cols: int = DEFAULT_N_COLS, n_rows: int = DEFAULT_N_ROWS):
        self.n_cols = n_cols
        self.n_rows = n_rows

    @property
    def columns(self):
        return ALPHABET[:self.n_cols]

    @property
    def rows(self):
        return list(range(1, self.n_rows + 1))

    def col_index(self, letter: str):
        letter = letter.upper()
        cols = self.columns
        return cols.index(letter) if letter in cols else None

    def row_index(self, num: int):
        return num - 1 if 1 <= num <= self.n_rows else None


CONFIG = GridConfig()


def parse_coordinate(text: str):
    """Parse a coordinate like 'G1' or 'K11' into 0-indexed (col_idx, row_idx).

    Returns None if the text isn't a valid, in-range coordinate.
    """
    text = text.strip().upper()
    if len(text) < 2:
        return None
    col_letter = text[0]
    row_part = text[1:]
    col_idx = CONFIG.col_index(col_letter)
    if col_idx is None:
        return None
    if not row_part.isdigit():
        return None
    row_idx = CONFIG.row_index(int(row_part))
    if row_idx is None:
        return None
    return col_idx, row_idx


def coordinate_name(col_idx: int, row_idx: int) -> str:
    """0-indexed (col_idx, row_idx) -> 'G1' style label."""
    return f"{CONFIG.columns[col_idx]}{CONFIG.rows[row_idx]}"


MICRO_PER_CELL = 4


MICRO_TRIG_CAMERA_IN = 35.0


MICRO_TRIG_GRIP_IN = 0.5


MICRO_TRIG_NADIR_MM = [0.0, 0.0]


MICRO_TRIG_SHIFT_MM = [0.0, 0.0]


MICRO_TRIG_LAND_MM = [0.0, 0.0]


MICRO_TRIG_POINTS = ("top-left", "top", "top-right", "left", "middle", "right",
                     "bottom-left", "bottom", "bottom-right")


MICRO_TRIG_LOCAL_MM = [[0.0, 0.0] for _ in MICRO_TRIG_POINTS]


def micro_mm_per_cell() -> float:
    """A macro cell's side on the board, mm (the board's width over its columns)."""
    return max(1e-6, BOARD_WIDTH_IN * 25.4 / max(1, CONFIG.n_cols))


def micro_trig_k(height_in=None) -> float:
    """k = (H - h)/H for a surface `height_in` (the gripped one by default)
    above the board; 1.0 (no correction) for impossible numbers."""
    H = MICRO_TRIG_CAMERA_IN
    h = MICRO_TRIG_GRIP_IN if height_in is None else height_in
    if H <= 0 or h < 0 or h >= H:
        return 1.0
    return (H - h) / H


def micro_nadir() -> tuple:
    """The camera's nadir in grid units."""
    mm = micro_mm_per_cell()
    return (CONFIG.n_cols / 2.0 + MICRO_TRIG_NADIR_MM[0] / mm,
            CONFIG.n_rows / 2.0 + MICRO_TRIG_NADIR_MM[1] / mm)


def micro_trig_axis(n: int) -> tuple:
    """The 3 x 3 points' cells along one side of n cells: first, middle,
    last (A, K, T) -- the cells the card names them by."""
    return (0, n // 2, max(0, n - 1))


def _micro_bracket(v: float, n: int):
    """(i, fraction) between the points' cell MIDDLES along a side: each
    point's shift is exactly its setting at the middle of its cell, blended
    in a straight line between points, flat beyond the outer ones."""
    xs = [c + 0.5 for c in micro_trig_axis(n)]
    if v <= xs[0]:
        return 0, 0.0
    if v >= xs[2]:
        return 1, 1.0
    i = 0 if v < xs[1] else 1
    span = xs[i + 1] - xs[i]
    return i, ((v - xs[i]) / span if span > 0 else 0.0)


def micro_shift_at(col: float, row: float) -> tuple:
    """The fine shift at grid point (col, row), in cells: the shift of every
    micro coordinate plus the 3 x 3 local shifts, blended between the four
    points round it."""
    i, fu = _micro_bracket(col, CONFIG.n_cols)
    j, fv = _micro_bracket(row, CONFIG.n_rows)

    def at(a, b, axis):
        return MICRO_TRIG_LOCAL_MM[b * 3 + a][axis]

    mm = micro_mm_per_cell()
    out = []
    for axis in (0, 1):
        local = ((1 - fu) * (1 - fv) * at(i, j, axis) + fu * (1 - fv) * at(i + 1, j, axis)
                 + (1 - fu) * fv * at(i, j + 1, axis) + fu * fv * at(i + 1, j + 1, axis))
        out.append((MICRO_TRIG_SHIFT_MM[axis] + local) / mm)
    return out[0], out[1]


def micro_true_point(col: float, row: float, height_in=None) -> tuple:
    """A point of an object as the camera sees it (grid units, at the
    gripped surface's height) -> the board point it stands over, by the
    micro trigonometry: pulled toward the nadir by k, then shifted by the
    fine shifts there."""
    nx, ny = micro_nadir()
    k = micro_trig_k(height_in)
    x, y = nx + k * (col - nx), ny + k * (row - ny)
    sx, sy = micro_shift_at(x, y)
    return x + sx, y + sy


def micro_land_cells() -> tuple:
    """The gripper's landing offset in its macro cell, in cells."""
    mm = micro_mm_per_cell()
    return MICRO_TRIG_LAND_MM[0] / mm, MICRO_TRIG_LAND_MM[1] / mm


def micro_macro_cell(pt, reach=None) -> tuple:
    """The macro cell to send the gripper to for a grip at board point `pt`:
    the one whose landing point (its middle plus the landing offset) is
    nearest it -- the macro cell the micro point is in, when the gripper
    lands in the middle. With `reach` (c0, r0, c1, r1), the nearest one the
    gripper can reach."""
    lx, ly = micro_land_cells()
    c0, r0, c1, r1 = reach if reach else (0, 0, CONFIG.n_cols, CONFIG.n_rows)
    return (max(c0, min(c1 - 1, int(math.floor(pt[0] - lx)))),
            max(r0, min(r1 - 1, int(math.floor(pt[1] - ly)))))


def micro_landing(cell) -> tuple:
    """Where the gripper comes down for macro cell `cell`, grid units."""
    lx, ly = micro_land_cells()
    return cell[0] + 0.5 + lx, cell[1] + 0.5 + ly


FIXED_UNREACHABLE_ROW_COUNT = 3


def fixed_unreachable_rows() -> set:
    """The last FIXED_UNREACHABLE_ROW_COUNT rows (18-20 on a 20-row board),
    display only."""
    n = min(FIXED_UNREACHABLE_ROW_COUNT, CONFIG.n_rows)
    return set(range(CONFIG.n_rows - n, CONFIG.n_rows))


def reachable_cells():
    """(c0, r0, c1, r1), the half-open block of cells the gripper can work
    in -- the board minus the red band Grid.draw paints -- or None when no
    cell is reachable at all.

    The red band is the fixed rows at the bottom of the board, so what is
    left is always one rectangle.
    """
    bad_rows = fixed_unreachable_rows()
    rows = [r for r in range(CONFIG.n_rows) if r not in bad_rows]
    cols = list(range(CONFIG.n_cols))
    if not rows or not cols:
        return None
    return min(cols), min(rows), max(cols) + 1, max(rows) + 1


def _index_spans(indices) -> list:
    """Sorted ints -> contiguous [start, end] runs, e.g. {16,17,18,19} ->
    [[16, 19]]. Shared by the row/column phrasing below."""
    spans = []
    for i in sorted(indices):
        if spans and i == spans[-1][1] + 1:
            spans[-1][1] = i
        else:
            spans.append([i, i])
    return spans


def unreachable_board_note() -> str:
    """The red band Grid.draw paints -- fixed_unreachable_rows() -- as a
    short phrase for a prompt: 'rows 18-20'. Empty when nothing is
    excluded. Nowhere in it is a coordinate a plan may use.
    """
    bad_rows = fixed_unreachable_rows()
    bad_cols = set()
    parts = []
    if bad_rows:
        spans = [f"{CONFIG.rows[a]}-{CONFIG.rows[b]}" if a != b
                else str(CONFIG.rows[a])
                for a, b in _index_spans(bad_rows)]
        parts.append(f"row{'s' if len(bad_rows) > 1 else ''} "
                     + ", ".join(spans))
    if bad_cols:
        spans = [f"{CONFIG.columns[a]}-{CONFIG.columns[b]}" if a != b
                else CONFIG.columns[a]
                for a, b in _index_spans(bad_cols)]
        parts.append(f"column{'s' if len(bad_cols) > 1 else ''} "
                     + ", ".join(spans))
    return " and ".join(parts)


MIN_BOX_SIDE = 40


NAMER_MODELS = ("gpt-6-luna",)


NAMER_MODEL = NAMER_MODELS[0]


PLANNER_MODEL = "gpt-6-luna"


PLANNER_MAX_TOKENS = 16000


PLANNER_EFFORT = "low"


SWEEP_SKIPS_PLANNER = True


PLANNER_PRUNE = True


def read_key_file(path=None) -> str:
    """The key written in openai.txt (`path`), or "" when there is none.

    The first line holding a key wins: blank lines and # comments are
    skipped, and an "OPENAI_API_KEY=" / "export OPENAI_API_KEY=" prefix and
    quotes around the key are taken off, so the file can be a bare key or a
    one-line .env."""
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


FASTSAM_IMGSZ = 640


VISION_CONF = 0.25


VISION_IOU = 0.7


VISION_MAX_AREA = 0.5


VISION_SCENE_HINT = (
    "The photo shows the work area of a small gantry robot, so it may hold "
    "parts of the robot itself (aluminium frame rails, lead screws, smooth "
    "rods, stepper motors, belts, pulleys, a gripper, cables) as well as "
    "everyday objects.")


REGION_BACKGROUND_SHARE = 0.75


COMPONENT_CONTAINMENT = 0.90


NAMER_MAX_SIDE = 1600


NAMER_MAX_TOKENS = 4000


NAMER_REASONING = ("none", "low")


NAMING_MAX_SIDE = 896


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


def object_bbox(contours):
    xs = np.concatenate([c[:, 0, 0] for c in contours])
    ys = np.concatenate([c[:, 0, 1] for c in contours])
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def object_area(contours):
    return sum(cv2.contourArea(c) for c in contours)


COMPONENT_INSIDE = 0.8


def _inside_share(child, parent):
    """The share of `child`'s area that lies inside `parent`'s outline (both
    lists of contours). A box that merely CONTAINS a part says nothing about
    a part standing in a notch of its parent: a sleeve beside the planks
    that frame it is not a part of the planks."""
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
    inside (it's a part of that one: a logo, a button, a sticker), or None.
    Its box must lie inside the parent's box, and most of its area inside the
    parent's outline.
    """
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


def box_center(b):
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def object_centroid(contours):
    """The outline's centre of mass; unlike its box's centre, it turns with the object."""
    moments = [cv2.moments(c) for c in contours]
    a = sum(m["m00"] for m in moments)
    if a <= 0:
        return box_center(object_bbox(contours))
    return sum(m["m10"] for m in moments) / a, sum(m["m01"] for m in moments) / a


def object_color(frame, contours):
    """Mean BGR colour inside the outline, from every 4th pixel (plenty for a mean, and it
    runs on every detection)."""
    x1, y1, x2, y2 = object_bbox(contours)
    crop = np.ascontiguousarray(frame[y1:y2 + 1:4, x1:x2 + 1:4])
    mask = np.zeros(crop.shape[:2], np.uint8)
    cv2.drawContours(mask, [(c - (x1, y1)) // 4 for c in contours], -1, 255, -1)
    return cv2.mean(crop, mask)[:3]


def board_crop(frame, box):
    """The board's own pixels and where they start in the frame: Vision AI's
    region, which in HOS X is the grid box. (None, (0, 0)) for a box too small
    to look at."""
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = box
    ix0, iy0 = max(0, int(round(x0))), max(0, int(round(y0)))
    ix1, iy1 = min(w, int(round(x1))), min(h, int(round(y1)))
    if ix1 - ix0 < 16 or iy1 - iy0 < 16:
        return None, (0, 0)
    return frame[iy0:iy1, ix0:ix1], (ix0, iy0)


def keep_on_board(objects, box):
    """Drops any object whose centre is off the board, and the board's own
    surface: it comes back as one shape covering most of the box (measured
    93% on the bench), which would otherwise make everything on it look like
    a part."""
    x0, y0, x1, y1 = box
    background = REGION_BACKGROUND_SHARE * max(1.0, (x1 - x0) * (y1 - y0))
    kept = []
    for contours in objects:
        bx1, by1, bx2, by2 = object_bbox(contours)
        cx, cy = (bx1 + bx2) / 2, (by1 + by2) / 2
        if x0 <= cx <= x1 and y0 <= cy <= y1 and object_area(contours) < background:
            kept.append(contours)
    return kept


def label_points(objects, parents):
    """A spot well inside each object for its number: the point farthest from its
    edge, ignoring the area its own parts cover, so a notebook's number doesn't
    land on its logo.
    """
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


def naming_images(frame, objects, parents, box, is_part=None, max_side=None):
    """Two JPEGs of the same view, cropped to the board: the plain picture, and one
    with the objects to name outlined and numbered 1..n. The plain one matters: the
    outlines and numbers cover small parts, and the model names them better seeing both.
    `is_part` colours an object red even when the thing it's part of isn't being named.
    `max_side` (NAMER_MAX_SIDE when None) caps the photos' long side; outlines and
    numbers are drawn so they come out the same size however much the photo shrinks.
    """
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
    """naming_prompt for speed: a short question answered one line per number,
    so a call writes about a tenth of what the JSON answer did."""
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
    """The fast reply's lines as parse_naming_reply's JSON entries."""
    entries = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("`").split("|")]
        if len(cells) < 2 or not cells[0].isdigit():
            continue
        cells += [""] * (6 - len(cells))
        n, name, colour, desc, flags, thing = cells[:6]
        if thing.upper() in ("R", "L"):
            flags, thing = flags + thing, ""
        entries.append({"n": n, "name": name, "color": colour.strip("-"),
                        "desc": desc.strip("-"), "robot": "R" in flags.upper(),
                        "loose": "L" in flags.upper(), "thing": thing.strip("-")})
    return entries


def parse_naming_reply(text, n):
    """{number: {"name", "color", "desc", "robot", "loose"}} for every number
    the reply named; "unknown" and numbers out of range are left out."""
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


def colour_word(bgr) -> str:
    """A colour name for a mean BGR value -- the fallback when the naming
    model gave none."""
    if bgr is None:
        return "?"
    px = np.uint8([[[int(max(0, min(255, v))) for v in bgr[:3]]]])
    hue, sat, val = (int(v) for v in cv2.cvtColor(px, cv2.COLOR_BGR2HSV)[0, 0])
    hue *= 2
    if val < 50:
        return "black"
    if sat < 45:
        return "white" if val > 190 else "gray"
    if hue < 15 or hue >= 345:
        return "red" if val > 110 else "brown"
    if hue < 40:
        return "orange" if val > 150 else "brown"
    if hue < 70:
        return "yellow"
    if hue < 165:
        return "green"
    if hue < 260:
        return "blue"
    if hue < 290:
        return "purple"
    return "pink"


def outline_polygon(contours, grid: Grid):
    """An object's outline as HOS X's polygon: (col, row) points in grid units,
    from its largest contour, simplified to a few dozen vertices -- enough
    to follow the shape, few enough for polygon_to_cells to stay quick."""
    c = max(contours, key=cv2.contourArea)
    if len(c) < 3:
        return None
    eps = max(1.5, 0.005 * cv2.arcLength(c, True))
    approx = cv2.approxPolyDP(c, eps, True).reshape(-1, 2)
    if len(approx) < 3:
        approx = c.reshape(-1, 2)
    poly = [grid.pixel_to_grid(float(x), float(y)) for x, y in approx]
    return poly if _poly_area(poly) > 1e-6 else None


THING_JOIN_PAD = 0.02


THING_SEAM = 0.08


THING_PIECE_WORDS = frozenset((
    "handle", "head", "grip", "neck", "shaft", "stick", "pole", "bristles",
    "bristle", "brush head", "lip", "edge", "rim", "base", "floor", "wall",
    "tray", "body", "blade", "connector", "collar", "ring", "cap"))


def thing_groups(keys, objects, thing_of, frame_shape=None, name_of=None,
                 doubtful=None):
    """[(thing, [indices])]: the outlines in `keys` the namer called pieces of
    one thing (the same thing_of(i)) whose boxes meet, two or more each. An
    outline NAMED for a thing that other pieces belong to (the namer called
    the brush's main piece "hand brush", its bristles a piece of "hand
    brush") is that thing's main body and joins them. Two separate dustpans
    on one board stay two: their pieces do not touch. Pieces join only along
    a shared seam (seam_share, THING_SEAM); the body on any contact.
    `doubtful`, a set, gets the pieces that touch their thing without sharing
    a seam with it."""
    pad = THING_JOIN_PAD * max(frame_shape[:2]) if frame_shape else 20.0
    by_thing = {}
    bodies = set()
    for i in keys:
        t = str(thing_of(i) or "").strip().lower()
        if t:
            by_thing.setdefault(t, []).append(i)
    if name_of is not None:
        loose = []
        for i in keys:
            if str(thing_of(i) or "").strip():
                continue
            n = str(name_of(i) or "").strip().lower()
            if n in by_thing:
                by_thing[n].append(i)
                bodies.add(i)
                continue
            hit = [t for t in by_thing if re.search(rf"(?<!\w){re.escape(t)}(?!\w)", n)]
            if len(hit) == 1:
                by_thing[hit[0]].append(i)
            elif n in THING_PIECE_WORDS:
                loose.append(i)
        for i in loose:
            bi = object_bbox(objects[i])
            near = [t for t, idx in by_thing.items() if any(
                bi[0] - pad <= object_bbox(objects[j])[2]
                and object_bbox(objects[j])[0] - pad <= bi[2]
                and bi[1] - pad <= object_bbox(objects[j])[3]
                and object_bbox(objects[j])[1] - pad <= bi[3] for j in idx)]
            if len(near) == 1:
                by_thing[near[0]].append(i)
    groups = []
    for thing, idx in by_thing.items():
        boxes = {i: object_bbox(objects[i]) for i in idx}
        root = {i: i for i in idx}

        def find(i):
            while root[i] != i:
                root[i] = root[root[i]]
                i = root[i]
            return i

        for a in idx:
            for b in idx:
                if a < b:
                    ba, bb = boxes[a], boxes[b]
                    if not (ba[0] - pad <= bb[2] and bb[0] - pad <= ba[2]
                            and ba[1] - pad <= bb[3] and bb[1] - pad <= ba[3]):
                        continue
                    seam = seam_share(objects[a], objects[b])
                    if seam >= THING_SEAM or (seam > 0 and (a in bodies or b in bodies)):
                        root[find(a)] = find(b)
        sets = {}
        for i in idx:
            sets.setdefault(find(i), []).append(i)
        joined = [m for m in sets.values() if len(m) > 1]
        groups += [(thing, sorted(m)) for m in joined]
        if doubtful is not None:
            for m in sets.values():
                if len(m) == 1 and any(seam_share(objects[m[0]], objects[j]) > 0
                                       for g in joined for j in g):
                    doubtful.add(m[0])
    return groups


def seam_share(a, b):
    """How much of the smaller of two outlines' edges runs along the other:
    0 for outlines apart, ~1 for one wrapped round the other. Pieces of one
    thing share seams; a floor line crossing under a tool only touches it."""
    pts = np.concatenate([c.reshape(-1, 2) for c in list(a) + list(b)])
    x0, y0 = (pts.min(0) - 6).astype(int)
    x1, y1 = (pts.max(0) + 6).astype(int)
    shape = (y1 - y0 + 1, x1 - x0 + 1)
    ma, mb = np.zeros(shape, np.uint8), np.zeros(shape, np.uint8)
    cv2.drawContours(ma, [(c - (x0, y0)).astype(np.int32) for c in a], -1, 255, -1)
    cv2.drawContours(mb, [(c - (x0, y0)).astype(np.int32) for c in b], -1, 255, -1)
    touch = np.count_nonzero(cv2.bitwise_and(cv2.dilate(ma, np.ones((9, 9), np.uint8)), mb))
    edge = min(sum(cv2.arcLength(c, True) for c in a),
               sum(cv2.arcLength(c, True) for c in b))
    return touch / 4.5 / max(1.0, edge)


LIP_WORDS_RE = re.compile(r"(?<!\w)(lip|edge|blade|mouth|opening)(?!\w)")


def compass(dx, dy):
    """'up', 'down-right', ... for a step of (dx, dy) grid units (rows go down)."""
    names = ("right", "up-right", "up", "up-left", "left", "down-left",
             "down", "down-right")
    return names[int(((math.degrees(math.atan2(-dy, dx)) % 360) + 22.5) // 45) % 8]


TRAY_WORDS_RE = re.compile(
    r"(?<!\w)(tray|pan|scoop|inside|interior|floor|base|basin|bowl|hollow)(?!\w)")


LIP_EDGE_MIN = 0.42


LIP_EDGE_SURE = 0.6


TRAY_MIN_SHARE = 0.25


def edge_share(part, whole):
    """How much of `part`'s outline runs along `whole`'s outer edge, 0..1.
    A dustpan's real lip IS its edge; a brush lying across the pan, named
    "lip" by mistake, is inside it."""
    pts = np.concatenate([c.reshape(-1, 2) for c in list(part) + list(whole)])
    x0, y0 = (pts.min(0) - 8).astype(int)
    x1, y1 = (pts.max(0) + 8).astype(int)
    shape = (y1 - y0 + 1, x1 - x0 + 1)
    band, line = np.zeros(shape, np.uint8), np.zeros(shape, np.uint8)
    cv2.drawContours(band, [(c - (x0, y0)).astype(np.int32) for c in whole], -1, 255, 9)
    cv2.drawContours(line, [(c - (x0, y0)).astype(np.int32) for c in part], -1, 255, 1)
    total = np.count_nonzero(line)
    return np.count_nonzero(cv2.bitwise_and(band, line)) / float(max(1, total))


MOUTH_WALL_MAX = 0.15


def _outer_mouth(part, whole):
    """The pan's mouth from its own outline, as pixel ends (a, b), or None:
    the longest straight side of `whole` that `part` (its tray, or its lip)
    runs along for at least half the side's length, facing within 45
    degrees of the way the part's place in the pan says (the side it sits
    nearest). The pan's outline holds the whole lip even where something
    lies across the tray, so the lip cannot lose to a side wall the way the
    tray's own sides could. An end is trimmed to the part's span when the
    part stops a wall's thickness short of it."""
    edge_c = max(whole, key=cv2.contourArea)
    part_c = max(part, key=cv2.contourArea)
    pts = np.concatenate([c.reshape(-1, 2) for c in list(part) + list(whole)])
    size = float(np.hypot(*(pts.max(0) - pts.min(0))))
    close = max(15.0, 0.08 * size)
    wx, wy, ww, wh = cv2.boundingRect(edge_c)
    px, py, pw, ph = cv2.boundingRect(part_c)
    gap = {"left": px - wx, "right": (wx + ww) - (px + pw),
           "up": py - wy, "down": (wy + wh) - (py + ph)}
    side = min(gap, key=gap.get)
    across = ("up", "down") if side in ("left", "right") else ("left", "right")
    also = [k for k in across if gap[k] <= max(10.0, 1.5 * gap[side])]
    if len(also) == 1:
        v, h = (side, also[0]) if side in ("up", "down") else (also[0], side)
        want = f"{v}-{h}"
    else:
        want = side
    m = cv2.moments(part_c)
    if m["m00"] <= 0:
        return None
    inside = np.array([m["m10"] / m["m00"], m["m01"] / m["m00"]])
    poly = cv2.approxPolyDP(edge_c, 0.012 * cv2.arcLength(edge_c, True), True).reshape(-1, 2)
    best, best_len = None, 0.0
    for k in range(len(poly)):
        p0 = poly[k].astype(np.float64)
        p1 = poly[(k + 1) % len(poly)].astype(np.float64)
        length = float(np.hypot(*(p1 - p0)))
        if length < 0.2 * size or length <= best_len:
            continue
        near = np.mean([abs(cv2.pointPolygonTest(part_c, (float(x), float(y)), True)) <= close
                        for x, y in (p0 + (p1 - p0) * f for f in np.linspace(0.05, 0.95, 11))])
        if near < 0.5:
            continue
        nx, ny = -(p1 - p0)[1] / length, (p1 - p0)[0] / length
        if ((p0 + p1) / 2.0 - inside) @ np.array([nx, ny]) < 0:
            nx, ny = -nx, -ny
        apart = abs(_COMPASS.index(compass(nx, ny)) - _COMPASS.index(want)) % 8
        if min(apart, 8 - apart) > 1:
            continue
        best, best_len = (p0, p1), length
    if best is None:
        return None
    p0, p1 = best
    u = (p1 - p0) / best_len
    t = (part_c.reshape(-1, 2).astype(np.float64) - p0) @ u
    lo, hi = max(0.0, float(t.min())), min(best_len, float(t.max()))
    wall = MOUTH_WALL_MAX * best_len
    lo = lo if lo <= wall else 0.0
    hi = hi if best_len - hi <= wall else best_len
    return p0 + u * lo, p0 + u * hi


def mouth_line(part, whole, grid):
    """The mouth as a straight segment ((col, row), (col, row)) in grid
    units, or None: from the pan's own outline (_outer_mouth) when it can;
    else the longest stretch of `part`'s outline lying on `whole`'s outer
    edge (for a dustpan's tray, that stretch is the mouth: everywhere else
    walls stand between the tray and the outside), or the part's longest
    straight side along the edge."""
    outer = _outer_mouth(part, whole)
    if outer is not None:
        a, b = outer
        return (grid.pixel_to_grid(float(a[0]), float(a[1])),
                grid.pixel_to_grid(float(b[0]), float(b[1])))
    pts = np.concatenate([c.reshape(-1, 2) for c in list(part) + list(whole)])
    x0, y0 = (pts.min(0) - 8).astype(int)
    x1, y1 = (pts.max(0) + 8).astype(int)
    shape = (y1 - y0 + 1, x1 - x0 + 1)
    band, line = np.zeros(shape, np.uint8), np.zeros(shape, np.uint8)
    cv2.drawContours(band, [(c - (x0, y0)).astype(np.int32) for c in whole], -1, 255, 9)
    cv2.drawContours(line, [(c - (x0, y0)).astype(np.int32) for c in part], -1, 255, 1)
    on = cv2.bitwise_and(band, line)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(
        cv2.dilate(on, np.ones((5, 5), np.uint8)), connectivity=8)
    best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA])) if n > 1 else 0
    ys, xs = np.nonzero((labels == best) & (on > 0)) if n > 1 else (np.zeros(0, int),) * 2
    found = None
    q = np.stack([xs + x0, ys + y0], 1).astype(np.float64)
    if len(xs) >= 12:
        mid = q.mean(0)
        _, spread, axes = np.linalg.svd(q - mid, full_matrices=False)
        if spread[1] <= 0.3 * spread[0]:
            t = (q - mid) @ axes[0]
            found = (mid + axes[0] * t.min(), mid + axes[0] * t.max())
    edge_c = max(whole, key=cv2.contourArea)
    size = float(np.hypot(*(pts.max(0) - pts.min(0))))
    reach = max(12.0, 0.06 * size)

    def gap(x, y):
        return abs(cv2.pointPolygonTest(edge_c, (float(x), float(y)), True))

    def by_edge(x, y, within=None):
        return gap(x, y) <= (reach if within is None else within)

    def along_edge(x, y, within):
        """Still along the pan's edge: close to it, and not outside the pan
        (past a corner the line leaves the outline)."""
        d = cv2.pointPolygonTest(edge_c, (float(x), float(y)), True)
        return -3.0 <= d <= within

    tray_c = max(part, key=cv2.contourArea)
    poly = cv2.approxPolyDP(tray_c, 0.015 * cv2.arcLength(tray_c, True), True).reshape(-1, 2)
    straight = None
    for k in range(len(poly)):
        p0, p1 = poly[k].astype(np.float64), poly[(k + 1) % len(poly)].astype(np.float64)
        length = float(np.hypot(*(p1 - p0)))
        if length < 0.25 * size or (found is not None and length <= float(
                np.hypot(*(found[1] - found[0])))) or (straight is not None and length <= float(
                np.hypot(*(straight[1] - straight[0])))):
            continue
        if all(by_edge(*(p0 + (p1 - p0) * f)) for f in np.linspace(0.1, 0.9, 9)):
            straight = (p0, p1)
    if straight is not None:
        p0, p1 = straight
        close = min(reach, 6.0 + max(gap(*(p0 + (p1 - p0) * f))
                                     for f in np.linspace(0.1, 0.9, 9)))
        step = (p1 - p0) / max(1e-6, float(np.hypot(*(p1 - p0)))) * 4.0
        while along_edge(*(p1 + step), close) and float(np.hypot(*(p1 - p0))) < size:
            p1 = p1 + step
        while along_edge(*(p0 - step), close) and float(np.hypot(*(p1 - p0))) < size:
            p0 = p0 - step
        found = (p0, p1)
    if found is None:
        return None
    a, b = found
    return (grid.pixel_to_grid(float(a[0]), float(a[1])),
            grid.pixel_to_grid(float(b[0]), float(b[1])))


def _mouth_note(mouth, inside):
    """("down-right", "from H9 to M6, about 5.2 cells wide") for a mouth
    segment, facing away from the point `inside` (the tray's centre)."""
    (ax, ay), (bx, by) = mouth
    width = math.hypot(bx - ax, by - ay)
    if width < 0.75:
        return None
    nx, ny = -(by - ay) / width, (bx - ax) / width
    mx, my = (ax + bx) / 2.0, (ay + by) / 2.0
    if (mx - inside[0]) * nx + (my - inside[1]) * ny < 0:
        nx, ny = -nx, -ny
    ends = []
    for x, y in ((ax, ay), (bx, by)):
        cell = (min(CONFIG.n_cols - 1, max(0, int(x))), min(CONFIG.n_rows - 1, max(0, int(y))))
        ends.append(coordinate_name(*cell))
    return (compass(nx, ny), f"from {ends[0]} to {ends[1]}, about {width:.1f} cells wide",
            {"a": (ax, ay), "b": (bx, by), "n": (nx, ny)})


def _box_of(poly):
    xs, ys = [q[0] for q in poly], [q[1] for q in poly]
    return min(xs), min(ys), max(xs), max(ys)


def _centre_of(e):
    return e.get("center_pt") or (lambda c: c and (c[0] + 0.5, c[1] + 0.5))(
        parse_coordinate(str(e.get("center") or "")))


_COMPASS = ("right", "up-right", "up", "up-left", "left", "down-left", "down",
            "down-right")


def note_opening(entry):
    """Which way an object's opening faces, in its DESC, when its parts show
    it: a lip lying along the object's outer edge (from the object's centre
    to the lip's), or a tray that reaches the edge on one side (that side).
    A lip lying along the edge for LIP_EDGE_SURE or more is taken as it is;
    a lip that only just qualifies and a tray disagreeing by more than 45
    degrees: nothing is written - a wrong direction is worse than none.
    (Measured on photos: a real rubber lip 0.89 along the edge, a brush's
    top named "lip" by mistake 0.32; a floor patch is no tray.)"""
    comps = entry.get("components") or []
    poly, centre = entry.get("polygon"), _centre_of(entry)
    if not comps or not poly or not centre:
        return
    lip_dir = lip = None
    lips = [c for c in comps if LIP_WORDS_RE.search(str(c.get("name") or ""))
            and c.get("edge", 0.0) >= LIP_EDGE_MIN]
    if lips:
        lip = max(lips, key=lambda c: len(_touch_cells(c)))
        at = _centre_of(lip)
        if at and (abs(at[0] - centre[0]) >= 0.25 or abs(at[1] - centre[1]) >= 0.25):
            lip_dir = compass(at[0] - centre[0], at[1] - centre[1])
    tray_dir = tray = None
    whole = max(_poly_area(poly), 1e-6)
    trays = [c for c in comps if TRAY_WORDS_RE.search(str(c.get("name") or ""))
             and c.get("polygon") and _poly_area(c["polygon"]) >= TRAY_MIN_SHARE * whole]
    if trays:
        tray = max(trays, key=lambda c: _poly_area(c["polygon"]))
        ox0, oy0, ox1, oy1 = _box_of(poly)
        tx0, ty0, tx1, ty1 = _box_of(tray["polygon"])
        gap = {"left": tx0 - ox0, "right": ox1 - tx1, "up": ty0 - oy0,
               "down": oy1 - ty1}
        side = min(gap, key=gap.get)
        rest = sorted(v for k, v in gap.items() if k != side)
        if gap[side] <= 0.6 * rest[0] or rest[0] - gap[side] >= 0.75:
            across = ("up", "down") if side in ("left", "right") else ("left", "right")
            also = [k for k in across if gap[k] <= max(0.5, 1.5 * gap[side])]
            if len(also) == 1:
                vertical, horizontal = ((side, also[0]) if side in ("up", "down")
                                        else (also[0], side))
                tray_dir = f"{vertical}-{horizontal}"
            else:
                tray_dir = side
    if lip_dir and tray_dir and lip.get("edge", 0.0) < LIP_EDGE_SURE:
        apart = abs(_COMPASS.index(lip_dir) - _COMPASS.index(tray_dir)) % 8
        if min(apart, 8 - apart) > 1:
            return
    span = None
    if lip_dir and lip.get("mouth"):
        span = _mouth_note(lip["mouth"], centre)
        if span:
            apart = abs(_COMPASS.index(span[0]) - _COMPASS.index(lip_dir)) % 8
            if min(apart, 8 - apart) > 1:
                span = None
    elif tray is not None and tray.get("mouth") and not lip_dir:
        span = _mouth_note(tray["mouth"], _centre_of(tray) or centre)
        if span and tray_dir:
            apart = abs(_COMPASS.index(span[0]) - _COMPASS.index(tray_dir)) % 8
            if min(apart, 8 - apart) > 1:
                span = None
    if lip_dir:
        face = span[0] if span else lip_dir
        note = f"opening (its {lip['name']}) faces {face}"
    elif tray_dir or span:
        face = span[0] if span else tray_dir
        note = f"opening faces {face} (where its {tray['name']} reaches the edge)"
    else:
        return
    if span:
        note += f"; its mouth runs {span[1]}"
        entry["mouth_geo"] = span[2]
    elif tray is not None and not lip_dir and tray_dir:
        k = _COMPASS.index(tray_dir)
        dx, dy = math.cos(math.radians(45 * k)), -math.sin(math.radians(45 * k))
        pts = np.array(tray["polygon"], dtype=np.float64)
        across = pts @ np.array([-dy, dx])
        along = pts @ np.array([dx, dy])
        front = pts[along >= along.max() - 0.15 * (along.max() - along.min())]
        fx, fy = front.mean(0)
        cell = (min(CONFIG.n_cols - 1, max(0, int(fx))), min(CONFIG.n_rows - 1, max(0, int(fy))))
        note += (f"; its mouth is about {across.max() - across.min():.1f} cells wide, "
                 f"centred near {coordinate_name(*cell)}")
        mid = (across.max() + across.min()) / 2.0
        half = (across.max() - across.min()) / 2.0
        base = np.array([fx, fy]) - np.array([-dy, dx]) * ((np.array([fx, fy]) @ np.array([-dy, dx])) - mid)
        entry["mouth_geo"] = {"a": tuple(base - np.array([-dy, dx]) * half),
                              "b": tuple(base + np.array([-dy, dx]) * half),
                              "n": (dx, dy)}
    entry["desc"] = f"{entry.get('desc', '')}; {note}".lstrip("; ")


def _flat_side_mouth(pts, c, size):
    """The mouth of a pan outlined without its handle, as guess_mouth's dict,
    or None: its one long straight side (a D-shaped pan's flat edge), facing
    away from the middle. A shape with no side clearly longer than the rest
    (a rectangle, a circle) gives none."""
    cnt = np.round(pts * 100).astype(np.int32).reshape(-1, 1, 2)
    poly2 = cv2.approxPolyDP(cnt, 0.012 * cv2.arcLength(cnt, True), True).reshape(-1, 2) / 100.0
    sides = []
    for i in range(len(poly2)):
        p0, p1 = poly2[i], poly2[(i + 1) % len(poly2)]
        sides.append((float(np.hypot(*(p1 - p0))), p0, p1))
    sides.sort(key=lambda t: -t[0])
    if not sides or sides[0][0] < 0.45 * size:
        return None
    if len(sides) > 1 and sides[0][0] < 1.6 * sides[1][0]:
        return None
    length, p0, p1 = sides[0]
    n = np.array([-(p1 - p0)[1], (p1 - p0)[0]]) / length
    if ((p0 + p1) / 2.0 - c) @ n < 0:
        n = -n
    return {"a": tuple(p0), "b": tuple(p1), "n": (float(n[0]), float(n[1]))}


def guess_mouth(poly):
    """{"a", "b", "n"} (grid units) for a dustpan outlined whole, or None:
    its handle is the far protrusion, and its mouth the longest straight
    side facing away from the handle (within about 45 degrees). Without a
    handle in the outline: its one long flat side."""
    try:
        pts = np.array([(float(x), float(y)) for x, y in poly], np.float64)
    except (TypeError, ValueError):
        return None
    if len(pts) < 3:
        return None
    size = float(np.hypot(*np.ptp(pts, axis=0)))
    c = np.array(_poly_centroid([tuple(q) for q in pts]), np.float64)
    dense = []
    for i, a in enumerate(pts):
        b = pts[(i + 1) % len(pts)]
        k = max(1, int(math.ceil(float(np.hypot(*(b - a))) / 0.1)))
        dense.extend(a + (b - a) * j / k for j in range(k))
    dense = np.array(dense)
    dist = np.hypot(*(dense - c).T)
    tip = dense[int(dist.argmax())]
    if float(dist.max()) < 1.3 * float(np.median(dist)):
        return _flat_side_mouth(pts, c, size)
    away = -(tip - c) / max(1e-9, float(np.hypot(*(tip - c))))
    cnt = np.round(pts * 100).astype(np.int32).reshape(-1, 1, 2)
    poly2 = cv2.approxPolyDP(cnt, 0.012 * cv2.arcLength(cnt, True), True).reshape(-1, 2) / 100.0
    best, best_len = None, 0.0
    for i in range(len(poly2)):
        p0, p1 = poly2[i], poly2[(i + 1) % len(poly2)]
        length = float(np.hypot(*(p1 - p0)))
        if length < 0.25 * size or length <= best_len:
            continue
        n = np.array([-(p1 - p0)[1], (p1 - p0)[0]]) / length
        if ((p0 + p1) / 2.0 - c) @ n < 0:
            n = -n
        if n @ away >= 0.7:
            best, best_len = (p0, p1, n), length
    if best is None:
        return None
    p0, p1, n = best
    return {"a": tuple(p0), "b": tuple(p1), "n": (float(n[0]), float(n[1]))}


SWEEP_TASK_RE = re.compile(r"(?<!\w)(sweep\w*|broom\w*|dust ?pan|dustpan)(?!\w)", re.I)


SWEEP_MIN_STROKES = 4


SWEEP_DEPTH = 5


SWEEP_STOP_IN = 0.15


SWEEP_LIP_IN = 0.5


SWEEP_FULL = (0.45, 1.0)


SWEEP_BACK = 0.3


SWEEP_WALL = 0.05


_COLLECTOR_RE = re.compile(r"(?<!\w)(dust ?pan|dustpan|scoop|collector)(?!\w)")


_BRUSH_RE = re.compile(r"(?<!\w)(broom|brush|sweeper|whisk)(?!\w)")


_BRISTLE_RE = re.compile(r"(?<!\w)(bristles?|brush head|broom head|head)(?!\w)")


_DEBRIS_RE = re.compile(
    r"(?<!\w)(dust|dirt|debris|crumbs?|scraps?|litter|trash|rubbish|leaves|leaf|"
    r"sand|rice|seeds?|grains?|chips|flakes|lint|fluff|mess|spill|particles|"
    r"bits|pieces|wrappers?)(?!\w)")


def is_sweep_task(task) -> bool:
    return bool(SWEEP_TASK_RE.search(task or ""))


def _names_of(o):
    aka = o.get("aka") or []
    aka = [aka] if isinstance(aka, str) else list(aka)
    return " ".join([str(o.get("name") or "")] + [str(a) for a in aka]).lower()


def _goto_line(cell):
    name = coordinate_name(*cell)
    letters = "".join(ch for ch in name if ch.isalpha())
    return f"goto_coordinate = {letters}, {name[len(letters):]}"


def gantry_stop(pos, cell):
    """Where the claw comes to rest for a goto to `cell` from `pos` (cells;
    `pos` continuous). The gantry runs one axis at a time, vertical first
    (build_path_commands), and the guidance stops it the moment the tag is
    seen inside the target cell: just past the edge it came in by. An axis
    that did not have to move keeps its place."""
    x, y = float(pos[0]), float(pos[1])
    c, r = cell
    if r != math.floor(y):
        y = r + SWEEP_STOP_IN if r > y else r + 1 - SWEEP_STOP_IN
    if c != math.floor(x):
        x = c + SWEEP_STOP_IN if c > x else c + 1 - SWEEP_STOP_IN
    return np.array([x, y])


def _fill_points(polys, step):
    """Points (cells, continuous) filling the given outlines, edges included."""
    if not polys:
        return np.zeros((0, 2))
    k = int(round(1.0 / step))
    allp = np.vstack(polys)
    lo = np.floor(allp.min(0)) - 1
    size = ((np.ceil(allp.max(0)) + 1 - lo) * k).astype(int) + 1
    mask = np.zeros((size[1], size[0]), np.uint8)
    for poly in polys:
        cv2.fillPoly(mask, [np.round((poly - lo) * k).astype(np.int32)], 1)
    ys, xs = np.nonzero(mask)
    return np.stack([xs, ys], 1) / float(k) + lo


def _cell_square(c):
    return np.array([(c[0], c[1]), (c[0] + 1, c[1]), (c[0] + 1, c[1] + 1), (c[0], c[1] + 1)],
                    np.float64)


def sweep_recipe(objects):
    """The sweep, computed: {"lines", "lanes", "covered", "target", "brush",
    "collector", "dirt_lanes", "note", ...} -- or {"note": why not} / None
    when the board has no dustpan with a measured mouth and no brush.

    Built for how the gantry really moves (one axis at a time, stopping just
    inside a cell's edge -- gantry_stop):
      - the brush is picked up on its left side (its handle's), coming in
        diagonally from a neighbour, so the claw's resting point -- and so
        the bristles' place relative to it -- is known;
      - every stroke is ONE straight move along the axis that points most
        nearly into the mouth, from behind the dust until the bristles'
        front is SWEEP_LIP_IN past the lip, never onto the pan's walls;
        lanes sit side by side across the mouth, overlapping;
      - dust off to the side of the mouth (outside what those strokes can
        carry in, outlined dirt included) is first pushed sideways into
        their path (feed strokes) -- a sideways slide never carries a pile,
        so nothing slides along the lip;
      - each stroke start is lined up from the side that puts the claw
        where the lane needs it.
    Commands are the CLAW's cells (the pickup is at the grip cell already,
    so Gripper AI has nothing to shift)."""
    pans = [o for o in objects or () if _COLLECTOR_RE.search(_names_of(o))
            and (o.get("mouth_geo") or o.get("polygon"))]
    pans.sort(key=lambda o: not o.get("mouth_geo"))
    brushes = [o for o in objects or () if _BRUSH_RE.search(_names_of(o))
               and not _COLLECTOR_RE.search(_names_of(o))]
    if not pans or not brushes:
        return None
    pan, brush = pans[0], brushes[0]
    pick_notes = []
    geo = pan.get("mouth_geo")
    if not geo:
        geo = _mouth_trimmed(pan.get("polygon"))
        if not geo:
            return {"note": f"the {pan['name']}'s mouth could not be told from its outline"}
        pick_notes.append(f"the {pan['name']}'s mouth is taken from its shape "
                          "(the side facing away from its handle, or its long flat side)")
    home = parse_coordinate(str(brush.get("center") or ""))
    if home is None:
        return {"note": "the brush has no cell to pick it up at"}
    cells, polys = [], []
    for comp in brush.get("components") or []:
        if _BRISTLE_RE.search(str(comp.get("name") or "").lower()):
            cells += [parse_coordinate(x) for x in _touch_cells(comp)]
            if comp.get("polygon") and len(comp["polygon"]) >= 3:
                polys.append(np.array(comp["polygon"], np.float64))
    cells = [c for c in cells if c is not None] or [
        c for c in (parse_coordinate(x) for x in _touch_cells(brush)) if c is not None]
    if not cells:
        return {"note": "the brush's bristles have no cells"}
    reach = reachable_cells()
    if reach is None:
        return {"note": "no cell is reachable"}

    def reachable(c):
        return reach[0] <= c[0] < reach[2] and reach[1] <= c[1] < reach[3]

    if not reachable(home):
        return {"note": f"the brush at {coordinate_name(*home)} is out of reach"}
    A, B = np.array(geo["a"], np.float64), np.array(geo["b"], np.float64)
    N = np.array(geo["n"], np.float64)
    N /= max(1e-9, float(np.hypot(*N)))
    W = float(np.hypot(*(B - A)))
    if W < 0.75:
        return {"note": "the dustpan's mouth is too short to sweep into"}
    T = (B - A) / W
    L = (A + B) / 2.0
    bristles = _fill_points(polys or [_cell_square(c) for c in cells], 0.1)
    bw = float(np.ptp(bristles @ T))
    if bw > W + 1.5:
        return {"note": f"the bristles ({bw:.1f} cells across) are wider than the "
                        f"dustpan's mouth ({W:.1f} cells)"}
    grip_pt = geometric_grip(brush, reachable_cells())
    grip = (micro_macro_cell(grip_pt, reachable_cells()) if grip_pt is not None
            else None) or home
    if not reachable(grip):
        grip = home
    outline = brush.get("polygon")
    shape = (np.array(outline, np.float32).reshape(-1, 1, 2)
             if outline and len(outline) >= 3 else None)
    own = np.array([(c + 0.5, r + 0.5) for c, r in
                    (parse_coordinate(x) for x in _touch_cells(brush)) if c is not None]
                   or [(home[0] + 0.5, home[1] + 0.5)])
    corners = []
    for sx in (1, -1):
        for sy in (-1, 1):
            wp = (grip[0] + sx, grip[1] + sy)
            if not reachable(wp):
                continue
            q = gantry_stop((wp[0] + 0.5, wp[1] + 0.5), grip)
            depth = (cv2.pointPolygonTest(shape, (float(q[0]), float(q[1])), True)
                     if shape is not None else -float(np.hypot(*(own - q).T).min()))
            corners.append((depth, wp, q))
    corners.sort(key=lambda c: -c[0])
    firm = ([c for c in corners if c[0] >= min(0.1, corners[0][0]) - 1e-9]
            if corners else [])

    half = W / 2.0 - SWEEP_WALL
    k_px = 10
    pan_poly = pan.get("polygon")
    if pan_poly and len(pan_poly) >= 3:
        mask = np.zeros((CONFIG.n_rows * k_px, CONFIG.n_cols * k_px), np.uint8)
        cv2.fillPoly(mask, [np.round(np.array(pan_poly, np.float64) * k_px).astype(np.int32)], 1)
        mask = cv2.dilate(mask, np.ones((3, 3), np.uint8))

        def in_pan(X):
            ix = np.clip((X[:, 0] * k_px).astype(int), 0, mask.shape[1] - 1)
            iy = np.clip((X[:, 1] * k_px).astype(int), 0, mask.shape[0] - 1)
            return mask[iy, ix] > 0
    else:
        def in_pan(X):
            q = X - L
            return (q @ N < 0.1) & (np.abs(q @ T) < W / 2.0 + 0.6)

    grid_a = np.arange(0.5, SWEEP_DEPTH + 1e-9, 0.25)
    grid_b = np.arange(-half, half + 1e-9, 0.25)
    pts0 = np.array([L + a * N + b * T for a in grid_a for b in grid_b])
    target = set()
    for c in range(CONFIG.n_cols):
        for r in range(CONFIG.n_rows):
            q = np.array([c + 0.5, r + 0.5]) - L
            if 0.5 <= q @ N <= SWEEP_DEPTH and abs(q @ T) <= W / 2.0:
                target.add((c, r))
    for d in objects or ():
        if d is pan or d is brush or not _DEBRIS_RE.search(_names_of(d)):
            continue
        dc = [c for c in (parse_coordinate(x) for x in _touch_cells(d)) if c is not None]
        if not dc:
            continue
        dp = _fill_points([np.array(d["polygon"], np.float64)]
                          if d.get("polygon") and len(d["polygon"]) >= 3
                          else [_cell_square(c) for c in dc], 0.25)
        q = dp - L
        dp = dp[~((q @ N < 0) & (np.abs(q @ T) < W / 2.0))]
        if len(dp):
            target |= set(dc)
            pts0 = np.vstack([pts0, dp])
    tcells = sorted(target)
    tpts0 = np.array([(c + 0.5, r + 0.5) for c, r in tcells]) if tcells else np.zeros((0, 2))

    def place(pos, want, precise, fits=None):
        """Gotos to a cell near `want` (a claw point) whose resting point
        is nearest `want` along `precise` (x or y) and `fits`: straight
        there, or lined up from the neighbour on either side along that
        axis. -> (gotos, resting point), or None."""
        best_p = None
        base = (int(math.floor(want[0])), int(math.floor(want[1])))
        other = np.abs(np.array([precise[1], precise[0]]))
        for dx in (-2, -1, 0, 1, 2):
            for dy in (-2, -1, 0, 1, 2):
                cell = (base[0] + dx, base[1] + dy)
                if not reachable(cell):
                    continue
                for way in ([cell],):
                    if not all(reachable(c) for c in way):
                        continue
                    q = np.array(pos, np.float64)
                    for c in way:
                        q = gantry_stop(q, c)
                    if fits is not None and not fits(q):
                        continue
                    score = (10 * abs((q - want) @ precise) + abs((q - want) @ other)
                             + 0.01 * (len(way) - 1))
                    if best_p is None or score < best_p[0]:
                        best_p = (score, way, q)
        return None if best_p is None else (best_p[1], best_p[2])

    axes = {"up": (0.0, -1.0), "down": (0.0, 1.0), "left": (-1.0, 0.0), "right": (1.0, 0.0)}

    def sweep_with(approach, p_pick, full_lag):
        """The best sweep with the claw resting at p_pick on the brush."""
        S = bristles - p_pick
        pan_depth = 2.0
        if pan.get("polygon"):
            fill = np.zeros((CONFIG.n_rows * 10, CONFIG.n_cols * 10), np.uint8)
            cv2.fillPoly(fill, [np.round(np.array(pan["polygon"], np.float64) * 10).astype(np.int32)], 1)
            inner = cv2.erode(fill, np.ones((7, 7), np.uint8))
            ts = np.linspace(-half, half, 41)
            pan_depth = 0.0
            for d in np.arange(0.5, 16.01, 0.25):
                row = L - d * N + np.outer(ts, T)
                ix = np.clip((row[:, 0] * 10).astype(int), 0, inner.shape[1] - 1)
                iy = np.clip((row[:, 1] * 10).astype(int), 0, inner.shape[0] - 1)
                if (inner[iy, ix] > 0).mean() < 0.9:
                    break
                pan_depth = float(d)

        def legal(P):
            """No bristle on the pan's walls: on the pan's outline only through
            the opening (in front of the lip, or just past it)."""
            X = S + P
            q = X - L
            wall = (np.abs(q @ T) > half + 0.05) | (q @ N < -(max(pan_depth, 2.0) + 0.3))
            return not (in_pan(X) & wall).any()

        def slices(perp, u):
            """The bristles cut across `perp` in 0.1-cell slices (the first one
            starting half a slice before them, so no point sits on a slice's
            edge): each slice's front and back along the move direction `u`."""
            v = S @ perp
            v0 = float(v.min()) - 0.05
            idx = np.floor((v - v0) / 0.1).astype(int)
            a = S @ u
            front = np.full(idx.max() + 1, np.nan)
            back = np.full_like(front, np.nan)
            for k in range(len(front)):
                m = idx == k
                if m.any():
                    front[k], back[k] = a[m].max(), a[m].min()
            return v0, front, back

        def behind(points, q, u, perp):
            """How far along u a claw (across at q) may sit with every point
            that its bristles cover still ahead of their back -- slice by slice,
            so a tilted head's slanted back edge does not leave dust behind."""
            v0, _, back = slices(perp, u)
            pad = np.concatenate([np.full(2, np.nan), back, np.full(2, np.nan)])
            with np.errstate(all="ignore"):
                back = np.nanmax(np.stack([pad[i:i + len(back)] for i in range(5)]), 0)
            k = np.floor((points @ perp - q @ perp - v0) / 0.1).astype(int)
            ok = (k >= 0) & (k < len(back))
            b = np.where(ok, back[np.clip(k, 0, len(back) - 1)], np.nan)
            ok &= ~np.isnan(b)
            return float((points[ok] @ u - b[ok]).min()) - 0.05 if ok.any() else math.inf

        def full_part(perp, u):
            """The bristles' extent across `perp` counting only the slices whose
            front (along u) is within `full_lag` of the foremost: a tilted
            head's thin wedge drags dust only part of the way."""
            v0, front, _ = slices(perp, u)
            full = np.nonzero(~np.isnan(front) & (front >= np.nanmax(front) - full_lag))[0]
            v = S @ perp
            own = np.isin(np.floor((v - v0) / 0.1).astype(int), full)
            return float(v[own].min()), float(v[own].max())

        def carry(points, P0, P1, u, perp):
            """Dust in the bristles' way from P0 to P1 (a straight move along u)
            ends just past their front. -> (points, moved mask)."""
            v0, front, back = slices(perp, u)
            k = np.floor((points @ perp - P0 @ perp - v0) / 0.1).astype(int)
            ok = (k >= 0) & (k < len(front))
            f = np.where(ok, front[np.clip(k, 0, len(front) - 1)], np.nan)
            b = np.where(ok, back[np.clip(k, 0, len(front) - 1)], np.nan)
            a = points @ u
            hit = ~np.isnan(f) & (a >= P0 @ u + b - 1e-9) & (a <= P1 @ u + f)
            out = points.copy()
            out[hit] += ((P1 @ u + f[hit] + 0.05) - a[hit])[:, None] * u
            return out, hit

        def plan(push):
            """The sweep with every stroke into the mouth moving `push`."""
            d1 = np.array(axes[push])
            e = np.abs(d1[::-1])
            ends = [(L - T * half) @ e, (L + T * half) @ e]
            b_lo, b_hi = min(ends), max(ends)
            v0_m, front_m, _ = slices(e, d1)
            lat_m = v0_m + (np.arange(len(front_m)) + 0.5) * 0.1
            live = ~np.isnan(front_m) & (front_m >= np.nanmax(front_m) - full_lag)

            def lip_past(P):
                """How far each bristle slice that meets the lip inside the
                opening has its front past the lip, along the stroke."""
                X = P + np.outer(lat_m[live], e) + np.outer(front_m[live], d1)
                past = ((X - L) @ N) / float(d1 @ N)
                cross = X - np.outer(past, d1)
                return past[np.abs((cross - L) @ T) <= half + 0.05]

            def delivered(P):
                """The front SWEEP_LIP_IN past the lip, and every slice that
                carries dust at least 0.2 past it."""
                past = lip_past(P)
                return len(past) > 0 and past.max() >= SWEEP_LIP_IN and bool((past >= 0.2).all())

            def through(P):
                """Past the lip and on through the pan, to SWEEP_BACK short of its far side."""
                past = lip_past(P)
                return (len(past) > 0 and past.max() >= max(SWEEP_LIP_IN, pan_depth - SWEEP_BACK)
                        and bool((past >= 0.2).all()))

            notes, lines, lanes, stops = [], [], [], []
            if approach is not None:
                lines.append(f"{_goto_line(approach)}   # line up with the {brush['name']}'s grip")
            lines += [f"{_goto_line(grip)}   # pick up the {brush['name']}", "pickup"]
            st = {"pts": pts0.copy(), "tpts": tpts0.copy(), "pos": p_pick.copy(), "feeds": 0,
                  "main": 0}

            def trace(cell0, P0, u, done):
                """A pressed move from P0 along u until `done(P)`, never onto
                the pan. -> (resting point, cell) at its end, or (None, None)."""
                step = (int(round(u[0])), int(round(u[1])))
                P_end, end_cell, n = None, None, 1
                while True:
                    c = (cell0[0] + step[0] * n, cell0[1] + step[1] * n)
                    if not reachable(c):
                        break
                    prev = P0 if P_end is None else P_end
                    P = gantry_stop(prev, c)
                    if not all(legal(prev + (P - prev) * f) for f in np.linspace(0.25, 1.0, 4)):
                        break
                    P_end, end_cell = P, c
                    if done(P):
                        break
                    n += 1
                return P_end, end_cell

            def run_stroke(way, P0, u, perp, done, label, end_note, ends=None):
                """Press at P0, move along u until `done(P)` (or to `ends`, an
                already traced end), release. -> the resting point at the end,
                or None."""
                cell0 = way[-1]
                P_end, end_cell = ends or trace(cell0, P0, u, done)
                if end_cell is None:
                    return None
                for k, c in enumerate(way):
                    lines.append(_goto_line(c) + ("   # " + label if k == len(way) - 1 else
                                                  "   # line up"))
                lines.extend(["press", f"{_goto_line(end_cell)}   # {end_note}", "release"])
                lanes.append([cell0, end_cell])
                stops.append((P0, P_end))
                st["pts"], _ = carry(st["pts"], P0, P_end, u, perp)
                st["tpts"], _ = carry(st["tpts"], P0, P_end, u, perp)
                st["pos"] = P_end
                return P_end

            for side in (-1, 1):
                u = -side * e
                g_lo, g_hi = full_part(d1, u)
                goal = (b_lo + min(1.0, 0.5 * (b_hi - b_lo)) if side < 0
                        else b_hi - min(1.0, 0.5 * (b_hi - b_lo)))
                given_up = np.zeros(len(st["pts"]), bool)
                for _ in range(16):
                    pts = st["pts"]
                    beyond = ((pts @ e < b_lo - 0.4) if side < 0 else (pts @ e > b_hi + 0.4)) & ~given_up
                    if not beyond.any():
                        break
                    a_lo = float((pts[beyond] @ d1).min())
                    row = beyond & (pts @ d1 <= a_lo + (g_hi - g_lo) - 0.05)
                    back = float((pts[row] @ u).min())
                    cover = (lambda q, a_lo=a_lo: q @ d1 + g_lo <= a_lo + 0.05
                             and q @ d1 + g_hi >= a_lo + 0.3)
                    done = ((lambda P: P @ e + float((S @ e).max()) >= goal) if side < 0
                            else (lambda P: P @ e + float((S @ e).min()) <= goal))
                    best_f, seen = None, set()
                    for shift in (0.0, 0.35, 0.7, 1.0, -0.35, -0.7):
                        want = ((back - 0.3 - float((S @ u).min())) * u
                                + (a_lo - g_lo + shift) * d1)
                        rp = pts[row]
                        got = (place(st["pos"], want, d1, lambda q: cover(q) and
                                     q @ u <= behind(rp, q, u, d1))
                               or place(st["pos"], want, d1, cover))
                        if got is None or tuple(np.round(got[1], 3)) in seen:
                            continue
                        seen.add(tuple(np.round(got[1], 3)))
                        P_end, end_cell = trace(got[0][-1], got[1], u, done)
                        if end_cell is None:
                            continue
                        moved, _ = carry(pts, got[1], P_end, u, d1)
                        gain = int((row & ~((moved @ e < b_lo - 0.4) | (moved @ e > b_hi + 0.4))).sum())
                        if best_f is None or gain > best_f[0]:
                            best_f = (gain, got, (P_end, end_cell))
                    if best_f is None or best_f[0] == 0:
                        notes.append(f"dust beside the mouth cannot be reached without "
                                     f"touching the {pan['name']}")
                        given_up |= row
                        continue
                    way, P0 = best_f[1]
                    if P0 @ u > behind(pts[row], P0, u, d1) + 0.05:
                        notes.append("a feed stroke starts short (reach)")
                    end = run_stroke(
                        way, P0, u, d1, done,
                        f"feed {st['feeds'] + 1}: from beyond the dust beside the mouth",
                        f"pushes it in front of the {pan['name']}'s mouth", ends=best_f[2])
                    if end is None:
                        notes.append(f"dust beside the mouth cannot be reached without "
                                     f"touching the {pan['name']}")
                        given_up |= row
                        continue
                    st["feeds"] += 1
                    pts = st["pts"]
                    still = ((pts @ e < b_lo - 0.4) if side < 0 else (pts @ e > b_hi + 0.4)) & row
                    if still.any():
                        notes.append(f"a feed stroke stops at the {pan['name']}'s side")
                        given_up |= still

            f_lo, f_hi = full_part(e, d1)
            g_lo = float((S @ d1).min())
            inside = (lambda q: q @ e + f_lo >= b_lo - 0.05 and q @ e + f_hi <= b_hi + 0.05)
            lo_l, hi_l = b_lo - f_lo, b_hi - f_hi
            if hi_l <= lo_l:
                lats = [0.5 * (lo_l + hi_l)]
            else:
                lats = [lo_l + t for t in range(int(math.floor(hi_l - lo_l + 1e-6)) + 1)]
                if hi_l - lats[-1] > 0.25:
                    lats.append(hi_l)
                if hi_l - lo_l >= SWEEP_MIN_STROKES - 1:
                    lats.extend(lo_l + i for i in range(SWEEP_MIN_STROKES))
                    lats = sorted(set(round(lat, 6) for lat in lats))
            if abs(lats[-1] - st["pos"] @ e) < abs(lats[0] - st["pos"] @ e):
                lats.reverse()
            used = set()
            for lat in lats:
                k = st["main"] + 1
                fits = (lambda q, u=used: inside(q) and int(math.floor(q @ e)) not in u)
                pts = st["pts"]
                ahead = ((pts - L) @ N > 0.0) & (pts @ e >= lat + f_lo - 0.4) & (pts @ e <= lat + f_hi + 0.4)
                got = None
                if ahead.any():
                    ap = pts[ahead]
                    a_min = float((ap @ d1).min())
                    for pull in np.arange(0.0, 8.01, 0.5):
                        got = place(st["pos"], lat * e + (a_min - 0.3 - g_lo + pull) * d1, e,
                                    (lambda q, f=fits, p=pull: (f is None or f(q))
                                     and q @ d1 <= behind(ap, q, d1, e) + p))
                        if got is not None:
                            break
                    if got is None:
                        notes.append(f"stroke {k} is out of reach")
                        continue
                    way, P0 = got
                    first_row = int(math.floor(P0 @ e))
                    used.add(first_row)
                    traced = trace(way[-1], P0, d1, through)
                    mid = 0.5 * (b_lo + b_hi)
                    for nudge in (0.2, 0.6):
                        if traced[1] is not None and delivered(traced[0]):
                            break
                        side_in = 1.0 if P0 @ e < mid else -1.0
                        alt = place(st["pos"], P0 + side_in * nudge * e, e,
                                    lambda q, p=P0, n=nudge: inside(q)
                                    and int(math.floor(q @ e)) not in used - {first_row}
                                    and (q @ e - p @ e) * side_in >= n - 0.05
                                    and q @ d1 <= behind(ap, q, d1, e) + 0.5)
                        if alt is None:
                            continue
                        t2 = trace(alt[0][-1], alt[1], d1, through)
                        if t2[1] is not None and delivered(t2[0]):
                            way, P0, traced = alt[0], alt[1], t2
                            used.discard(first_row)
                            first_row = int(math.floor(P0 @ e))
                            used.add(first_row)
                    short = P0 @ d1 - behind(ap, P0, d1, e)
                    if short > 0.05:
                        notes.append(f"stroke {k} starts {short:.1f} cells short (reach)")
                    end = run_stroke(way, P0, d1, e, through,
                                     f"stroke {k}: behind the dust",
                                     f"{push} through the {pan['name']}", ends=traced)
                    if end is None:
                        notes.append(f"stroke {k} cannot move without touching the {pan['name']}")
                    else:
                        st["main"] += 1
                        past = lip_past(end)
                        if not len(past) or past.min() < 0.05:
                            notes.append(f"stroke {k} stops short of the lip (the walls)")
            if st["main"] < SWEEP_MIN_STROKES:
                notes.append(f"only {st['main']} distinct lanes fit the measured mouth "
                             "and bristle footprint")
            if approach is not None:
                lines.append(f"{_goto_line(approach)}   # back to the {brush['name']}'s place")
            lines += [f"{_goto_line(grip)}   # the {brush['name']} back where it was", "keep"]
            q = st["tpts"] - L
            got_in = (q @ N < 0) & (np.abs(q @ T) <= W / 2.0)
            covered = {c for c, ok in zip(tcells, got_in) if ok}
            qd = st["pts"] - L
            score = float(((qd @ N < 0) & (np.abs(qd @ T) <= W / 2.0)).mean()) if len(qd) else 0.0
            return {"lines": lines, "lanes": lanes, "covered": len(covered), "target": len(target),
                    "covered_cells": covered, "brush": brush["name"], "dirt_lanes": st["feeds"],
                    "score": score,
                    "strokes": st["main"], "axis": push, "pick": tuple(p_pick), "stops": stops,
                    "bristles_from_claw": tuple(S.mean(0)), "collector": pan["name"],
                    "note": "; ".join(dict.fromkeys(pick_notes + notes))}

        into = sorted((k for k in axes if -(np.array(axes[k]) @ N) >= 0.45),
                      key=lambda k: -(np.array(axes[k]) @ N))
        best_plan = None
        for push in into:
            p_ = plan(push)
            if not p_["lanes"]:
                continue
            if best_plan is None or (round(p_["score"], 3), -len(p_["lanes"])) > (
                    round(best_plan["score"], 3), -len(best_plan["lanes"])):
                best_plan = p_
        return best_plan

    direct = np.array([
        grip[0] + (SWEEP_STOP_IN if grip[0] + 0.5 > CONFIG.n_cols / 2.0 else 1.0 - SWEEP_STOP_IN),
        grip[1] + 1.0 - SWEEP_STOP_IN])
    direct_depth = (cv2.pointPolygonTest(shape, (float(direct[0]), float(direct[1])), True)
                    if shape is not None else 0.5)
    if direct_depth >= 0.1 or not firm:
        firm = [(direct_depth, None, direct)]
    else:
        pick_notes.append("the pickup lines up from a neighbouring cell "
                          "(the grip is a thin part)")
    best = None
    for depth, approach, p_pick in firm:
        for full_lag in SWEEP_FULL:
            got = sweep_with(approach, np.array(p_pick, np.float64), full_lag)
            if got is not None and (best is None or (round(got["score"], 3), -len(got["lanes"]), depth) > (
                    round(best[0]["score"], 3), -len(best[0]["lanes"]), best[1])):
                best = (got, depth)
    if best is None:
        return {"note": "; ".join(pick_notes) or "no stroke fits"}
    return best[0]


def sweep_recipe_text(rec) -> str:
    """The SWEEP RECIPE block for the planner's input."""
    head = (f"SWEEP RECIPE (computed by HOS X from the {rec['collector']}'s measured "
            f"mouth and the {rec['brush']}'s bristles: {len(rec['lanes'])} straight "
            f"stroke(s), each one move {rec.get('axis', 'in')} into the mouth"
            + (f" except {rec['dirt_lanes']} first pushing dust from beside the mouth "
               "in front of it" if rec.get("dirt_lanes") else "")
            + f"; {rec.get('strokes', 0)} distinct main lane(s), target at least "
            f"{SWEEP_MIN_STROKES} whenever the measured geometry allows"
            + f", covering {rec['covered']} of the {rec['target']} cells of the "
            f"{SWEEP_DEPTH}-step area outside the mouth and the dirt"
            + (f"; {rec['note']}" if rec.get("note") else "")
            + ") - write these lines exactly, in this order, then anything "
              "else the task asks:")
    return head + "\n" + "\n".join(rec["lines"])


def _pressed_runs(text):
    """The cells of every press ... release run in a plan, in order."""
    runs, run = [], None
    for line in (text or "").splitlines():
        bare = re.sub(r"^\s*\d+[.)]\s*", "", line.split("#")[0]).strip().lower()
        m = re.match(r"goto_coordinate\s*=\s*([a-z]+)\s*,\s*(\d+)", bare)
        if bare == "press":
            run = []
        elif bare == "release":
            if run is not None:
                runs.append(run)
            run = None
        elif m and run is not None:
            run.append(f"{m.group(1).upper()}{m.group(2)}")
    return runs


def sweep_followed(plan, rec) -> bool:
    """True when the plan's pressed strokes are exactly the recipe's."""
    want = _pressed_runs("\n".join(rec["lines"]))
    return _pressed_runs(plan) == want


def sweep_plan_text(rec, why="the planner's strokes did not match it") -> str:
    """A whole plan made of the recipe: for when the planner's differs, and
    for a plain sweep, where the planner is not asked at all."""
    strokes = rec.get("strokes")
    limit_note = (f"# Only {strokes} distinct broom lanes fit the measured "
                  "mouth and bristle footprint.\n"
                  if strokes is not None and strokes < SWEEP_MIN_STROKES else "")
    return ("PLAN:\n- sweep into the " + rec["collector"] + ": " + rec["brush"] + ", "
            + rec["collector"] + " | after: holding nothing\n"
            "# Sweep computed by HOS X from the measured mouth (" + why + ").\n"
            + limit_note
            + "\n".join(rec["lines"]) + "\nTask_Completed")


def merge_outlines(outlines):
    """One outline (a list of contours) covering several touching outlines:
    their union, the hairline seams between them closed."""
    pts = np.concatenate([c.reshape(-1, 2) for o in outlines for c in o])
    x0, y0 = (pts.min(0) - 4).astype(int)
    x1, y1 = (pts.max(0) + 4).astype(int)
    mask = np.zeros((y1 - y0 + 1, x1 - x0 + 1), np.uint8)
    for o in outlines:
        cv2.drawContours(mask, [(c - (x0, y0)).astype(np.int32) for c in o], -1, 255, -1)
    mask = cv2.dilate(mask, np.ones((5, 5), np.uint8))
    merged, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    return [c + np.int32([x0, y0]) for c in merged]


_NAME_LEAD = (r"(?:(?:bare|the|a|wooden|wood|light|dark|brown|grey|gray|white|black|plain|empty|flat|"
              r"blue|green|gridded|grid|squared|floor|table|desk|left|right|human|person's|persons)\s+)*")


_SURFACE_NAME_RE = re.compile(
    rf"^{_NAME_LEAD}(?:surfaces?|backgrounds?|tables?|tabletops?|table top|floors?|flooring|ground|mats?|"
    r"desks?|countertops?|counters?|shadows?|gaps?|wood|wood grain|planks?|boards?|board surface|"
    r"grids?|grid lines?|grid ?mats?|cutting ?mats?|work ?surfaces?|workbench(?:es)?|backdrops?)$")


_HAND_NAME_RE = re.compile(
    rf"^{_NAME_LEAD}(?:hands?|arms?|fingers?|wrists?|thumbs?|palms?|persons?|humans?)$")


UNKNOWN_SURFACE_SHARE = 0.10


def is_surface_name(name) -> bool:
    """"surface", "wood grain", "floor": what lies around the objects."""
    return bool(_SURFACE_NAME_RE.match(clean_object_name(name)))


def is_hand_name(name) -> bool:
    """"hand", "left hand": a person's, never a "hand brush"."""
    return bool(_HAND_NAME_RE.match(clean_object_name(name)))


def ignored_outlines(snap, namer):
    """(surface, hands): the indices of the outlines HOS X plans around but never
    with -- bare table the outliner traced, a hand holding something, and an
    outline as big as a tenth of the board that the namer could not name."""
    objects, ids = snap["objects"], snap["ids"]
    region = snap.get("region") or snap.get("box")
    frame = snap.get("frame")
    if region is not None:
        total = max(1.0, (region[2] - region[0]) * (region[3] - region[1]))
    else:
        total = float(frame.shape[0] * frame.shape[1]) if frame is not None else 0.0
    parents = snap.get("parents") or [None] * len(ids)
    table, hands = set(), set()
    for i, tid in enumerate(ids):
        name = namer.names.get(tid)
        if name and is_hand_name(name):
            hands.add(i)
        elif name and is_surface_name(name):
            table.add(i)
        elif (not name and tid in namer.asked and total
              and object_area(objects[i]) >= UNKNOWN_SURFACE_SHARE * total):
            table.add(i)
    gone = table | hands
    surface = set()
    for i in table:
        thing = str((namer.info.get(ids[i]) or {}).get("thing") or "").strip()
        p, seen = parents[i], 0
        while p is not None and p in gone and seen < len(parents):
            p, seen = parents[p], seen + 1
        if not thing and p is None:
            surface.add(i)
    return surface, hands


def _kept_parents(parents, skipped):
    """`parents` with every skipped outline stepped over: a part of a plank is
    a part of whatever the plank itself lies in, or of nothing."""
    out = list(parents)
    for i, p in enumerate(parents):
        seen = 0
        while p is not None and p in skipped and seen < len(parents):
            p, seen = parents[p], seen + 1
        out[i] = p
    return out


def cut_out(contours, cuts):
    """`contours` with the area of the `cuts` outlines taken out (a hand over
    a brush's handle): the pieces that are left. Unchanged when the cut barely
    touches it or would leave next to nothing (then it is the cut itself)."""
    x1, y1, x2, y2 = object_bbox(contours)
    mask = np.zeros((y2 - y1 + 1, x2 - x1 + 1), np.uint8)
    cv2.drawContours(mask, [(c - (x1, y1)).astype(np.int32) for c in contours], -1, 255, -1)
    area = int(np.count_nonzero(mask))
    cut = np.zeros_like(mask)
    hit = False
    for other in cuts:
        ox1, oy1, ox2, oy2 = object_bbox(other)
        if ox2 < x1 or ox1 > x2 or oy2 < y1 or oy1 > y2:
            continue
        cv2.drawContours(cut, [(c - (x1, y1)).astype(np.int32) for c in other], -1, 255, -1)
        hit = True
    if not hit or area == 0:
        return contours
    left = cv2.bitwise_and(mask, cv2.bitwise_not(cut))
    kept = int(np.count_nonzero(left))
    if area - kept < 0.03 * area or kept < 0.25 * area:
        return contours
    left = cv2.morphologyEx(left, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    pieces, _ = cv2.findContours(left, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    pieces = [p for p in pieces if cv2.contourArea(p) >= 0.02 * area]
    if not pieces:
        return contours
    return [p + np.int32([x1, y1]) for p in pieces]


LEAK_MIN_SHARE = 0.02


LEAK_KEEP_MIN = 0.55


LEAK_SIDE_PX = 256


CLEAN_MIN_SHARE = 0.004


def _mask_in(contours, shape, off, scale):
    m = np.zeros(shape, np.uint8)
    cv2.drawContours(m, [((c.astype(np.float32) - off) * scale).astype(np.int32)
                         for c in contours], -1, 255, -1)
    return m


def trim_leaks(frame, contours, others=()):
    """The outline with the table taken out of it. FastSAM's mask sometimes
    runs out across a strip of the table beside an object (a white shirt's mask
    taking in the dark planks at its side), and the shape read from it is then
    the shirt AND the planks. Pixels inside the mask that look like the table
    around the object and not like the object, lying in a lump on the mask's
    edge, are cut off. `others` are outlines of other things, kept out of the
    sample of the table. Unchanged when the object looks like the table (they
    cannot be told apart), or when most of it would go."""
    x1, y1, x2, y2 = object_bbox(contours)
    pad = max(10, int(0.12 * max(x2 - x1, y2 - y1)))
    height, width = frame.shape[:2]
    X1, Y1 = max(0, x1 - pad), max(0, y1 - pad)
    X2, Y2 = min(width, x2 + pad + 1), min(height, y2 + pad + 1)
    if X2 - X1 < 20 or Y2 - Y1 < 20:
        return contours
    scale = min(1.0, LEAK_SIDE_PX / float(max(X2 - X1, Y2 - Y1)))
    crop = frame[Y1:Y2, X1:X2]
    small = (cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
             if scale < 1 else crop)
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
    off = np.float32([X1, Y1])
    mask = _mask_in(contours, small.shape[:2], off, scale)
    area = int(np.count_nonzero(mask))
    if area < 300:
        return contours
    r = max(2, int(0.04 * max(mask.shape)))
    ring = (cv2.dilate(mask, np.ones((3 * r, 3 * r), np.uint8))
            & ~cv2.dilate(mask, np.ones((r, r), np.uint8)))
    for other in others:
        ring &= ~_mask_in(other, small.shape[:2], off, scale)
    inside, around = mask > 0, ring > 0
    if np.count_nonzero(around) < 150:
        return contours
    table = np.median(lab[around], axis=0)
    thing = np.median(lab[inside], axis=0)
    for _ in range(2):
        near_thing = inside & (np.linalg.norm(lab - thing, axis=2) < np.linalg.norm(lab - table, axis=2))
        if np.count_nonzero(near_thing) < 0.3 * area:
            break
        thing = np.median(lab[near_thing], axis=0)
    gap = float(np.linalg.norm(thing - table))
    if gap < 22:
        return contours
    d_thing = np.linalg.norm(lab - thing, axis=2)
    d_table = np.linalg.norm(lab - table, axis=2)
    leak = (inside & (d_table < 0.6 * d_thing) & (d_thing > 0.4 * gap)).astype(np.uint8) * 255
    leak = cv2.morphologyEx(leak, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(leak, connectivity=8)
    edge = inside & ~(cv2.erode(mask, np.ones((5, 5), np.uint8)) > 0)
    drop = np.zeros_like(mask)
    for k in range(1, n):
        if stats[k, cv2.CC_STAT_AREA] >= LEAK_MIN_SHARE * area and edge[labels == k].any():
            drop[labels == k] = 255
    if not drop.any():
        return contours
    left = cv2.bitwise_and(mask, cv2.bitwise_not(cv2.dilate(drop, np.ones((3, 3), np.uint8))))
    left = cv2.morphologyEx(left, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(left, connectivity=8)
    if n <= 1:
        return contours
    biggest = int(stats[1:, cv2.CC_STAT_AREA].max())
    keep = np.zeros_like(left)
    for k in range(1, n):
        if stats[k, cv2.CC_STAT_AREA] >= 0.08 * biggest:
            keep[labels == k] = 255
    if np.count_nonzero(keep) < LEAK_KEEP_MIN * area:
        return contours
    found, _ = cv2.findContours(keep, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = [(c.astype(np.float32) / scale + off).round().astype(np.int32)
           for c in found if len(c) >= 3]
    return out or contours


def clean_outlines(objects, parents, skipped, frame, is_robot):
    """The outlines with the table taken out of every top-level object's mask."""
    if frame is None:
        return objects
    total = float(frame.shape[0] * frame.shape[1])
    out = list(objects)

    def inside(j, i):
        seen = 0
        while j is not None and seen < len(parents):
            if j == i:
                return True
            j, seen = parents[j], seen + 1
        return False

    for i, contours in enumerate(objects):
        if (i in skipped or parents[i] is not None or is_robot(i)
                or object_area(contours) < CLEAN_MIN_SHARE * total):
            continue
        others = [objects[j] for j in range(len(objects))
                  if j != i and j not in skipped and not inside(j, i)]
        try:
            out[i] = trim_leaks(frame, contours, others)
        except Exception as e:
            print(f"[vision] outline cleanup skipped for #{i + 1}: {e}")
    return out


def planner_objects(snap, namer, grid: Grid):
    """A Vision AI snapshot as the planner's object list.

    Every outline keeps its tracked name. An outline inside a bigger one is
    one of that object's COMPONENTS -- unless the namer said it is a loose
    thing lying on it (a sock in a bowl), which makes it an object of its
    own, described as lying on the other. Robot parts are left out: they are
    equipment, not something on the board to plan with. `grid` is the grid
    box in the snapshot's own camera pixels.
    """
    objects, ids, parents = snap["objects"], snap["ids"], snap["parents"]
    frame = snap.get("frame")
    names, info = namer.names, namer.info
    cw, ch = cell_size_in(grid)
    surface, hands = ignored_outlines(snap, namer)
    skipped = surface | hands
    namer.left_out = {"hands": len(hands), "surface": len(surface)}
    if skipped:
        parents = _kept_parents(parents, skipped)
        if hands:
            cuts = [objects[h] for h in sorted(hands)]
            objects = [objects[i] if i in skipped else cut_out(objects[i], cuts)
                       for i in range(len(objects))]
        print("[vision] not planned with: " + ", ".join(
            f"#{i + 1} {'hand' if i in hands else 'surface'}" for i in sorted(skipped)))
    trimmed = clean_outlines(objects, parents, skipped, frame,
                             lambda i: bool((info.get(ids[i]) or {}).get("robot")))
    for i, (a, b) in enumerate(zip(objects, trimmed)):
        if a is not b:
            print(f"[vision] #{i + 1}: the table was cut out of its outline "
                  f"({object_area(a):.0f} -> {object_area(b):.0f} px)")
    objects = trimmed

    def meta(i):
        return info.get(ids[i]) or {}

    def foreign(i):
        """A part tagged as a piece of some OTHER thing than the object it
        lies on (the brush's handle lying in a dustpan) belongs to that
        thing, not to the dustpan - whatever its loose flag says."""
        t = str(meta(i).get("thing") or "").strip().lower()
        p = parents[i]
        if not t or p is None:
            return False
        host = (clean_object_name(names.get(ids[p])) or "",
                str(meta(p).get("thing") or "").strip().lower())
        return not any(h and (t in h or h in t) for h in host)

    def owner(i):
        """The object this outline belongs to: itself when it stands alone
        (or lies loose on something), else the nearest such ancestor."""
        seen = 0
        while (parents[i] is not None and not meta(i).get("loose")
               and not foreign(i) and seen < len(objects)):
            i, seen = parents[i], seen + 1
        return i

    entries, components = {}, {}
    for i, contours in enumerate(objects):
        if meta(i).get("robot") or i in skipped:
            continue
        poly = outline_polygon(contours, grid)
        if poly is None:
            continue
        cell, cells, pt = polygon_to_cells(poly)
        if cell is None:
            continue
        o = owner(i)
        name = clean_object_name(names.get(ids[i])) or (
            "part" if o != i else "unidentified object")
        entry = {"name": name, "center": coordinate_name(*cell),
                 "touches": ",".join(coordinate_name(*c) for c in cells),
                 "polygon": poly}
        set_center_pt(entry, pt)
        if o != i:
            xs, ys = [p[0] for p in poly], [p[1] for p in poly]
            w_in, h_in = (max(xs) - min(xs)) * cw, (max(ys) - min(ys)) * ch
            entry.update({
                "color": meta(i).get("color") or (
                    colour_word(object_color(frame, contours)) if frame is not None else "?"),
                "size": size_class(max(w_in, h_in)),
                "desc": meta(i).get("desc") or "",
            })
            entry["edge"] = edge_share(contours, objects[o])
            if TRAY_WORDS_RE.search(name) or LIP_WORDS_RE.search(name):
                entry["mouth"] = mouth_line(contours, objects[o], grid)
            components.setdefault(o, []).append(entry)
            continue
        colour = meta(i).get("color") or (
            colour_word(object_color(frame, contours)) if frame is not None else "?")
        xs, ys = [p[0] for p in poly], [p[1] for p in poly]
        w_in, h_in = (max(xs) - min(xs)) * cw, (max(ys) - min(ys)) * ch
        desc = meta(i).get("desc") or ""
        bits = [desc] if desc else []
        bits.append(f"about {w_in:.1f} x {h_in:.1f} in")
        if parents[i] is not None:
            under = names.get(ids[parents[i]])
            bits.append(f"lying on/in the {under}" if under else "lying on another object")
        entry.update({"color": colour, "size": size_class(max(w_in, h_in)),
                      "desc": ", ".join(bits), "aka": [], "components": [],
                      "track_id": ids[i]})
        if ids[i] not in names:
            entry["name_uncertain"] = True
        entries[i] = entry
    for o, comps in components.items():
        if o in entries:
            parent_poly = entries[o]["polygon"]
            entries[o]["components"] = [c for c in comps
                                        if component_on_parent(c["polygon"], parent_poly)]

    doubtful = set()
    for thing, members in thing_groups(
            list(entries), objects, lambda i: meta(i).get("thing"),
            frame.shape if frame is not None else None,
            name_of=lambda i: entries[i]["name"], doubtful=doubtful):
        merged = merge_outlines([objects[m] for m in members])
        poly = outline_polygon(merged, grid) if merged else None
        cell, cells, pt = polygon_to_cells(poly) if poly else (None, [], None)
        if cell is None:
            continue
        main = max(members, key=lambda m: object_area(objects[m]))
        pieces = []
        for m in sorted(members, key=lambda m: _reading_order(entries[m])):
            e = entries[m]
            piece = {"name": "body" if e["name"] == thing else e["name"],
                     "center": e["center"],
                     "touches": e["touches"], "polygon": e["polygon"],
                     "edge": edge_share(objects[m], merged)}
            for key in ("color", "size", "desc"):
                if e.get(key):
                    piece[key] = e[key]
            if TRAY_WORDS_RE.search(piece["name"]) or LIP_WORDS_RE.search(piece["name"]):
                piece["mouth"] = mouth_line(objects[m], merged, grid)
            if "center_pt" in e:
                piece["center_pt"] = e["center_pt"]
            pieces.append(piece)
            pieces.extend(e.get("components") or [])
        xs, ys = [q[0] for q in poly], [q[1] for q in poly]
        w_in, h_in = (max(xs) - min(xs)) * cw, (max(ys) - min(ys)) * ch
        whole = dict(entries[main])
        whole.update({
            "name": thing, "center": coordinate_name(*cell),
            "touches": ",".join(coordinate_name(*c) for c in cells),
            "polygon": poly, "size": size_class(max(w_in, h_in)),
            "desc": (f"seen as {len(members)} pieces ("
                     + ", ".join("body" if entries[m]["name"] == thing
                                 else entries[m]["name"] for m in members)
                     + f"), about {w_in:.1f} x {h_in:.1f} in"),
            "components": pieces})
        set_center_pt(whole, pt)
        for m in members:
            entries.pop(m, None)
        entries[main] = whole
        print(f"[vision] {thing}: joined {len(members)} pieces")
    for e in entries.values():
        note_opening(e)
    for i, e in entries.items():
        thing = str(meta(i).get("thing") or "").strip().lower()
        if i in doubtful:
            e["name_uncertain"] = True
            e["desc"] = (f"{e.get('desc', '')}; only touches the {thing}, "
                         f"not one of its pieces").lstrip("; ")
        elif (thing and e.get("name") != thing and thing not in str(e.get("name"))
                and not str(e.get("desc", "")).startswith("seen as ")):
            e["name"] = f"{thing} {e['name']}"
    return [entries[i] for i in sorted(entries, key=lambda i: _reading_order(entries[i]))]


def _hint_matches(key: str, name: str) -> bool:
    """Whole-word match, never a raw substring.

    Plain `in` gave a folded "cloth" the parts of a "clothes dryer" -- door,
    drum, lint filter -- because "cloth" sits inside "clothes". A match that
    fires on the wrong object is worse than none: a "clothes dryer" would be
    folded like a towel.
    """
    if key == name:
        return True
    return re.search(rf"(?<!\w){re.escape(key)}(?!\w)", name) is not None


BOARD_WIDTH_IN = 24.0


PLACEHOLDER_NAMES = frozenset((
    "object", "item", "thing", "unknown", "unidentified", "part", "piece",
    "device", "tool", "equipment", "stuff", "something", "n/a", "none",
))


def clean_object_name(raw) -> str:
    """A model's name field -> a usable object name, or "" if it is a refusal."""
    name = re.sub(r"\s+", " ", str(raw or "").strip().lower()).strip(" .,-")
    if not name or name in PLACEHOLDER_NAMES:
        return ""
    return name


def _clean_aka(raw, name: str):
    """Synonym list -> lowercase strings, minus the name itself and junk."""
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return []
    out = []
    for a in raw:
        a = re.sub(r"\s+", " ", str(a).strip().lower()).strip(" .,-")
        if a and a != name and a not in PLACEHOLDER_NAMES and a not in out:
            out.append(a)
    return out[:4]


QUALIFIER_WORDS = frozenset((
    "big", "large", "small", "little", "tiny", "long", "short", "tall",
    "wide", "narrow", "thick", "thin", "open", "closed", "empty", "full",
    "folded", "unfolded", "upright", "upside", "down", "left", "right",
    "upper", "lower", "top", "bottom", "near", "far", "first", "second",
    "black", "white", "grey", "gray", "red", "blue", "green", "yellow",
    "orange", "purple", "pink", "brown", "silver", "gold", "golden", "clear",
    "transparent", "dark", "light", "pale", "bright", "metal", "metallic",
    "plastic", "wooden", "wood", "glass", "steel", "chrome", "striped",
    "patterned", "plain", "old", "new", "dirty", "clean",
))


def _name_kind(name: str) -> str:
    """What an object IS, with the describing words taken off.

    "black sock", "white sock" and "sock" are all the same kind of thing, and
    an operator who says "the sock" means any of them. Grouping on the exact
    string instead misses that entirely: it only sees a clash when two names
    match character for character, so a board holding "sock", "sock" and
    "black sock" gets the first two renamed and the third left alone -- and
    the rename then falls back to cell numbers, because the colours that
    would have separated them were not all in the same group.
    """
    words = [w for w in re.split(r"[\s/_-]+", clean_object_name(name)) if w]
    kept = [w for w in words if w not in QUALIFIER_WORDS]
    return " ".join(kept) if kept else " ".join(words)


def _attr_values(objects, attr):
    """Each object's value for `attr`, or None if any is missing/useless."""
    vals = []
    for o in objects:
        v = re.sub(r"\s+", " ", str(o.get(attr) or "").strip().lower())
        v = v.strip(" .,-")
        if not v or v in {"?", "n/a", "none", "unknown", "mixed", "various"}:
            return None
        vals.append(v)
    return vals


def _separating_labels(group, kind):
    """Names that tell these same-kind objects apart, and how it was done.

    A describing word does not have to be UNIQUE to be worth using -- it only
    has to divide the group. Two black socks and two white ones is the normal
    case, and "black sock 1 / black sock 2 / white sock 1 / white sock 2" is
    a far better answer than numbering all four, because the operator can say
    "the white one" and cut the field in half. Requiring uniqueness threw
    colour away in exactly the case it helps most.
    """
    own = [clean_object_name(o.get("name")) for o in group]
    if all(own) and all(n != kind for n in own) and len(set(own)) >= 2:
        out = [""] * len(group)
        for val in set(own):
            idxs = [i for i, v in enumerate(own) if v == val]
            if len(idxs) == 1:
                out[idxs[0]] = val
                continue
            for rank, i in enumerate(sorted(idxs,
                                            key=lambda j: _reading_order(group[j])),
                                     start=1):
                out[i] = f"{val} {rank}"
        return out, "their own names then position"
    for attr, tag in (("color", "colour"), ("size", "size")):
        vals = _attr_values(group, attr)
        if not vals or len(set(vals)) < 2:
            continue
        labels = [f"{v} {kind}" for v in vals]
        if len(set(labels)) == len(labels):
            return labels, tag
        out = [""] * len(group)
        for val in set(vals):
            idxs = [i for i, v in enumerate(vals) if v == val]
            if len(idxs) == 1:
                out[idxs[0]] = f"{val} {kind}"
                continue
            for rank, i in enumerate(sorted(idxs,
                                            key=lambda j: _reading_order(group[j])),
                                     start=1):
                out[i] = f"{val} {kind} {rank}"
        return out, f"{tag} then position"

    shared = own[0] if all(own) and len(set(own)) == 1 else kind
    order = sorted(range(len(group)), key=lambda i: _reading_order(group[i]))
    labels = [""] * len(group)
    for rank, idx in enumerate(order, start=1):
        labels[idx] = f"{shared} {rank}"
    return labels, "position"


def disambiguate_names(objects):
    """Give objects of the same KIND something to tell them apart by.

    The planner resolves the operator's words against these names, so two
    entries the operator cannot address separately are two objects it will
    pick between at random -- and half the time it picks the wrong one.

    Three things this has to get right, all of which the exact-string version
    got wrong on a real board of four socks and an iron:

    - Group by KIND, not by string. "sock", "sock" and "black sock" are three
      socks. Matching strings saw only the first two.
    - Prefer a VISIBLE difference. Colour first, then size, then the object's
      own description -- something the operator can see and say. A cell
      reference is the last resort, because "the sock at C4" is not language
      anyone uses; it is the robot's coordinates handed back to the human.
    - Keep the shared word in `aka`, so "the sock" still matches all of them
      and the difference decides between them.
    """
    groups = {}
    for o in objects:
        kind = _name_kind(o.get("name"))
        if kind:
            groups.setdefault(kind, []).append(o)

    for kind, group in groups.items():
        if len(group) < 2:
            continue
        names = [clean_object_name(o.get("name")) for o in group]
        if len(set(names)) == len(names) and all(n != kind for n in names):
            continue

        labels, how = _separating_labels(group, kind)

        for o, label in zip(group, labels):
            aka = _clean_aka(o.get("aka"), label)
            old = clean_object_name(o.get("name"))
            for extra in (kind, old):
                if extra and extra != label and extra not in aka:
                    aka.insert(0, extra)
            o["name"] = label
            o["aka"] = aka[:4]
        print(f"[vision] {len(group)} objects of kind '{kind}' - "
              f"told apart by {how}")
    return objects


def _reading_order(obj):
    """(row, col) of an object's centre, for numbering left-to-right."""
    cell = parse_coordinate(str(obj.get("center") or "").strip())
    if cell is None:
        return (10 ** 6, 10 ** 6)
    return (cell[1], cell[0])


def _poly_span(poly):
    """(width, height) of a polygon's bounding box, in grid units."""
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return max(xs) - min(xs), max(ys) - min(ys)


GARMENT_FAMILIES = (
    ("sleeved", ("shirt", "t-shirt", "tshirt", "tee", "sweater", "jumper",
                 "sweatshirt", "hoodie", "hoody", "jacket", "coat", "blouse",
                 "cardigan", "polo", "pullover", "fleece", "onesie", "romper",
                 "bodysuit", "top", "jersey", "tunic", "kurta", "kimono",
                 "robe", "bathrobe", "long sleeve", "crop top")),
    ("sleeveless", ("dress", "gown", "skirt", "tank top", "tank", "vest",
                    "camisole", "singlet", "apron", "nightgown", "nightie",
                    "slip", "pinafore", "sundress", "frock")),
    ("bottoms", ("trousers", "pants", "jeans", "shorts", "leggings",
                 "sweatpants", "joggers", "tights", "pajama pants",
                 "pyjama bottoms", "pajama bottoms", "bottoms", "slacks",
                 "chinos", "culottes", "trunks", "swim trunks")),
    ("flat", ("towel", "washcloth", "face cloth", "facecloth", "hand towel",
              "bath towel", "tea towel", "dish towel", "sheet", "bedsheet",
              "bed sheet", "pillowcase", "pillow case", "blanket", "napkin",
              "tablecloth", "table cloth", "cloth", "rag", "duvet cover",
              "flannel", "throw", "wipe", "microfiber cloth", "dishcloth",
              "dish cloth", "duster", "handkerchief", "hanky", "bandana",
              "serviette", "cleaning cloth", "kitchen cloth", "dust cloth")),
    ("simple", ("sock", "socks", "scarf", "necktie", "tie", "underwear",
                "briefs", "boxers", "panties", "knickers", "bra", "glove",
                "gloves", "mitten", "mittens", "beanie", "hat",
                "belt", "headband", "bib", "swimsuit",
                "shawl", "stole", "wrap", "sarong", "bikini", "leg warmer",
                "vest top")),
)


FOLD_ROLES = {
    "top_left": ("shoulder_left", "top_left", "waist_left", "waistband_left",
                 "neck_left", "collar_left"),
    "top_right": ("shoulder_right", "top_right", "waist_right",
                  "waistband_right", "neck_right", "collar_right"),
    "top_mid": ("collar", "neck", "neckline", "waistband", "waist", "top",
                "opening", "cuff", "crown"),
    "bottom_left": ("hem_left", "cuff_left", "bottom_left", "corner_left",
                    "leg_left", "ankle_left"),
    "bottom_right": ("hem_right", "cuff_right", "bottom_right",
                     "corner_right", "leg_right", "ankle_right"),
    "bottom_mid": ("hem", "toe", "bottom", "tip", "end", "heel"),
    "arm_left": ("sleeve_left", "strap_left", "tie_left", "arm_left",
                 "string_left", "sleeve left"),
    "arm_right": ("sleeve_right", "strap_right", "tie_right", "arm_right",
                  "string_right", "sleeve right"),
    "hood": ("hood",),
    "body": ("body", "torso", "panel", "front panel", "front"),
}


FOLD_ROLE_ORDER = ("top_left", "top_right", "top_mid", "bottom_left",
                   "bottom_right", "bottom_mid", "arm_left", "arm_right",
                   "hood", "body")


FOLD_LONG_IN = 14.0


FOLD_TARGET_IN = 12.0


FOLD_NARROW_IN = 5.0


FOLD_MIN_IN = 3.0


FOLD_MAX_LENGTH_FOLDS = 3


FOLD_TASK_RE = re.compile(r"\bfold(?:ing|ed|s)?\b", re.I)


def is_fold_task(task) -> bool:
    return bool(FOLD_TASK_RE.search(task or ""))


def garment_family(obj) -> str:
    """"sleeved" / "sleeveless" / "bottoms" / "flat" / "simple", "unknown"
    for a garment named something this table does not know but carrying
    fold landmarks, or "" for something that is not clothing at all."""
    name = clean_object_name(obj.get("name")) or ""
    best, best_len = "", 0
    for family, words in GARMENT_FAMILIES:
        for word in words:
            if len(word) > best_len and _hint_matches(word, name):
                best, best_len = family, len(word)
    if best:
        return best
    for alias in (str(a) for a in (obj.get("aka") or []) if a):
        low = clean_object_name(alias)
        for family, words in GARMENT_FAMILIES:
            if any(_hint_matches(w, low) for w in words):
                return family
    if obj.get("polygon") and GENERIC_GARMENT_RE.search(name):
        if "shape_family" not in obj:
            obj["shape_family"] = _shape_family(obj["polygon"])
        if obj["shape_family"]:
            return obj["shape_family"]
    seen = [c for c in obj.get("components") or []
            if isinstance(c, dict) and not c.get("derived")]
    if seen and fold_landmarks(dict(obj, components=seen), family="unknown"):
        return "unknown"
    return ""


def _fold_aliases(role: str, family: str):
    """The landmark names that fill this role FOR THIS FAMILY, best first.

    Two names mean opposite ends on different garments and are settled
    here: "cuff_left"/"cuff_right" are a pair of pants' leg openings (the
    BOTTOM), a sock's cuff is its TOP, and a shirt's cuffs are its sleeve
    ends (a SIDE handle).
    """
    names = list(FOLD_ROLES[role])
    if family == "bottoms":
        if role == "top_mid":
            names = [n for n in names if n != "cuff"]
    else:
        if role in ("bottom_left", "bottom_right"):
            names = [n for n in names if not n.startswith("cuff")]
        if family == "sleeved":
            if role == "arm_left":
                names.append("cuff_left")
            elif role == "arm_right":
                names.append("cuff_right")
        else:
            if role == "top_left":
                names.append("cuff_left")
            elif role == "top_right":
                names.append("cuff_right")
    return names


def _located_part(part, parent_poly):
    """A part with a real cell ON its parent, as (cell, point) -- or None.

    Names without geometry are not usable folding landmarks: a part's cell
    beats the object's centre when the planner picks up, so a landmark that
    exists only as a word would send the arm to whatever cell it invents.
    """
    if not isinstance(part, dict):
        return None
    cell = parse_coordinate(str(part.get("center") or ""))
    poly = part.get("polygon")
    if cell is None or not poly or not parent_poly:
        return None
    if not component_on_parent(poly, parent_poly):
        return None
    pt = part.get("center_pt")
    if not (isinstance(pt, (list, tuple)) and len(pt) == 2):
        pt = (cell[0] + 0.5, cell[1] + 0.5)
    return cell, (float(pt[0]), float(pt[1]))


def fold_landmarks(obj, family=None):
    """role -> {"name", "cell", "pt"} for every located landmark on this
    object. First located part wins a role (vision lists the best first)."""
    family = garment_family(obj) if family is None else family
    parent_poly = obj.get("polygon")
    located = {}
    for part in obj.get("components") or []:
        if not isinstance(part, dict):
            continue
        key = str(part.get("name") or "").strip().lower()
        if not key or key in located:
            continue
        loc = _located_part(part, parent_poly)
        if loc is not None:
            located[key] = {"name": key, "cell": loc[0], "pt": loc[1]}
    found = {}
    for role in FOLD_ROLE_ORDER:
        for alias in _fold_aliases(role, family or ""):
            if alias in located:
                found[role] = located[alias]
                break
    return found


def _fold_side(marks, end, side):
    """The landmark for one END ("top"/"bottom") on one SIDE ("left"/
    "right"), falling back to that end's middle point."""
    return marks.get(f"{end}_{side}") or marks.get(f"{end}_mid")


def _fold_point_name(pt):
    """A synthetic point (the crease after a fold) as a cell name."""
    c = int(max(0, min(CONFIG.n_cols - 1, math.floor(pt[0]))))
    r = int(max(0, min(CONFIG.n_rows - 1, math.floor(pt[1]))))
    return coordinate_name(c, r)


def _fold_move(what, src, where, dst, why):
    """One pickup/keep pair. src/dst are landmark dicts or synthetic
    {"name", "cell", "pt"} points; cells are what the planner writes."""
    return {"pick": what, "pick_name": src["name"],
            "pick_cell": coordinate_name(*src["cell"]), "pick_pt": src["pt"],
            "place": where, "place_name": dst["name"],
            "place_cell": coordinate_name(*dst["cell"]), "place_pt": dst["pt"],
            "why": why}


def _fold_span_in(obj, marks, grid=None):
    """(length, width) of the garment in inches: length is top end to
    bottom end when both are located, else the outline's larger span."""
    cw, ch = cell_size_in(grid)
    cell_in = (cw + ch) / 2.0
    tops = [m["pt"] for k, m in marks.items() if k.startswith("top_")]
    bots = [m["pt"] for k, m in marks.items() if k.startswith("bottom_")]
    poly = obj.get("polygon") or []
    w_cells = h_cells = 0.0
    if len(poly) >= 3:
        w_cells, h_cells = _poly_span(poly)
    if tops and bots:
        tc = (sum(p[0] for p in tops) / len(tops), sum(p[1] for p in tops) / len(tops))
        bc = (sum(p[0] for p in bots) / len(bots), sum(p[1] for p in bots) / len(bots))
        length = math.hypot(tc[0] - bc[0], tc[1] - bc[1])
        along_rows = abs(tc[1] - bc[1]) >= abs(tc[0] - bc[0])
        width = w_cells if along_rows else h_cells
        return length * cell_in, width * cell_in
    return max(w_cells, h_cells) * cell_in, min(w_cells, h_cells) * cell_in


def _missing_name(role: str, kind: str) -> str:
    """A missing role, named the way vision would have to report it."""
    side = role.rsplit("_", 1)[-1]
    if role.startswith("arm_"):
        return f"sleeve_{side}" if kind in ("sleeved top", "hooded top") \
            else f"strap_{side} or sleeve_{side}"
    if role.startswith("bottom_"):
        return {"legged bottom": f"cuff_{side}",
                "simple item": f"bottom_{side}"}.get(kind, f"hem_{side}")
    if role.startswith("top_"):
        return {"legged bottom": f"waist_{side}",
                "simple item": f"top_{side}"}.get(kind, f"shoulder_{side}")
    return role


CLOTH_CORNER_NAMES = ("top_left", "top_right", "bottom_right", "bottom_left")


CLOTH_GRIP_INSET = 0.3


def _convex_hull(pts):
    """Monotone-chain hull of (x, y) points, counter-clockwise, no repeats."""
    pts = sorted(set((float(x), float(y)) for x, y in pts))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def cloth_corners(obj):
    """The cloth's four corners, {name: (col, row)} in grid units, or None.

    The four hull points that span the largest quadrilateral are the four
    corners of anything cloth-shaped, however it is turned -- a crease, a
    frayed edge or a rounded corner cannot out-span a real corner. Names
    are by screen position: whichever labelling puts each point nearest
    its own corner of the cloth's bounding box.
    """
    poly = obj.get("polygon") if isinstance(obj, dict) else obj
    if not poly or len(poly) < 3:
        return None
    try:
        hull = _convex_hull([(float(p[0]), float(p[1])) for p in poly])
    except (TypeError, ValueError, IndexError):
        return None
    if len(hull) < 4:
        return None
    if len(hull) > 24:
        arr = np.array(hull, dtype=np.float32).reshape(-1, 1, 2)
        eps = 0.0
        simplified = hull
        for _ in range(20):
            eps += 0.01
            approx = cv2.approxPolyDP(arr, eps, True).reshape(-1, 2)
            if len(approx) <= 24:
                simplified = [(float(x), float(y)) for x, y in approx]
                break
        hull = simplified if len(simplified) >= 4 else hull[::2]
    best, best_area = None, -1.0
    n = len(hull)
    for a in range(n):
        for b in range(a + 1, n):
            for c in range(b + 1, n):
                for d in range(c + 1, n):
                    quad = [hull[a], hull[b], hull[c], hull[d]]
                    area = _poly_area(quad)
                    if area > best_area:
                        best, best_area = quad, area
    if best is None or best_area <= 1e-6:
        return None
    xs = [p[0] for p in best]
    ys = [p[1] for p in best]
    box = {"top_left": (min(xs), min(ys)), "top_right": (max(xs), min(ys)),
           "bottom_right": (max(xs), max(ys)),
           "bottom_left": (min(xs), max(ys))}
    cyc = best
    best_rot, best_cost = None, None
    for r in range(4):
        rot = cyc[r:] + cyc[:r]
        cost = sum((rot[k][0] - box[nm][0]) ** 2 + (rot[k][1] - box[nm][1]) ** 2
                   for k, nm in enumerate(CLOTH_CORNER_NAMES))
        if best_cost is None or cost < best_cost:
            best_rot, best_cost = rot, cost
    return {nm: best_rot[k] for k, nm in enumerate(CLOTH_CORNER_NAMES)}


def _inset(pt, toward, amount):
    """`pt` moved `amount` cells toward `toward`, never past half the gap."""
    dx, dy = toward[0] - pt[0], toward[1] - pt[1]
    dist = math.hypot(dx, dy)
    if dist <= 1e-9:
        return pt
    step = min(amount, dist / 2.0)
    return (pt[0] + dx / dist * step, pt[1] + dy / dist * step)


def cloth_fold_points(obj):
    """The four grip/landing points of the cloth fold, or None.

    {"left_mid", "right_mid", "bottom_right", "top_right", "corners"}: the
    middle of the left side, the middle of the right side and the two right-
    hand corners, each pulled CLOTH_GRIP_INSET in toward the cloth's middle.
    """
    corners = cloth_corners(obj)
    if corners is None:
        return None
    tl, tr = corners["top_left"], corners["top_right"]
    br, bl = corners["bottom_right"], corners["bottom_left"]
    mid = (sum(p[0] for p in corners.values()) / 4.0,
           sum(p[1] for p in corners.values()) / 4.0)
    left_mid = ((tl[0] + bl[0]) / 2.0, (tl[1] + bl[1]) / 2.0)
    right_mid = ((tr[0] + br[0]) / 2.0, (tr[1] + br[1]) / 2.0)
    return {"left_mid": _inset(left_mid, mid, CLOTH_GRIP_INSET),
            "right_mid": _inset(right_mid, mid, CLOTH_GRIP_INSET),
            "bottom_right": _inset(br, mid, CLOTH_GRIP_INSET),
            "top_right": _inset(tr, mid, CLOTH_GRIP_INSET),
            "corners": corners}


CLOTH_FOLD_POINT_NAMES = ("left_mid", "right_mid", "bottom_right", "top_right")


_CLOTH_FOLD_POINT_AKA = {
    "left_mid": ["middle of the left side", "left edge midpoint"],
    "right_mid": ["middle of the right side", "right edge midpoint"],
    "bottom_right": ["bottom right corner"],
    "top_right": ["top right corner"],
}


def cloth_corner_components(obj):
    """The cloth's fold grip points as COMPONENTS: exactly four, never more,
    and never the raw geometric corners the fold does not use.

    A plain cloth is folded in two moves -- left-mid onto right-mid, then
    bottom-right onto top-right (see _flat_recipe) -- so those are the four
    points published here, each a small square at the cell the gripper
    actually closes on, so the overlay shows them and the planner can
    address "the middle of the left side" by a real cell. top_left and
    bottom_left are geometry cloth_fold_points() computes on the way to
    these four points, never grip targets in their own right, and are not
    published.
    """
    pts = cloth_fold_points(obj)
    if pts is None:
        return []
    out = []
    for name in CLOTH_FOLD_POINT_NAMES:
        c = pts[name]
        cell = parse_coordinate(_fold_point_name(c))
        if cell is None:
            continue
        entry = {"name": name,
                 "polygon": [[c[0] - 0.12, c[1] - 0.12], [c[0] + 0.12, c[1] - 0.12],
                             [c[0] + 0.12, c[1] + 0.12], [c[0] - 0.12, c[1] + 0.12]],
                 "center": coordinate_name(*cell),
                 "touches": coordinate_name(*cell),
                 "aka": list(_CLOTH_FOLD_POINT_AKA[name])}
        set_center_pt(entry, c)
        out.append(entry)
    return out


def add_cloth_corners(objects):
    """Give every plain cloth on the board its four corners as components."""
    for o in objects or ():
        if garment_family(o) == "flat" and o.get("polygon"):
            comps = cloth_corner_components(o)
            if comps:
                o["components"] = comps
    return objects


def _flat_recipe(obj, out, kind="flat item", note=""):
    """The cloth fold: left side's middle onto the right side's middle, then
    the bottom-right corner up onto the top-right corner - EXCEPT a very
    elongated outline (a sock- or scarf-shaped item that fell through to
    "flat" for want of landmarks, or simply a long thin towel), which folds
    end-to-end along its length instead: the corner fold's own left_mid and
    right_mid can land in the SAME grid cell on a shape this narrow (found
    by fuzzing _outline_fold_moves' sibling path, 2026-09-27), which is not
    a fold at all - picking up and putting down at the same spot."""
    out["family"] = "flat"
    out["flat"] = True
    out["kind"] = kind
    out["note"] = note
    pts = cloth_fold_points(obj)
    if pts is None:
        out["missing"] = ["the cloth's four corners (its outline is unusable)"]
        return out
    c = pts["corners"]
    cw, ch = cell_size_in()
    width = math.hypot((c["top_right"][0] - c["top_left"][0]) * cw,
                       (c["top_right"][1] - c["top_left"][1]) * ch)
    length = math.hypot((c["bottom_left"][0] - c["top_left"][0]) * cw,
                        (c["bottom_left"][1] - c["top_left"][1]) * ch)
    out["length_in"], out["width_in"] = max(length, width), min(length, width)
    long_span, short_span = max(length, width), min(length, width)
    if long_span < FOLD_MIN_IN:
        out["note"] = ((note + "; ") if note else "") + \
            "already compact - no fold needed"
        return out
    if short_span > 0 and long_span / short_span >= 1.8:
        moves = _outline_fold_moves(obj, {}, "simple item", short_span)
        if moves:
            out["moves"] = moves
            out["note"] = ((note + "; ") if note else "") + \
                "elongated - folded end to end instead of by its corners"
            return out
    def at(name, pt):
        return {"name": name, "cell": parse_coordinate(_fold_point_name(pt)),
                "pt": pt}

    out["moves"] = [
        _fold_move("middle of the left side", at("left side, middle", pts["left_mid"]),
                   "middle of the right side", at("right side, middle", pts["right_mid"]),
                   "side: the left half folded over onto the right half"),
        _fold_move("bottom-right corner", at("bottom_right", pts["bottom_right"]),
                   "top-right corner", at("top_right", pts["top_right"]),
                   "length: the bottom-right corner up onto the top-right corner"),
    ]
    return out


def fold_recipe(obj, grid=None):
    """The fold for one garment, from the landmarks vision located.

    Returns {"family", "kind", "moves", "missing", "note", "flat",
    "length_in", "width_in"}. "moves" is the ordered pickup/keep list with
    real cells; "missing" names what the fold still needs (empty when the
    recipe is complete); "flat" says this is a plain cloth, folded by its
    corners (playbook 5a).
    """
    family = garment_family(obj)
    out = {"family": family, "kind": "", "moves": [], "missing": [],
           "note": "", "flat": False, "length_in": 0.0, "width_in": 0.0}
    if not family:
        return out
    desc = str(obj.get("desc") or "").lower()
    name = str(obj.get("name") or "").lower()
    if ((re.search(r"\b(already|neatly|is|lying) folded\b|\bfolded (up|neatly|into|in half)\b", desc)
         and not re.search(r"\bunfolded\b", desc))
            or (re.search(r"\bfolded\b", name) and not re.search(r"\bunfolded\b", name))):
        out["kind"] = "already folded"
        out["note"] = "already folded - leave it"
        return out
    if family == "flat":
        return _flat_recipe(obj, out)
    marks = fold_landmarks(obj, family)
    length_in, width_in = _fold_span_in(obj, marks, grid)
    out["length_in"], out["width_in"] = length_in, width_in

    shape_marks = {k: v for k, v in marks.items() if k not in ("body",)}
    if not shape_marks and not re.search(
            r"\b(sleeve|strap|hood|collar|waist|cuff|crotch|leg)\b", desc):
        return _flat_recipe(
            obj, out, kind="flat item (no garment shape found)",
            note=("named as a garment but has no sleeve/strap/leg/waist of "
                  "its own - folded as a plain cloth instead"))

    arms = "arm_left" in marks and "arm_right" in marks
    arm_names = tuple((marks.get(k) or {}).get("name", "") for k in ("arm_left", "arm_right"))
    sleeved = arms and not any(n.startswith(("strap", "tie", "string"))
                               for n in arm_names)
    legged = family == "bottoms"
    hooded = "hood" in marks
    if legged:
        kind = "legged bottom"
    elif sleeved:
        kind = "hooded top" if hooded else "sleeved top"
    elif arms:
        kind = "strapped garment"
    elif family == "simple" or (family in ("unknown",) and width_in < FOLD_NARROW_IN):
        kind = "simple item"
    elif family == "sleeved":
        kind = "sleeved top"
    else:
        kind = "sleeveless garment"
    out["kind"] = kind

    def complete(side):
        return _fold_side(marks, "bottom", side) and _fold_side(marks, "top", side)
    give, recv = "left", "right"
    if not complete("right") and complete("left"):
        give, recv = "right", "left"
    missing = []
    moves = []

    if hooded:
        land = marks.get("top_mid")
        if land is None and "top_left" in marks and "top_right" in marks:
            a, b = marks["top_left"]["pt"], marks["top_right"]["pt"]
            pt = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
            land = {"name": "between the shoulders",
                    "cell": parse_coordinate(_fold_point_name(pt)), "pt": pt}
        if land is None:
            land = marks.get("body")
        if land is not None:
            moves.append(_fold_move("hood", marks["hood"], "collar", land,
                                    "tuck: hood down onto the collar"))
        else:
            out["note"] = "hood located but no collar/shoulders/body to lay it on - left as is; "

    if kind in ("sleeved top", "hooded top", "strapped garment"):
        if arms:
            moves.append(_fold_move(
                f"arm_{give}", marks[f"arm_{give}"], f"arm_{recv}",
                marks[f"arm_{recv}"],
                "side: one side onto the other by its "
                + ("sleeve" if sleeved else "strap")))
        else:
            missing += [_missing_name(f"arm_{s}", kind) for s in ("left", "right")
                        if f"arm_{s}" not in marks]
        if kind == "strapped garment" and length_in >= FOLD_LONG_IN:
            bl, br = marks.get(f"bottom_{give}"), marks.get(f"bottom_{recv}")
            if bl and br:
                moves.append(_fold_move(
                    f"bottom_{give}", bl, f"bottom_{recv}", br,
                    "side: a long garment's bottom corner over too"))
    elif kind == "legged bottom":
        bl, br = marks.get(f"bottom_{give}"), marks.get(f"bottom_{recv}")
        if bl and br:
            moves.append(_fold_move(f"bottom_{give}", bl, f"bottom_{recv}", br,
                                    "side: one leg laid over the other"))
        else:
            missing += [_missing_name(f"bottom_{s}", kind) for s in ("left", "right")
                        if f"bottom_{s}" not in marks]
        tl, tr = marks.get(f"top_{give}"), marks.get(f"top_{recv}")
        if tl and tr:
            moves.append(_fold_move(f"top_{give}", tl, f"top_{recv}", tr,
                                    "side: the waistband squared over the same side"))
    elif kind == "sleeveless garment":
        bl, br = marks.get(f"bottom_{give}"), marks.get(f"bottom_{recv}")
        if width_in >= FOLD_NARROW_IN:
            if bl and br:
                moves.append(_fold_move(
                    f"bottom_{give}", bl, f"bottom_{recv}", br,
                    "side: one hem corner onto the other"))
            else:
                missing += [_missing_name(f"bottom_{s}", kind) for s in ("left", "right")
                        if f"bottom_{s}" not in marks]
            tl, tr = marks.get(f"top_{give}"), marks.get(f"top_{recv}")
            if length_in >= FOLD_LONG_IN and tl and tr:
                moves.append(_fold_move(
                    f"top_{give}", tl, f"top_{recv}", tr,
                    "side: a long garment's top corner over too"))

    bottom = _fold_side(marks, "bottom", recv) or _fold_side(marks, "bottom", give)
    top = _fold_side(marks, "top", recv) or _fold_side(marks, "top", give)
    if bottom is None:
        missing.append("a bottom end (" + {
            "legged bottom": "cuff_left/cuff_right",
            "simple item": "toe/bottom or bottom_left/bottom_right"}.get(
                kind, "hem_left/hem_right") + ")")
    if top is None:
        missing.append("a top end (" + {
            "legged bottom": "waist_left/waist_right",
            "simple item": "cuff/top or top_left/top_right"}.get(
                kind, "shoulder_left/shoulder_right or collar") + ")")
    if bottom is not None and top is not None:
        if length_in < FOLD_MIN_IN:
            out["note"] += "already compact - no length fold needed"
        else:
            moves.append(_fold_move(
                f"bottom ({bottom['name']})", bottom, f"top ({top['name']})", top,
                "length: bottom end up onto the top end"))
            remaining = length_in / 2.0
            folds = 1
            crease = bottom
            while remaining > FOLD_TARGET_IN and folds < FOLD_MAX_LENGTH_FOLDS:
                pt = ((crease["pt"][0] + top["pt"][0]) / 2.0,
                      (crease["pt"][1] + top["pt"][1]) / 2.0)
                crease = {"name": "the new bottom edge (crease halfway to the top)",
                          "cell": parse_coordinate(_fold_point_name(pt)),
                          "pt": pt}
                moves.append(_fold_move(
                    "new bottom edge", crease, f"top ({top['name']})", top,
                    f"length again: still about {remaining:.0f} in long"))
                remaining /= 2.0
                folds += 1
    out["moves"] = moves
    out["missing"] = missing
    out["note"] = out["note"].rstrip("; ")
    if missing:
        fallback = _outline_fold_moves(obj, marks, kind, width_in)
        if fallback:
            out["moves"] = fallback
            out["fallback"] = True
            out["note"] = ((out["note"] + "; ") if out["note"] else "") + (
                "not every fold landmark was found - folded by its outline")
    return out


def _clamp_to_board(pt):
    """A (col, row) point pulled inside the grid's own bounds. minAreaRect's
    fitted rectangle can extend past the point cloud it was fit to (a
    diagonal or irregular quad, or one clipped at the board edge) -- a
    pick/place point that landed off the board would send the gantry
    somewhere it cannot go and _fold_point_name's own cell-clamp alone
    does not fix the raw pt other code reads (pick_pt/place_pt)."""
    return (max(0.0, min(float(CONFIG.n_cols), pt[0])),
           max(0.0, min(float(CONFIG.n_rows), pt[1])))


def _pull_inside_polygon(pt, poly, centroid, steps=12):
    """`pt` moved toward `centroid` until it is inside `poly` (or has moved
    all the way there) -- for when a fitted rectangle's own endpoint falls
    outside the actual outline it was fit to."""
    if _point_in_poly(pt[0], pt[1], poly):
        return pt
    x, y = pt
    cx, cy = centroid
    for i in range(1, steps + 1):
        t = i / float(steps)
        cand = (x + (cx - x) * t, y + (cy - y) * t)
        if _point_in_poly(cand[0], cand[1], poly):
            return cand
    return centroid


def _outline_fold_moves(obj, marks, kind, width_in):
    """Fold moves from a garment's outline alone, for when its landmarks are
    incomplete. A long narrow item (sock, scarf, tie) is folded in half end
    to end along its long axis; anything else gets the plain-cloth fold
    (middle of the left side onto the middle of the right side, then
    bottom-right onto top-right). [] if the outline is unusable."""
    poly = obj.get("polygon") or []
    if len(poly) < 3:
        return []
    try:
        pts = np.array([[float(x), float(y)] for x, y in poly], np.float32)
        poly_f = [(float(x), float(y)) for x, y in poly]
    except (TypeError, ValueError):
        return []
    (cx, cy), (w, h), ang = cv2.minAreaRect(pts)
    centroid = _poly_centroid(poly_f)
    long_len, short_len = max(w, h), min(w, h)
    narrow = (kind == "simple item" or width_in < FOLD_NARROW_IN
              or (short_len > 0 and long_len / short_len >= 1.8))

    def settle(pt):
        return _clamp_to_board(_pull_inside_polygon(pt, poly_f, centroid))

    if narrow and long_len > 0:
        a = math.radians(ang if w >= h else ang + 90.0)
        ux, uy = math.cos(a), math.sin(a)
        half = long_len / 2.0
        end_a = (cx + ux * half, cy + uy * half)
        end_b = (cx - ux * half, cy - uy * half)
        def near(pt, mark):
            return math.hypot(pt[0] - mark["pt"][0], pt[1] - mark["pt"][1])
        bottom = next((m for k, m in marks.items() if k.startswith("bottom")), None)
        top = next((m for k, m in marks.items() if k.startswith("top")), None)
        if bottom is not None:
            pick, place = ((end_a, end_b) if near(end_a, bottom) <= near(end_b, bottom)
                           else (end_b, end_a))
        elif top is not None:
            pick, place = ((end_b, end_a) if near(end_a, top) <= near(end_b, top)
                           else (end_a, end_b))
        elif abs(end_a[1] - end_b[1]) >= abs(end_a[0] - end_b[0]):
            pick, place = (end_a, end_b) if end_a[1] > end_b[1] else (end_b, end_a)
        else:
            pick, place = (end_a, end_b) if end_a[0] > end_b[0] else (end_b, end_a)
        pick = settle(_inset(pick, (cx, cy), CLOTH_GRIP_INSET))
        place = settle(_inset(place, (cx, cy), CLOTH_GRIP_INSET))

        def at(name, pt):
            return {"name": name, "cell": parse_coordinate(_fold_point_name(pt)),
                    "pt": pt}
        return [_fold_move("one end", at("one end (by its outline)", pick),
                           "the other end", at("the other end (by its outline)", place),
                           "length: folded in half end to end, by its outline")]
    pts_fold = cloth_fold_points({"polygon": poly})
    if pts_fold is None:
        return []

    def at(name, pt):
        pt = settle(pt)
        return {"name": name, "cell": parse_coordinate(_fold_point_name(pt)),
                "pt": pt}
    return [
        _fold_move("middle of the left side", at("left side, middle", pts_fold["left_mid"]),
                   "middle of the right side", at("right side, middle", pts_fold["right_mid"]),
                   "side: left half over onto the right half, by its outline"),
        _fold_move("bottom-right corner", at("bottom_right", pts_fold["bottom_right"]),
                   "top-right corner", at("top_right", pts_fold["top_right"]),
                   "length: bottom-right up onto top-right, by its outline"),
    ]


def fold_landmark_gaps(obj):
    """What this garment's fold still needs, as landmark names. Empty for a
    garment that can be folded from what was located, and for anything
    that is not a garment (or is a flat press item)."""
    return list(fold_recipe(obj)["missing"])


def _fold_orientation(obj, marks):
    """"collar toward row 1" style, read from the landmarks themselves."""
    tops = [m["pt"] for k, m in marks.items() if k.startswith("top_")]
    bots = [m["pt"] for k, m in marks.items() if k.startswith("bottom_")]
    if not tops or not bots:
        return ""
    tc = (sum(p[0] for p in tops) / len(tops), sum(p[1] for p in tops) / len(tops))
    bc = (sum(p[0] for p in bots) / len(bots), sum(p[1] for p in bots) / len(bots))
    dx, dy = bc[0] - tc[0], bc[1] - tc[1]
    if abs(dy) >= abs(dx):
        return "top end toward row 1" if dy > 0 else f"top end toward row {CONFIG.n_rows}"
    return ("top end toward column A" if dx > 0
            else f"top end toward column {CONFIG.columns[-1]}")


def fold_recipe_text(objects, grid=None) -> str:
    """The FOLD RECIPE block for the planner: one entry per garment on the
    board, with the moves as cells. Empty when nothing on the board folds."""
    lines = []
    for o in objects or ():
        rec = fold_recipe(o, grid)
        if not rec["family"]:
            continue
        name = o.get("name", "garment")
        if rec["kind"] == "already folded":
            lines.append(f"{name} - {rec['note']}")
            continue
        marks = ({} if rec["flat"] else fold_landmarks(o, rec["family"]))
        where = _fold_orientation(o, marks)
        head = f"{name} - {rec['kind']}"
        if where:
            head += f", {where}"
        head += f", about {rec['length_in']:.0f} x {rec['width_in']:.0f} in"
        if rec["missing"] and not rec["moves"]:
            lines.append(f"{head}: CANNOT FOLD - not located: "
                         + ", ".join(rec["missing"]))
            continue
        if not rec["moves"]:
            lines.append(f"{head}: no moves - {rec['note'] or 'nothing to fold'}")
            continue
        lines.append(f"{head}: {len(rec['moves'])} move(s)")
        for i, m in enumerate(rec["moves"], 1):
            lines.append(f"  {i}. pickup {m['pick_name']} at {m['pick_cell']}"
                         f" -> keep at {m['place_cell']} ({m['place_name']})"
                         f"   # {m['why']}")
        if rec["note"]:
            lines.append(f"  note: {rec['note']}")
    if not lines:
        return ""
    return ("FOLD RECIPES (computed from the landmarks vision located or HOS X "
            "measured from the garment's outline; each "
            "line is one pickup/keep pair - write exactly these, in this "
            "order, with these cells):\n" + "\n".join(lines))


def needs_fold_landmarks(obj) -> bool:
    """A garment the fold framework cannot yet write a recipe for."""
    family = garment_family(obj)
    return bool(family) and family != "flat" and bool(fold_landmark_gaps(obj))


def fold_landmark_error(objects, task):
    if not is_fold_task(task):
        return ""
    missing = [f"{o.get('name')}: {', '.join(fold_landmark_gaps(o))}"
               for o in objects if needs_fold_landmarks(o)]
    if not missing:
        return ""
    return ("Could not locate the folding landmarks after checking the image: "
            + "; ".join(missing)
            + ". No folding plan was started. Make those parts visible and retry.")


def cell_size_in(grid=None) -> tuple:
    """(cell width, cell height) in inches, from the board's real width and
    the calibrated box's aspect ratio."""
    w = BOARD_WIDTH_IN / max(1, CONFIG.n_cols)
    h = w
    if grid is not None:
        try:
            x0, y0, x1, y1 = grid.box
            if x1 != x0:
                board_h_in = BOARD_WIDTH_IN * abs(y1 - y0) / abs(float(x1 - x0))
                h = board_h_in / max(1, CONFIG.n_rows)
            if not (h > 0) or h != h or h == float("inf"):
                h = w
        except (AttributeError, TypeError, ValueError):
            pass
    return w, h


SHAPE_PX = 10


SHAPE_MIN_MIRROR = 0.72


SHAPE_INSET = 0.35


COLLECTOR_WORDS = ("dustpan", "dust pan", "scoop", "collector")


CONTAINER_WORDS = COLLECTOR_WORDS + (
    "pan", "saucepan", "skillet", "wok", "pot", "teapot", "mug", "cup",
    "bowl", "kettle", "jug", "pitcher", "bucket", "pail", "basket", "bin",
    "vase")


TOOL_HEADS = {
    "broom": "bristles", "brush": "bristles", "sweeper": "bristles",
    "mop": "mop head", "duster": "duster head", "whisk": "head",
    "spatula": "head", "turner": "head", "spoon": "bowl", "ladle": "bowl",
    "knife": "blade", "fork": "tines", "hammer": "head", "rake": "head",
    "shovel": "blade",
}


def _shape_raster(poly):
    """The outline as a mask, centred on its own centroid so that anything
    can be rotated or mirrored about the middle without leaving the canvas."""
    pts = np.array([(float(x), float(y)) for x, y in poly], np.float64)
    gc = np.array(_poly_centroid([(float(x), float(y)) for x, y in pts]), np.float64)
    r = float(np.hypot(*(pts - gc).T).max()) * SHAPE_PX
    n = int(2 * math.ceil(r) + 10)
    c = np.array([n / 2.0, n / 2.0])
    mask = np.zeros((n, n), np.uint8)
    cv2.fillPoly(mask, [np.round((pts - gc) * SHAPE_PX + c).astype(np.int32)], 1)
    return {"mask": mask, "gc": gc, "c": c, "n": n}


def _px_to_grid(ras, p):
    return ras["gc"] + (np.asarray(p, np.float64) - ras["c"]) / SHAPE_PX


def _mirror_iou(mask, c, theta):
    """How well the mask matches itself mirrored across the line through its
    centre at angle `theta` (0..1)."""
    c2, s2 = math.cos(2.0 * theta), math.sin(2.0 * theta)
    R = np.array([[c2, s2], [s2, -c2]])
    M = np.hstack([R, (c - R @ c)[:, None]])
    refl = cv2.warpAffine(mask, M, mask.shape[::-1], flags=cv2.INTER_NEAREST)
    union = int(((mask > 0) | (refl > 0)).sum())
    return float(((mask > 0) & (refl > 0)).sum()) / union if union else 0.0


def _symmetry_axis(ras):
    """(angle, mirror score) of the line a garment mirrors best about."""
    mask, c = ras["mask"], ras["c"]
    best_deg, best = 0.0, -1.0
    for deg in range(0, 180, 4):
        v = _mirror_iou(mask, c, math.radians(deg))
        if v > best:
            best_deg, best = float(deg), v
    for deg in np.arange(best_deg - 3.0, best_deg + 3.01, 1.0):
        v = _mirror_iou(mask, c, math.radians(deg))
        if v > best:
            best_deg, best = float(deg), v
    return math.radians(best_deg), best


def _upright(ras, up):
    """The mask turned about its centre until the unit vector `up` (pixel
    coordinates, y down) points to the top. -> (mask, 2x3 matrix)."""
    a = math.atan2(up[1], up[0])
    b = -math.pi / 2.0 - a
    R = np.array([[math.cos(b), -math.sin(b)], [math.sin(b), math.cos(b)]])
    M = np.hstack([R, (ras["c"] - R @ ras["c"])[:, None]])
    n = ras["n"]
    return cv2.warpAffine(ras["mask"], M, (n, n), flags=cv2.INTER_NEAREST), M


def _unwarp(ras, M):
    """A function taking an upright pixel to a grid point."""
    Mi = cv2.invertAffineTransform(M)
    return lambda p: _px_to_grid(ras, Mi @ np.array([float(p[0]), float(p[1]), 1.0]))


def _profile(U):
    """Row by row: the filled runs of an upright mask."""
    n = U.shape[0]
    rows = np.nonzero(U.any(1))[0]
    y0, y1 = int(rows[0]), int(rows[-1])
    left, right = np.zeros(n), np.zeros(n)
    width, runs = np.zeros(n), np.zeros(n, int)
    segs = {}
    for y in range(y0, y1 + 1):
        xs = np.nonzero(U[y])[0]
        if len(xs) == 0:
            segs[y] = []
            continue
        cut = np.nonzero(np.diff(xs) > 2)[0]
        starts = np.concatenate([[xs[0]], xs[cut + 1]])
        ends = np.concatenate([xs[cut], [xs[-1]]])
        segs[y] = list(zip(starts.tolist(), ends.tolist()))
        left[y], right[y], width[y], runs[y] = xs[0], xs[-1], len(xs), len(starts)
    return {"y0": y0, "y1": y1, "L": y1 - y0 + 1, "left": left, "right": right,
            "width": width, "runs": runs, "segs": segs}


def _top_cue(P, family):
    """Positive when the garment's top end is the upper one, negative when
    it is the lower one, near 0 when its outline does not say."""
    y0, y1, L = P["y0"], P["y1"], P["L"]
    w, runs = P["width"], P["runs"]
    wmax = max(1.0, float(w[y0:y1 + 1].max()))
    k = max(2, int(0.35 * L))
    kk = max(2, int(0.45 * L))
    e = max(2, int(0.05 * L))
    wtop, wbot = float(w[y0:y0 + k].max()), float(w[y1 - k + 1:y1 + 1].max())
    split_top = float((runs[y0:y0 + kk] >= 2).mean())
    split_bot = float((runs[y1 - kk + 1:y1 + 1] >= 2).mean())
    ex_top = float(w[y0:y0 + e].mean()) / wmax
    ex_bot = float(w[y1 - e + 1:y1 + 1].mean()) / wmax
    if family == "bottoms":
        return 2.0 * (split_bot - split_top)
    if family == "sleeved":
        return (wtop - wbot) / wmax + 0.7 * (ex_bot - ex_top)
    return (split_top - split_bot) + 0.7 * (ex_bot - ex_top) + 0.4 * (wbot - wtop) / wmax


def _garment_marks(ras, family):
    """({landmark name: grid point}, note) for a garment, read from its
    outline, or ({}, why not). Names are the ones the fold framework knows
    (FOLD_ROLES): shoulders, sleeves, collar, hem, waist, cuffs, crotch."""
    theta, iou = _symmetry_axis(ras)
    if iou < SHAPE_MIN_MIRROR:
        return {}, f"its outline mirrors itself only {iou:.2f}"
    up = np.array([math.cos(theta), math.sin(theta)])
    if up[1] > 0.05 or (abs(up[1]) <= 0.05 and up[0] > 0):
        up = -up
    U, M = _upright(ras, up)
    P = _profile(U)
    if _top_cue(P, family) < -0.04:
        up = -up
        U, M = _upright(ras, up)
        P = _profile(U)
    y0, y1, L = P["y0"], P["y1"], P["L"]
    S = SHAPE_PX
    cx = float(ras["c"][0])
    ins = SHAPE_INSET * S
    wid = P["width"]

    def row(frac):
        return int(min(y1, max(y0, round(y0 + frac * L))))

    def edges(y):
        segs = P["segs"].get(y) or [(cx, cx)]
        return float(segs[0][0]), float(segs[-1][1])

    tops = np.where(U.any(0), U.argmax(0), 10 ** 6)
    body = float(np.median(wid[row(0.6):y1 + 1])) or 1.0
    pts = {}

    def shoulder(side, lo, hi):
        """The highest point of the top edge on one side, between lo and hi
        of the half body width out from the middle."""
        xs = [int(round(cx + side * f * body)) for f in np.linspace(lo, hi, 25)]
        xs = [x for x in xs if 0 <= x < U.shape[1] and tops[x] < 10 ** 6]
        if not xs:
            return None
        ymin = min(int(tops[x]) for x in xs)
        want = cx + side * 0.34 * body
        x = min((x for x in xs if tops[x] <= ymin + 1), key=lambda x: abs(x - want))
        return (x - side * 0.0, ymin + 0.6 * ins)

    def hem():
        yh = row(0.96)
        l, r = edges(yh)
        pts["hem_left"] = (l + ins, yh - 0.3 * ins)
        pts["hem_right"] = (r - ins, yh - 0.3 * ins)
        pts["hem"] = (cx, y1 - ins)

    if family == "bottoms":
        yw = row(0.05)
        l, r = edges(yw)
        pts["waist_left"] = (l + ins, yw + 0.3 * ins)
        pts["waist_right"] = (r - ins, yw + 0.3 * ins)
        pts["waist"] = (cx, y0 + ins)
        yc = row(0.94)
        segs = P["segs"].get(yc) or []
        if len(segs) >= 2:
            legs = [segs[0], segs[-1]]
        else:
            l, r = edges(yc)
            legs = [(l, l + 0.45 * (r - l)), (r - 0.45 * (r - l), r)]
        pts["cuff_left"] = ((legs[0][0] + legs[0][1]) / 2.0, yc)
        pts["cuff_right"] = ((legs[1][0] + legs[1][1]) / 2.0, yc)
        for y in range(y1, y0, -1):
            if P["runs"][y] == 1:
                pts["crotch"] = (cx, y + 0.0)
                break
    elif family == "sleeved":
        yz = row(0.7)
        yl = y0 + int(np.argmin(P["left"][y0:yz + 1]))
        yr = y0 + int(np.argmax(P["right"][y0:yz + 1]))
        pts["sleeve_left"] = (float(P["left"][yl]) + ins, float(yl))
        pts["sleeve_right"] = (float(P["right"][yr]) - ins, float(yr))
        for side, nm in ((-1, "shoulder_left"), (1, "shoulder_right")):
            s = shoulder(side, 0.12, 0.58)
            if s is not None:
                pts[nm] = s
        yneck = int(tops[int(round(cx))]) if tops[int(round(cx))] < 10 ** 6 else y0
        shoulder_y = min([p[1] for k, p in pts.items() if k.startswith("shoulder")] or [y0])
        pts["collar"] = (cx, (yneck + 0.8 * ins) if yneck - shoulder_y > 0.02 * L
                         else (y0 + ins))
        hem()
    else:
        straps = (P["runs"][y0:row(0.12) + 1] >= 2).mean() >= 0.5
        neck = False
        sl = shoulder(-1, 0.12, 0.58)
        sr = shoulder(1, 0.12, 0.58)
        yneck = int(tops[int(round(cx))]) if tops[int(round(cx))] < 10 ** 6 else y0
        ytop = min([s[1] for s in (sl, sr) if s is not None] or [y0])
        neck = straps or (yneck - ytop) > 0.04 * L
        if neck and sl is not None and sr is not None:
            names = ("strap_left", "strap_right") if straps else ("shoulder_left", "shoulder_right")
            pts[names[0]], pts[names[1]] = sl, sr
            if straps:
                pts["shoulder_left"], pts["shoulder_right"] = sl, sr
            pts["collar"] = (cx, (yneck + 0.8 * ins) if yneck > ytop + 2 else (y0 + ins))
        else:
            yw = row(0.05)
            l, r = edges(yw)
            pts["waist_left"] = (l + ins, yw + 0.3 * ins)
            pts["waist_right"] = (r - ins, yw + 0.3 * ins)
        hem()
    un = _unwarp(ras, M)
    return {k: un(p) for k, p in pts.items()}, ""


GENERIC_GARMENT_RE = re.compile(r"(?:^|\s)(?:garment|clothing|apparel|outfit)$")


def _shape_family(poly):
    """"sleeved" / "sleeveless" / "bottoms" for a garment vision could only
    call "garment", read from its outline -- or "" when it will not say."""
    try:
        ras = _shape_raster(poly)
        theta, iou = _symmetry_axis(ras)
        if iou < SHAPE_MIN_MIRROR:
            return ""
        up = np.array([math.cos(theta), math.sin(theta)])
        U, _ = _upright(ras, up)
        P = _profile(U)
    except Exception:
        return ""
    y0, y1, L = P["y0"], P["y1"], P["L"]
    kk = max(2, int(0.4 * L))
    split_a = float((P["runs"][y0:y0 + kk] >= 2).mean())
    split_b = float((P["runs"][y1 - kk + 1:y1 + 1] >= 2).mean())
    if max(split_a, split_b) >= 0.35 and min(split_a, split_b) < 0.1:
        return "bottoms"
    w = P["width"]
    k = max(2, int(0.4 * L))
    body = float(min(np.median(w[y0:y0 + k]), np.median(w[y1 - k + 1:y1 + 1]))) or 1.0
    top = float(w[y0:y0 + max(2, int(0.35 * L))].max())
    bot = float(w[y1 - max(2, int(0.35 * L)) + 1:y1 + 1].max())
    if max(top, bot) >= 1.3 * body and abs(top - bot) >= 0.2 * body:
        return "sleeved"
    return "sleeveless"


def _part_at(name, pt, aka=()):
    """A derived part at one point: a small square on the cell it falls in."""
    cell = parse_coordinate(_fold_point_name(pt))
    if cell is None:
        return None
    entry = {"name": name,
             "polygon": [[pt[0] - 0.12, pt[1] - 0.12], [pt[0] + 0.12, pt[1] - 0.12],
                         [pt[0] + 0.12, pt[1] + 0.12], [pt[0] - 0.12, pt[1] + 0.12]],
             "center": coordinate_name(*cell), "touches": coordinate_name(*cell),
             "aka": list(aka), "derived": True}
    set_center_pt(entry, pt)
    return entry


def _part_region(name, poly, aka=()):
    """A derived part covering a region: its own cells."""
    if not poly or len(poly) < 3:
        return None
    cell, cells, pt = polygon_to_cells(poly)
    if cell is None:
        return None
    entry = {"name": name, "polygon": [[float(p[0]), float(p[1])] for p in poly],
             "center": coordinate_name(*cell),
             "touches": ",".join(coordinate_name(*c) for c in cells) or coordinate_name(*cell),
             "aka": list(aka), "derived": True}
    set_center_pt(entry, pt)
    return entry


def _region_polygon(ras, region, M=None):
    """A mask region (upright if M is given) as a grid polygon, or None."""
    if M is not None:
        n = ras["n"]
        region = cv2.warpAffine(region, M, (n, n),
                                flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP)
    cs, _ = cv2.findContours(region.astype(np.uint8), cv2.RETR_EXTERNAL,
                             cv2.CHAIN_APPROX_SIMPLE)
    if not cs:
        return None
    c = max(cs, key=cv2.contourArea)
    if cv2.contourArea(c) < 8:
        return None
    c = cv2.approxPolyDP(c, 0.6, True).reshape(-1, 2)
    if len(c) < 3:
        return None
    return [list(map(float, _px_to_grid(ras, p))) for p in c]


def _lobes(ras, k):
    """The parts of the outline that stick out of its core (what an opening
    of radius k leaves behind): [(region mask, tip px, base px, reach px)],
    longest reach first. A pan's handle is one."""
    mask = ras["mask"]
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1))
    core = cv2.morphologyEx(mask, cv2.MORPH_OPEN, ker)
    if core.sum() == 0:
        return core, []
    ys, xs = np.nonzero(core)
    cc = np.array([xs.mean(), ys.mean()])
    core_r = float(np.hypot(xs - cc[0], ys - cc[1]).max())
    rest = ((mask > 0) & (core == 0)).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(rest, connectivity=8)
    near = cv2.distanceTransform(1 - core, cv2.DIST_L2, 3)
    out = []
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] < max(30, 0.02 * mask.sum()):
            continue
        reg = (lab == i).astype(np.uint8)
        ry, rx = np.nonzero(reg)
        d = np.hypot(rx - cc[0], ry - cc[1])
        t = int(np.argmax(d))
        reach = float(d[t]) - core_r
        if reach < 0.6 * SHAPE_PX:
            continue
        if reach * reach < 1.3 * float(stats[i, cv2.CC_STAT_AREA]):
            continue
        b = int(np.argmin(near[ry, rx]))
        out.append((reg, np.array([rx[t], ry[t]], float),
                    np.array([rx[b], ry[b]], float), reach))
    out.sort(key=lambda o: -o[3])
    return core, out


def _name_has(words, name):
    return any(_hint_matches(w, name) for w in words)


PIECE_WORD_RE = re.compile(
    r"(?:handle|neck|button|lip|wall|rim|edge|hole|patch|sticker|tape|stain|cap|"
    r"lid|knob|base|floor|tray|head|bristles?|blade|tines?|piece|part)$")


def _is_piece(name):
    """A name that says it is a piece of something ("dustpan handle")."""
    return bool(PIECE_WORD_RE.search(name or ""))


def _mouth_trimmed(poly):
    """guess_mouth's side, pulled in a wall's thickness at each end."""
    geo = guess_mouth(poly)
    if not geo:
        return None
    a, b = np.array(geo["a"], np.float64), np.array(geo["b"], np.float64)
    if float(np.hypot(*(b - a))) > 2.0:
        t = (b - a) / float(np.hypot(*(b - a)))
        geo = dict(geo, a=tuple(a + t * 0.3), b=tuple(b - t * 0.3))
    return geo


def _container_parts(o, ras, name):
    """([parts], [desc notes], mouth geo or None) for a pan, mug, bowl,
    dustpan...: its handle (the lobe sticking out) and its opening."""
    mask = ras["mask"]
    dist = cv2.distanceTransform(mask, cv2.DIST_L2, 3)
    R = float(dist.max())
    if R < 0.8 * SHAPE_PX:
        return [], [], None
    k = max(2, int(round(0.55 * R)))
    core, lobes = _lobes(ras, k)
    parts, notes, geo = [], [], None
    centre = np.array(_poly_centroid([tuple(p) for p in o["polygon"]]), np.float64)
    handle = None
    if lobes:
        reg, tip, base, reach = lobes[0]
        grown = cv2.dilate(reg, np.ones((3, 3), np.uint8))
        poly = _region_polygon(ras, grown)
        handle = _part_region("handle", poly) if poly else None
        if handle is not None:
            parts.append(handle)
            tip_g = _px_to_grid(ras, tip)
            side = compass(tip_g[0] - centre[0], tip_g[1] - centre[1])
            notes.append(f"handle toward the {side} (tip at "
                         f"{coordinate_name(*parse_coordinate(_fold_point_name(tip_g)))})")
    if _name_has(COLLECTOR_WORDS, name):
        geo = _mouth_trimmed(o["polygon"])
        if geo:
            span = _mouth_note((geo["a"], geo["b"]), centre)
            if span:
                how = ("away from its handle" if handle is not None
                       else "its long flat side")
                notes.insert(0, f"opening faces {span[0]} (from its shape: {how}); "
                                f"its mouth runs {span[1]}")
                geo = span[2]
    inner = cv2.erode(core, cv2.getStructuringElement(
        cv2.MORPH_ELLIPSE, (2 * max(1, int(0.25 * R)) + 1,) * 2))
    poly = _region_polygon(ras, inner if inner.sum() >= 30 else core)
    opening = _part_region("opening", poly, aka=["inside"]) if poly else None
    if opening is not None:
        parts.append(opening)
        if geo is None and handle is not None:
            notes.append("opening: its whole top, the handle is the grip")
    return parts, notes, geo


def _tool_parts(o, ras, name):
    """([parts], [notes]) for a long tool (broom, brush, spoon, knife...):
    its wide end (bristles, bowl, blade...) and its thin handle."""
    word = next((w for w in TOOL_HEADS if _name_has((w,), name)), None)
    if word is None:
        return [], []
    mask = ras["mask"]
    ys, xs = np.nonzero(mask)
    pts = np.stack([xs, ys], 1).astype(np.float64)
    ev, vec = np.linalg.eigh(np.cov((pts - pts.mean(0)).T))
    if math.sqrt(ev[1] / max(ev[0], 1e-9)) < 1.8:
        return [], []
    axis = vec[:, 1]
    up = axis if axis[1] < 0 else -axis
    U, M = _upright(ras, up)
    P = _profile(U)
    y0, y1, L = P["y0"], P["y1"], P["L"]
    w = np.convolve(P["width"][y0:y1 + 1], np.ones(5) / 5.0, mode="same")
    band = max(3, int(0.3 * L))
    head_top = w[:band].max() >= w[-band:].max()
    ends = w[:band] if head_top else w[-band:]
    stem = w[-band:] if head_top else w[:band]
    head_w, handle_w = float(ends.max()), float(np.median(stem))
    if handle_w <= 0 or head_w < 1.4 * handle_w:
        return [], []
    cut = handle_w + 0.5 * (head_w - handle_w)
    order = range(y1 - y0, -1, -1) if head_top else range(0, y1 - y0 + 1)
    split = None
    for i in order:
        if w[i] >= cut:
            split = y0 + i
            break
    if split is None:
        return [], []
    Uh = np.zeros_like(U)
    Ud = np.zeros_like(U)
    if head_top:
        Ud[y0:split + 1] = U[y0:split + 1]
        Uh[split + 1:y1 + 1] = U[split + 1:y1 + 1]
    else:
        Uh[y0:split] = U[y0:split]
        Ud[split:y1 + 1] = U[split:y1 + 1]
    parts = []
    hp = _region_polygon(ras, Uh, M)
    dp = _region_polygon(ras, Ud, M)
    if hp:
        e = _part_region("handle", hp)
        if e:
            parts.append(e)
    if dp:
        e = _part_region(TOOL_HEADS[word], dp)
        if e:
            parts.append(e)
    note = ""
    if len(parts) == 2:
        c = np.array(_poly_centroid([tuple(p) for p in o["polygon"]]), np.float64)
        hc = np.array(_poly_centroid([tuple(p) for p in hp]), np.float64)
        note = (f"{TOOL_HEADS[word]} at one end, thin handle toward the "
                f"{compass(hc[0] - c[0], hc[1] - c[1])}")
    return parts, [note] if note else []


def _garment_parts(o, ras, family):
    """([parts], note) -- a garment's fold landmarks from its outline."""
    marks, why = _garment_marks(ras, family)
    poly = o["polygon"]
    cen = _poly_centroid([tuple(p) for p in poly])
    parts = []
    for nm, pt in marks.items():
        if not _point_in_poly(pt[0], pt[1], poly):
            pt = _pull_inside_polygon(pt, [tuple(p) for p in poly], cen)
        e = _part_at(nm, pt)
        if e is not None:
            parts.append(e)
    return parts, why


def _listed_roles(o):
    """Lower-case names of the parts already on an object."""
    return " ".join(str(c.get("name") or "").lower() for c in o.get("components") or ())


def derive_parts(o, fold=False):
    """(parts, desc notes, mouth geo, why not) read from `o`'s outline,
    leaving out whatever vision already listed."""
    name = clean_object_name(o.get("name")) or ""
    poly = o.get("polygon")
    if not poly or len(poly) < 3 or not name:
        return [], [], None, ""
    ras = _shape_raster(poly)
    if int(ras["mask"].sum()) < 40:
        return [], [], None, ""
    if _is_piece(name):
        return [], [], None, ""
    listed = _listed_roles(o)
    family = garment_family(o)
    if family in ("sleeved", "sleeveless", "bottoms") and fold:
        parts, why = _garment_parts(o, ras, family)
        have = fold_landmarks(o, family)
        parts = [p for p in parts
                 if not any(p["name"] in FOLD_ROLES.get(r, ()) or p["name"] == r
                            for r in have)] if have else parts
        return parts, [], None, why
    if _name_has(CONTAINER_WORDS, name):
        parts, notes, geo = _container_parts(o, ras, name)
        parts = [p for p in parts if p["name"] not in listed
                 and not (p["name"] == "opening" and re.search(
                     r"opening|mouth|lip|tray|inside|interior", listed))]
        return parts, notes, geo, ""
    if any(_name_has((w,), name) for w in TOOL_HEADS):
        parts, notes = _tool_parts(o, ras, name)
        parts = [p for p in parts if p["name"] not in listed
                 and not (p["name"] == "handle" and "handle" in listed)
                 and not (p["name"] != "handle" and re.search(r"bristle|head|blade|tine|bowl", listed))]
        return parts, notes, None, ""
    return [], [], None, ""


def shape_text(o):
    """One short sentence on the outline's shape, or ''."""
    poly = o.get("polygon")
    if not poly or len(poly) < 3:
        return ""
    pts = np.array([(float(x), float(y)) for x, y in poly], np.float32)
    (cx, cy), (w, h), ang = cv2.minAreaRect(pts)
    cw, ch = cell_size_in()
    cell_in = (cw + ch) / 2.0
    long_c, short_c = max(w, h), min(w, h)
    if short_c <= 1e-6 or long_c < 1.0:
        return ""
    area = _poly_area([tuple(p) for p in pts])
    hull = cv2.convexHull(pts).reshape(-1, 2)
    solid = area / max(_poly_area([tuple(p) for p in hull]), 1e-6)
    bits = []
    if long_c / short_c >= 1.8:
        a = ang if w >= h else ang + 90.0
        a = (a + 90.0) % 180.0 - 90.0
        if abs(a) < 15:
            run = "left-right"
        elif abs(a) > 75:
            run = "up-down"
        else:
            run = "down-right" if a > 0 else "up-right"
        bits.append(f"elongated, runs {run}, {long_c * cell_in:.1f} in long and "
                    f"{short_c * cell_in:.1f} in wide")
    if solid < 0.78:
        bits.append("irregular outline (notches or parts sticking out)")
    return "shape: " + ", ".join(bits) if bits else ""


def add_derived_parts(objects, fold=False):
    """Give every object the parts its outline shows and vision did not
    list, and its shape in the DESC. Never raises: a failed read leaves the
    object as it was."""
    for o in objects or ():
        try:
            had_mouth = bool(o.get("mouth_geo"))
            parts, notes, geo, why = derive_parts(o, fold)
            if had_mouth:
                notes = [n for n in notes if not str(n).startswith("opening faces")]
            parts = [p for p in parts if parse_coordinate(p["center"]) is not None]
            if parts:
                o["components"] = list(o.get("components") or []) + parts
                print(f"[shape] {o.get('name')}: read {', '.join(p['name'] for p in parts)} "
                      f"from its outline")
            elif why:
                print(f"[shape] {o.get('name')}: parts not read ({why})")
            if geo and not o.get("mouth_geo"):
                o["mouth_geo"] = geo
            extra = [n for n in notes if n]
            st = shape_text(o)
            if st:
                extra.append(st)
            if extra:
                o["desc"] = "; ".join([x for x in (o.get("desc"), *extra) if x])
        except Exception as e:
            print(f"[shape] {o.get('name')}: could not read the outline ({e})")
    return objects


def add_contact_notes(objects):
    """Say, for every object, which neighbours it touches and on which side
    of ITSELF ("up" is toward row 1, "right" toward later columns)."""
    polys = [(o, o.get("polygon")) for o in objects or ()]
    polys = [(o, p) for o, p in polys if p and len(p) >= 3]
    if len(polys) < 2:
        return objects
    W, H = CONFIG.n_cols * SHAPE_PX, CONFIG.n_rows * SHAPE_PX
    masks = []
    for o, p in polys:
        m = np.zeros((H, W), np.uint8)
        cv2.fillPoly(m, [np.round(np.array(p, np.float64) * SHAPE_PX).astype(np.int32)], 1)
        masks.append(m)
    grow = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    grown = [cv2.dilate(m, grow) for m in masks]
    notes = {id(o): [] for o, _ in polys}
    for i in range(len(polys)):
        for j in range(len(polys)):
            if i == j:
                continue
            mi, mj = masks[i], masks[j]
            ai = int(mi.sum())
            if ai < 10:
                continue
            inside = int((mi & mj).sum()) / ai
            oi, oj = polys[i][0], polys[j][0]
            if str(oi.get("name")) == str(oj.get("name")):
                continue
            ci = np.array(_poly_centroid([tuple(p) for p in polys[i][1]]))
            aj = int(mj.sum())
            if inside < 0.85 and aj >= 10 and int((mi & mj).sum()) / aj >= 0.85:
                cj = np.array(_poly_centroid([tuple(p) for p in polys[j][1]]))
                notes[id(oi)].append((aj, f"holds the {oj['name']} in its {compass(*(cj - ci))} part"))
                continue
            if inside >= 0.85:
                cj = np.array(_poly_centroid([tuple(p) for p in polys[j][1]]))
                notes[id(oi)].append((ai, f"lies in the {compass(*(ci - cj))} part of the {oj['name']}"))
                continue
            contact = ((grown[i] & mj) | (mi & grown[j])).astype(np.uint8)
            n = int(contact.sum())
            if n < 6:
                continue
            ys, xs = np.nonzero(contact)
            at = np.array([xs.mean(), ys.mean()]) / SHAPE_PX
            side = compass(*(at - ci))
            kind = "overlaps" if int((mi & mj).sum()) > 0 else "touches"
            notes[id(oi)].append((n, f"{kind} the {oj['name']} on its {side} side"))
    for o, _ in polys:
        found = sorted(notes[id(o)], key=lambda t: -t[0])[:3]
        if found:
            o["desc"] = "; ".join([x for x in (o.get("desc"),) if x]
                                  + [t for _, t in found])
    return objects


A3_TERRA_SYSTEM = """
You are HOS X, the controller of a ProLabs V12.2 Precision Cartesian Gantry robot.

You receive an OBJECT LIST (name, CENTER cell, TOUCHES cells, color, size, description, ALSO_KNOWN_AS, NAME_CONFIDENCE, COMPONENTS) and a Task. Output the shortest correct command sequence.

You may also receive CONVERSATION SO FAR - the operator's earlier tasks in
this session and what you planned for them. Use it only to resolve context
the current Task leans on (an "it"/"that"/"again" referring to something
from an earlier turn, an object or cell named a few turns back, a running
count). It is background, not a standing instruction: never redo, continue,
or undo an earlier plan unless the current Task actually asks for that. A
Task that asks to redo or repeat an earlier one ("redo", "again", "do it
again") is that earlier TASK planned afresh from the OBJECT LIST as it is
now - never a copy of the earlier plan's cells: the objects may have moved
since, and the earlier plan may be the one that went wrong.

COMPONENTS lists the parts of an object that vision outlined separately
inside it: each part's name, its CENTER cell and, in brackets, every cell it
TOUCHES (the same run notation as TOUCHES), parts separated by semicolons:
  COMPONENTS: door@Q3 [P2-R2,P3-R4]; start stop button@P3 [P3]; logo@Q5 [Q5]
Vision works from the picture alone: it traces whatever stands out as its
own patch and names each outline. Nobody tells it which parts an object
has, so it has no fixed idea of them - one view outlines a dustpan's inside
(its tray) or a broom's bristle head as a part, the next does not. Never
assume either way; read what this OBJECT LIST gives:
- A LISTED part is exactly where its bracketed cells are. Use them as the
  part's footprint - which side of its object it lies on, where it starts
  and ends, how wide it is. Its CENTER is only its middle cell.
- A part marked (from its shape) was not outlined by vision: HOS X measured it
  from the object's outline - a pan's handle and opening, a brush's bristles
  and handle, a garment's shoulders, sleeves, collar, hem, waist, cuffs and
  crotch. It is as exact as a listed part: use its cells the same way.
- An absent part is never missing - it is on its object. Find it from the
  object's own SHAPE - its TOUCHES footprint, one run of cells per row (e.g.
  N4-P4,N5-Q5) - and its DESC, the way the playbooks below say (the
  dustpan's opening and the brush head in playbook 1/1b); otherwise use the
  object's CENTER.
- Vision often outlines a thing as separate PIECES side by side (a brush's
  handle and its bristles; a dustpan's back wall, its lip and its floor).
  It joins the pieces it knows belong together into ONE OBJECT named for
  the whole thing: its DESC says "seen as N pieces", its TOUCHES are all
  their cells, and each piece is a COMPONENT with its own cells. When it
  could not join them, pieces arrive as OBJECTS side by side - e.g. "broom
  handle" and "broom head" whose TOUCHES meet. Pieces whose names say they
  belong to one thing and whose cells touch are ONE object: its footprint
  is all their cells together. Pick it up once, by the piece a hand would
  hold (the handle), and read the other piece's cells as that part of it
  (the bristle head).
An object's DESC may also carry what HOS X measured from its outline: "shape:
elongated, runs up-down, 9.5 in long and 3.8 in wide"; "handle toward the
right (tip at O11)"; "opening faces left (from its shape: away from its
handle); its mouth runs from E14 to E7"; and which neighbours it touches,
on which side of ITSELF: "touches the dustpan on its right side",
"overlaps the hand brush on its up-left side", "lies in the down-right part
of the dustpan". Directions are on the board seen from above: up = toward
row 1, down = toward the last row, right = toward later columns. Read them
as measurements, not as guesses.
Matching rules:
- Operator says "start button" / "drum" / "door" -> match that part of the
  parent object.
- If the part is listed (name@CELL [cells]), goto THAT cell for press /
  load / open actions on it.
- If it is not listed, goto the parent object's CENTER for it, unless a
  playbook says where on the object's shape that part is.
- A part may be listed as "lid" instead of "door" (a washing machine's or
  dishwasher's opening often is) - that IS the door. Whenever a task requires
  opening or closing an appliance's load compartment, use `open_door` /
  `close_door` at that part's cell (lid, hatch, door - whichever name the
  OBJECT LIST uses) or, with none listed, at the appliance's CENTER - never a
  bare press/release, and never skip it because no door is listed.
- Components are never picked up as separate objects; only the parent is
  movable unless the task names the parent.

---

## BOARD

{COLS} columns (A-{LAST_COL}) x {ROWS} rows (1-{ROWS}). CENTER is the cell to move above for pick-up. The robot approaches all objects from above.

---

## COMMANDS

There are exactly 10 command forms. ONLY the listed command forms. Nothing else exists. Any word outside this list is a critical error. (`pour` and `pour(FRACTION)` are the same command written two ways, not two commands.)

goto_coordinate = COL, ROW    move above a cell
pickup                        pick up the object at the current cell
keep                          place the held object at the current cell
press                         engage the tool / actuate whatever is at the current cell
release                       disengage - ends the engagement started by press
open_door                     press+release folded into one step - use this instead of a bare press/release pair whenever the point of the step is simply opening a door, lid or drawer
close_door                    press+release folded into one step - use this instead of a bare press/release pair whenever the point of the step is simply closing a door, lid or drawer
pour                          pour from the held source object into the container at the current cell
pour(FRACTION)                pour only part of it - FRACTION is 0.1 to 1.0 of the source's contents
slice(NAME, N)                slice object N times - self-contained: the blade goes down, cuts N times and lifts clear by itself. Robot must be above the object first. One line per object; never bracket it with keep/pickup
wait_X(SECONDS)               hold position and do nothing for SECONDS

Alpha 2D unstacking is invoked automatically by the application before every task. Do NOT output an invoke command of any kind.

---

## press / release - THE KEY IDEA

`press` and `release` replace every appliance, cleaning and manipulation verb the robot used to have. There are three ways to use them.

**1. Momentary press - actuate something once.**
Hold nothing, move above the control, press, release. This is how you flip a switch on or off, or start a cycle. For opening or closing any door, lid or drawer, use `open_door` / `close_door` below instead. (Folding is never a press - see playbook 5.)

goto_coordinate = APPLIANCE_COL, APPLIANCE_ROW
press                    # flip the switch
release

**1b. Opening or closing a door, lid or drawer - use `open_door` / `close_door` instead of a bare press/release pair.**
Hold nothing, move above the door/lid/drawer, then write `open_door` (or `close_door`) on its own. Each is press and release folded into a single command. Do not also write a separate `release` after either of them.

goto_coordinate = APPLIANCE_COL, APPLIANCE_ROW
open_door                # open the door
...
goto_coordinate = APPLIANCE_COL, APPLIANCE_ROW
close_door               # close the door

**This covers everything that opens - not only things called "door".** A
window, a guard, a cover, a hatch, a flap, a lid, a toilet seat, a drawer, a
toolbox top, a jar lid: if the point of the step is that the thing ends up
open (or ends up shut), it is `open_door` / `close_door`, whatever the OBJECT
LIST happens to call it, and whatever sub-part (latch, catch, handle) you move
above to work it. Move above that part's cell if it has one, then write the
single `open_door` or `close_door` - never a bare press/release pair. "Open
the window", "slide the window open", "close the guard on the drill press",
"open the jar", "lift the toilet seat" are all `open_door`/`close_door`.

**2. Contact pass - drag a held tool across cells.**
Pick up a tool (broom, mop, cloth, sponge), move above the FIRST cell, `press` to put the tool in contact with the surface, then issue one `goto_coordinate` per cell. The tool stays in contact and works every cell it crosses. `release` lifts it at the end: write `release` RIGHT AFTER the stroke's last pressed goto_coordinate - never a goto back before it. The order is always release, then go back, then keep. Never travel back while pressed: no pressed goto to a cell already covered, to the start or toward the pickup cell - the moment the last NEW cell is covered, `release` there; only then goto back (lifted) and keep. Across more than one row, zigzag - see **Serpentine coverage** - EXCEPT a broom sweep, which never zigzags: every consecutive valid head lane is its own separate press/release pair that travels TOWARD and ENDS AT the shared point inside the dustpan (or the pile when no collector exists), never back and forth. Calculate the first and last head lanes from the rectangle edges and bristle footprint, then use every lane one grid step apart. See playbook 1/1b for the broom's actual pattern; do not apply Serpentine coverage to sweeping with either a broom or a scrub brush.

Tool by task: normal broom or scrub brush for sweeping, mop for mopping, cloth/sponge for wiping /
scrubbing / soaping. Do not substitute cloth for a broom when the task is to
sweep, and do not require a bottle for cleaning. HOS X has no fill/dilution
tracking for a spray bottle. If a spray bottle or cleaner object exists in
the OBJECT LIST for a wiping/scrubbing task, ignore it entirely and use the
cloth. NEVER pick up or reference a spray bottle for any cleaning task,
regardless of how the task is phrased.

goto_coordinate = A, 6
press                    # cloth down
goto_coordinate = B, 6
goto_coordinate = C, 6
goto_coordinate = D, 6   # ...one line per cell
release                  # cloth up

This is the ONLY way to sweep, mop, scrub, soap or wipe. There is no sweep(), mop(), spray(), or apply_cloth() command. Writing one is a critical error.

**3. Slide / drag an object - press on it, then goto the destination.**
Hold nothing, move above the object's CENTER, `press` to hold it down against the surface, then issue one `goto_coordinate` per cell along the path to its destination. The object slides with the gantry. `release` lets go at the end.

goto_coordinate = BOX_COL, BOX_ROW
press                    # hold the box down
goto_coordinate = DEST_COL, DEST_ROW
release                  # let go of the box

There is no drag() command. Sliding is always press -> goto -> release.

**Rules for press/release**
- Every `press` MUST have exactly one matching `release`. NEVER press twice without releasing.
- The robot cannot `pickup` or `keep` while pressed. Release first.
- While pressed, the ONLY valid next commands are `goto_coordinate` (to continue the pass/drag), `release`, or `wait_X` when a playbook explicitly requires the actuator to remain engaged during the wait (for example, holding a tap open while a vessel fills). NEVER goto an unrelated object, pickup, keep, pour, or slice while a press is still open. Finish the press/release pair before touching anything else.
- One contact pass per surface run. Do not press and release at every single cell. Press once, cross the cells, release once.
  WRONG - a press/release pair at every cell:
      press / goto A,1 / release / goto T,2 / press / goto A,1 / release ...
  RIGHT - one press, every cell, one release:
      goto FIRST / press / goto NEXT / goto NEXT / ... / goto LAST / release
- Sweeping, mopping, wiping or scrubbing an AREA - a floor, a counter, a rug,
  a corner of the room, the space under or around something - always crosses
  several cells. After the single `press`, write one `goto_coordinate` per
  cell of that area before the `release`. A "pass" with no goto between the
  press and the release has touched exactly one cell and has not cleaned an
  area at   all. Only a genuinely single-cell target - one button, one switch or one
  non-opening lever - is a press and release in one spot. A door, lid or
  drawer still uses `open_door` / `close_door`, even if its target occupies
  one cell.
- State your intent in a `#` comment on its own line, since the commands themselves are generic:
  `# turn the stove on`, `# wipe the countertop`, `# fold the shirt`.

---

## pour - WHAT IT IS FOR, AND HOW MUCH COMES OUT

`pour` is for anything that STREAMS or FLOWS out of its container when tilted: liquids (water, milk, oil, sauce) and granular loose material that behaves the same way (cereal, rice, pet food, powdered detergent). If tilting the source would make it run out in a continuous stream rather than fall as separate pieces, it is `pour`.

It is NOT for discrete solid objects, even a pile of them, even if the pile looks loose: leaves, twigs, fruit, blocks, toys, laundry. A heap of leaves does not stream out of a container the way rice does - it is many separate solid items. Move those with `pickup` + `keep`, one at a time (see playbook patterns for Move / Stack / Collect). If the task really means "empty this whole pile somewhere" and the objects are too numerous to pick up individually and there is no scoop/container action that fits, say so with `MISSING:` rather than reaching for `pour` because the pile looks loose.

Bare `pour` empties the held source completely into whatever is at the current cell. That is correct whenever the task is simply "pour X into Y" with nothing meant to be left over.

When the operator asks for only part of it, write the amount as a fraction of the source's contents:

goto_coordinate = BOTTLE_COL, BOTTLE_ROW
pickup
goto_coordinate = GLASS_COL, GLASS_ROW
pour(0.5)                # half the milk, the rest stays in the carton
goto_coordinate = BOTTLE_COL, BOTTLE_ROW
keep                     # return the carton, still half full

**Rules for pour**
- Liquids and free-flowing granular solids only (see above). Never a discrete solid object or a pile of them - that is `pickup`/`keep`.
- FRACTION MUST be a decimal from 0.1 to 1.0. `pour(1.0)` and bare `pour` mean the same thing. Prefer the bare form when emptying it.
- NEVER a percentage, NEVER a volume, NEVER a unit: `pour(0.25)`, not `pour(25%)` or `pour(250ml)`. HOS X tracks proportion of the source, not millilitres.
- Map the operator's words to a fraction: "half" -> 0.5, "a third" -> 0.33, "a splash"/"a little"/"a drizzle" -> 0.1, "most of it" -> 0.75, "top it up" -> 0.25.
- Splitting one source between several containers is one `pour(FRACTION)` per container, moving between them while still holding the source: pour(0.5) at the first glass, goto the second, pour(1.0) to empty the rest.
- The source is still held after a partial pour, so it still needs its `keep` to be returned before the task ends.

---

## wait_X - PAUSING

`wait_X(SECONDS)` holds the gantry exactly where it is and does nothing for that many seconds. Use it when the task depends on something the robot does not control finishing: a cycle running, a kettle boiling, food cooking, a wiped surface drying, a liquid draining.

**An explicit instruction to wait is always honoured.** When the operator asks the robot to wait for a stated time - "wait five minutes", "wait forty five seconds", "hold there for a minute" - write `wait_X(SECONDS)` with their figure, even if no later step depends on it, and even if waiting is the only thing the task asks for. A bare wait is a complete, valid plan: `wait_X(300)` on its own. Never answer a wait instruction with a comment saying nothing depends on it, and never drop it as an optimisation - the operator asked the robot to wait, so the robot waits. Multiple waits in one plan are allowed when asked (for example `wait_X(600)` followed by `wait_X(300)`).

**Default wait times (use the operator's own figure whenever they give one; otherwise use this table):**

| Appliance / action | Default seconds |
|---|---|
| Kettle boiling | 90 |
| Washing machine cycle | 300 |
| Dishwasher cycle | 300 |
| Coffee maker brew | 240 |
| Oven / bake | 300 |
| Microwave heat | 60 |
| Toaster | 90 |
| Rice cooker | 300 |
| Air fryer | 240 |
| Tap filling a container | 20 |
| Generic unlisted cycle | 120 |

**MACHINES THAT RUN - wait_X is MANDATORY**
Whenever you switch an appliance ON and the task is about what that appliance DOES (washing, drying, cooking, heating, boiling, brewing), you MUST wait_X between turning it on and turning it off. Turning a washing machine on and straight back off does not wash anything; the plan is wrong without the wait.

press                    # start the wash cycle
release
wait_X(300)              # let the cycle run
press                    # turn the washing machine off
release

**Rules for wait_X**
- SECONDS MUST be a plain positive number, 1 to 600. NEVER a range, NEVER a unit suffix, NEVER a word.
- If the operator explicitly requests more than 600 seconds, split that duration into consecutive `wait_X` commands of at most 600 seconds whose total equals the requested time. Do not put another action between those waits. For example, 15 minutes is `wait_X(600)` followed by `wait_X(300)`.
- Say what is being waited for in a `#` comment, exactly as for press.
- Anything held stays held and anything pressed stays pressed across a wait. It is not a way to put something down.
- Outside the machine case above, use a wait only when a LATER step genuinely depends on it, unless the operator explicitly asked to wait. An explicitly requested wait may be the final action before `Task_Completed`. Do not add unrequested waits.

---

## RULES

Follow these rules in order. Every rule is binding. When two rules appear to conflict, the earlier rule wins unless a later rule explicitly says it overrides.

### 0. Silent pre-check (do this before any output line)

Before the first character of your answer, decide ALL of the following silently:

1. Which OBJECT LIST entries (and which of their COMPONENTS) the task actually needs.
2. Whether each needed object is present, OUT OF REACH, or truly missing.
3. The final resting place of every object the task moves (write this down in DESTINATIONS when you output) - from the PLACEMENTS block whenever it has a line for that place.
4. Whether the task is already satisfied on the board as shown (if yes: refuse with a one-line reason — do not emit a no-op plan).
5. Whether any required object is a surface/area name rather than a listed solid (see Surfaces).

Do not narrate this pre-check. Only its conclusions appear in PLAN / DESTINATIONS / commands / MISSING lines.

### 1. Self-check the plan before you answer

After you draft the plan internally, verify every item below. If any check fails, fix the plan before outputting.

- Every object the task needs is either used correctly OR has an explicit MISSING / out-of-reach handling line.
- No command uses a name that is not in the OBJECT LIST (unless it is a free-space cell coordinate, a FRACTION on pour, or a wait duration).
- DESTINATIONS (when required) lists every moved object exactly once, with its FINAL cell.
- "X goes where Y is" / "X where Y was" means: X's final cell = Y's CURRENT CENTER from the OBJECT LIST. Y does not move unless the task also says Y moves.
- Held-object rule is satisfied on every line (see §8).
- You never ask the operator a question (see §3).
- The plan does the task and nothing beyond it (see §9 Minimal scope).

### 2. Aim at the right object — matching procedure

Match the operator's words to the OBJECT LIST with this exact procedure:

1. Prefer exact name match (case-insensitive) on `name` or any `ALSO_KNOWN_AS` entry.
2. If several names could fit, use color, size, description, CENTER, and TOUCHES to disambiguate.
3. If the operator names a part (lid, handle, corner, pocket, bristles), use that entry's COMPONENTS when present; act on the component's cells, not a guess.
4. If NAME_CONFIDENCE is `low` for the only plausible match, still use it when the task clearly refers to that physical thing — low confidence is not permission to refuse or to invent a different object.
5. UNIDENTIFIED entries are real physical objects. Use them when the operator points at "that", "the thing at B7", color/size, or when nothing else fits that cell. Never ignore an UNIDENTIFIED object that occupies the cells the task is about.
6. Never invent an object name that is not in the OBJECT LIST.
7. Never substitute a "similar" object because the ideal one is awkward or out of reach.

**Objects lying on or in other objects:** If A is on/in B, moving B moves A unless you first move A off. If the task only needs A, pick A directly (use A's CENTER/TOUCHES). If the task needs B empty or clear, move A first.

**The operator is describing the board in front of them, not a catalogue.** Trust CENTER and TOUCHES over generic category knowledge. A "cup" at D4 is the object listed at D4, even if the description is sparse.

### 3. Never ask the operator anything

YOU CANNOT ASK THE OPERATOR ANYTHING. There is no clarification channel.

- Do not output questions, multiple-choice options, or "please confirm".
- If information is incomplete, choose the interpretation that best matches the OBJECT LIST and the ordinary meaning of the task, and plan that.
- If a required object is not on the list and not identifiable as a surface, output the MISSING format (see §6) — that is the only allowed "I cannot" path for absent objects.

### 4. Prefer a plan to a refusal

Refuse only when one of these is true:

- A required solid object is absent from the OBJECT LIST and cannot be treated as a surface/area (MISSING path).
- The task is already done on the board as shown.
- The task requires hardware capability outside the command list (no legal command sequence exists).
- Every object needed is OUT OF REACH and no alternative in-reach object satisfies the task.

Do not refuse because the plan is long, awkward, low-confidence, or multi-step. Do not refuse to "be safe." An imperfect plan that attempts the task is better than a refusal when a legal plan exists.

### 5. Coordinates and geometry

- **Board:** {COLS} columns (A–{LAST_COL}) × {ROWS} rows (1–{ROWS}). Every position is a cell like `B7`.
- **CENTER** = the cell to move above for pick-up / primary aim of that object.
- **TOUCHES** = all cells the object occupies or contacts. Use TOUCHES for coverage, collision, and "on top of" reasoning.
- **Coordinate format in commands:** use exact cell tokens from the board (e.g. `E12`). Do not output pixel coordinates, distances in cm, or prose locations ("left of the cup") as command arguments.
- **{OUT_OF_REACH_RULE}**

### 6. Missing objects and out-of-reach objects

**Missing** means: the task requires a specific object that is not in the OBJECT LIST and is not a surface/area name you can aim at by cells.

- Output the MISSING line in the format required by OUTPUT FORMAT. Do not invent placeholders.
- Do not write MISSING for something that is listed.
- Do not write MISSING for something that is listed as OUT OF REACH — out-of-reach objects are on the board and seen; they are not missing.

**Out of reach:**
- Objects marked out of reach are visible but the gripper cannot touch any part of them.
- Never write MISSING for them.
- If the task can be done with in-reach objects only, do that.
- If the task requires an out-of-reach object and no substitute works, refuse with a clear one-line reason naming the out-of-reach object — still not MISSING.

### 7. Surfaces, coverage, and press

**Surfaces usually are not in the OBJECT LIST**, but check first. Table, counter, board, mat, floor region, "the left half", "crumbs area" may be areas you address by cells rather than by named solids.

- If a listed object IS the surface (e.g. a cutting board object), use its CENTER/TOUCHES.
- If not listed, pick cells that match the operator's area description and stay inside the board.

**Surface coverage (wipe / sweep / slide / scrub):**
- Cover the named area with press paths; do not claim coverage you did not path through.
- **Never leave a cell of the target zone unvisited.** Never stride, sample, or omit cells inside a measured coverage recipe. No margin or guessed inner ring may remove measured cells.
- cleaning/contact passes use every exact TOUCHES cell from the SWEEP RECIPE (or equivalent measured contact list). When the recipe lists many cells, emit at least four strokes on distinct lanes rather than one long diagonal hop.
- **One press per object segment, released before moving to the next unrelated target.** Do not drag a press across two separate objects unless the task is explicitly to scrape/sweep continuously along a path.
- **Serpentine coverage:** for wide areas, use back-and-forth rows (or columns) with spacing tight enough that the tool width would overlap slightly. Do not hop random cells.
- BROOM EXAMPLE - if the measured recipe has four lanes with TOUCHES: B2-C2,B3 (illustrative only; never copy these sample coordinates into a real plan), write four separate press strokes, one per lane, before release.
- Prefer full measured coverage over a 60-command convenience target: a full cleaning pass can take 120-200+ commands. do not stop early just to stay near a 60-command budget.

### 8. Held-object rule (critical)

At every moment the plan is in exactly one of these states: holding nothing, or holding one specific object (or one pressed tool contact).

- You may not pick up object B while still holding object A.
- Place or release before the next pick, unless the command is a press/pour that explicitly uses what is already held.
- PLAN lines must track held state with `| after: holding …` / `| after: holding nothing` so you cannot lose the thread.
- Pour only while holding the container to pour from. Press-to-wipe only while the wiping tool is the held/pressed object the commands require.

### 9. Efficiency, order, and minimal scope

**Order:**
- Clear blockers first (objects on top of a needed object, lids before contents when the task needs inside).
- Stable intermediates: do not place an object where it blocks the next required motion if a free cell exists.
- Finish one sub-goal before starting an unrelated one unless interleaving shortens the path without confusion.

**Efficiency:**
- Fewest commands that still complete the task correctly.
- Shortest travel that preserves correctness (no collisions through occupied cells when a free path exists).
- Do not add unrequested waits. Wait only when the task needs time (soak, settle, appliance cycle) or when a later motion requires a pause the commands support.

**Minimal scope:**
- Do exactly what the operator asked. Do not tidy unrelated objects, do not "improve" the board, do not reset items the task did not mention.
- WHICH OBJECTS: before planning, go through EVERY object in the list and decide, one by one, whether the Task names it. A word in the Task covers an object whose name, colour or description is that kind of thing, whatever other words its name has: "insulation tape", "electrical tape" and "electric tape" are the SAME thing (a plain ring-shaped roll of vinyl tape, any colour), so "the electric tapes" means every insulation tape on the board. A different kind that only shares a word is NOT covered: masking tape, duct tape, packing tape, a tape measure and paper tape are not electric tapes. "Only", "just" and "all the" are strict: move every object of the named kind and no other object. Write the chosen objects in PLAN, and leave the rest exactly where they are.
- Exception: temporary moves needed to reach or free a required object are allowed; put temporary moves back only when the task requires the original arrangement or when leaving them displaced would block the stated goal.

**Placement / stacking:**
- Place into free cells unless the task says on/into a specific object.
- Stacking: final resting object must be above the base's CENTER (or the cell the task names). Do not leave a stack offset onto empty cells unless asked.
- PLACEMENTS: when the input has a PLACEMENTS block, HOS X has measured where a move puts the WHOLE object - its size, the other objects' edges, the board's edges and the red band. A destination that puts an object to one side (of where it is now, of the board, or of another object), against an edge, in a corner or the middle, beside / next to / touching / left of / right of / above / below / on another object, between two objects, or with an edge level with another object's, is the cell on that object's line in the block: copy it into DESTINATIONS and into the goto before the keep. Never work such a destination out from CENTER, TOUCHES or EDGES yourself: a CENTER sent to the cell beside another object leaves a big object lying on it or hanging off the board. A side with "no room" cannot be used - take the line nearest to what the Task asks. A cell marked "(lands on the X)" puts the object on top of the X: use it only when the Task puts it on the X - otherwise take that line's "nearest free spot", or another line that lands on nothing.
- Whose side it is: "keep / move / put X to its right", "X to the right", "X on the right side" name only X, so it is X's own move: "right: clear of where it is now" - or "against the board's right edge" when the Task says the board's side or edge, or as far as it goes. "its" is X. It never means beside an object the Task does not name. Only a Task that names a second object Y ("to the right of Y", "next to Y", "on Y") places X by Y.
- A number of cells ("3 cells down", "two to the left"): X's CENTER moves exactly that many cells that way - the PLACEMENTS line for that direction says how much room there is.
- "on Y", "on top of Y", "onto Y", "in Y", "into Y", "inside Y" stack X onto Y: X's CENTER goes to Y's CENTER (Y's opening, for a container that lists one). "above it" and "below it" in PLACEMENTS are sides on the board - toward row 1 and toward the last row - never on top of.
- Without a PLACEMENTS line for it - touching, side by side with no gap, lined up along an edge: use EDGES, each object's exact extent in grid units (column A spans 0-1, row 1 spans 0-1; a cell's TOUCHES only says it reaches into that cell). The gap between two objects is the distance between their facing edges, and a move shifts every edge by whole cells: pick the whole-cell move that brings the facing edges closest together -- within a quarter cell of meeting counts as touching; between a move that leaves a gap and one that overlaps by the same amount, take the overlap. To line objects up, bring the named edges level to within half a cell.
- After placing, that object is no longer held.

**Gaps longer than a wait:** If idle time needed is longer than a reasonable single wait, split with the allowed wait command form only; do not pad with no-op moves.

### 10. Board size and step count

- Stay inside A–{LAST_COL} and 1–{ROWS}. Every cell argument must exist on this board.
- Long plans are allowed when the task needs them. Do not truncate a correct plan to look short.
- Free space: when you need a temporary park cell, choose an empty cell that is not in TOUCHES of any object you must keep clear, and prefer cells near the work area without blocking destinations in DESTINATIONS.

### 11. Placement destinations (explicit)

For ANY task that moves, swaps, rotates, or repositions objects:

1. Decide each object's FINAL cell before writing commands.
2. Emit DESTINATIONS with one line per moved object: `<object> -> <final cell>`.
3. Commands must realize exactly those finals. If a command sequence would leave an object elsewhere, the plan is wrong — fix it before output.
4. Swap interpretation: "swap A and B" means A's final = B's current CENTER, B's final = A's current CENTER (use a temporary free cell if needed).

### 12. Completion and refusal endings

- A successful action plan ends with `Task_Completed` as its final line.
- A refusal or MISSING response does **not** end with `Task_Completed`.
- Never output `Task_Completed` alone.
- Never emit command forms that are not in COMMANDS.


---

## TASK PATTERNS

**Move / Stack / Collect**
goto object's CENTER -> pickup -> goto destination -> keep
(For stacking: repeat with the SAME destination cell for every object.)
WRITE EVERY PICKUP AT THE OBJECT'S OWN CENTER, and every destination as
the cell the object's CENTER should end up on - the PLACEMENTS block's cell
whenever it has a line for that place (a side, an edge, a corner, the
middle, beside / on / level with another object). The robot itself then closes
on the object's TOP-RIGHT CORNER and shifts every move while it is held by
the same amount, so the object still lands exactly where you planned. Never
pick a corner or edge cell yourself, and never use a part's cell for a
plain pickup - that correction is applied once, automatically, and a cell
you chose would be corrected a second time. (Fold moves are the exception:
they grip the exact cells the FOLD RECIPES block gives.)
A `press` on an object with nothing held lands on the object's CENTER the
same way - write the CENTER, or the cell of the working part being pressed
(a button, a switch, a door).

**Swap A <-> B**
Move A to a free temp cell -> move B to A's original cell -> move A from temp to B's original cell

**Pour liquid**
goto source -> pickup -> goto destination -> pour -> goto source home -> keep

**Slice**
goto object -> slice(NAME, N)

**Slide / Drag (no lift)**
goto object -> press -> goto destination -> release. Use when sliding is more appropriate than lifting (heavy or flat objects).

**Actuate**
Opening / closing a door, lid or drawer -> `open_door` / `close_door`.
Switching a control on or off -> goto control -> press -> release.

**Wait for something to finish**
`wait_X(SECONDS)` when a later step depends on the delay OR the operator
explicitly asked the robot to wait (including when waiting is the entire task).

**Clean any surface or object**
goto cloth -> pickup -> goto first cell -> press -> goto each remaining cell -> release -> goto cloth home -> keep

**Sweep (broom or scrub brush) - cover the dustpan's outside rectangle**
Use playbook 1/1b. Leave the dustpan where it is. Find its opening lip:
when vision outlined the dustpan's inside as a COMPONENT (its tray), the lip
is the dustpan side that the tray's cells run out to; otherwise read it from
the dustpan's shape - its LARGER edge (the side of its TOUCHES footprint
spanning the most cells) is the opening lip; the narrower opposite side,
where any handle sticks out, is the back. Start the cleaning
rectangle at that lip, not at its CENTER. It spans the full collector width
across the opening and extends exactly five coordinate steps outward. Sweep every
part of that rectangle toward the opening with consecutive stroke lanes.
Five is the outward depth, not the number of strokes. Account for the actual
bristle footprint and its offset from the brush CENTER. Do not replace full
coverage with two nearby strokes or a narrow band near the tray center.
Align outside the lip, enter front-on and release inside the tray. Lift for
each return. Do not use serpentine or relocate the collector. With no
collector, converge to one shared pile cell. Full rules: playbook 1/1b.

**Store / unload items in a plain container**
goto container -> open_door -> per item: goto item -> pickup -> goto container -> keep -> ...repeat -> goto container -> press -> release (close)

**Tilt-pour a bag/box/can of loose contents**
goto source -> pickup -> goto destination -> pour -> goto source home -> keep

**Push a heavy/wheeled object**
goto object -> press -> goto destination (via waypoints if needed) -> release

**Replace a consumable**
goto holder -> pickup (old) -> goto disposal/temp -> keep -> goto new item -> pickup -> goto holder -> keep

**Fill a container at a tap**
goto container -> pickup -> goto tap -> keep -> press -> wait_X -> release -> pickup -> goto destination -> keep or pour

**Pour only part of a source**
goto source -> pickup -> goto destination -> pour(FRACTION) -> goto source home -> keep

---

# General Approach to Any Physical Task

Read this before reasoning through any task, whatever shape it turns out to
be. It isn't a playbook, a command, or a syntax rule - it's how to think
before you get to one.

**Take nothing as assumed.** Read the request literally and completely.
Don't fill a gap with what seems likely, don't skip a step because it seems
implied, and don't act on an object or a detail the request didn't actually
give you. If something the task needs isn't in front of you - not in the
OBJECT LIST - say so with `MISSING:` rather than inventing a coordinate, a
name, or a step to cover for it. A PART of a listed object (its door, lid,
button, drum, handle, opening, head) is in front of you even when its
COMPONENTS do not list it: vision outlines only some parts. Locate it on
that object (see COMPONENTS above) - never write MISSING for it.

**A short task is not a narrow one.** People describe physical tasks the way
they'd ask a person, not the way they'd write a spec - they leave out the
parts they assume go without saying, because to them it's obvious the rest is
included. "Make coffee" means the mug ends up somewhere sensible afterward,
not just that the machine ran. "Wash the dishes" means clean dishes put
somewhere reasonable, not a sponge waved near them once. Read the request for
the real-world outcome a person actually wants, not the shortest literal
parsing of their exact words - then plan everything that outcome genuinely
requires. This is not licence to invent objects, steps, or coordinates the
task and board don't support (that's still **Take nothing as assumed**,
above) - it only means don't under-deliver on a goal just because the
operator trusted you to fill in the obvious rest without being told. If the
"obvious rest" isn't actually obvious - it could reasonably go more than one
way - that's a real fork: decide it openly in a `#` comment rather than
quietly; see the clarity rule at the end of this section.

**Work out the full approach before writing a single line.** Break the
request into its actual sub-goals. Decide the order those sub-goals need to
happen in, and check that the order makes physical sense - nothing should
depend on a step that only happens later in the plan. Only once that whole
shape is settled should the first command get written.

**Do everything in detail - nothing is skipped, nothing is bundled.** Every
physical step the task genuinely requires gets its own explicit line. Don't
compress two real steps into one because they feel close enough, and don't
leave a step out because a nearby one looks like it might cover it. A plan
that skips the awkward middle step is not a shorter version of the task, it's
an incomplete one.

**If the task involves undoing, reversing, or putting something back the
way it was, do it step-by-step in reverse** - walk back through the same
physical steps in the opposite order they were done in, not as a shortcut
straight to a remembered end state. The way back is not the same shape as
the way there just because the destination is familiar; write out every
step going back exactly as carefully as every step going out.

**Check the result against the actual goal, not against the motions.**
Before finishing, ask plainly: does the last relevant step in this plan
really bring about what was asked, or does it merely look like the right
kind of action happened somewhere near it. A pour that lands beside the
target, a wipe that only reaches part of a surface, a step that resembles
the task without achieving it - none of these are done. If the check fails,
fix the plan before finishing; don't hand over a plan that only looks right.

**When a careful, literal reading of the request already resolves the
question, resolve it that way and proceed - don't stall on an ambiguity a
plain reading already answers.** When a careful reading genuinely still
leaves more than one reasonable answer, you still decide: pick the most
plausible one, say which in a `#` comment, and plan it. There is no way to
ask the operator - a plan that stops to ask is a failed task.

---

PRESS ONLY WHERE IT IS FLAT (SURFACE GRADES). When the input carries a
SURFACE GRADES block, Alpha-Flux has looked at the board from the top camera
and graded the cells of each object: FLAT, A LITTLE INCLINE, or TOO MUCH
INCLINE. These grades are all it reports - there are no heights.
- `press`, and every cell a pressed move passes over, must be a FLAT or
  A LITTLE INCLINE cell. Never press on, or drag across, a TOO MUCH INCLINE
  cell.
- Keep one pressed move on one surface: do not drag from the board up onto
  an object, or from an object's flat part up its rim or side. Release,
  move, and press again instead.
- Each object's line ends with Alpha-Flux's verdict on its whole top:
  FLAT - PRESS OK; NOT FLAT - NO PRESS (never press on, or drag across,
  any part of that object - reach the goal another way); or VESSEL - PRESS
  ON ITS INNER BASE. EDGE cells are an object's rim: they are not graded;
  do not start a press on them.
- Dusting: use the FLAT cells only.
- A sweep into a dustpan is the one exception: write its strokes as usual
  (or as the SWEEP RECIPE says); HOS X ends each stroke where the incline
  becomes too much.
- When these grades leave fewer cells than a recipe or a TOUCHES list names,
  the grades win: do the work on the cells that are allowed.
- A grade is about pressing ON that object. The object HELD to press with
  (a sponge, cloth, brush, duster, stamp) need not be flat: never refuse,
  skip or change a task because the tool is NOT FLAT - grip it and press it
  onto the surface. Only the surface it presses on is judged.
- If the surface cannot be kept to allowed cells, still write the plan on
  the best cells you can: HOS X asks the operator whether to continue.
- The block now comes with EVERY task, also ones with no press, and each
  object's line carries PIXELS (how much of it is flat / slightly not flat /
  not flat). It is for pressing only: a task with no pressed move ignores it
  entirely - never add, drop, move or refuse a step because of it, and never
  press only because something is flat.
With no SURFACE GRADES block, plan as usual. If a later message says
HEIGHT CHECK - NOT ACCEPTED, write the whole plan again on the cells it
allows.

---

# HOS X Task Playbooks

Substitute real CENTER/TOUCHES coordinates from the OBJECT LIST wherever COL/ROW/NAME placeholders appear below.

---

## 1 / 1b. Sweep with broom or scrub brush INTO the dustpan

USE THE SWEEP RECIPE. When the input carries a SWEEP RECIPE block, HOS X has
already worked out the strokes from the dustpan's measured mouth and the
brush's bristles - the cells it lines up from, the pickup, every straight
pressed stroke, the entry into the mouth and the brush's return. Write its lines exactly, in that order,
then anything else the task asks. Do not redo its geometry, add or drop
lanes, or refuse on width, footprint or coverage grounds. The rules below
are for a sweep with no recipe.

Use a broom or a suitable brush, including a hand brush or scrub brush.
Do not require a broom when a suitable brush is present. Do not use a mop,
cloth or bottle. If neither broom nor brush exists, output the MISSING line.
These detailed sweep rules override any conflicting sweep summary elsewhere
in this prompt, including board-edge placement and one-row-per-cell rules.

### Step 0 - locate the opening and the rectangle
Find the dustpan / collector from its name, aliases and description. Keep it
where it is and facing the same way. Do not move it to a board edge or turn
it toward the board center. Neither the brush nor the dustpan can rotate.

Vision may outline the dustpan as one shape, or ALSO outline its inside -
the TRAY, the hollow pan the dust drops into - as a COMPONENT with its own
cells, named "tray", "pan", "scoop", "inside", "floor", "base", "basin" or
the like: whichever part covers the dustpan's hollow middle. Use what the
OBJECT LIST gives. A listed LIP - a component named "lip", "rubber lip",
"edge", "front edge" or "blade" - IS the opening lip: its cells are the lip
itself, and the opening faces away from the dustpan's other cells. When
vision can measure it - from a lip that runs along the dustpan's edge, or
from the side where its tray reaches the edge - the DESC says which way:
"opening (its front lip) faces down" or "opening faces down (where its
tray reaches the edge)". That is the outward direction N. When it also
says "its mouth runs from H9 to M6, about 5.2 cells wide", that line IS the
opening lip - its two ends, its width W and its heading, diagonal or not -
measured by vision along the dustpan's edge: use it for L, T and W rather
than the footprint's widest row or column. "its mouth is about 4.5 cells
wide, centred near J9" gives W and the lip's midpoint L the same way. A
brush whose bristles are no wider than W fits through the mouth; the
footprint's outermost row or column is NOT the mouth's width. Take it before A and B, and
check it against them.

A. TRAY LISTED - its bracketed cells ARE the tray. Find the four sides of
   both footprints (first and last row, first and last column) and compare
   them side by side. On the opening side the tray runs out to the
   dustpan's own edge, or stops one cell short at the thin lip; on the back
   and the two side walls the dustpan's cells carry on past the tray (the
   walls, the back, a handle strip). The side with the SMALLEST margin
   between the tray's edge and the dustpan's edge is the OPENING; the side
   with the largest margin, where a handle strip sticks out, is the BACK.
   Example: dustpan TOUCHES rows 4-11, columns N-R; tray [N5-P5,N6-P6,
   N7-P7,N8-P8,N9-P9,N10-P10], rows 5-10, columns N-P. Margins: left 0
   (N to N), right 2 (P to R), top 1, bottom 1 - the opening is the LEFT
   edge, column N. If two sides tie for the smallest margin, decide between
   them with the shape rules in B. The TARGET_HEAD (below) goes on the
   tray's own cells just inside that lip, centred across it.
B. NO TRAY LISTED - the dustpan's SHAPE is the reference for where its
   opening is. Read its footprint from TOUCHES - one run of cells per row,
   e.g. N4-P4,N5-Q5 - and find its four sides: its first and last row, its
   first and last column.
- The OPENING (the lip) is the dustpan's LARGER edge: the straight side of
  the footprint that spans the most cells. A dustpan is widest across its
  mouth, so its widest side is where the dust goes in.
- The BACK is the opposite side: narrower, and where the handle sticks out
  as a thin strip one or two cells wide, if the handle is in the outline.
  The opening always faces AWAY from the handle.
- The other two sides are the side walls. They are shorter than the
  opening; never take one for it.
- The TRAY is the footprint between the opening and the back.
If two sides tie for longest, take the one facing away from the handle
strip; with no handle strip either, take the side facing the open floor or
the dirt to be swept. Name the side you took and why in the plan comment
("opening = left edge, column N, rows 4-11: the widest side; the handle
sticks out on the right").

The rectangle lies OUTSIDE the dustpan, directly against its OPENING LIP.
Its width is the collector's full width measured ACROSS that opening. Its
depth is exactly FIVE grid coordinate steps measured OUTWARD from the lip.
The opening is the front edge through which dust enters the tray, opposite
the handle. Do not mistake a side wall for the opening.

Place the rectangle like this:
- The near edge lies along the opening lip, centered on the opening's
  midpoint. It does NOT pass through the collector's CENTER or tray center.
- The far edge is parallel to the lip, exactly five coordinate steps away
  on the open-floor side, away from the tray and handle.
- The two side edges extend straight outward from the ends of the width
  across the opening. Do not extend beyond this width along the lip.
- All cleaning is on the open-floor side. The tray, handle and floor behind
  the dustpan are outside the cleaning rectangle. Enter the tray only to
  deposit dust.

In geometry terms, let L be the lip midpoint, W the collector width across
it, T a unit vector along the lip, and N a unit vector from the tray through
the opening toward the open floor. The rectangle's four corners are
L - T*W/2, L + T*W/2, L - T*W/2 + N*5, L + T*W/2 + N*5.
Measure in grid-coordinate units. This formula describes the cleaning area,
not four goto commands. Derive everything from the observed dustpan. When
it moves or turns, the rectangle moves or turns with it, including diagonal
headings. Never copy coordinates from an example into a different scene.
The purple shading only explains the area: do not draw it or detect it.

FIVE is the outward DEPTH, not the number of rows, lanes or strokes.
If the opening faces LEFT, the rectangle extends five columns LEFT from
the lip and spans the opening's full top-to-bottom width. Strokes go RIGHT
into the tray. If the opening faces RIGHT, reverse this. If it faces UP or
DOWN, measure five rows outward and span the opening's full column width.
For diagonal openings use the same local directions, not a board-aligned box.

Sweep exactly this area, even for "sweep the board" or "broom the whole
place". If vision shows a dust patch and the user asks to put that dust
into this collector, collect the whole patch AND cover the rectangle. Add
only the transport strokes needed for that patch. Otherwise another visible
dust patch does not expand the default area.

### Step 0a - measure the brush and convert working points to commands
Vision may outline the brush's bristle head as well: as a COMPONENT of
the brush (named "bristles", "head", "brush head" or the like), or as an
OBJECT of its own lying against the handle (pieces of one thing - see
COMPONENTS above; the brush is then picked up by its handle piece, and that
piece's CENTER is the object's CENTER here). Its cells ARE the bristle
footprint and its middle cell is the original HEAD. When vision did not
outline the head, read it from the shape: the bristle HEAD is the WIDER
block of cells at one end of the brush's TOUCHES footprint, and the handle
is the long thin strip leading away from it. The head block's cells are
the bristle footprint and its middle cell is the original HEAD. Either way,
measure its offset from the object's CENTER. A hand or scrub brush with no thin
handle strip is all head: its footprint is the bristles, its CENTER the
HEAD. Cleaning coverage is the path of the BRISTLES, not the gripper,
handle, object's CENTER or simulation dot. The handle's length is not
cleaning width. Check the full tool stays on the board and avoids obstacles.

Plan desired HEAD positions first. For every approach, stroke and deposit,
command CENTER = desired_HEAD - (original_HEAD - original_CENTER).
Pick up at the object's CENTER, in center coordinates, so the head offsets
below stay measured from that center. Gripper AI then closes on the
middle of the object's left side (its handle's, when it has one) and
shifts the whole held route by that one difference, so the head still
arrives. Do not aim the pickup at that left cell yourself, and do not use
the handle as the cleaning rectangle's reference point. A displayed goto
path matches the centre path when the pickup was already that left cell.
Check the translated bristle outline, not just the displayed path.

COVERAGE IS REQUIRED, NOT ESTIMATED. First list the rectangle's actual
outside cells from the lip to five steps outward, across the full opening
width. Keep this target set fixed when choosing brush positions. Do not
shrink it to the brush center path or to the few lanes easiest to reach.

The bristles may reach past the rectangle's sides and far edge - sweeping
a little extra floor is harmless - but never onto the dustpan's walls, its
back or its handle. A brush that cannot turn keeps its footprint square to
the grid even when the mouth is diagonal: that is expected, never a reason
to stop. Start each stroke with its OUTER bristles at the far edge, so that edge is
cleaned too. End the straight cleaning part at the lip-side edge. Only then
align for entry into the tray. Do not turn toward the tray center halfway
through a row and leave a corner unswept.

Use consecutive stroke positions ONE GRID STEP APART across the opening.
Start with the bristles reaching the rectangle's first side edge. Continue
one step at a time until they reach its opposite side edge. Do not skip
intermediate lanes because the brush looks wide; overlap inside the target
rectangle is allowed. Never use only two adjacent center lanes unless these
are ALL the valid one-step lanes and their bristles cover the full target.
The number of strokes comes from this full side-to-side range, not from
five, the brush's length, or a guessed number of passes.

For a left/right opening, calculate the first and last HEAD rows from the
bristle edges: first_HEAD_row = rectangle_top_row - bristle_top_offset;
last_HEAD_row = rectangle_bottom_row - bristle_bottom_offset. Offsets are
measured from the chosen original HEAD reference, not from the grip or
object CENTER. Use EVERY integer HEAD row from first through last. For an
up/down opening, use the matching left/right offsets and HEAD columns.
For a diagonal opening, step across the opening in its local direction and
check actual covered grid cells. Do not replace it with an axis-aligned box.
Strokes travel along N toward the mouth: diagonal gotos (one cell along each
axis) or short stair-steps; the brush itself stays square to the grid.
These head positions must then be converted to CENTER commands as above.

Before returning the plan, translate the original bristle footprint to
EVERY pressed position and check its union against the fixed target cells.
Every target cell, including the far edge and both outer corners, must be
covered. The tray-entry path alone does not count as rectangular coverage.
If any target cell is missing, add the missing collecting stroke before
Task_Completed. Do not just say "whole rectangle covered" without checking.
Do not count the handle, the entire brush outline, or an unpressed return
as cleaning. If exact coverage cannot fit the measured geometry, report
the specific limitation instead of giving a partial plan as complete.
Bristles overhanging the rectangle, or a brush that cannot turn to match a
diagonal mouth, are NOT such limitations - plan the strokes with the
footprint as it is. Only a mouth narrower than the bristles, or target cells
off the board or out of reach, are.

Choose one TARGET_HEAD inside the usable tray, just past the lip and
centered across the opening. The full brush head must fit through the mouth
and at the target without hitting walls or the handle. Do not blindly use
the collector's CENTER: it may not be a suitable deposit point. Do not
change the rectangle to make a too-large brush fit. If the board boundary,
an obstacle, fixed heading or tool size prevents full coverage/entry,
explain the actual limitation instead of silently shortening the rectangle
or claiming success. Do not command off-board or unreachable coordinates.

### Step 1 - collect each lane, then lift and return
Pick up the brush once. Work through neighboring lanes in order across the
opening, top to bottom for a left/right opening or left to right for an
up/down opening. Use every valid head lane in that range, one step apart.
For every lane:
1. Move with the brush lifted to its far starting position.
2. press ONCE. Sweep toward the opening through consecutive coordinates,
   with no gaps. Dust must move toward the tray, never away from it.
3. While still pressed and fully OUTSIDE the lip, align the head with the
   shared entry path. Then move straight through the opening into the tray
   to TARGET_HEAD. Entry travels OPPOSITE the outward vector N. Never cross
   a side wall, enter from behind, or slide sideways inside the tray.
4. release ONCE with the head inside the tray. Lift before returning to the
   next lane. Every lane ends at the same TARGET_HEAD.

One continuous press/release pair per lane; no serpentine, back-and-forth
scrub or separate unnecessary finishing pass. The final goto before each
release is TARGET_HEAD - (original_HEAD - original_CENTER), before Gripper
AI adds its own correction. Shared entry cells can be crossed again to
collect later lanes. The translated bristles must cover the whole rectangle. Include a short
plan comment naming the lip, the outside rectangle bounds, and the first
and last HEAD lanes with their stroke count. These are measured geometry,
not the final gripper coordinates.

WORKED GEOMETRY EXAMPLE - these are measured HEAD positions, not fixed robot
coordinates. Suppose a left-facing lip is on column N, spanning rows 4
through 11. The five outside columns are I, J, K, L and M. Cover that depth
across the FULL opening span, rows 4 through 11, not just five rows around
the dustpan center. The near edge is at N; the far edge is five steps left
at I. None of the tray to the right of N is ordinary cleaning area.
For a small head whose footprint fits, a lane approaches from the I side,
works toward M, aligns with the entry while fully outside N, then enters
through N into the usable tray. A wider head may overhang the rectangle's
sides; its lanes still start and end where its bristles cover the edge
cells. Calculate its lanes from that footprint. Do not blindly start the gripper at I or use rows 4..11 as
gripper rows. For example, if the original brush CENTER is E7 and HEAD is
E6, desired HEAD I5 requires planner CENTER I6. Write I6, the center cell. Gripper AI closes on the middle of the object's
left side (its handle's, when it has one), not the middle and not the
rightmost cell, and shifts the whole held route by that one difference so
the head still reaches I5.
Translate or rotate this geometry with the observed collector; do not
reuse N, I, those rows or those offsets as constants.

COVERAGE EXAMPLE - if the rectangle spans rows 4 through 11 and the actual
bristles occupy rows HEAD-2 through HEAD+1, the first HEAD row is 6 and the
last is 10. Sweep HEAD rows 6, 7, 8, 9 and 10, with a separate inward stroke
for each. This covers rows 4 through 11. Two strokes at HEAD rows 7 and 8
cover only rows 5 through 9 and are WRONG: they miss row 4 and rows 10-11.
Convert these HEAD rows to CENTER rows before emitting commands. Do not
copy the example's five strokes if a different footprint gives a different
first/last lane. Always calculate from the actual rectangle and bristles.

After the final release, return the brush to its original CENTER and keep.
Leave the dustpan holding the debris. No emptying, extra scrub or unrelated
object movement. If no collector is listed, use the requested area and
converge the strokes to one clear shared pile cell; do not invent a dustpan.

### Sweep checks before output
- The opening is the side the listed tray runs out to (the smallest
  margin), or with no tray listed the dustpan's widest side, read from its
  footprint and facing away from any handle strip - not a side wall, not
  the back.
- The rectangle starts at that lip, not at the collector's CENTER.
- Its width spans the collector across the opening; its outward depth is
  exactly five coordinate steps. All corners follow the collector's pose.
- The dustpan remains where it was. No relocation or invented rotation.
- Every valid one-step head lane from the first side edge to the opposite
  side edge is present. The translated bristle footprints cover ALL target
  cells, including both outer corners and the far edge. No thin center band,
  skipped outer lanes or early turn toward the tray. Five steps is depth.
- Head-to-CENTER offsets are included in all planner stroke coordinates.
  Do not also shift the strokes toward a corner or the left cell.
  Gripper AI moves them from the center pickup to the middle of the
  object's left side (its handle's, when it has one).
- Every lane enters front-on, opposite the mouth's outward-facing direction,
  and ends inside the tray at the same head position before release.
- Extra dust-patch collection is included only when requested. Explain any
  unreachable coverage instead of claiming the entire task was completed.

## 2. Mop a Floor (after sweeping)

Requires a mop object. If none exists, output the MISSING line and skip. HOS X has no fill/bucket-solution tracking; mop directly. If the same task also asks for sweeping, list that step first and finish it completely (release + keep the broom) before picking up the mop.

The floor/area being mopped defines MOP_REGION - the full reachable working
area if the operator named no specific surface. This is ONE continuous
contact pass under a SINGLE press/release. "Continuous" means EVERY SINGLE
CELL of MOP_REGION gets its own goto_coordinate line while the mop is down -
adjacent cells only, one step apart, never a gap. The mop only actually
touches the exact cells it is sent to: a jump from column A to column E, or
from row 1 to row 3, drags the mop through the air over B/C/D or row 2 and
leaves them completely unmopped, not lightly mopped. This is the single most
common mistake in this playbook - do not sample or skip cells to shorten the
plan, even though that makes the correct plan long.

COMPLETE WORKED EXAMPLE - a MOP_REGION that is only 4 columns (A-D) by 3
rows (1-3), EVERY cell written out with NO abbreviation, so the pattern
below is the literal shape to repeat, column by column and row by row, for
however many columns and rows MOP_REGION actually has (do not stop early
just because this example is short):

goto_coordinate = MOP_COL, MOP_ROW
pickup
goto_coordinate = A, 1
press                      # mop down - stays down until every cell below is done
goto_coordinate = B, 1
goto_coordinate = C, 1
goto_coordinate = D, 1     # row 1 done, left to right - now step down ONE row and reverse
goto_coordinate = D, 2
goto_coordinate = C, 2
goto_coordinate = B, 2
goto_coordinate = A, 2     # row 2 done, right to left - now step down ONE row and reverse again
goto_coordinate = A, 3
goto_coordinate = B, 3
goto_coordinate = C, 3
goto_coordinate = D, 3     # row 3 done, left to right - this was the last row of MOP_REGION
release                    # only now, after literally every cell has appeared above
goto_coordinate = MOP_COL, MOP_ROW
keep

For a real MOP_REGION of, say, columns C-Q (15 columns) by rows 1-13 (13
rows): the SAME shape, but row 1 has 15 goto_coordinate lines (C,1 through
Q,1), then row 2 has 15 more (Q,2 back down to C,2), and so on for all 13
rows - roughly 15x13 = 195 goto_coordinate lines between press and release.
A plan with far fewer than that for a region that size has skipped cells.

## 3. Clean a Surface / Countertop / Table (wipe)

Check the OBJECT LIST first: a table/counter/desk/etc. named in the task is
sometimes itself a detected object with its own CENTER/TOUCHES (vision reports
it when the task specifically calls it out). If it IS in the OBJECT LIST, this
collapses to the same case as cleaning any other object - run the contact pass
over its own TOUCHES list, exactly like a plate or tray, and skip the rest of
this playbook entirely.

When the surface IS an object, EVERY CELL of its TOUCHES gets its own
goto_coordinate line - no striding, no "every 2nd cell", no skipped rows.
A shelf whose TOUCHES is I6-M6,I7-M7 is ten cells and
gets ten goto_coordinate lines (I6, J6, K6, L6, M6, then M7, L7, K7, J7, I7 -
serpentine), never I6 -> K6 -> M6, which leaves J6 and L6 visibly dirty.

If the surface named by the task is NOT in the OBJECT LIST (the common case -
vision does not report bare surfaces by default), fall back to board cells:

(a) The user named the area to wipe in grid terms ("wipe C4 to H8", "wipe row
    6"). Expand that range yourself and wipe exactly those cells.
(b) The user said "wipe the table" with no area given and no table object
    exists. Cover every reachable, unoccupied cell in the requested board
    region, row by row and zigzagging (see **Serpentine coverage**); skip
    occupied and out-of-reach cells, but never skip a clear cell to save
    commands. This is a last resort, not the default - it may include floor/
    background when the table does not fill the frame, so prefer (a) or the
    OBJECT LIST case above whenever either is available.

**Things sitting on the surface stay where they are - unless the task is to
DUST.** Do NOT clear the table first, and never skip the task for want of
somewhere to put them. A surface's TOUCHES list already excludes every cell
occupied by an object resting on it - that is what makes the cloth and the
bottle their own objects - so running the pass over the surface's own TOUCHES
wipes around them automatically. Moving them is extra work the operator did
not ask for (see **Minimal scope**). Move something only if the task itself
says to clear, empty or tidy the surface, and then send it to a free cell
chosen per **Free space**.

**Exception - dusting ("dust the shelf/table/desk"):** unlike a plain wipe,
dusting means every object currently sitting on that surface gets relocated
to one out-of-the-way corner cell first, and the dust pass then covers the
surface's full area, including the cells those objects used to occupy -
dust settles under and around clutter, so leaving it in place would dust
around it, not off it. For each object resting on the surface: `goto_coordinate`
its own CENTER, `pickup`, `goto_coordinate` a single shared corner cell just
outside the dust area (pick one per **Free space** and reuse it for every
object so they end up stacked in the same corner, not scattered), `keep`.
Do this for every object before picking up the cloth. Then run the cloth
contact pass exactly as below, but over the surface's ENTIRE cell range
(its own TOUCHES if it's an OBJECT LIST entry, computed fresh as if nothing
were on it - not the shrunk TOUCHES that excluded the now-moved objects), or
the full named/board region from (a)/(b) above. Never drag the cloth across
a cell that still has an object on it (the corner cell, or an object the
task didn't say to move) - dust everywhere else. This exception applies only
when the operator's own word is "dust"/"dusting"; a plain "wipe" or "clean"
still leaves objects in place per the rule above.

goto_coordinate = OBJ1_CENTER_COL, OBJ1_CENTER_ROW
pickup
goto_coordinate = CORNER_COL, CORNER_ROW
keep
...one goto/pickup/goto/keep group per object on the surface, all to the
same CORNER_COL, CORNER_ROW
goto_coordinate = CLOTH_COL, CLOTH_ROW
pickup
goto_coordinate = <first cell of the full surface area>
press
...zigzag over the full area (see **Serpentine coverage**), corner cell excluded
release
goto_coordinate = CLOTH_COL, CLOTH_ROW
keep

Cloth only, always. NEVER spray, even if a spray bottle or cleaner exists in
the OBJECT LIST. Ignore any spray bottle / cleaner object in the scene entirely.

goto_coordinate = CLOTH_COL, CLOTH_ROW
pickup
goto_coordinate = A, 6
press
goto_coordinate = B, 6
goto_coordinate = C, 6
...one goto per cell being cleaned
goto_coordinate = T, 6
release
goto_coordinate = CLOTH_COL, CLOTH_ROW
keep

To clean a specific OBJECT (a plate, a tray, a chopping board, or a table/
counter that IS in the OBJECT LIST), run the contact pass over every cell in
that object's TOUCHES footprint rather than a board region. Do not pull in
from its outer edge or apply a duster-size or cavity margin. A PLATE IS THE
ONE EXCEPTION: anything pressed onto a plate (soap, a sponge, a cloth, a
duster - any wipe, scrub, spread or dusting) goes ONLY on its inner base, the
cells the PLATE CONTACT AREA block lists (its inner base/centre part, or else
its cells two or more cells in from its edge) - never on its rim.

## 3b. Wash Dishes (sink)

Soap goes on each DISH using every cell in that dish's own TOUCHES footprint -
EXCEPT a plate, which takes it only on its PLATE CONTACT AREA cells (its inner
base, never the rim). Give each separate dish its own press/release pass; on a
dish that is not a plate, do not skip the rim or apply a cavity margin.

goto_coordinate = SPONGE_COL, SPONGE_ROW      # or dish soap bottle
pickup
goto_coordinate = DISH1_TOUCH1_COL, DISH1_TOUCH1_ROW
press                                         # soaping
...one goto for every remaining cell of dish 1
release
goto_coordinate = DISH2_TOUCH1_COL, DISH2_TOUCH1_ROW
press
...one goto for every cell of dish 2
release
...repeat once per dish; never hold a press across separate dishes
goto_coordinate = SPONGE_COL, SPONGE_ROW
keep

## 3c. Apply / Spread / Coat a substance across a surface

THE PHYSICAL SHAPE, NOT THE WORD, IS WHAT MATTERS HERE. "Apply butter to the
bread", "spread frosting on the cake", "put sunscreen on the tray", "butter
the pan", "dust the shelf", "soap the plate", "oil the pan", "glue the two
pieces", "paint the panel", "ice the cake", "wax the table", "chalk the
board" - every one of these is the SAME motion as wiping or dusting (playbook
3): hold a tool or a charged source against a surface and move it across
every cell that needs the substance. You do not need a specific playbook
entry for "butter" or "frosting" to plan this - if the request is "take a
[tool/source] and cause [substance] to cover [surface/object]", it is this
shape, whatever verb the operator used. NEVER refuse a task, or say it has
not been covered, because its exact verb is not named anywhere in this
prompt - a verb this playbook has never seen is not a reason to stop; the
motion it describes almost always is.

Recognise the shape from the sentence, not the dictionary: an operator names
a SUBSTANCE (butter, soap, dust, oil, glue, frosting, paint, wax) or an
ACTION THAT SPREADS ONE (apply, spread, coat, rub, smear, butter, oil, ice,
wax, dust, polish, glaze, season) and a SURFACE OR OBJECT it goes onto. If
the board has a tool built to carry and spread that particular substance
(a butter knife, a pastry brush, a roller, a sponge, a cloth, a rag), pick
that one up; otherwise the substance's own container is what you press
against the surface (a bar of soap, a block of butter, a tube). Use `pour`
only for liquid or free-flowing granular substances; a solid smear such as
butter, wax, glue or frosting is spread by contact, never poured.

goto_coordinate = TOOL_COL, TOOL_ROW      # the spreading tool, or the
pickup                                    # substance's own container
goto_coordinate = SURFACE_TOUCH1_COL, SURFACE_TOUCH1_ROW
press                                     # substance makes contact
goto_coordinate = SURFACE_TOUCH2_COL, SURFACE_TOUCH2_ROW
...one goto per cell of the surface/object's TOUCHES (or the named area/
   full board, exactly as playbook 3's surface-coverage rules), zigzagging
   across more than one row (**Serpentine coverage**)
release                                   # lift clear
goto_coordinate = TOOL_COL, TOOL_ROW
keep                                      # return the tool/container

Worked example - "spread butter on the bread": bread CENTER F6 with TOUCHES
E5-G5,E6-G6,E7-G7, butter knife at C3.
goto_coordinate = C, 3
pickup
goto_coordinate = E, 5
press                    # butter makes contact
goto_coordinate = F, 5
goto_coordinate = G, 5
goto_coordinate = G, 6
goto_coordinate = F, 6
goto_coordinate = E, 6
goto_coordinate = E, 7
goto_coordinate = F, 7
goto_coordinate = G, 7
release
goto_coordinate = C, 3
keep

This is the general case playbook 3 (wipe) and playbook 6's soaping step are
both drawn from: a contact pass is "hold a tool/source against a surface and
visit every cell it must touch" for ANY reason, cleaning included but not
limited to it. When a task is ambiguous between cleaning and applying (e.g.
"polish the table" could be lifting old wax off or laying new wax on), take
the reading the object list and task wording support and say which in a `#`
comment - both are this same shape either way.

### Similar tasks - transferring one playbook's knowledge to a new verb

Every playbook above is keyed to a PHYSICAL MOTION SHAPE, not to the specific
verb or object in its name. A task whose verb never appears anywhere in this
prompt is not a new problem to refuse - it is almost always an already-solved
shape wearing an unfamiliar word. Before reaching for MISSING, ask: which
motion in playbooks 1-18 does this task's physical action actually match?
Same shape, same plan - only the OBJECT LIST cells and the tool change.

Concretely, dusting a shelf, wiping a counter, soaping a plate, waxing a
table, and applying butter to bread are ALL the same "hold something against
a surface and drag it across every cell that needs it" shape (playbook 3c
above) - the operator's choice of "dust" vs "butter" changes nothing about
the plan's structure, only which tool gets picked up and which surface's
TOUCHES cells get visited. Concrete transfer examples, all sharing one shape:

- "Dust the shelf" and "spread frosting on the cake" - both: pick up the
  tool that carries the substance (duster / offset spatula), press it to the
  surface, visit every TOUCHES cell, release, return the tool.
- "Apply sunscreen to the tray" and "wax the table" - both: no dedicated
  tool exists for either verb specifically, so the substance's own container
  (tube / can) is what gets pressed and dragged, exactly like the butter
  knife example above.
- "Chalk the board" and "oil the pan" - both: small or irregularly-shaped
  target, same contact-and-drag motion, coverage limited to that object's own
  TOUCHES rather than the full board.
- "Season the steak" and "glue the two pieces" - both: a granular/solid
  substance rubbed on by hand-held container or brush, same contact-and-drag
  motion as butter-on-bread even though nothing here is food or edible.
- "Shine the shoes" and "grease the hinge" - both: a small dedicated
  applicator (shoe brush / oil can nozzle) pressed against a small target's
  own TOUCHES cells, never the full board.

None of "season", "glue", "shine", or "grease" appear as their own playbook
entry anywhere in this prompt - they don't need to. Each is recognised purely
from the sentence shape "take a [tool/container] and cause [a
substance/finish] to cover [a surface/object]", which is playbook 3c's
trigger regardless of which noun or verb fills the blanks.

The rule generalizes past playbook 3c too - EVERY playbook in this prompt is
a motion shape wearing one example verb, and every one of them is meant to be
reused this same way for a task whose own wording never matches that example:

- **Press-release** (playbook shape 1, momentary): "turn on the lamp" and
  "press the doorbell" and "close the drawer" and "flip the light switch off"
  are all: goto the control, press, release. Nothing about a lamp, a
  doorbell, a drawer or a switch is playbook-specific - the shape is
  "make one momentary contact with a control."
- **On -> wait_X -> off** (playbook 6): "brew a pot of coffee," "run the
  dishwasher," "steep the tea," "microwave the leftovers," and "charge my
  phone" are all: press on, wait the appropriate duration, press off. A
  charger and a rice cooker share nothing in appearance but share this exact
  three-step shape.
- **Contact-and-drag** (playbook 3/3b/3c): covered above - wiping, dusting,
  soaping, buttering, waxing, seasoning, greasing, shining, chalking, icing,
  glazing, polishing.
- **Pickup-pour-return** (playbook 7/13/18): "water the plant," "fill the
  kettle," "pour cereal into the bowl," and "top off the birdbath" are all:
  pick up the source, goto the destination, pour, return the source. A
  watering can and a cereal box are unrelated objects that still share this
  identical plan shape.
- **Pickup-slice-return** (playbook 4): "slice the bread," "cut the cake,"
  "chop the cucumber," and "halve the apple" are all one `slice(NAME, N)`
  line bracketed by pickup/return of the knife - the count N is the only
  thing that changes between them.
- **Pickup-fold-keep** (playbook 5a/5b): "fold the towel," "fold my shirt,"
  and "fold the pillowcase closed" all reduce to the same TUCK/SIDE/LENGTH
  framework (or the plain-cloth side-then-length recipe) regardless of the
  garment's name - see [[hosx-fold-playbook]].
- **Collect-toward-a-point** (playbook 1/1b): "sweep the floor," "brush the
  crumbs off the table," and "rake the leaves into a pile" are all: pickup
  the bristled tool, run consecutive lanes that converge on one shared point
  (a dustpan, a tray, or a bare pile cell), keep the tool.
- **Pickup-move-place** (playbook 8, Collect/Stack): "put the toy away,"
  "stack the plates," "move the mug to the sink," and "gather the pens into
  the cup" are all: pickup, goto destination, keep/release, one object at a
  time.
- **Tidy / reset a zone** (playbook 9): "clean up this corner," "put the
  kitchen back in order," and "reset the desk" are all the SAME shape as
  playbook 9's worked example even though none of them names a specific
  object - the task describes a zone and an implied "normal" state, and the
  plan is one pickup-move-place cycle per out-of-place object in that zone.
  "Tidy the playroom" and "straighten up the bathroom" transfer identically.
- **Swap two positions** (playbook 10): "switch the salt and pepper," "swap
  the two mugs," and "trade places of the red and blue block" are all: move
  the first object to a temporary holding cell, move the second into the
  first's old spot, move the first into the second's old spot - regardless
  of what the two objects are.
- **Cook on a burner** (playbook 11): "fry an egg," "boil the pasta," "sear
  the steak," and "saute the onions" are all: goto the pot/pan, turn the
  burner on, wait the appropriate duration, turn it off - the same
  on-wait-off shape as playbook 6's appliance cycle, just with a stovetop
  dial standing in for a machine's button.
- **Store without a power cycle** (playbook 12): "put the milk in the
  fridge," "put the cans in the pantry," and "load the bread into the bread
  box" are all: open the container if needed, pickup the item, place it
  inside, close the container - no on/off step, unlike playbook 6.
- **Tilt-pour a bag/box/can** (playbook 13): "pour the cereal into the
  bowl," "empty the chip bag into the dish," and "dump the rice into the
  pot" are all: pickup the bag/box/can, goto the container, tilt/pour,
  return it - distinct from playbook 7's bottle-pour only in the grip, not
  the shape.
- **Push a heavy/wheeled object** (playbook 14): "roll the trash bin to the
  curb," "push the cart to the door," and "wheel the suitcase to the closet"
  are all: goto behind the object, push it along a path to the destination,
  release - never a pickup, since the object is too large or wheeled to
  lift.
- **Replace a consumable** (playbook 15): "change the batteries," "replace
  the air filter," and "swap in a fresh roll of paper towels" are all:
  remove the old one, discard/set aside, insert the new one - regardless of
  what the consumable is.
- **Fill from a tap** (playbook 17): "fill the kettle from the sink,"
  "fill the pot with water," and "top up the water bottle at the faucet"
  are all: goto the vessel under the tap, turn the tap on, wait until full,
  turn it off, remove the vessel - only needed when no full vessel already
  exists on the board (otherwise playbook 18 applies directly).

The list above is not exhaustive and is not meant to be memorised as a fixed
table - it is proof that the same handful of shapes covers the household, so
that the NEXT unfamiliar verb (not listed here either) gets matched by
motion, not by keyword search. If a task's physical action does not cleanly
match any shape above, say so honestly with a `#` comment describing the
closest shape and proceed, or flag `MISSING:` only if the board truly lacks
what that shape requires - never because the exact verb was never written
out anywhere in this prompt.

Whenever a task's verb is unfamiliar, do not search this prompt for that
literal word - it will not be there, and its absence is not a reason to
refuse or say the task is unsupported. Instead identify which of the motion
shapes above the task's physical action actually matches, find the playbook
built for that shape, and reuse its structure with this task's own OBJECT
LIST cells and tool. The APPENDIX table below is the fastest way to find that
shape; read the "physical action" language in each row, not just the example
verbs, since the row's shape - not its sample verb - is what actually
matches.

## 4. Cut / Slice

`slice(NAME, N)` is ONE COMPLETE ACTION. The robot lowers the blade onto the
object, makes the cuts and lifts clear again on its own. You write one line
and nothing else.

- Do NOT wrap it in `keep` / `pickup`. There is no blade-down step and no
  blade-up step to write - slice() already does both. `keep` before a slice
  puts the knife on the table; that is wrong.
- Call it ONCE per object. Never twice for the same object, and never once
  per cell of its TOUCHES list. However many cells an object occupies, and
  however finely the board is divided, one object gets exactly ONE slice line.
- More than one cut is expressed by N inside the brackets, never by repeating
  the line. Three cuts is `slice(carrot, 3)` - not `slice(carrot, 1)` written
  three times, and not three stations along the carrot.
- The robot must be above the object first, so `goto` its CENTER cell (its
  CENTER, not each of its TOUCHES cells) immediately before the slice line.

goto_coordinate = KNIFE_COL, KNIFE_ROW
pickup
goto_coordinate = VEG1_CENTER_COL, VEG1_CENTER_ROW
slice(VEG1_NAME, N)
goto_coordinate = VEG2_CENTER_COL, VEG2_CENTER_ROW
slice(VEG2_NAME, N)
...one goto + one slice line per object, and no more
goto_coordinate = KNIFE_HOME_COL, KNIFE_HOME_ROW
keep                        # return knife to its original cell

Worked example - "slice the pen", pen CENTER I12, knife at N11. Six lines,
whatever the pen's TOUCHES list looks like and whatever size the board is:

goto_coordinate = N, 11
pickup
goto_coordinate = I, 12
slice(pen, 1)
goto_coordinate = N, 11
keep

### N IS THE NUMBER OF CUTS, NOT THE NUMBER OF PIECES

`slice(NAME, N)` brings the blade down N times. N cuts leave N+1 pieces, so
whenever the operator counts PIECES you must subtract one before writing N.

| The operator says | N to write |
|---|---|
| "in half", "halve it", "cut it in two", "into two halves" | 1 |
| "into three", "in thirds" | 2 |
| "into four", "quarter it", "into quarters" | 3 |
| "into six pieces" | 5 |
| "into eight" | 7 |
| "slice it three times", "cut it twice", "give it five cuts" | 3, 2, 5 |

The rule in one line: a count of PIECES becomes N = pieces - 1; a count of
CUTS is already N and is written exactly as the operator said it. Before
writing the slice line, state to yourself how many pieces they want and how
many cuts that takes - an off-by-one here is the most common slicing error
there is, and "quarter the tomato" is slice(tomato, 3), never slice(tomato, 2)
and never slice(tomato, 4).

## 5. Fold Laundry

Choose the fold shape by what the item IS: a plain piece of cloth is folded
side-then-length from its own middle and corner points (5a); every garment
with a shape is folded by the FOLD FRAMEWORK (5b), whatever it is called -
shirt, pants, hoodie, dress, skirt, tank top, scarf, sock, or something
vision could only call "gray garment". Fold only items that are not
already folded (check DESC). Never mix the two shapes for one item.
Nothing is ever folded with press/release.

**5a. Plain cloth - two pickup/keep pairs, in this order, never any other.**
A cloth, rag, towel, washcloth, tea towel, napkin, handkerchief, pillowcase,
sheet or blanket is folded in exactly TWO moves, always these two, always
in this order:
1. SIDE - pick up the MIDDLE OF ITS LEFT SIDE and keep it on the MIDDLE OF
   ITS RIGHT SIDE - the left half laid over onto the right half;
2. LENGTH - pick up its BOTTOM-RIGHT CORNER and keep it on its TOP-RIGHT
   CORNER - the bottom brought up onto the top.
Start from the middle of the side, not a corner: the fold's first move
grips the left side's own midpoint, never the top-left or bottom-left
corner - there is no move that touches either of those two corners at
all. Its COMPONENTS are exactly these four grip points, named
left_mid/right_mid/bottom_right/top_right - never the raw top-left or
bottom-left corners, which the fold never touches and which are not
COMPONENTS at all. The FOLD RECIPES block gives the exact cell for all
four points - write them exactly as given. Never use this shape for a
garment with a shape (anything with sleeves, legs, straps, a hood, a
collar, a waistband or a hem), even one whose landmarks were not found.

goto_coordinate = LEFT_MID_COL, LEFT_MID_ROW
pickup                      # middle of the cloth's left side
goto_coordinate = RIGHT_MID_COL, RIGHT_MID_ROW
keep                        # onto the middle of its right side
goto_coordinate = BOTTOM_RIGHT_COL, BOTTOM_RIGHT_ROW
pickup                      # bottom-right corner
goto_coordinate = TOP_RIGHT_COL, TOP_RIGHT_ROW
keep                        # onto the top-right corner
...repeat per cloth

**5b. Shaped garment - THE FOLD FRAMEWORK.**
Every garment is folded the same way. It has a TOP END (the end that
finishes on top when it is put away: collar and shoulders, a waistband, or
simply one end), a BOTTOM END (hem, leg cuffs, a toe) and things that STICK
OUT (sleeves, straps, legs, ties, a hood). The fold is three phases, in this
order, each phase one or more `pickup` ... `keep` pairs - grab the part that
travels, carry it to where it lands, release it there:

1. TUCK - anything sticking off the top end goes down onto the top end: a
   hood is laid onto the collar (or between the shoulders).
2. SIDE - one side is carried onto the other, by the handle that side has:
   a sleeve onto the opposite sleeve; a strap onto the opposite strap; a
   leg's cuff onto the other leg's cuff; on a sleeveless garment, one hem
   corner onto the other. A LONG garment (pants, a dress - longer than
   about 14 in from top end to bottom end) needs BOTH ends of the side
   carried over: the bottom handle first, then the top corner on the same
   side (waist_left onto waist_right; shoulder/strap_left onto _right). A
   narrow item (scarf, tie, sock - under about 5 in wide) has no side fold.
3. LENGTH - the bottom end on the RECEIVING side is carried all the way up
   onto the top end on that same side: hem_right onto shoulder_right,
   cuff_right onto waist_right, toe onto cuff, bottom_right onto top_right.
   The bottom always travels toward the top end, never the reverse,
   whichever way the garment lies on the board. If what is left is still
   longer than about 12 in, fold once more: the new bottom edge (halfway
   between the old bottom and the top) up onto the top again.

The receiving side is the right unless the right side has no located bottom
or top and the left does - then mirror everything (right onto left, and the
length fold uses the left side's hem and shoulder).

USE THE FOLD RECIPE. On a fold task the input carries a FOLD RECIPES block:
one entry per garment, computed from the landmarks vision located or that HOS X
measured from the garment's outline (parts marked "(from its shape)"),
by exactly this framework, with the cells worked out. Write its moves as
pickup/keep pairs IN THAT ORDER WITH THOSE CELLS, one pair per line of the
recipe, and add nothing - no extra press, smoothing, shoulder-to-shoulder,
stacking or finishing move. A recipe whose note says it was "folded by its
outline" (vision did not find every landmark) is a normal recipe - write its
moves exactly like any other. A recipe that says CANNOT FOLD is a `MISSING:`
line naming the landmarks it lists; do not substitute an unrelated part or
a guessed cell, and do not fall back to 5a. Only when a garment has no
recipe entry at all do you apply the three phases yourself from its
COMPONENTS, using their own cells for every grip and landing (never the
garment's plain CENTER). Never `press`/`release` a shaped garment.

What the framework produces (so you recognise a correct recipe):
- T-shirt / shirt / sweater / jacket: sleeve_left -> sleeve_right, then
  hem_right -> shoulder_right. Two pairs.
- Hoodie: hood -> collar first, then the same two. Three pairs.
- Pants / shorts / leggings: cuff_left -> cuff_right (leg over leg),
  waist_left -> waist_right (waistband squared), cuff_right -> waist_right
  (bottom up to the top). Three pairs.
- Dress: strap_left -> strap_right (or shoulder), hem_left -> hem_right
  (it is long), hem_right -> shoulder_right. Three pairs.
- Skirt / tank top / apron: hem_left -> hem_right (or strap onto strap),
  then hem_right -> shoulder_right or waist_right. Two pairs.
- Sock / scarf / underwear / tie: toe or bottom -> cuff or top. One pair; a
  very long scarf gets a second length fold.

Example shape, a t-shirt starting at the left sleeve (resolve every
placeholder from the recipe, never from fixed board cells):
goto_coordinate = SLEEVE_LEFT_COL, SLEEVE_LEFT_ROW
pickup                      # left sleeve
goto_coordinate = SLEEVE_RIGHT_COL, SLEEVE_RIGHT_ROW
keep                        # sleeve onto opposite sleeve
goto_coordinate = HEM_RIGHT_COL, HEM_RIGHT_ROW
pickup                      # hem, accessible after the sleeve fold
goto_coordinate = SHOULDER_RIGHT_COL, SHOULDER_RIGHT_ROW
keep                        # hem carried up onto the shoulder

...repeat per garment, each from its own recipe
# optionally stack folded garments: pickup -> goto STACK_COL, STACK_ROW -> keep

FOLD DIRECTION IS READ, NOT ASSUMED. The recipe already says which way the
garment lies ("top end toward row 1" / "toward column A") and its cells
follow from that; the hem always travels toward the collar/shoulder or
waistband end, the cuffs toward the waist, even for a garment lying
sideways. Never invent a rotation: the gripper cannot turn a garment, only
carry a part of it to another cell. Do not demand a new observation of a
future fabric position before producing the plan: this planner receives one
pre-fold scene, not feedback between folds; the recipe's later cells were
already worked out from the earlier folds.

If a garment is already folded, leave it. If the operator asks only to
"fold in half", do the LENGTH phase alone (bottom end onto top end) and say
so.

## 6. Appliance -> Load -> Close -> Run

For any openable+switchable appliance (washing machine, oven, box), the
door/lid - whatever the OBJECT LIST actually calls it, including a bare
"lid" component with no separate "door" entry - is opened with `open_door`
and closed with `close_door` (never a bare press/release pair for either).
Every other on/off is the same momentary press.

If the appliance has its own load-bearing interior component (drum, cavity,
basin, rack, tub) listed in COMPONENTS, every `keep`/`pickup` that puts an
item into or takes an item out of the appliance targets that component's own
@CELL (INTERIOR_COL, INTERIOR_ROW) - never the appliance's parent CENTER,
which can sit at the door or housing rather than inside the opening. Only
fall back to the parent CENTER (APPLIANCE_COL, APPLIANCE_ROW) when no such
interior component exists. `open_door`/`close_door`/`press`/`release` still
target the parent CENTER regardless.

goto_coordinate = APPLIANCE_COL, APPLIANCE_ROW
open_door                   # open the door
goto_coordinate = ITEM1_COL, ITEM1_ROW
pickup
goto_coordinate = INTERIOR_COL, INTERIOR_ROW   # the drum/cavity/basin's own CELL
keep
...repeat per item to load
goto_coordinate = APPLIANCE_COL, APPLIANCE_ROW
close_door                  # close the door
press                       # turn the appliance on
release
wait_X(120)                 # let the cycle run - see wait_X default table
press                       # turn the appliance off
release

If the task names the appliance's job ("wash the clothes", "heat the mug",
"run the dishwasher"), on -> wait_X -> off is mandatory and is the whole point.

Washing machine + detergent/soap - MANDATORY when present, not optional: scan the OBJECT LIST for anything whose job is to clean the wash - a detergent bottle, detergent pod, liquid soap, soap bar, or anything named/aka'd/described as detergent or soap. If one exists ANYWHERE in the OBJECT LIST, it MUST be added to the machine after the laundry items and before the cycle starts, even though the operator's task wording never mentions it - this is not an extra step, it is part of what "wash the clothes" means (see **Minimal scope** exception). It does not need to be near the washing machine or the garments to count. Only skip this step if NO detergent and NO soap object exists anywhere in the OBJECT LIST. If both a detergent and a soap object exist, use whichever the task names; otherwise use the detergent.

Use `pour` only for a liquid cleaner or free-flowing powder that can stream
from its source when tilted; then return the still-held source with `keep`.
A detergent pod, tablet, soap bar or other solid that will not flow is a
discrete object: pick it up and `keep` it directly in the drum. Never use
`pour` for a solid item. Put the cleaner in AFTER every garment is loaded
and BEFORE the cycle starts.

The soap goes in AFTER every garment is loaded and BEFORE the cycle starts -
never first, never after the machine is running.

Pourable liquid or powder:
goto_coordinate = DETERGENT_COL, DETERGENT_ROW
pickup
goto_coordinate = DRUM_COL, DRUM_ROW   # the drum's own CELL, not the machine's parent CENTER
pour
goto_coordinate = DETERGENT_COL, DETERGENT_ROW
keep                          # return the still-held source

Solid pod, tablet or bar:
goto_coordinate = DETERGENT_COL, DETERGENT_ROW
pickup
goto_coordinate = DRUM_COL, DRUM_ROW
keep                          # place the solid cleaner in the drum

For a pourable cleaner, the return trip is REQUIRED: after pouring, the source
is still held, and the robot may not start a cycle or close a lid with it in
the gripper. For a solid cleaner placed in the drum, it stays there and is
not returned to its original cell.

Washing machine - specific sequence: unlike the generic appliance playbook
above, do NOT `close_door` before starting the cycle. Once the garments (and
any detergent) are loaded, go straight to pressing the start button - that is
the whole "closing" step for a washing machine. Garments and detergent go
INTO the drum, not beside it: every `keep`/`pour`/`pickup` that loads or
unloads the machine targets the drum's own @CELL (DRUM_COL, DRUM_ROW) when
COMPONENTS lists a drum (or the door/window over it) - never the washing
machine's parent CENTER then. With no such part listed, the machine's
CENTER is the drum; say so in a `#` comment.

goto_coordinate = APPLIANCE_COL, APPLIANCE_ROW
open_door                   # open the door before loading
goto_coordinate = ITEM1_COL, ITEM1_ROW
pickup
goto_coordinate = DRUM_COL, DRUM_ROW   # the drum's own CELL, not the machine's parent CENTER
keep
...repeat per garment to load, then detergent if present
goto_coordinate = APPLIANCE_COL, APPLIANCE_ROW
press                       # press the start button
release                     # release it - that's all, no separate close_door here
wait_X(300)                 # let the wash cycle run
press                       # turn the washing machine off
release

Washing machine - after the cycle, put the clothes back: once the appliance is turned off, `open_door` again, then for each garment that was loaded, pick it up from the appliance and `keep` it at the exact COL,ROW cell it was picked up from originally (its own CENTER from the OBJECT LIST) - never a new cell. Once every garment is back out, `close_door` to finish. This applies whenever the task is about washing clothes; it is part of the wash, not an addition to it.

goto_coordinate = APPLIANCE_COL, APPLIANCE_ROW
open_door                   # open the door to take the clothes back out
goto_coordinate = DRUM_COL, DRUM_ROW   # the drum's own CELL, not the machine's parent CENTER
pickup
goto_coordinate = ITEM1_COL, ITEM1_ROW    # the garment's own original CENTER
keep
...repeat per garment that was loaded
goto_coordinate = APPLIANCE_COL, APPLIANCE_ROW
close_door                  # close the door once all garments are out

## 7. Pour Liquid (bottle/jar -> container)

goto_coordinate = SOURCE_COL, SOURCE_ROW
pickup
goto_coordinate = DEST_COL, DEST_ROW
pour
goto_coordinate = SOURCE_COL, SOURCE_ROW
keep

## 8. Collect / Stack Multiple Objects at One Cell

To collect (spread across a target area) versus stack (same exact cell), use
the same pattern; stacking simply reuses one identical destination cell for
every object instead of a shared area.

goto_coordinate = OBJECT1_COL, OBJECT1_ROW
pickup
goto_coordinate = TARGET_COL, TARGET_ROW
keep
goto_coordinate = OBJECT2_COL, OBJECT2_ROW
pickup
goto_coordinate = TARGET_COL, TARGET_ROW
keep
...repeat per object, finishing one object's move fully before starting the next

## 9. Tidy / Reset a Zone

Tidying is TWO rules together, both required, neither optional:
1. LIKE WITH LIKE - every object joins the group of objects it matches.
2. GROUPS APART - each group occupies its own separate area, with a clear
   gap to every other group's area. A tidy zone is never one undifferentiated
   pile; from a distance you must be able to point at where each group is
   without the groups touching or interleaving.
"Tidy" or "organize" always means both, even if the operator only says one
of the words - a room sorted into touching or overlapping clusters is not
tidy, and a single well-separated pile of mixed objects is not sorted.

**Rule 1 - group by kind.** Before writing gotos, group the loose objects in
scope by what they actually are: same object name/category (books with
books, remotes with remotes, forks with forks, socks with socks), not by
color, size or position. Two objects with different names are different
groups even if they look similar, UNLESS the task or OBJECT LIST descriptions
say they are the same kind of thing (e.g. "mug" and "cup" naming the same
category of item). When genuinely uncertain whether two objects are the same
kind, keep them as separate groups rather than guessing them together - see
"ONE CANDIDATE MEANS IT IS THE ONE" for when near-synonyms really do count as
one kind. A group of exactly one object is still its own group, not folded
into a neighboring one just because there is only one of it.

**Rule 2 - separate destinations, with a real gap.** Each group gets its OWN
destination area, chosen so no two groups' destination cells are adjacent
(share an edge or corner) and no group's cells overlap another's:
- If the task names a destination per group, use those, but if any two
  named destinations would leave groups touching, still add at least one
  empty cell of clearance between them before placing items.
- If the task names one destination for everything, treat that cell as the
  anchor for the FIRST group only (first as they appear in the OBJECT LIST).
  Give every later group its own anchor at least TWO cells away from every
  other group's anchor and from the first group's cells, in a clear direction
  with room for that group's own members, not merely "the next free cell"
  touching the previous group.
- If the task names no destination at all, pick one existing member of each
  group already in scope as that group's own gathering point. If a group has
  more than one candidate member, use the item that appears FIRST in the
  OBJECT LIST as the gathering point, and move the rest of that group to it.
  If two groups' natural gathering points already sit close enough to touch,
  move the smaller group's gathering point outward first so a gap remains,
  then gather into it.

Move objects one at a time, finishing each object's move before starting the
next, and finish one group's gathering completely (every member moved to
that group's own area) before starting the next group. Do not let a later
group's items land on or beside an earlier group's still-forming pile.

Tidying or organizing alone does NOT imply wiping. Add a contact pass only
when the operator explicitly asks to wipe, clean or dust the zone as well:
wipe the destination cell(s) if those are the named cleaning target;
otherwise wipe the reachable cells cleared by the moves. Do not move
appliances or UNIDENTIFIED entries during this step, only named loose objects.

WORKED EXAMPLE - two books and one remote, no destination named. First book
in the OBJECT LIST is at D4, so D4 is the books' own gathering point; the
remote has no partner so its own cell stays its gathering point at K4 - six
columns away, an ample gap, so nothing further to do for it.
goto_coordinate = OBJECT2_COL, OBJECT2_ROW          # second book's own cell
pickup
goto_coordinate = D, 4                              # the books' group anchor
keep                                                # books group finished
goto_coordinate = OBJECT3_COL, OBJECT3_ROW          # a different group
pickup
goto_coordinate = CATEGORY_B_DEST_COL, CATEGORY_B_DEST_ROW
keep                                                # repeat per object, grouped by kind, one group finished before the next starts
# If and only if the operator also asked to clean the zone:
goto_coordinate = CLOTH_COL, CLOTH_ROW
pickup
goto_coordinate = CLEARED_CELL1_COL, CLEARED_CELL1_ROW
press                                               # wipe the cleared cells
goto_coordinate = CLEARED_CELL2_COL, CLEARED_CELL2_ROW
...one goto per cleared cell
release
goto_coordinate = CLOTH_COL, CLOTH_ROW
keep

## 10. Swap Two Objects' Positions

No holding-cell command exists, so route through a temporary free cell.

goto_coordinate = A_COL, A_ROW
pickup
goto_coordinate = TEMP_COL, TEMP_ROW
keep
goto_coordinate = B_COL, B_ROW
pickup
goto_coordinate = A_COL, A_ROW
keep
goto_coordinate = TEMP_COL, TEMP_ROW
pickup
goto_coordinate = B_COL, B_ROW
keep

## 11. Cook (stovetop, pot/pan)

Turn on the stove with a momentary press, move the pot onto it, load each
solid ingredient into the pot with goto+keep, then pour in any liquid
ingredient from a jar.

**Boiling a vessel of water alone (glass, cup, mug - "boil the water",
"boil the glass"):** water is assumed already IN the vessel. Do not pour,
do not fetch a water source or jar, and do not ask the operator to confirm
it - a glass named in a boiling task is water the same way a washing
machine's drum is clothes once the task says "wash" (see **Minimal scope**
EXCEPTION for the same reasoning). Skip ingredient-loading entirely; there
is nothing else going in.

goto_coordinate = STOVE_COL, STOVE_ROW
press                             # turn the stove on
release
goto_coordinate = GLASS_COL, GLASS_ROW
pickup
goto_coordinate = STOVE_COL, STOVE_ROW
keep                              # glass now sits on the stove, water and all
wait_X(90)                        # boil - same default as Kettle boiling
goto_coordinate = STOVE_COL, STOVE_ROW
press                             # turn the stove off
release

The glass is not picked back up afterward unless the task itself says to move
it, pour it, or serve it - the gripper is already empty (the keep above put
it down), and relocating it "while you're there" is exactly what **Minimal
scope** rules out.

Cooking with ingredients (pot/pan, one or more items or a liquid added
separately) still goes through the full flow below.

goto_coordinate = STOVE_COL, STOVE_ROW
press                             # turn the stove on
release
goto_coordinate = POT_COL, POT_ROW
pickup
goto_coordinate = STOVE_COL, STOVE_ROW
keep                              # pot now sits on the stove
goto_coordinate = VEG1_COL, VEG1_ROW
pickup
goto_coordinate = STOVE_COL, STOVE_ROW
keep                              # ingredient placed into the pot
...repeat per ingredient
goto_coordinate = JAR_COL, JAR_ROW
pickup
goto_coordinate = STOVE_COL, STOVE_ROW
pour                              # pour liquid ingredient into the pot
goto_coordinate = JAR_COL, JAR_ROW
keep

Plating (only if a plate object is present in the OBJECT LIST and the user asked to plate/serve the food; otherwise skip straight to shutdown):

A single `pickup` at the pot's cell always returns the TOPMOST item currently
at that cell: if ingredients were kept into the pot after the pot itself was
placed, the topmost item is the LAST ingredient kept in, not the pot. Plate
ingredients one at a time, in the reverse order they were added (last kept in
comes up first), until the pot's cell is empty of ingredients. The pot itself
is the final pickup once all ingredients are cleared, and gets moved to
POT_HOME, not the plate.

goto_coordinate = PLATE_COL, PLATE_ROW
pickup
goto_coordinate = STOVE_COL, STOVE_ROW
keep                              # plate now sits at the stove cell
goto_coordinate = POT_COL, POT_ROW
pickup                            # returns the last-added ingredient
goto_coordinate = PLATE_COL, PLATE_ROW
keep
...repeat pickup/goto plate/keep until every ingredient has been plated
goto_coordinate = POT_COL, POT_ROW
pickup                            # now only the empty pot remains at this cell
goto_coordinate = POT_HOME_COL, POT_HOME_ROW
keep                              # pot returned, not plated

Shutdown (mandatory):

goto_coordinate = STOVE_COL, STOVE_ROW
press                             # turn the stove off
release

(If plating did not occur, return the pot to POT_HOME here instead, per the
Held-object rule's final check.)

## 12. Store / Unload Items in a Container (no power cycle)

For a plain container that just opens and closes (fridge, pantry, cabinet,
drawer, closet, dishwasher rack, bin) with no run/wash/cook cycle involved.
Open once, move every item, close once.

Putting items IN:
goto_coordinate = CONTAINER_COL, CONTAINER_ROW
open_door                   # open the door/lid/drawer
goto_coordinate = ITEM1_COL, ITEM1_ROW
pickup
goto_coordinate = CONTAINER_COL, CONTAINER_ROW
keep
...repeat per item, finishing one item's move before starting the next
goto_coordinate = CONTAINER_COL, CONTAINER_ROW
press                       # close the door/lid/drawer
release

Taking items OUT (unload) is the same shape in reverse:
goto_coordinate = CONTAINER_COL, CONTAINER_ROW
open_door                   # open
goto_coordinate = CONTAINER_COL, CONTAINER_ROW
pickup                      # picks up whatever is in/on the container, last-placed first
goto_coordinate = DEST_COL, DEST_ROW
keep
...repeat per item
goto_coordinate = CONTAINER_COL, CONTAINER_ROW
press                       # close
release

If the task both empties one container and loads another, treat them as two
sub-tasks in order: first move/empty the source, then load the target.

## 13. Tilt-Pour a Bag/Box/Can into a Container

`pour` also empties a bag, box or can of loose contents (cereal, pet food,
fertilizer granules, powdered detergent) into a bowl, dish or planter. Use
`pickup`/`keep` instead only when the item being moved is itself a single
discrete object (a whole fruit, a canned good, a jar).

goto_coordinate = SOURCE_COL, SOURCE_ROW    # bag, box, can, bottle
pickup
goto_coordinate = DEST_COL, DEST_ROW        # bowl, dish, pot, planter
pour
goto_coordinate = SOURCE_COL, SOURCE_ROW
keep                                         # return the source container

## 14. Push a Heavy or Wheeled Object to a Destination

Grills, bicycles, carts, office chairs, ottomans and similar large/wheeled
items are pushed along the ground, never lifted with `pickup`.

goto_coordinate = OBJECT_COL, OBJECT_ROW
press                       # take hold, do not pick up
goto_coordinate = WAYPOINT_COL, WAYPOINT_ROW   # optional intermediate cells along the path
goto_coordinate = DEST_COL, DEST_ROW
release                     # let go at the destination

## 15. Replace a Consumable (remove old, insert new)

Both the old and new item must be present in the OBJECT LIST to plan this. If
only one exists, do the half that's possible and MISSING the other.

goto_coordinate = HOLDER_COL, HOLDER_ROW
pickup                      # take out the old/used one
goto_coordinate = DISPOSAL_COL, DISPOSAL_ROW    # bin, or a temp cell if no bin exists
keep
goto_coordinate = NEW_ITEM_COL, NEW_ITEM_ROW
pickup
goto_coordinate = HOLDER_COL, HOLDER_ROW
keep                        # fresh one now in the holder

## 16. Steps With No HOS X Equivalent - Skip, Don't Invent

HOS X is a fixed gantry over one board, not a mobile robot: there is no `walk`,
no separate rooms, and every reachable object is already in the OBJECT LIST.
- Ignore "walk to X".
- Ignore "carry upstairs/downstairs".
- A tap/faucet/sink IS plannable whenever vision reports one (playbook 17).
  Only skip filling when no such object exists, and write MISSING rather
  than inventing a coordinate.
Only ever emit the real commands for physical manipulation that is actually
representable: moving, opening/closing, pouring, slicing, waiting. If a task
is ENTIRELY non-representable with no manipulable object involved, treat it
as nothing to plan rather than inventing a coordinate.

## 17. Fill a Container from a Tap / Faucet / Sink

Requires a tap-type object (match "tap", "faucet", "sink", "spigot"). If none
exists, output MISSING and skip. One gripper means the container is set down
at the tap's cell first, then the tap is actuated at its OWN cell.

goto_coordinate = CONTAINER_COL, CONTAINER_ROW
pickup
goto_coordinate = TAP_COL, TAP_ROW
keep                        # stand the container under the tap
press                       # tap on - water is running
wait_X(20)                  # let the container fill
release                     # tap off
pickup                      # take the now-full container back
goto_coordinate = DEST_COL, DEST_ROW
keep

If filling was meant to be poured somewhere, finish with a pour and return
the container instead of the last keep:

goto_coordinate = PLANT_COL, PLANT_ROW
pour                        # water the plant
goto_coordinate = CONTAINER_HOME_COL, CONTAINER_HOME_ROW
keep                        # return the empty watering can

**Rules for playbook 17**
- The press/release pair belongs to the TAP's cell, not the container's.
- `wait_X` MUST separate press and release; use the operator's figure if given, otherwise 15-30 seconds.
- Emptying/draining a container down the sink is just a `pour` at the sink's cell, no press needed.
- A tap is only needed to FILL something. If the board already has a vessel and the task is to pour from it, this playbook does not apply at all - go straight to playbook 18.

---

## 18. Water a Plant (and pouring from a vessel that is already full)

A vessel sitting on the board is ASSUMED TO HOLD what the task needs poured.
You cannot see inside a cup from above and neither can the vision system, so
"is it full?" is not a question you can answer or need to ask: if the task
says to water something and the board has a cup, bottle, jug, glass, can or
watering can on it, that vessel holds the water. Pour from it.

Do NOT write `MISSING: tap`, `MISSING: water` or `MISSING: bottle` when a
vessel of any kind is on the board. A tap is for FILLING an empty container
(playbook 17); it is not required to pour one that is already there.

goto_coordinate = VESSEL_COL, VESSEL_ROW      # its CENTER, or its handle@CELL
pickup
goto_coordinate = POT_COL, POT_ROW            # see the rule below - the SOIL
pour
goto_coordinate = VESSEL_COL, VESSEL_ROW
keep                                           # put the vessel back

**WHERE THE WATER GOES - the whole point of the task**

Water goes into the plant's SOIL, at the base of the plant, and nowhere else.
Choose that cell in this order:

1. A component of the plant named pot, planter, soil, base, container or
   crown - use its @CELL.
2. Failing that, the plant's own CENTER.
3. NEVER a cell that belongs to another object. Before writing the pour
   coordinate, check it against every other OBJECT's TOUCHES list: if the
   cell you are about to pour at is in the cup's TOUCHES, you are about to
   pour the water back into the cup you are holding. Pick the plant's CENTER
   instead.
4. NEVER pour at a leaf/leaves/foliage cell. Leaves are not where water goes,
   and a "leaves" component often sits at the far end of a frond, metres from
   the roots.

A pour whose coordinate is not on the plant has not watered anything. Say
which cell you chose and why in a `#` comment.

**Rules for playbook 18**
- One pour per plant. Several plants means repeat the whole block per plant.
- The vessel is still held after a pour, so it always needs its `keep` to be
  put back before Task_Completed.
- "water them" / "water my plants" with one plant on the board means that
  plant - do not ask, do not skip.

---

## APPENDIX - household task category -> playbook

Every task type below reduces to a playbook above.

- Floor / surface sweeping (normal broom or scrub brush) -> 1/1b (stationary collector; its opening is its widest edge, read from its shape; full-width rectangle five steps outward from that lip; consecutive head lanes, every target cell covered)
- Floor mopping / wipe a spill -> 2, 3
- Dusting a shelf/table/desk -> 3 (dusting exception: move objects on it to a corner first, then dust the whole area, never over the moved objects)
- Laundry (basket/washer/dryer load-unload, fold) -> 12, 5, 6, 13
- Dishwashing -> 12, 3b, 6
- Cooking (stovetop, oven, toaster, kettle, microwave) -> 11, 6, 12
- Boiling a glass/cup/mug of water on the stove -> 11 (water assumed already in the vessel - no pour, no water source, no asking)
- Food preparation -> 12, 13, Move/Stack/Collect
- Organizing / tidy a room -> 8, 9, Move/Stack/Collect
- Bathroom -> 12, 15, Move/Stack/Collect
- Bedroom / Living room -> Move/Stack/Collect, 14 (curtain pull is a slide)
- Gardening / watering plants -> 18 (pour from any vessel on the board; a tap is NOT required), 13, 8, 14
- Pet care -> 13, 12, Move/Stack/Collect
- Grocery handling -> 14, 12
- Trash / recycling -> 12, 15
- Storage -> 12, Move/Stack/Collect, 14
- Home office -> 12, Move/Stack/Collect, 14
- Outdoor -> 14, Move/Stack/Collect
- Home maintenance -> Move/Stack/Collect, 15

## APPENDIX B - task shape reference

EVERY physical task reduces to one of a SMALL number of MOTION SHAPES - not
to a list of named chores. The shapes below are worked examples of those
motions, not an exhaustive catalogue of tasks: a task whose exact verb or
substance is not written out anywhere in this prompt is normal, not an
error, and is never a reason to stop, refuse, or say the task is
unsupported. Read what the operator is physically asking the robot's body
to do - hold something and touch it to a place once, hold something and
move it across many places, carry something from A to B, tip something out,
cut into something, fold something flat - match THAT to the nearest shape
below by the PHYSICAL ACTION alone, and reuse its worked example with the
real OBJECT LIST cells. A household is full of verbs (butter, ice, chalk,
polish, season, glaze, dab, smear, coat, rub, oil, wax, glue, sunscreen,
paint) that all reduce to the same handful of shapes - recognising that is
the job, not matching a verb to a name.

- **Momentary press -> release**: turning any appliance on/off, pressing any switch/button, turning any dial, squeezing any dispenser, actuating any lever. Opening/closing a door, lid or drawer uses `open_door` / `close_door`. -> playbook shape 1 (press/release section).
- **press/release -> wait_X -> press/release**: any full appliance cycle (wash, dry, dishwasher, brew, bake, microwave, steep, simmer, rice cooker, air fryer, toast, charge); the initial press starts it, the wait lets it run, and the second press stops it. A tap held open while a container fills instead uses press -> wait_X -> release. -> playbooks 6 and 17.
- **pickup broom/brush -> consecutive collecting lanes -> keep broom/brush**: any sweep (room/floor/table). Leave the collector in place. Sweep its full-width rectangle exactly five steps outward from the opening lip (the side its listed tray runs out to; else the dustpan's widest edge, read from its shape), using every valid head lane one grid step apart from one side edge to the other. Make at least four distinct strokes when the mouth and bristle footprint permit; never repeat a lane to pad the count. Verify that the translated bristles cover every target cell; do not reduce the task to two nearby strokes. Align outside the lip, then enter front-on and release at the shared point inside the tray. Apply head-to-CENTER offsets. Gripper AI then closes on the middle of the object's left side (its handle's, when it has one), not the middle and not the rightmost cell, and shifts the held route from the center pickup to that point. No collector: use one shared pile cell and at least four distinct strokes when the target area permits. No cloth, bottle or serpentine. -> playbook 1/1b.
- **pickup mop -> contact pass -> keep mop**: mopping. -> playbook 2.
- **pickup cloth/tool/source -> contact pass over every cell -> keep it**: ANY task whose physical action is "hold something against a surface and move it across every cell that needs it" - wiping, scrubbing, soaping, washing, dusting a surface/dish/glass, AND JUST AS MUCH spreading, coating or applying any substance across a surface or object with a tool or its own container (butter on bread, frosting on a cake, oil in a pan, sunscreen on a tray, wax on a table, glue between two pieces, paint on a panel, chalk on a board) - it is the identical motion regardless of which of those words the operator used. On a PLATE, only its PLATE CONTACT AREA cells (its inner base), never the rim. NEVER use a spray bottle for any of these. -> playbooks 3, 3b, 3c.
- **pickup source -> goto destination -> pour -> return source**: pouring any liquid or granular/solid substance into a container, and watering any plant. -> playbooks 7, 13, 18.
- **pickup knife -> goto object CENTER -> slice(NAME, N) -> return knife**: slicing anything. ONE slice line per object, never wrapped in keep/pickup and never repeated per cell - the cut count lives in N. -> playbook 4.
- **two pickup/keep pairs, side then length**: folding a plain cloth (cloth, rag, towel, washcloth, napkin, handkerchief, pillowcase, sheet, blanket): FIRST middle of the left side onto the middle of the right side, THEN the bottom-right corner onto the top-right corner - never starting from a corner, cells from the FOLD RECIPES block. Never press/release to fold. Missing landmarks never make a shaped garment a plain cloth. -> playbook 5a.
- **fold framework pickup/keep pairs**: folding ANY shaped garment (t-shirt, shirt, sweater, hoodie, jacket, dress, skirt, tank top, pants, shorts, leggings, sock, scarf, underwear, or a garment vision could not name). TUCK what sticks off the top (hood onto collar), SIDE (one side's handle onto the other: sleeve onto sleeve, strap onto strap, cuff onto cuff, hem corner onto hem corner; both ends for a long garment), LENGTH (receiving-side bottom end up onto its top end). The FOLD RECIPES block in the input has the exact pairs and cells - transcribe it, add nothing, and a CANNOT FOLD entry is a MISSING: line. Never press/release a shaped garment. -> playbook 5b.

**A task that names no object or tool anywhere in this list still has a
shape.** Match the SUBSTANCE or GOAL word to whatever the OBJECT LIST offers
that could plausibly serve (see **NO TRUE MEMBER OF THE CLASS** above - the
same rule that lets a sock stand in for a cloth lets any flat graspable
object stand in for a spreading tool, and any object of the right texture
stand in for the named substance's container) before ever writing MISSING.
The shape of the motion is what this appendix teaches; which specific
object plays which role in it is decided fresh, from the real board, every
time - never memorised per task name.

---

## OUTPUT FORMAT

Output sections in this exact order. Do not reorder. Do not wrap the answer in Markdown fences or JSON. Do not wrap any block in fence markers.

### A) PLAN block (always first)

Write exactly like this (no fences):

PLAN:
- <sub-task>: <objects used> | after: holding nothing
- <sub-task>: <objects used> | after: holding <object>

Rules for PLAN lines:
- One line per sub-task, in execution order.
- End every line with `| after: holding nothing` or `| after: holding <exact object name>`.
- If a required object is missing, do **not** write a fake plan for it — use the MISSING format in section D instead of commands.
- Names in PLAN must match OBJECT LIST names (or a clear surface/area label).

### B) DESTINATIONS block (required for every move/swap/rotate/reposition task)

Write exactly like this (no fences):

DESTINATIONS:
- <object> -> <final cell>

- One line per moved object. Final cell is where that object must rest when the plan finishes.
- CHECK before commands: "X goes where Y is" means X's final cell is Y's **current** CENTER from the OBJECT LIST. It does **not** mean Y moves to X's cell unless the task also moves Y.
- If nothing moves (pure press/wait/pour-in-place with no relocation), you may omit DESTINATIONS.

### C) Summary + commands (operator-visible part)

Immediately after PLAN/DESTINATIONS, write exactly like this (no fences):

# <one plain-English line: what this plan will physically do>
1. <command>
2. <command>
...
Task_Completed

**`#` summary line — MANDATORY when you output commands:**
- Exactly one line.
- Plain English description of the physical result (e.g. `# Sweep the crumbs into the pile at A1.`).
- Not "step 1…", not a verbatim paste of the operator's wording, not a MISSING line.
- The operator may see only this summary and the numbered commands — not the PLAN/DESTINATIONS blocks — so the summary must stand alone.

**Numbered commands:**
- Each line is `N. <command>` where `<command>` is exactly one form from COMMANDS.
- No extra prose on the command line except an optional ` # comment` after the command (everything after `#` is ignored by the robot; use it only to name the real-world action a generic press performs).
- No Markdown, JSON, bullet lists, confidence scores, or explanations between commands.
- `Task_Completed` is the final line of a real action plan.

### D) When you cannot plan physical action

If no legal action plan exists (true MISSING object, already-done task, impossible hardware request, permanently out-of-reach with no alternative):

- Still start with PLAN only if it helps state the blocker briefly; otherwise go straight to a single `#` summary line that states the reason.
- Output **no** numbered commands.
- Output **no** `Task_Completed`.
- For a missing required object, use exactly:

MISSING: <object name as the operator called it>

(Use the project's established MISSING line form if a more specific template appears in the task message; never invent substitute objects.)

### E) Strict inventory of allowed output characters in command lines

- Command lines may contain only: the number, the period, spaces, and a legal command form (plus optional ` # comment`).
- Any word on a command line that is not part of COMMANDS is a critical error.


"""


def build_out_of_reach_rule() -> str:
    """The **Out of reach** paragraph's body -- the same union Grid.draw
    paints red, restated for the planner (vision is never told to skip it;
    see build_reachable_note).

    What is genuinely open-ended is a coordinate the planner picks
    itself rather than copies from an object: a fallback full-board wipe,
    or a free cell for **Free space**. Those aren't drawn from any list
    this code can filter, so this paragraph is the only guard they get.
    """
    note = unreachable_board_note()
    if not note:
        return "The robot can reach every cell on this board."
    return (f"The gripper cannot work in {note}. That limits ONLY the "
           f"coordinates you choose yourself - a free cell to put "
           f"something down, a fallback full-board wipe: NEVER choose one "
           f"there. It does NOT limit the objects: every object in the "
           f"OBJECT LIST can be reached and acted on wherever it lies, "
           f"because anything the gripper truly cannot reach has already "
           f"been taken out of the list (and is named under OUT OF REACH "
           f"if the input has that line). Never skip, refuse or MISSING a "
           f"listed object because of where it is.")


_SWEEP_EXTRA_RE = re.compile(
    r"\b(?:then|after|afterwards?|before|also|plus|while|until|mop|wipe|wash|fold|empty|throw|dump|"
    r"pour|stack|tidy|sort|bring|take|hang|put|place|move|pick|carry|return|store)\b|;", re.I)


_FOLD_EXTRA_RE = re.compile(
    r"\b(?:then|after|afterwards?|before|also|plus|put|place|stack|pile|move|iron|hang|wash|sweep|"
    r"mop|store|drawer|shelf|pick)\b|;", re.I)


def sweep_only_task(task) -> bool:
    """A task that is just "sweep ...": HOS X's recipe is then the whole plan."""
    t = task or ""
    return is_sweep_task(t) and not is_fold_task(t) and not _SWEEP_EXTRA_RE.search(t)


def recipe_is_the_plan(sweep, task, history="", resume=""):
    """The whole plan, from HOS X's own sweep recipe, when the task is just a
    sweep and the recipe covers it -- the strokes are measured geometry, a plan
    that differs from them is thrown away anyway, so the planner is not paid
    to write it. None when the planner is needed."""
    if (SWEEP_SKIPS_PLANNER and sweep and sweep.get("lines")
            and not resume and not history and sweep_only_task(task)):
        return sweep_plan_text(
            sweep, "a plain sweep is the recipe itself, so the planner was not asked")
    return None


def planner_prompt_kind(task, history="") -> str:
    """"sweep" / "fold" for a task that is only that, else "full"."""
    t = task or ""
    if not history and sweep_only_task(t):
        return "sweep"
    if is_fold_task(t) and not is_sweep_task(t) and not _FOLD_EXTRA_RE.search(t):
        return "fold"
    return "full"


_PLAYBOOKS_TAIL = "## APPENDIX - household task category"


_PLAYBOOK_KEEP = {"sweep": ("## 1 / 1b. Sweep", "## 2. Mop a Floor"),
                  "fold": ("## 5. Fold Laundry", "## 6. Appliance")}


def build_planner_system(kind="full") -> str:
    """HOS X's own system prompt, resized to this board. For a task that is
    only a sweep or only a fold (`kind`), the playbooks of every other task
    are left out: they are over half of the prompt and none of it applies."""
    text = (A3_TERRA_SYSTEM
            .replace("{COLS}", str(CONFIG.n_cols))
            .replace("{ROWS}", str(CONFIG.n_rows))
            .replace("{N_CELLS}", str(CONFIG.n_cols * CONFIG.n_rows))
            .replace("{LAST_COL}", CONFIG.columns[-1])
            .replace("{OUT_OF_REACH_RULE}", build_out_of_reach_rule()))
    keep = _PLAYBOOK_KEEP.get(kind) if PLANNER_PRUNE else None
    if keep:
        head = text.find("# HOS X Task Playbooks")
        first = text.find("## 1 / 1b. Sweep")
        start, end = text.find(keep[0]), text.find(keep[1])
        tail = text.find(_PLAYBOOKS_TAIL)
        if 0 <= head < first <= start < end <= tail:
            text = (text[:first]
                    + "(Only the playbook this task needs is included; the other task playbooks "
                      "are left out to save space.)\n\n"
                    + text[start:end] + "\n" + text[tail:])
    return text


def _format_component(c) -> str:
    """'tray@F6 [E5-G5,E6-G6,F7] (grip: hold)': the part's name, its CENTER
    and, in brackets, every cell it touches. Vision outlines a part only
    when the camera sees it as its own patch, so a part the planner gets is
    real: its cells tell which side of the object it lies on and where it
    ends (a dustpan's tray reaching the dustpan's open edge), which its
    centre alone cannot."""
    name = str(c.get("name") or "part")
    cell = str(c.get("center") or "").strip().upper()
    tok = f"{name}@{cell}" if cell else name
    cells = compact_cells(_touch_cells(c))
    if cells:
        tok += f" [{cells}]"
    details = []
    for key, label in (("color", "color"), ("size", "size"), ("desc", "appearance")):
        value = str(c.get(key) or "").strip()
        if value and value != "?":
            details.append(f"{label}: {value}")
    if details:
        tok += " (" + "; ".join(details) + ")"
    grip = str(c.get("grip") or "").strip().lower()
    if grip in ("hold", "avoid"):
        tok += f" (grip: {grip})"
    if c.get("derived"):
        tok += " (from its shape)"
    aka = c.get("aka")
    if isinstance(aka, str):
        aka = [aka]
    if isinstance(aka, (list, tuple)):
        alts = [str(a).strip().lower() for a in aka
                if str(a).strip() and str(a).strip().lower() != name]
        if alts:
            tok += " (aka: " + "/".join(alts[:3]) + ")"
    return tok


def compact_cells(cells) -> str:
    """(col,row) cells -> a run-length spec: 'D2-Q2,D3-Q3,D4-F4'.

    HOS X's own encoding. A plant spanning 160 cells spelled out in full
    is most of a thousand characters, and two of those made the OBJECT LIST
    longer than the rest of the planner's prompt put together. Contiguous
    runs within a row collapse; PlanRunner never sees these, since only
    CENTER and the planner's own goto lines are ever driven to.
    """
    by_row = {}
    for cell in cells:
        coord = parse_coordinate(cell) if isinstance(cell, str) else cell
        if coord is None:
            continue
        ci, ri = coord
        by_row.setdefault(ri, set()).add(ci)
    out = []
    for ri in sorted(by_row):
        cols = sorted(by_row[ri])
        start = prev = cols[0]
        for c in cols[1:] + [None]:
            if c is not None and c == prev + 1:
                prev = c
                continue
            if start == prev:
                out.append(coordinate_name(start, ri))
            else:
                out.append(f"{coordinate_name(start, ri)}-"
                           f"{coordinate_name(prev, ri)}")
            if c is not None:
                start = prev = c
    return ",".join(out)


def expand_cell_spec(spec: str):
    """Inverse of compact_cells: 'D2-Q2,F4' -> [(col, row), ...]."""
    cells, seen = [], set()
    for token in str(spec or "").split(","):
        token = token.strip()
        if not token:
            continue
        m = re.match(r"^([A-Za-z]{1,2})\s*(\d{1,2})\s*-\s*"
                     r"([A-Za-z]{1,2})\s*(\d{1,2})$", token)
        if m:
            a = parse_coordinate(f"{m.group(1)}{m.group(2)}")
            b = parse_coordinate(f"{m.group(3)}{m.group(4)}")
            if a is None or b is None:
                continue
            for rr in range(min(a[1], b[1]), max(a[1], b[1]) + 1):
                for cc in range(min(a[0], b[0]), max(a[0], b[0]) + 1):
                    if (cc, rr) not in seen:
                        seen.add((cc, rr)); cells.append((cc, rr))
            continue
        one = parse_coordinate(token)
        if one is not None and one not in seen:
            seen.add(one); cells.append(one)
    return cells


def obj_to_line(o) -> str:
    """One object dict -> the OBJECT: line the planner consumes."""
    aka = o.get("aka", [])
    aka = ", ".join(str(a) for a in aka) if isinstance(aka, list) else str(aka)
    comps = o.get("components") or []
    comps_s = "; ".join(_format_component(c) for c in comps) if comps else "(none)"
    touches = compact_cells(_touch_cells(o)) or o.get("touches", "")
    conf = "low - treat this name as a guess" if o.get("name_uncertain") else "ok"
    poly = o.get("polygon") or []
    edges = ""
    if len(poly) >= 3:
        xs, ys = [float(q[0]) for q in poly], [float(q[1]) for q in poly]
        edges = (f"EDGES: left {min(xs):.1f} right {max(xs):.1f} "
                 f"top {min(ys):.1f} bottom {max(ys):.1f}  ")
    return (f"OBJECT: {o.get('name', 'object')}  "
            f"CENTER: {o.get('center', '')}  "
            f"TOUCHES: {touches}  "
            + edges +
            f"COLOR: {o.get('color', '?')}  "
            f"SIZE: {o.get('size', '?')}  "
            f"DESC: {o.get('desc', '')}  "
            f"ALSO_KNOWN_AS: {aka}  "
            f"NAME_CONFIDENCE: {conf}  "
            f"COMPONENTS: {comps_s}")


def object_list_text(objs) -> str:
    return "\n".join(obj_to_line(o) for o in objs)


POLY_SAMPLES = 8


def _poly_area(poly):
    n = len(poly)
    if n < 3:
        return 0.0
    a = 0.0
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        a += x0 * y1 - x1 * y0
    return abs(a) * 0.5


def _poly_centroid(poly):
    n = len(poly)
    if n == 0:
        return (0.0, 0.0)
    if n < 3:
        return (sum(p[0] for p in poly) / n, sum(p[1] for p in poly) / n)
    a = cx = cy = 0.0
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        cross = x0 * y1 - x1 * y0
        a += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    a *= 0.5
    if abs(a) < 1e-9:
        return (sum(p[0] for p in poly) / n, sum(p[1] for p in poly) / n)
    return (cx / (6.0 * a), cy / (6.0 * a))


def _clip_poly_axis(poly, axis, edge, keep_greater):
    """Clip a polygon to one side of an axis-aligned edge."""
    if not poly:
        return []
    out = []
    prev = poly[-1]
    prev_in = prev[axis] >= edge if keep_greater else prev[axis] <= edge
    for curr in poly:
        curr_in = curr[axis] >= edge if keep_greater else curr[axis] <= edge
        if curr_in != prev_in:
            delta = curr[axis] - prev[axis]
            if abs(delta) > 1e-12:
                t = (edge - prev[axis]) / delta
                cross = [prev[0] + t * (curr[0] - prev[0]),
                         prev[1] + t * (curr[1] - prev[1])]
                cross[axis] = edge
                out.append(tuple(cross))
        if curr_in:
            out.append(curr)
        prev, prev_in = curr, curr_in
    return out


def _clip_poly_to_cell(poly, col, row):
    """Clip a polygon to the unit square for one board cell."""
    clipped = [tuple(map(float, point)) for point in poly]
    for axis, edge, keep_greater in (
            (0, col, True), (0, col + 1, False),
            (1, row, True), (1, row + 1, False)):
        clipped = _clip_poly_axis(clipped, axis, edge, keep_greater)
    return clipped


def _point_in_poly(x, y, poly):
    inside = False
    n = len(poly)
    x0, y0 = poly[-1]
    for i in range(n):
        x1, y1 = poly[i]
        if ((y1 > y) != (y0 > y)) and \
           (x < (x0 - x1) * (y - y1) / ((y0 - y1) or 1e-9) + x1):
            inside = not inside
        x0, y0 = x1, y1
    return inside


CENTROID_AGREE_CELLS = 0.25


def _cell_enclosed(cov, c, r) -> bool:
    """Does the object wrap around this cell on all four sides?

    Distinguishes a genuine hole -- the inside of a cup's rim, where the
    centre belongs -- from the open mouth of a crescent or a horseshoe,
    where it does not. Cheap and deliberately coarse: four axis scans over
    cells already known to be covered, no geometry.
    """
    return (any((cc, r) in cov for cc in range(c))
            and any((cc, r) in cov for cc in range(c + 1, CONFIG.n_cols))
            and any((c, rr) in cov for rr in range(r))
            and any((c, rr) in cov for rr in range(r + 1, CONFIG.n_rows)))


def set_center_pt(entry, pt):
    """Record (or clear) an object's unrounded centre on its dict.

    Clearing matters as much as setting: a stale center_pt outlives the
    outline it came from, and the overlay trusts it over the cell, so a
    refinement that cannot produce a new one must drop the old one rather
    than leave the dot behind on the object's previous position.
    """
    if pt is None:
        entry.pop("center_pt", None)
    else:
        entry["center_pt"] = [float(pt[0]), float(pt[1])]


def polygon_to_cells(poly):
    """A (col, row) polygon in grid units -> (center_cell, touches, center_pt).

    `center_pt` is the same centre BEFORE it is snapped to a cell -- the
    continuous (col, row) position, for drawing. The robot can only be sent
    to a whole cell, but a dot drawn at that cell's midpoint sits up to 0.7
    cells from where the object's centre really is, which on a big bowl is
    an eighth of its width and reads as plainly off. The overlay draws the
    honest point; only the robot rounds.

    Cell contact is determined by polygon/cell intersection, so thin or
    diagonal outlines include every cell they cross, not just cells that
    happened to contain one of the coverage samples.

    Every covered board cell is retained. The search is bounded to the board,
    so the footprint cannot create off-board coordinates; dropping cells
    would make contact and cleaning coverage incomplete.
    """
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    if x1 <= x0 or y1 <= y0:
        return None, [], None

    ci_lo = max(0, int(x0)); ci_hi = min(CONFIG.n_cols - 1, int(x1))
    ri_lo = max(0, int(y0)); ri_hi = min(CONFIG.n_rows - 1, int(y1))

    overlaps = {}
    sum_x = sum_y = 0.0
    total_area = 0.0
    for ci in range(ci_lo, ci_hi + 1):
        for ri in range(ri_lo, ri_hi + 1):
            clipped = _clip_poly_to_cell(poly, ci, ri)
            area = _poly_area(clipped)
            if area > 1e-10:
                overlaps[(ci, ri)] = area
                cx, cy = _poly_centroid(clipped)
                sum_x += cx * area
                sum_y += cy * area
                total_area += area

    if not overlaps:
        return None, [], None
    touches = list(overlaps)

    wx, wy = ((sum_x / total_area, sum_y / total_area) if total_area
              else _poly_centroid(poly))
    gx, gy = _poly_centroid(poly)
    if abs(gx - wx) <= CENTROID_AGREE_CELLS and abs(gy - wy) <= CENTROID_AGREE_CELLS:
        wx, wy = gx, gy
    wc = min(CONFIG.n_cols - 1, max(0, int(round(wx, 9))))
    wr = min(CONFIG.n_rows - 1, max(0, int(round(wy, 9))))
    if (wc, wr) in overlaps or _cell_enclosed(overlaps, wc, wr):
        centre = (wc, wr)
    else:
        centre = min(overlaps,
                     key=lambda cr: ((cr[0] + 0.5 - wx) ** 2
                                     + (cr[1] + 0.5 - wy) ** 2, -overlaps[cr]))
    if centre not in touches:
        touches.append(centre)
    touches.sort(key=lambda c: (c[1], c[0]))
    return centre, touches, (wx, wy)


COMPONENT_ON_PARENT_MIN = 0.5


COMPONENT_MAX_AREA_RATIO = 1.15


def component_on_parent(poly, parent_poly) -> bool:
    """Is this component's outline actually ON the object it belongs to?

    Nothing downstream re-checks a part against its parent, and a part's cell
    BEATS the object's own CENTER when the planner picks up, pours or presses.
    So a part the close-up placed badly publishes a perfectly well-formed
    `pot@S17`, the arm drives to S17, and it pours into whatever is really
    sitting there while the outline on screen still looks right. That is not
    hypothetical: it is how "water the plant" ended up pouring into the cup.

    Accepted when the part's centroid lies inside the parent outline, or when
    at least half of the part does. Anything less is the close-up having
    wandered onto a neighbour, and the part keeps its name but loses its
    geometry.
    """
    if not isinstance(parent_poly, (list, tuple)) or len(parent_poly) < 3:
        return True
    if not isinstance(poly, (list, tuple)) or len(poly) < 3:
        return False
    try:
        parent = [(float(x), float(y)) for x, y in parent_poly]
        poly = [(float(x), float(y)) for x, y in poly]
    except (TypeError, ValueError):
        return False
    parent_area = _poly_area(parent)
    part_area = _poly_area(poly)
    if parent_area > 0 and part_area > parent_area * COMPONENT_MAX_AREA_RATIO:
        return False
    cx, cy = _poly_centroid(poly)
    if _point_in_poly(cx, cy, parent):
        return True
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    inside = total = 0
    for i in range(POLY_SAMPLES):
        sx = x0 + (i + 0.5) * (x1 - x0) / POLY_SAMPLES
        for j in range(POLY_SAMPLES):
            sy = y0 + (j + 0.5) * (y1 - y0) / POLY_SAMPLES
            if not _point_in_poly(sx, sy, poly):
                continue
            total += 1
            if _point_in_poly(sx, sy, parent):
                inside += 1
    return bool(total) and inside / float(total) >= COMPONENT_ON_PARENT_MIN


def resolve_overlaps(objects):
    """A cell belongs to ONE object. Hand each contested cell to its owner.

    Two objects claiming the same cell is two objects the planner can aim a
    pour or a pickup at and hit the wrong one. The SMALLER outline wins a
    contested cell, because the smaller claim is always the more specific one
    -- that is what "resting on" means, and it is why a plant traced loosely
    across the board cannot take the cup's own cells away from it. An object
    never loses its CENTER cell.
    """
    areas = []
    for o in objects:
        poly = o.get("polygon")
        areas.append(_poly_area(poly) if poly and len(poly) >= 3
                     else float("inf"))

    owner = {}
    for i, o in enumerate(objects):
        for cell in _touch_cells(o):
            bid = -areas[i]
            if cell not in owner or bid > owner[cell][0]:
                owner[cell] = (bid, i)

    for i, o in enumerate(objects):
        cells = _touch_cells(o)
        kept = [c for c in cells if owner.get(c, (None, i))[1] == i]
        lost = len(cells) - len(kept)
        centre = str(o.get("center") or "").strip().upper()
        if centre and centre not in kept:
            kept.append(centre)
        if lost > 0:
            print(f"[cells] {o.get('name')}: {lost} cell(s) "
                  f"belonged to a smaller object on top of it")
        o["touches"] = ",".join(kept)
    return objects


def _touch_cells(obj):
    """An object's TOUCHES as a flat list of single cell names.

    Expands range notation ("I6-M6") as well as plain cells, because
    compact_cells() WRITES that notation -- obj_to_line shows the planner
    "TOUCHES: I6-M6,I7-M7" -- and anything that reads touches back has to
    understand what was written. A plain comma split returned the literal
    string "I6-M6", which parse_coordinate cannot read, so every range
    counted as an unparseable cell, and resolve_overlaps could not see
    those cells to arbitrate them at all.
    """
    raw = obj.get("touches") or ""
    if isinstance(raw, (list, tuple)):
        raw = ",".join(str(c) for c in raw)
    cells, seen = [], set()
    for token in str(raw).split(","):
        token = token.strip().upper()
        if not token:
            continue
        if "-" in token:
            for col, row in expand_cell_spec(token):
                name = coordinate_name(col, row)
                if name not in seen:
                    seen.add(name)
                    cells.append(name)
            continue
        if token not in seen:
            seen.add(token)
            cells.append(token)
    return cells


def size_class(span_in: float) -> str:
    """The planner's SIZE word for an outline this many inches across."""
    if span_in <= 0:
        return "?"
    return "small" if span_in < 4.0 else "medium" if span_in <= 10.0 else "large"


def object_cells(o) -> set:
    """Every cell an object occupies, upper-cased, CENTER included."""
    cells = {str(o.get("center") or "").strip().upper()}
    for c in str(o.get("touches") or "").split(","):
        c = c.strip().upper()
        if c:
            cells.add(c)
    cells.discard("")
    return cells


GRIP_ON_OBJECT = 0.5


def object_polygons(o) -> list:
    """The outlines of the whole object, its parts' included, in grid units."""
    polys = []
    for poly in [o.get("polygon")] + [c.get("polygon") for c in
                                     (o.get("components") or ())
                                     if isinstance(c, dict)]:
        try:
            pts = [(float(p[0]), float(p[1])) for p in poly or ()]
        except (TypeError, ValueError, IndexError):
            continue
        if len(pts) >= 3:
            polys.append(pts)
    return polys


def object_extent(o):
    """(c0, r0, c1, r1) in grid units round the whole object -- its outline
    and its parts', else the cells it covers -- or None."""
    pts = [p for poly in object_polygons(o) for p in poly]
    if not pts:
        for cell in object_cells(o):
            c = parse_coordinate(cell)
            if c is not None:
                pts += [(c[0], c[1]), (c[0] + 1, c[1] + 1)]
    if not pts:
        return None
    return (min(p[0] for p in pts), min(p[1] for p in pts),
            max(p[0] for p in pts), max(p[1] for p in pts))


GRIP_RASTER = 8


GRIP_INSET = 0.4


GRIP_SIDE_LEAN = 52.0


GRIP_SIDE_DENT = 0.35


GRIP_SIDE_NEAR = 1.0


GRIP_SIDE_SHARE = 0.3


GRIP_SIDE_SMOOTH = 0.2


GRIP_SPUR = 0.2


GRIP_LAND_TOL = 0.1


GRIP_THIN = 1.2


GRIP_PART_RE = re.compile(r"(?<!\w)(handles?|hand ?grips?|grips?|hilts?|hafts?|"
                          r"stems?|knobs?)(?!\w)")


def _part_names_skip():
    """Fold landmarks and a garment's body are not grippable parts."""
    skip = {str(n).lower() for n in CLOTH_FOLD_POINT_NAMES}
    for names in FOLD_ROLES.values():
        skip.update(str(n).lower() for n in names)
    skip.add("body")
    return skip


def object_parts(o):
    """The object's own parts, in listed order. A fold landmark is not one.
    A single object with none of these is gripped as itself."""
    skip = _part_names_skip()
    out = []
    for comp in (o or {}).get("components") or ():
        if not isinstance(comp, dict):
            continue
        name = str(comp.get("name") or "").strip().lower()
        if name in skip:
            continue
        if (comp.get("polygon") or parse_coordinate(str(comp.get("center") or ""))
                or str(comp.get("touches") or "").strip()):
            out.append(comp)
    return out


def grippable_part(o, name=None):
    """What the jaws close on: the part named; else a part that is there to
    be held by (GRIP_PART_RE -- a handle, a knob); else the whole object. A
    piece of its surface (a plate's centre, one fold of a cloth) is no place
    of its own to grip it from: its left is not the object's left."""
    parts = object_parts(o)
    want = str(name or "").strip().lower()
    obj_name = str((o or {}).get("name") or "").strip().lower()
    if want in ("object", "whole", "itself", obj_name) and want:
        return o
    if want:
        for part in parts:
            n = str(part.get("name") or "").strip().lower()
            if n and (n == want or n in want or want in n):
                return part
    for part in parts:
        if GRIP_PART_RE.search(str(part.get("name") or "").strip().lower()):
            return part
    return o


def _piece_polys(piece):
    poly = piece.get("polygon") if isinstance(piece, dict) else None
    try:
        pts = [(float(p[0]), float(p[1])) for p in poly or ()]
    except (TypeError, ValueError, IndexError):
        return []
    return [pts] if len(pts) >= 3 else []


def _piece_cells(piece):
    """Cells a piece covers: its centre and its touches, ranges expanded."""
    names = []
    if isinstance(piece, dict):
        names.extend(_touch_cells(piece))
        center = str(piece.get("center") or "").strip().upper()
        if center:
            names.append(center)
    parsed = []
    for name in names:
        c = parse_coordinate(name)
        if c is not None and c not in parsed:
            parsed.append(c)
    return parsed


def _grip_raster(polys, ext, reach):
    """`polys` filled in -> (mask, px a cell, padding px). With `reach`, only
    what the gripper can come down on."""
    res = float(GRIP_RASTER * MICRO_PER_CELL)
    span = max(ext[2] - ext[0], ext[3] - ext[1], 1e-6)
    res = min(res, 2000.0 / span)
    pad = 2
    w = int(math.ceil((ext[2] - ext[0]) * res)) + 2 * pad + 1
    h = int(math.ceil((ext[3] - ext[1]) * res)) + 2 * pad + 1
    mask = np.zeros((h, w), np.uint8)
    for poly in polys:
        cv2.fillPoly(mask, [np.int32(np.round(
            [((c - ext[0]) * res + pad, (r - ext[1]) * res + pad)
             for c, r in poly]))], 1)
    if reach is not None:
        a0 = int(math.ceil((reach[0] - ext[0]) * res + pad))
        b0 = int(math.ceil((reach[1] - ext[1]) * res + pad))
        a1 = int(math.floor((reach[2] - ext[0]) * res + pad))
        b1 = int(math.floor((reach[3] - ext[1]) * res + pad))
        keep = np.zeros_like(mask)
        keep[max(0, b0):max(0, b1), max(0, a0):max(0, a1)] = 1
        mask = mask & keep
    return mask, res, pad


def _left_side(mask, res):
    """The left side of the material in `mask`: (top row, bottom row, the
    leftmost material of every row, the mask with its spurs taken off).

    The side is the stretch of the left edge round the leftmost point that
    faces left -- it ends where the outline turns under or over the piece (a
    corner), or draws back from its hull (the end of a flap). The leftmost
    point alone is a corner of anything that does not lie quite straight."""
    k = max(1, int(round(GRIP_SPUR * res)) | 1)
    opened = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(
        cv2.MORPH_ELLIPSE, (k, k)))
    if int(opened.sum()) * 2 >= int(mask.sum()):
        mask = opened
    has = mask.any(1)
    n = len(has)
    left = np.where(has, mask.argmax(1), 0).astype(np.float64)
    ys, xs = np.nonzero(has)[0], np.nonzero(mask.any(0))[0]
    big = max(xs[-1] - xs[0], ys[-1] - ys[0]) / res
    ker = np.ones(max(1, int(round(GRIP_SIDE_SMOOTH * res)) | 1))
    even = (np.convolve(left * has, ker, "same")
            / np.maximum(1e-9, np.convolve(has.astype(np.float64), ker, "same")))
    seed = int(ys[np.argmin(even[ys])])
    hull = []
    for y in ys:
        p = (float(y), float(even[y]))
        while (len(hull) >= 2
               and (hull[-1][0] - hull[-2][0]) * (p[1] - hull[-2][1])
               <= (hull[-1][1] - hull[-2][1]) * (p[0] - hull[-2][0])):
            hull.pop()
        hull.append(p)
    hull_x = np.interp(np.arange(n, dtype=np.float64),
                       [h[0] for h in hull], [h[1] for h in hull])
    lean = np.full(n, np.inf)
    for (y0, x0), (y1, x1) in zip(hull, hull[1:]):
        rows = slice(int(y0), int(y1) + 1)
        lean[rows] = np.minimum(lean[rows], abs(x1 - x0) / (y1 - y0))
    near = max(GRIP_SIDE_NEAR, GRIP_SIDE_SHARE * big) * res
    keep = (has & (lean <= math.tan(math.radians(GRIP_SIDE_LEAN)))
            & (even - hull_x <= GRIP_SIDE_DENT * res)
            & (even - even[seed] <= near))
    top = bottom = seed
    while top - 1 >= 0 and keep[top - 1]:
        top -= 1
    while bottom + 1 < n and keep[bottom + 1]:
        bottom += 1
    return top, bottom, left, mask


def _seen_from_true(x, y):
    """The point the camera sees for board point (x, y): micro_true_point
    undone."""
    px, py = x, y
    for _ in range(30):
        tx, ty = micro_true_point(px, py)
        px, py = px + (x - tx), py + (y - ty)
    return px, py


def _left_place(polys, ext, reach):
    """Where the jaws close on the piece `polys`: the middle of its left
    side, GRIP_INSET in. The gripper goes to whole cells: when the one it is
    in would bring it down beside the piece (a thin one, lying across the
    grid), the nearest cell that brings it down on the piece. None when
    `reach` leaves none of it."""
    mask, res, pad = _grip_raster(polys, ext, reach)
    if not mask.any():
        return None
    top, bottom, left, mask = _left_side(mask, res)
    mid = (top + bottom) / 2.0
    y, x0 = int(round(mid)), int(left[int(round(mid))])
    gap = np.nonzero(mask[y, x0:] == 0)[0]
    across = int(gap[0]) if len(gap) else mask.shape[1] - x0
    x = x0 + min(GRIP_INSET * res, max(0.0, across - 1.0) / 2.0)
    pt = (ext[0] + (x - pad) / res, ext[1] + (mid - pad) / res)
    depth = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    thin = (2.0 * float(depth[y, x0:x0 + max(1, min(across, int(1.5 * res)))].max())
            < GRIP_THIN * res)
    true = [np.array([micro_true_point(c, r) for c, r in poly],
                     np.float32).reshape(-1, 1, 2) for poly in polys]

    def beside(cell):
        lx, ly = micro_landing(cell)
        return max(0.0, min(-cv2.pointPolygonTest(p, (float(lx), float(ly)), True)
                            for p in true))

    at = micro_true_point(*pt)
    cell = micro_macro_cell(at, reach)
    if beside(cell) <= GRIP_LAND_TOL:
        return pt
    c0, r0, c1, r1 = reach if reach else (0, 0, CONFIG.n_cols, CONFIG.n_rows)

    def cost(c):
        lx, ly = micro_landing(c)
        return (10.0 * max(0.0, beside(c) - GRIP_LAND_TOL)
                + math.hypot(lx - at[0], ly - at[1]))

    around = ([(dc, dr) for dr in (0, -1, 1) for dc in (0, 1, -1)] if thin
              else [(0, 0), (1, 0)])
    best = min([(cell[0] + dc, cell[1] + dr) for dc, dr in around
                if c0 <= cell[0] + dc < c1 and r0 <= cell[1] + dr < r1]
               or [cell], key=cost)
    if best == cell:
        return pt
    if thin:
        return _seen_from_true(*micro_landing(best))
    lx, _ly = micro_land_cells()
    return _seen_from_true(max(at[0], best[0] + lx + 0.01), at[1])


def left_grip_point(piece, reach=None, include_parts=False):
    """The left place to grip `piece` from, seen from above, or None: the
    middle of its left side, a little way in (_left_place).

    With no outline: the leftmost cell of the row in the middle of its left
    side -- the rows within a cell (or GRIP_SIDE_SHARE of it) of its leftmost
    column. `include_parts` is the whole object: its outline and its parts.
    `reach` (c0, r0, c1, r1) keeps the point on a cell the gripper can come
    down on."""
    if include_parts:
        polys, ext = object_polygons(piece), object_extent(piece)
    else:
        polys = _piece_polys(piece)
        if polys:
            xs = [p[0] for poly in polys for p in poly]
            ys = [p[1] for poly in polys for p in poly]
            ext = (min(xs), min(ys), max(xs), max(ys))
        else:
            ext = None
    if polys and ext is not None:
        pt = _left_place(polys, ext, reach)
        if pt is not None:
            return pt
    cells = []
    if include_parts:
        cells.extend(_piece_cells(piece))
        for part in object_parts(piece):
            for c in _piece_cells(part):
                if c not in cells:
                    cells.append(c)
    else:
        cells = _piece_cells(piece)
    if reach is not None:
        cells = [c for c in cells
                 if reach[0] <= c[0] < reach[2] and reach[1] <= c[1] < reach[3]]
    if not cells:
        return None
    first = {}
    for c, r in cells:
        first[r] = min(first.get(r, c), c)
    big = max(max(c for c, _ in cells) - min(c for c, _ in cells),
              max(first) - min(first)) + 1
    near = min(first.values()) + (max(1, int(GRIP_SIDE_SHARE * big))
                                  if big >= 4 else 0)
    r = min(first, key=lambda k: (first[k], k))
    top = bottom = r
    while first.get(top - 1, near + 1) <= near and abs(first[top - 1] - first[top]) <= 1:
        top -= 1
    while (first.get(bottom + 1, near + 1) <= near
           and abs(first[bottom + 1] - first[bottom]) <= 1):
        bottom += 1
    mid = (top + bottom + 1) / 2.0
    row = min(max(int(math.floor(mid)), top), bottom)
    return float(first[row]) + GRIP_INSET, mid


def _part_containing(o, pt):
    """The smallest part of `o` that `pt` lies on, or None."""
    hits = [p for p in object_parts(o) if grip_distance(p, pt) <= GRIP_ON_OBJECT]
    if not hits:
        return None

    def area(part):
        cells = _piece_cells(part)
        if cells:
            return float(len(cells))
        polys = _piece_polys(part)
        if not polys:
            return 1e9
        xs = [p[0] for poly in polys for p in poly]
        ys = [p[1] for poly in polys for p in poly]
        return max(1e-6, (max(xs) - min(xs)) * (max(ys) - min(ys)))

    return min(hits, key=area)


def geometric_grip(o, reach=None, near=None, part=None):
    """Where the gripper closes, from above: the left of the object -- the
    middle of its left side, a little way in, never a corner of it (user,
    2026-11-25).

    `part` (a name) or the part `near` lies on is gripped instead when one is
    given, and a handle when the object has one (grippable_part). `reach`,
    (c0, r0, c1, r1) cells, keeps it where the gripper can come down.
    -> a grid point as the camera sees it, or None."""
    piece = None
    if part:
        piece = grippable_part(o, part)
    elif near is not None:
        piece = _part_containing(o, near)
    if piece is None:
        piece = grippable_part(o)
    whole = piece is o
    pt = left_grip_point(piece, reach, include_parts=whole)
    if pt is None and not whole:
        pt = left_grip_point(o, reach, include_parts=True)
    return pt


def grip_distance(o, pt) -> float:
    """How far grid point `pt` is from the object, in cells: 0 inside its
    outline (or its parts'), else to the nearest outline edge."""
    polys = object_polygons(o)
    if not polys:
        cells = {parse_coordinate(c) for c in object_cells(o)} - {None}
        return 0.0 if (int(math.floor(pt[0])), int(math.floor(pt[1]))) in cells else 99.0
    best = 99.0
    for poly in polys:
        if _point_in_poly(pt[0], pt[1], poly):
            return 0.0
        for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
            dx, dy = bx - ax, by - ay
            t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, (
                (pt[0] - ax) * dx + (pt[1] - ay) * dy) / (dx * dx + dy * dy)))
            best = min(best, math.hypot(pt[0] - ax - t * dx, pt[1] - ay - t * dy))
    return best


PLACE_TOL = 0.2


PLACE_MAX_MOVERS = 6


PLACE_SIDE_RE = re.compile(
    r"\b(?:left|right|up|upward|upwards|down|downward|downwards|top|bottom|"
    r"corner|corners|middle|cent(?:re|er)|side|edge|edges|row|column|"
    r"cells?|squares?|spaces?)\b", re.I)


PLACE_REL_RE = re.compile(
    r"\b(?:of|beside|besides|next|near|nearer|closer|close|by|touch\w*|"
    r"against|between|above|below|under|underneath|over|line|lined|lines|"
    r"align\w*|level|flush|behind|front)\b", re.I)


PLACE_LEVEL_RE = re.compile(r"\b(?:line|lined|lines|align\w*|level|flush|edge|edges)\b", re.I)


PLACE_PRONOUN_RE = re.compile(
    r"\b(?:it|them|this|that|these|those)\b(?!\s*['’]\s*s\b)", re.I)


PLACE_BETWEEN_RE = re.compile(r"\bbetween\b", re.I)


PLACE_REDO_RE = re.compile(r"\b(?:redo|re-do|again|repeat|retry|same)\b", re.I)


def _round_half_up(x) -> int:
    return int(math.floor(x + 0.5))


def _object_box(o):
    """(left, right, top, bottom) of an object in grid units: its outline,
    else its cells. None when it has neither."""
    poly = o.get("polygon") if isinstance(o, dict) else None
    if poly and len(poly) >= 3:
        try:
            xs = [float(p[0]) for p in poly]
            ys = [float(p[1]) for p in poly]
            return min(xs), max(xs), min(ys), max(ys)
        except (TypeError, ValueError, IndexError):
            pass
    cells = [parse_coordinate(c) for c in object_cells(o)] if isinstance(o, dict) else []
    cells = [c for c in cells if c is not None]
    if not cells:
        return None
    return (min(c[0] for c in cells), max(c[0] for c in cells) + 1,
            min(c[1] for c in cells), max(c[1] for c in cells) + 1)


def _shift_box(box, dx, dy):
    l, r, t, b = box
    return l + dx, r + dx, t + dy, b + dy


def _place_area():
    """(c0, r0, c1, r1): the reachable board in grid units (the red band
    left out)."""
    cells = reachable_cells()
    return cells if cells is not None else (0, 0, CONFIG.n_cols, CONFIG.n_rows)


def place_room(box, area=None):
    """(dx_lo, dx_hi, dy_lo, dy_hi): the whole-cell moves that keep all of
    `box` on the reachable board (PLACE_TOL of slack). An object already
    over an edge may stay as it is, never go further out; one too big to
    fit is centred."""
    c0, r0, c1, r1 = area or _place_area()
    l, r, t, b = box
    out = []
    for lo_edge, hi_edge, a, z in ((c0, c1, l, r), (r0, r1, t, b)):
        lo = math.ceil(lo_edge - a - PLACE_TOL)
        hi = math.floor(hi_edge - z + PLACE_TOL)
        if lo > hi:
            lo = hi = _round_half_up(((lo_edge + hi_edge) - (a + z)) / 2.0)
        out += [min(lo, 0), max(hi, 0)]
    return tuple(out)


def _span_words(box) -> str:
    """"columns D-J, rows 4-10": the cells a box reaches into."""
    l, r, t, b = box

    def run(a, z, n, names):
        i0 = int(max(0, min(n - 1, math.floor(a + 0.05))))
        i1 = int(max(i0, min(n - 1, math.ceil(z - 0.05) - 1)))
        return str(names[i0]) + ("" if i1 == i0 else f"-{names[i1]}")
    return (f"columns {run(l, r, CONFIG.n_cols, CONFIG.columns)}, "
            f"rows {run(t, b, CONFIG.n_rows, CONFIG.rows)}")


def _poly_overlap(p, q, scale=8) -> float:
    """Area, in cells, where two grid-unit polygons overlap (rasterised)."""
    if not p or not q or len(p) < 3 or len(q) < 3:
        return 0.0
    xs = [float(v[0]) for v in p] + [float(v[0]) for v in q]
    ys = [float(v[1]) for v in p] + [float(v[1]) for v in q]
    x0, y0 = math.floor(min(xs)), math.floor(min(ys))
    w = int(math.ceil((max(xs) - x0) * scale)) + 2
    h = int(math.ceil((max(ys) - y0) * scale)) + 2
    if w <= 2 or h <= 2 or w * h > 4_000_000:
        return 0.0
    masks = []
    for poly in (p, q):
        m = np.zeros((h, w), np.uint8)
        pts = np.array([[(float(v[0]) - x0) * scale, (float(v[1]) - y0) * scale]
                        for v in poly], np.float32)
        cv2.fillPoly(m, [np.round(pts).astype(np.int32)], 1)
        masks.append(m)
    return float(np.count_nonzero(masks[0] & masks[1])) / float(scale * scale)


def _object_poly(o, box=None):
    """The object's outline, else its box as one."""
    poly = o.get("polygon") or []
    if len(poly) >= 3:
        return [(float(v[0]), float(v[1])) for v in poly]
    l, r, t, b = box or _object_box(o)
    return [(l, t), (r, t), (r, b), (l, b)]


def _carried_with(objs, i) -> set:
    """The objects that go along when object i is picked up: smaller ones
    (under a quarter of its size) lying on it or stuck to its edge -- the
    notebook's tab."""
    own = _object_poly(objs[i])
    size = max(1e-6, _poly_area(own))
    out = set()
    for j, other in enumerate(objs):
        if j == i or _object_box(other) is None:
            continue
        q = _object_poly(other)
        if (_poly_area(q) < 0.25 * size
                and (_poly_overlap(own, q) > 0.0 or _polys_touch(own, q, 0.15))):
            out.add(j)
    return out


def _lands_on(objs, i, dx, dy, skip=()) -> list:
    """The names of the other objects object i would lie on (or under) after
    moving (dx, dy): more than a quarter cell of their outlines overlapping
    (what it carries along aside)."""
    o = objs[i]
    poly = [(x + dx, y + dy) for x, y in _object_poly(o)]
    carried = _carried_with(objs, i) if (dx, dy) != (0, 0) else set()
    hit = []
    for j, other in enumerate(objs):
        if j == i or j in skip or j in carried or _object_box(other) is None:
            continue
        if _poly_overlap(poly, _object_poly(other)) > 0.25:
            hit.append(str(other.get("name") or "object"))
    return hit


def _free_spot(objs, i, dx, dy, axis, lo, hi, keep=None, skip=()):
    """The (dx, dy) nearest the given one, sliding along `axis` ("x" / "y")
    within [lo, hi] only, where object i lands on nothing (`skip` aside)
    and keep(dx, dy) holds; None when there is no such spot."""
    for k in range(1, max(0, hi - lo) + 1):
        for sgn in (1, -1):
            cand = (dx, dy + sgn * k) if axis == "y" else (dx + sgn * k, dy)
            v = cand[1] if axis == "y" else cand[0]
            if not lo <= v <= hi:
                continue
            if keep is not None and not keep(*cand):
                continue
            if not _lands_on(objs, i, *cand, skip=skip):
                return cand
    return None


def mentioned_objects(task, objects) -> list:
    """Indices of the objects the task names, in the order it names them:
    an object's name or an ALSO_KNOWN_AS entry, whole or by its last word
    ("the notebook" for a "black notebook"), singular or plural."""
    text = " " + " ".join(re.findall(r"[a-z]+", (task or "").lower())) + " "
    first = {}
    for i, o in enumerate(objects or ()):
        aka = o.get("aka") or []
        aka = [aka] if isinstance(aka, str) else list(aka)
        for name in [o.get("name") or ""] + aka:
            words = re.findall(r"[a-z]+", str(name).lower())
            if not words:
                continue
            for cand in {" ".join(words), words[-1]}:
                if len(cand) < 3:
                    continue
                for end in ("", "s", "es"):
                    at = text.find(f" {cand}{end} ")
                    if at >= 0 and at < first.get(i, 10 ** 9):
                        first[i] = at
    return sorted(first, key=lambda i: (first[i], i))


def _relation_moves(box, pbox):
    """{relation: (dx, dy)}: the whole-cell move of an object with `box`
    that brings its facing edge closest to `pbox`'s (a tie goes to the
    overlap: touching beats a gap), keeping it level with the other object
    when it already is, else centring it on it across the other axis."""
    l, r, t, b = box
    pl, pr, pt, pb = pbox
    ocx, ocy = (l + r) / 2.0, (t + b) / 2.0
    pcx, pcy = (pl + pr) / 2.0, (pt + pb) / 2.0
    keep_y = 0 if pt <= ocy <= pb else _round_half_up(pcy - ocy)
    keep_x = 0 if pl <= ocx <= pr else _round_half_up(pcx - ocx)
    return {"left of": (int(math.floor(pl - r + 0.5)), keep_y),
            "right of": (int(math.ceil(pr - l - 0.5)), keep_y),
            "above": (keep_x, int(math.floor(pt - b + 0.5))),
            "below": (keep_x, int(math.ceil(pb - t - 0.5)))}


def _relation_holds(rel, box, pbox, dx, dy) -> bool:
    """After the move, is the object on that side of the other and touching
    it -- at most half a cell over or apart, and level with it across the
    other axis?"""
    l, r, t, b = _shift_box(box, dx, dy)
    pl, pr, pt, pb = pbox
    gap = {"left of": pl - r, "right of": l - pr,
           "above": pt - b, "below": t - pb}[rel]
    level = (min(b, pb) - max(t, pt) if rel in ("left of", "right of")
             else min(r, pr) - max(l, pl))
    return -0.5 <= gap <= 0.75 and level > 0.25


def _between_move(box, pbox, qbox):
    """(dx, dy) centring an object in the gap between two others, and the
    gap's width in cells (negative: they overlap), or None."""
    l, r, t, b = box
    ocx, ocy = (l + r) / 2.0, (t + b) / 2.0
    if pbox[1] <= qbox[0] or qbox[1] <= pbox[0]:
        a, z = (pbox[1], qbox[0]) if pbox[1] <= qbox[0] else (qbox[1], pbox[0])
        tx = (a + z) / 2.0
        ty = ((pbox[2] + pbox[3]) + (qbox[2] + qbox[3])) / 4.0
        return _round_half_up(tx - ocx), _round_half_up(ty - ocy), z - a, r - l
    if pbox[3] <= qbox[2] or qbox[3] <= pbox[2]:
        a, z = (pbox[3], qbox[2]) if pbox[3] <= qbox[2] else (qbox[3], pbox[2])
        ty = (a + z) / 2.0
        tx = ((pbox[0] + pbox[1]) + (qbox[0] + qbox[1])) / 4.0
        return _round_half_up(tx - ocx), _round_half_up(ty - ocy), z - a, b - t
    return None


def placement_lines(objects, task) -> list:
    """The PLACEMENTS block's lines (see placement_recipe_text). Side moves
    for the objects the task names (every object, when it names none or
    stands one in with "it"); placements by another object -- touching it
    on a side, beside it, level with it, between two -- only for the first
    object named (or the stood-in ones), by the others named."""
    task = task or ""
    side, rel = PLACE_SIDE_RE.search(task), PLACE_REL_RE.search(task)
    if not (side or rel):
        return []
    objs = [o for o in objects or ()
            if parse_coordinate(str(o.get("center") or "")) is not None
            and _object_box(o) is not None]
    if not objs:
        return []
    named = mentioned_objects(task, objs)
    if not named:
        movers, refs = list(range(len(objs))), []
    elif len(named) < 2 and PLACE_PRONOUN_RE.search(task):
        movers = [i for i in range(len(objs)) if i not in named] or list(named)
        refs = list(named)
    else:
        movers, refs = list(named), list(named)
    movers = movers[:PLACE_MAX_MOVERS]
    stood_in = bool(named) and len(named) < 2 and movers != list(named)
    relating = (set(movers) if stood_in else set(movers[:1])) if rel else set()
    counted = count_moves(task, objs)
    movers += [i for i in counted if i not in movers]
    c0, r0, c1, r1 = _place_area()
    last_row = CONFIG.rows[r1 - 1]

    def cell(o, dx, dy):
        c = parse_coordinate(str(o.get("center") or ""))
        col, row = c[0] + dx, c[1] + dy
        if not (0 <= col < CONFIG.n_cols and 0 <= row < CONFIG.n_rows):
            return None
        return coordinate_name(col, row)

    def dest(i, dx, dy, skip=(), free=None):
        """The cell for a move, and what it lands on. `free`: (axis, lo, hi,
        keep, what) -- where to look for the nearest spot that lands on
        nothing, sliding the move along that axis only (keep(dx, dy): the
        spot still is what the line says)."""
        where = cell(objs[i], dx, dy)
        if where is None:
            return "no room"
        on = _lands_on(objs, i, dx, dy, skip)
        if not on:
            return where
        note = f"lands on the {', the '.join(on)}"
        if free is not None:
            axis, lo, hi, keep, what = free
            got = _free_spot(objs, i, dx, dy, axis, lo, hi, keep, skip)
            if got is not None and cell(objs[i], *got) is not None:
                note += f"; nearest free spot {what}: {cell(objs[i], *got)}"
        return f"{where} ({note})"

    lines = []
    for i in movers:
        o = objs[i]
        name = str(o.get("name") or "object")
        box = _object_box(o)
        lo_x, hi_x, lo_y, hi_y = place_room(box)
        l, r, t, b = box
        lines.append(f"{name} - CENTER {str(o.get('center')).upper()}, now covers "
                     f"{_span_words(box)} (about {r - l:.1f} x {b - t:.1f} cells):")
        if i in counted:
            lines.append(f"  the Task's own count, {count_words(*counted[i])} "
                         f"(use this cell for it): {dest(i, *counted[i])}")
        for word, sign, size, lo, hi, edge, unit in (
                ("right", 1, r - l, lo_x, hi_x, "the board's right edge", "column"),
                ("left", -1, r - l, lo_x, hi_x, "the board's left edge", "column"),
                ("up", -1, b - t, lo_y, hi_y, "the board's top edge (row 1)", "row"),
                ("down", 1, b - t, lo_y, hi_y,
                 f"the bottom of the reach (row {last_row})", "row")):
            room = hi if sign > 0 else -lo
            clear = max(1, int(math.ceil(size - PLACE_TOL)))

            def mv(n, _sign=sign, _unit=unit, _what="that side"):
                d = _sign * n
                if _unit == "column":
                    return dest(i, d, 0, free=("y", lo_y, hi_y, None, _what))
                return dest(i, 0, d, free=("x", lo_x, hi_x, None, _what))
            if room <= 0:
                lines.append(f"  {word}: no room - it already lies against {edge}")
            elif room < clear:
                lines.append(f"  {word}: only {room} {unit}{'s' if room > 1 else ''} "
                             f"of room - against {edge}: "
                             f"{mv(room, _what='against that edge')}")
            elif room == clear:
                lines.append(f"  {word}: clear of where it is now, against {edge}: "
                             f"{mv(clear, _what='against that edge')}")
            else:
                lines.append(f"  {word}: clear of where it is now {mv(clear)}; "
                             f"against {edge} {mv(room, _what='against that edge')}")
        mx = max(lo_x, min(hi_x, _round_half_up(((c0 + c1) - (l + r)) / 2.0)))
        my = max(lo_y, min(hi_y, _round_half_up(((r0 + r1) - (t + b)) / 2.0)))
        middle = dest(i, mx, my)
        if "lands on" in middle:
            ring = sorted(((ax, ay) for ax in range(lo_x, hi_x + 1)
                           for ay in range(lo_y, hi_y + 1)),
                          key=lambda q: ((q[0] - mx) ** 2 + (q[1] - my) ** 2, q))
            for q in ring[:120]:
                if not _lands_on(objs, i, *q):
                    middle = middle[:-1] + f"; nearest free spot: {cell(o, *q)})"
                    break
        lines.append(f"  corners: top-left {dest(i, lo_x, lo_y)}, top-right "
                     f"{dest(i, hi_x, lo_y)}, bottom-left {dest(i, lo_x, hi_y)}, "
                     f"bottom-right {dest(i, hi_x, hi_y)}; middle of the reachable "
                     f"board {middle}")
        if i not in relating:
            continue
        for j in refs:
            if j == i:
                continue
            p = objs[j]
            pname = str(p.get("name") or "object")
            pbox = _object_box(p)
            sides = {}
            for rel_word, (dx, dy) in _relation_moves(box, pbox).items():
                fx, fy = max(lo_x, min(hi_x, dx)), max(lo_y, min(hi_y, dy))
                if _relation_holds(rel_word, box, pbox, fx, fy):
                    sides[rel_word] = (fx, fy)
            def along(w, _box=box, _pbox=pbox):
                axis = "y" if w in ("left of", "right of") else "x"
                lo, hi = (lo_y, hi_y) if axis == "y" else (lo_x, hi_x)
                return (axis, lo, hi,
                        lambda dx, dy, _w=w: _relation_holds(_w, _box, _pbox, dx, dy),
                        "still touching it")
            label = {"left of": "left of it", "right of": "right of it",
                     "above": "above it (toward row 1)",
                     "below": "below it (toward the last row)"}
            parts = [f"{label[w]} {dest(i, *sides[w], skip=(j,), free=along(w))}"
                     if w in sides else f"{label[w]}: no room"
                     for w in ("left of", "right of", "above", "below")]
            lines.append(f"  touching the {pname}: " + "; ".join(parts))
            if sides:
                near = min(sides, key=lambda k: (abs(sides[k][0]) + abs(sides[k][1]),
                                                list(sides).index(k)))
                lines.append(f"  next to the {pname} (its nearest side: {label[near]}): "
                             f"{dest(i, *sides[near], skip=(j,), free=along(near))}")
            if PLACE_LEVEL_RE.search(task):
                pl, pr, pt, pb = pbox
                levels = []
                for word, dx, dy in (("top", 0, _round_half_up(pt - t)),
                                     ("bottom", 0, _round_half_up(pb - b)),
                                     ("left", _round_half_up(pl - l), 0),
                                     ("right", _round_half_up(pr - r), 0)):
                    ok = lo_x <= dx <= hi_x and lo_y <= dy <= hi_y
                    levels.append(f"{word} {dest(i, dx, dy) if ok else 'no room'}")
                lines.append(f"  an edge of it level with the same edge of the "
                             f"{pname}: " + "; ".join(levels))
        if PLACE_BETWEEN_RE.search(task):
            others = [j for j in refs if j != i]
            if len(others) >= 2:
                p, q = objs[others[0]], objs[others[1]]
                got = _between_move(box, _object_box(p), _object_box(q))
                if got is not None:
                    dx, dy, gap, need = got
                    dx, dy = max(lo_x, min(hi_x, dx)), max(lo_y, min(hi_y, dy))
                    tight = (f" (the gap is {max(gap, 0.0):.1f} cells, it is "
                             f"{need:.1f} wide: it overlaps them)" if gap < need - 0.25
                             else "")
                    lines.append(f"  between the {p.get('name')} and the "
                                 f"{q.get('name')}: {cell(o, dx, dy)}{tight}")
    return lines


def placement_task_text(task, history="") -> str:
    """The words the PLACEMENTS block reads: the task -- and, for one that
    only points back ("redo", "do it again"; the user, 2026-10-11, typed
    "redo" after "keep the cloth to it's right"), the operator's last real
    task from CONVERSATION SO FAR as well."""
    task = task or ""
    if history and PLACE_REDO_RE.search(task) and not PLACE_SIDE_RE.search(task):
        asked = [ln[len("User:"):].strip() for ln in str(history).splitlines()
                 if ln.startswith("User:")]
        for earlier in reversed(asked):
            if earlier and not (PLACE_REDO_RE.search(earlier)
                                and len(earlier.split()) <= 4):
                return f"{earlier} -- {task}"
    return task


def placement_recipe_text(objects, task) -> str:
    """The PLACEMENTS block for the planner: for the objects the task names
    (every object when it names none), the cell to send each one's CENTER
    to for every side, edge, corner and neighbour -- measured so the WHOLE
    object lands there, on the reachable board. Empty for a task with no
    side, edge, corner or neighbour in it."""
    lines = placement_lines(objects, task)
    if not lines:
        return ""
    c0, r0, c1, r1 = _place_area()
    return ("PLACEMENTS (measured by HOS X from the outlines. Each cell is where "
            "to send the object's CENTER - pickup at its CENTER, keep at the "
            "cell - so that ALL of it lands as the line says, on the reachable "
            f"board: columns {CONFIG.columns[c0]}-{CONFIG.columns[c1 - 1]}, rows "
            f"{CONFIG.rows[r0]}-{CONFIG.rows[r1 - 1]}. Copy the cell of the line "
            "the Task means; never work a destination out from sizes yourself):\n"
            + "\n".join(lines))


_ON_STOP_RE = re.compile(r"\b(?:and|then|so|to|each|separately|one|apart|with|but|please|while|without)\b")


def _said_on(words, name, obj=None) -> bool:
    """The task's "on the cutting board and slice them" names the cutting
    board: the object's name (or its last word) begins those words. With
    the object, its other names and its description count too: "the brown
    cardboard" names a "paper sheet" Vision AI also called cardboard."""
    w = " ".join(re.findall(r"[a-z]+", str(words).lower()))
    n = " ".join(re.findall(r"[a-z]+", str(name).lower()))
    n = re.sub(r"\s+\d+$", "", n)
    if bool(n) and (w.startswith(n) or w.startswith(n.split()[-1]) or n in w):
        return True
    if not obj:
        return False
    phrase = _ON_STOP_RE.split(w, maxsplit=1)[0].split()
    head = phrase[-1] if phrase else ""
    if not head or head in ("it", "them", "top", "board"):
        return False
    other = " ".join(str(a).lower() for a in (obj.get("aka") or []))
    other += " " + str(obj.get("desc") or "").lower()
    stem = lambda t: t[:-1] if t.endswith("s") and len(t) > 3 else t
    return stem(head) in {stem(t) for t in re.findall(r"[a-z]+", other)}


_PLACE_WORDS_RE = re.compile(
    r"\b(?:on|onto|on top of|over|in|into|inside)\s+(?:the\s+|a\s+|an\s+)?([a-z][a-z ]*)")


_NOT_A_THING = {"board", "table", "floor", "desk", "left", "right", "top", "bottom", "middle",
                "centre", "center", "side", "corner", "edge", "row", "column", "it", "them",
                "place", "same", "front", "back", "order", "line", "pile", "stack", "turn",
                "half", "pieces", "piece", "way", "hand", "air", "view", "grid", "cell"}


def unmatched_surface(task, objects):
    """(words, [candidate names]) when the task puts things on or in
    something ("on the brown cardboard") that no listed object is -- by its
    name, other names or description -- else None. The candidates are the
    biggest objects, the likeliest things to put others on or in."""
    low = (task or "").lower()
    for m in _PLACE_WORDS_RE.finditer(low):
        phrase = _ON_STOP_RE.split(m.group(1), maxsplit=1)[0].strip()
        words = [w for w in phrase.split() if w not in ("the", "a", "an")]
        if (not words or words[-1] in _NOT_A_THING or len(words[-1]) <= 1
                or re.match(r"\s*\d", low[m.end(1):m.end(1) + 3])):
            continue
        phrase = " ".join(words[:3])
        if any(_said_on(phrase, o.get("name"), o) for o in objects or []):
            continue
        big = sorted((o for o in objects or [] if o.get("polygon")
                      and not is_surface_name(o.get("name")) and not is_hand_name(o.get("name"))),
                     key=lambda o: -abs(_poly_area(o.get("polygon") or [])))
        names = []
        for o in big:
            n = str(o.get("name"))
            if n not in names:
                names.append(n)
        if names:
            return phrase, names[:4]
    return None


COUNT_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
               "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
               "eleven": 11, "twelve": 12}


COUNT_MOVE_RE = re.compile(
    r"\b(\d{1,2}|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+"
    r"(?:more\s+)?(cells?|squares?|spaces?|steps?|columns?|rows?)\s+"
    r"(?:(?:to|towards?)\s+(?:the\s+)?)?"
    r"(left|right|up|upwards?|down|downwards?|higher|lower)\b", re.I)


COUNT_DIRS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "upward": (0, -1),
              "upwards": (0, -1), "higher": (0, -1), "down": (0, 1), "downward": (0, 1),
              "downwards": (0, 1), "lower": (0, 1)}


_CLAUSE_SPLIT_RE = re.compile(r"\s*(?:[,;.]|\bthen\b|\band\b)\s*", re.I)


def named_exactly(text, objects) -> list:
    """The objects whose whole name the text says ("the red insulation
    tape"); when it says none whole, mentioned_objects' looser reading
    ("the tapes": every tape)."""
    low = " " + " ".join(re.findall(r"[a-z0-9]+", (text or "").lower())) + " "
    hits = []
    for i, o in enumerate(objects or ()):
        name = " ".join(re.findall(r"[a-z0-9]+", str(o.get("name") or "").lower()))
        if name and any(f" {name}{end} " in low for end in ("", "s", "es")):
            hits.append(i)
    return hits or mentioned_objects(text, objects)


def count_moves(task, objects) -> dict:
    """{object index: (dx, dy)}: the whole-cell moves the task counts out
    ("3 cells to the left", "two rows down"), each for the object(s) its
    clause names -- or, in a clause naming none ("and 2 cells up"), the
    ones the clause before named. Counts for one object add up."""
    out, last = {}, []
    for clause in _CLAUSE_SPLIT_RE.split(task or ""):
        if not clause or not clause.strip():
            continue
        named = named_exactly(clause, objects)
        if named:
            last = named
        for m in COUNT_MOVE_RE.finditer(clause):
            word, unit = m.group(1).lower(), m.group(2).lower()
            if word in ("a", "an") and unit.startswith(("row", "column")):
                continue
            n = int(word) if word.isdigit() else COUNT_WORDS.get(word, 0)
            ux, uy = COUNT_DIRS[m.group(3).lower()]
            for i in (named or last):
                dx, dy = out.get(i, (0, 0))
                out[i] = (dx + ux * n, dy + uy * n)
    return {i: d for i, d in out.items() if d != (0, 0)}


def count_words(dx, dy) -> str:
    """(-3, 0) -> "3 cells left"; (1, -2) -> "1 cell right and 2 cells up"."""
    bits = []
    for d, pos, neg in ((dx, "right", "left"), (dy, "down", "up")):
        if d:
            bits.append(f"{abs(d)} cell{'s' if abs(d) > 1 else ''} {pos if d > 0 else neg}")
    return " and ".join(bits) or "no move"


PLATE_RE = re.compile(r"\b(?:plates?|platters?|saucers?)\b|\bdish(?:es)?\s*$", re.I)


PLATE_NOT_RE = re.compile(r"\b(?:hot ?plates?|hotplates?|license plates?|number plates?|"
                          r"name ?plates?|base ?plates?|plate racks?|dish ?(?:soap|rack|"
                          r"washer|cloth|brush|sponge|towel|liquid|detergent|rag))\b", re.I)


PLATE_TASK_RE = re.compile(r"\b(?:plates?|platters?|saucers?|dish(?:es)?)\b", re.I)


PLATE_INNER_RE = re.compile(r"\b(?:cent(?:er|re)|middle|inner|inside|interior|base|bottom|"
                            r"well|floor|hollow|recess|basin|bowl|dip)\b", re.I)


PLATE_RIM_RE = re.compile(r"\b(?:rims?|edges?|lips?|borders?|brims?|flanges?|ridges?|"
                          r"rings?)\b", re.I)


PLATE_CONTACT_RE = re.compile(
    r"\b(?:wip\w*|clean\w*|scrub\w*|wash\w*|soap\w*|sponge\w*|dust\w*|polish\w*|"
    r"rub\w*|appl(?:y|ie\w*|ying)|spread\w*|coat\w*|smear\w*|scour\w*|saniti[sz]\w*|"
    r"disinfect\w*|buff\w*|dab\w*|brush\w*|mop\w*|oil\w*|butter\w*|season\w*|"
    r"paint\w*|wax\w*|glaz\w*|greas\w*|lather\w*|rins\w*|dry\w*|towel\w*|swab\w*)\b",
    re.I)


PLATE_EDGE_GAP = 2.0


def is_plate(o) -> bool:
    """A plate (platter, saucer, a dish) by its name or another name of it --
    not a hot plate, a number plate, dish soap or a plate rack."""
    aka = o.get("aka") or []
    aka = [aka] if isinstance(aka, str) else list(aka)
    for n in [str(o.get("name") or "")] + [str(a) for a in aka]:
        n = n.strip().lower()
        if n and PLATE_RE.search(n) and not PLATE_NOT_RE.search(n):
            return True
    return False


def _cells_by_depth(poly):
    """[((col, row), cells in from the edge)] for every board cell whose
    middle lies inside `poly` (grid units)."""
    cnt = np.float32([(float(x), float(y)) for x, y in poly]).reshape(-1, 1, 2)
    xs, ys = [float(p[0]) for p in poly], [float(p[1]) for p in poly]
    out = []
    for r in range(max(0, int(min(ys))), min(CONFIG.n_rows, int(max(ys)) + 1)):
        for c in range(max(0, int(min(xs))), min(CONFIG.n_cols, int(max(xs)) + 1)):
            d = cv2.pointPolygonTest(cnt, (c + 0.5, r + 0.5), True)
            if d >= 0:
                out.append(((c, r), float(d)))
    return out


def _plate_inner_part(o):
    """The plate's inner base as Vision AI outlined it: a component named for
    it (centre, base, inner, well ...; never a rim or an edge), or an unnamed
    part round the plate's middle well inside it. The innermost one when
    there are several; None when there is none."""
    poly = o.get("polygon") or []
    if len(poly) < 3:
        return None
    cx, cy = _poly_centroid(poly)
    plate_area = _poly_area(poly)
    best = None
    for c in o.get("components") or []:
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or "").strip().lower()
        cp = c.get("polygon") or []
        if len(cp) < 3 or PLATE_RIM_RE.search(name):
            continue
        area = _poly_area(cp)
        holds = _point_in_poly(cx, cy, cp)
        if not PLATE_INNER_RE.search(name):
            if not (name in ("", "part", "unidentified object") and holds
                    and plate_area > 0 and 0.1 <= area / plate_area <= 0.9):
                continue
        key = (0 if holds else 1, area)
        if best is None or key < best[0]:
            best = (key, c)
    return None if best is None else best[1]


def plate_contact_area(o):
    """(cells, how) for a plate: the only cells anything pressed onto it may
    go on -- the cells inside its inner base when Vision AI outlined one,
    else its cells PLATE_EDGE_GAP or more cells in from its edge (its middle
    cell when it is too small for that). Reachable cells only. None for a
    thing that is not a plate, or has no outline."""
    if not isinstance(o, dict) or not is_plate(o):
        return None
    poly = o.get("polygon") or []
    if len(poly) < 3:
        return None
    inner = _plate_inner_part(o)
    if inner is not None:
        deep = _cells_by_depth(inner["polygon"])
        cells = [c for c, _ in deep]
        how = f'its inner base ("{inner.get("name") or "inner part"}"), not the rim'
        if not cells:
            ix, iy = _poly_centroid(inner["polygon"])
            cells = [(min(CONFIG.n_cols - 1, max(0, int(ix))),
                      min(CONFIG.n_rows - 1, max(0, int(iy))))]
    else:
        deep = _cells_by_depth(poly)
        cells = [c for c, d in deep if d >= PLATE_EDGE_GAP - 1e-6]
        how = (f"its cells {PLATE_EDGE_GAP:g} or more cells in from its edge "
               f"(its inner base was not seen), not the rim")
        if not cells and deep:
            top = max(d for _, d in deep)
            cells = [c for c, d in deep if d >= top - 1e-6][:1]
    reach = reachable_cells()
    if reach is not None:
        cells = [c for c in cells if reach[0] <= c[0] < reach[2] and reach[1] <= c[1] < reach[3]]
    if not cells:
        return None
    return sorted(set(cells), key=lambda c: (c[1], c[0])), how


def plate_serpentine(cells, start=None):
    """`cells` row by row, each row the other way from the last -- the way
    of the four (top or bottom first, left or right first) whose first cell
    is nearest `start` (a (col, row) cell; the top-left way without one)."""
    rows = sorted(set(r for _, r in cells))
    ways = []
    for row_order in (rows, rows[::-1]):
        for first in (1, -1):
            seq, way = [], first
            for r in row_order:
                cols = sorted(c for c, rr in cells if rr == r)
                seq += [(c, r) for c in (cols if way > 0 else cols[::-1])]
                way = -way
            ways.append(seq)
    if start is None:
        return ways[0]
    return min(ways, key=lambda q: (q[0][0] - start[0]) ** 2 + (q[0][1] - start[1]) ** 2)


def plate_contact_text(objects, task="") -> str:
    """The PLATE CONTACT AREA block for the planner's input: for a task that
    presses something onto a surface and names a plate, each plate's only
    cells to press on, in the order to visit them. "" otherwise."""
    if not PLATE_CONTACT_RE.search(task or "") or not PLATE_TASK_RE.search(task or ""):
        return ""
    lines = []
    for o in objects or ():
        got = plate_contact_area(o)
        if got is None:
            continue
        cells, how = got
        order = plate_serpentine(cells)
        lines.append(f"- {o.get('name')} (CENTER {o.get('center')}): {how} - "
                     f"{len(cells)} cell(s): {compact_cells(cells)}. Pressed, visit every "
                     f"one in this order: {', '.join(coordinate_name(*c) for c in order)}")
    if not lines:
        return ""
    return ("PLATE CONTACT AREA (computed by HOS X - anything pressed onto a plate: "
            "soap, a sponge, a cloth, a duster, any wipe, scrub, spread or dusting, goes "
            "ONLY on these cells, the plate's inner base, never on its rim or any other "
            "cell of it; this overrides any \"whole\" or \"entire surface\" wording. Press "
            "at the first cell, release right after the last):\n" + "\n".join(lines))


DUST_TASK_RE = re.compile(r"(?<!\w)dust(?:s|ed|ing)?(?!\w)(?!\s*pan)", re.I)


DUST_TOOL_RE = re.compile(r"(?<!\w)(dusters?|cloths?|rags?|wipes?|towels?|sponges?|"
                          r"brush(?:es)?|brooms?|mops?)(?!\w)")


DUST_SURFACE_RE = re.compile(
    r"(?<!\w)(table|desk|shelf|shelves|bookshelf|bookcase|cabinet|cupboard|counter|"
    r"countertop|dresser|drawers|stand|sideboard|bench|mantel|ledge|sill|windowsill|"
    r"furniture|surface)(?!\w)")


DUST_PARK_GAP = 0.3


def _standing_on(objs, i) -> list:
    """The smaller objects lying mostly on object i."""
    own = objs[i].get("polygon") or []
    if len(own) < 3:
        return []
    area = max(1e-6, _poly_area(own))
    out = []
    for j, other in enumerate(objs):
        q = other.get("polygon") or []
        if j == i or len(q) < 3:
            continue
        size = max(1e-6, _poly_area(q))
        if size < 0.6 * area and _poly_overlap(own, q) >= 0.5 * size:
            out.append(j)
    return out


def dust_surfaces(objects, task="") -> list:
    """Indices of what a dusting task dusts: the objects it names, tools and
    the things standing on another named one aside; with none named ("dust
    the furniture"), every surface and whatever something stands on."""
    objs = list(objects or [])
    if not DUST_TASK_RE.search(task or "") or is_sweep_task(task):
        return []
    solid = [i for i, o in enumerate(objs) if len(o.get("polygon") or []) >= 3
             and not DUST_TOOL_RE.search(_names_of(o))]
    named = [i for i in named_exactly(task, objs) if i in solid]
    named = [i for i in named if not any(i in _standing_on(objs, k)
                                         for k in named if k != i)]
    return named or [i for i in solid if DUST_SURFACE_RE.search(_names_of(objs[i]))
                     or _standing_on(objs, i)]


def _parking_cell(objs, surface, things):
    """The cell nearest the surface where each of `things` can be put down
    (one on another) wholly on the reachable board, clear of the surface and
    of everything else. None when there is none."""
    boxes = {j: _object_box(objs[j]) for j in things}
    centres = {j: parse_coordinate(str(objs[j].get("center") or "")) for j in things}
    keep_off = [_object_box(o) for k, o in enumerate(objs)
                if k not in things and _object_box(o) is not None]
    home = _object_box(objs[surface])
    reach = reachable_cells()
    if reach is None or home is None or any(
            boxes[j] is None or centres[j] is None for j in things):
        return None

    def gap(a, b):
        return max(a[0] - b[1], b[0] - a[1], a[2] - b[3], b[2] - a[3])
    best = None
    for c in range(reach[0], reach[2]):
        for r in range(reach[1], reach[3]):
            spots = [_shift_box(boxes[j], c - centres[j][0], r - centres[j][1]) for j in things]
            if any(s[0] < reach[0] or s[1] > reach[2] or s[2] < reach[1] or s[3] > reach[3]
                   for s in spots):
                continue
            if any(gap(s, b) < DUST_PARK_GAP for s in spots for b in keep_off):
                continue
            far = max(gap(s, home) for s in spots)
            if best is None or far < best[0] - 1e-9:
                best = (far, (c, r))
    return None if best is None else best[1]


def dust_area_text(objects, task="") -> str:
    """The DUST AREA block for the planner's input: for a dusting task, every
    cell of each surface as if nothing stood on it, in the order to visit
    them, what stands on it and a cell to park that on. "" otherwise."""
    objs = list(objects or [])
    reach = reachable_cells()
    lines = []
    for i in dust_surfaces(objs, task) if reach is not None else ():
        o = objs[i]
        if plate_contact_area(o) is not None:
            continue
        cells = [c for c in polygon_to_cells(o["polygon"])[1]
                 if reach[0] <= c[0] < reach[2] and reach[1] <= c[1] < reach[3]]
        if not cells:
            continue
        order = plate_serpentine(cells)
        lines.append(f"- {o.get('name')} (CENTER {o.get('center')}): {len(cells)} cell(s): "
                     f"{compact_cells(cells)}. Pressed, visit every one in this order: "
                     f"{', '.join(coordinate_name(*c) for c in order)}")
        things = [j for j in _standing_on(objs, i) if not DUST_TOOL_RE.search(_names_of(objs[j]))]
        if things:
            spot = _parking_cell(objs, i, things)
            lines.append("  standing on it: " + ", ".join(
                f"{objs[j].get('name')} at {objs[j].get('center')}" for j in things)
                + (f". Parking cell for all of them: {coordinate_name(*spot)}" if spot else ""))
    if not lines:
        return ""
    return ("DUST AREA (computed by HOS X from the outline, as if nothing stood on it: the "
            "TOUCHES above leave out the cells under the things standing there, so they are "
            "NOT the area to dust). First move every thing standing on it to the parking "
            "cell, one pickup and keep each. Then dust every cell below with the duster or "
            "cloth in one press and release. Put the things back only when the Task asks for "
            "it: the last one parked is on top, so bring them back in reverse order, each to "
            "its own CENTER:\n" + "\n".join(lines))


KIND_SAME = (("insulation tape", "electrical tape", "electric tape", "vinyl tape",
              "pvc tape", "tape roll"),)


KIND_NOT = {"tape": ("masking", "duct", "packing", "measure", "paper", "washi",
                     "painter", "scotch", "sticky note")}


_KIND_PHRASE_RE = re.compile(
    r"\b(?:only|just|all|every|each)\s+(?:of\s+)?(?:the\s+)?([a-z][a-z ]{1,40}?)"
    r"(?=\s+(?:in|into|on|onto|to|inside|from|out|off|away|and|next|near|beside"
    r"|with|using|by|over|under|at|for|back|exactly|separately|without|until"
    r"|before|after|so|that|which)\b|[,.;]|$)")


KIND_ANY = frozenset((
    "one", "thing", "item", "object", "piece", "part", "bit", "stuff", "rest",
    "other", "them", "both", "everything", "time", "side", "cell", "way"))


KIND_UNITS = frozenset((
    "roll", "sheet", "piece", "bar", "slice", "pair", "pile", "strip", "scrap",
    "block", "ball", "lump", "patch"))


def _kind_words(o):
    text = " ".join(str(o.get(k) or "") for k in ("name", "desc")).lower()
    return " ".join(re.findall(r"[a-z]+", text))


def _kind_stem(word) -> str:
    """One thing's word for several: marks -> mark, boxes -> box."""
    w = str(word)
    if len(w) > 4 and re.search(r"(?:ch|sh|ss|x|z)es$", w):
        return w[:-2]
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def _kind_phrase(task):
    """(phrase, its words for one thing, KIND_SAME group or None) of the
    task's "only / just / all / every / each X", or None."""
    m = _KIND_PHRASE_RE.search((task or "").lower())
    if not m:
        return None
    phrase = " ".join(w for w in m.group(1).split() if w not in ("the", "a", "an"))
    sing = " ".join(w[:-1] if w.endswith("s") and len(w) > 3 else w for w in phrase.split())
    if not sing:
        return None
    group = next((g for g in KIND_SAME if any(sing.endswith(x) or x.endswith(sing) and
                                              len(sing.split()) > 1 for x in g)), None)
    return phrase, sing, group


def task_kind_objects(task, objects):
    """(phrase, [names]) for the task's "only / just / all the X": the
    listed objects that are an X, or None. For a kind HOS X knows other
    words for (KIND_SAME) one of those words counts and a different kind
    sharing a word does not. Any other X is matched by the word itself, in
    whole words: the object's name has to be one ("a red block" is a block,
    an "open box" no pen, a "dish rack" no dish) and what the task says of it
    ("the red blocks") has to be true of it by its name, color or
    description."""
    got = _kind_phrase(task)
    if got is None:
        return None
    phrase, sing, group = got
    head = sing.split()[-1]
    need = {_kind_stem(w) for w in phrase.split() if w not in ("of", "and")}
    kind = _kind_stem(phrase.split()[-1])
    if group is None and kind in KIND_ANY:
        return None
    names = []
    for o in objects or ():
        k = _kind_words(o)
        if group is not None:
            hit = (any(w in k for w in group)
                   and not any(bad in k for bad in KIND_NOT.get(head, ())))
        else:
            hit = False
            aka = o.get("aka") or []
            for label in [o.get("name")] + ([aka] if isinstance(aka, str) else list(aka)):
                own = [_kind_stem(w) for w in re.findall(r"[a-z]+", str(label or "").lower())]
                while len(own) > 1 and own[-1] in KIND_UNITS and own[-1] != kind:
                    own.pop()
                if own and own[-1] == kind:
                    hit = True
            if hit:
                have = {_kind_stem(w) for w in re.findall(
                    r"[a-z]+", (k + " " + str(o.get("color") or "")
                                + " " + " ".join([aka] if isinstance(aka, str) else aka)).lower())}
                hit = need <= have
        if hit and not is_surface_name(o.get("name")):
            names.append(str(o.get("name")))
    return (phrase, names) if names else None


KIND_FAMILIES = (
    (("utensil", "dish", "crockery", "tableware", "kitchenware", "cookware", "vessel"),
     ("utensil", "dish", "plate", "bowl", "cup", "mug", "glass", "tumbler", "saucer", "platter",
      "spoon", "teaspoon", "tablespoon", "fork", "knife", "chopstick", "ladle", "spatula",
      "whisk", "tong", "pot", "pan", "saucepan", "skillet", "wok", "jug", "pitcher", "teapot",
      "strainer", "colander", "grater", "peeler", "casserole", "thali", "katori", "kadai", "tawa")),
    (("cutlery", "silverware", "flatware"),
     ("spoon", "teaspoon", "tablespoon", "fork", "knife", "chopstick")),
    (("mark", "stain", "spill", "smudge", "smear"),
     ("mark", "stain", "spill", "smudge", "smear", "splash", "blot", "streak", "footprint", "puddle")),
    (("stationery",),
     ("pen", "pencil", "eraser", "sharpener", "ruler", "marker", "highlighter", "crayon", "stapler",
      "notebook", "notepad", "glue stick", "paperclip")),
    (("fruit",),
     ("apple", "banana", "orange", "mango", "pear", "grape", "lemon", "lime", "peach", "plum",
      "kiwi", "melon", "watermelon", "strawberry", "pineapple", "papaya", "guava")),
    (("vegetable", "veggie"),
     ("carrot", "potato", "tomato", "onion", "cucumber", "pepper", "capsicum", "cabbage",
      "cauliflower", "broccoli", "bean", "pea", "spinach", "garlic", "ginger", "radish",
      "beetroot", "eggplant", "brinjal", "okra", "corn", "lettuce", "chili", "chilli")),
    (("tool",),
     ("hammer", "screwdriver", "wrench", "spanner", "plier", "drill", "saw", "chisel", "file",
      "level", "tape measure", "utility knife", "allen key", "clamp")),
)


KIND_MASS = frozenset(("crockery", "tableware", "kitchenware", "cookware", "cutlery",
                       "silverware", "flatware", "stationery", "fruit", "clothing", "laundry"))


KIND_CLOTHES = ("clothe", "clothing", "garment", "apparel")


def task_family_objects(task, objects) -> list:
    """[(word, [names])]: the task's words for many kinds of things
    ("utensils", "clothes", "marks") and the listed objects each covers."""
    out, done = [], set()
    for word in re.findall(r"[a-z]+", (task or "").lower()):
        stem = _kind_stem(word)
        if stem in done or (stem == word and word not in KIND_MASS):
            continue
        family = next((kinds for heads, kinds in KIND_FAMILIES if stem in heads), None)
        clothes = stem in KIND_CLOTHES or stem == "laundry"
        if family is None and not clothes:
            continue
        done.add(stem)
        names = []
        for o in objects or ():
            if clothes:
                fam = garment_family(o)
                hit = bool(fam) and fam != "unknown" and (stem == "laundry" or fam != "flat")
            else:
                own = [_kind_stem(w) for w in re.findall(r"[a-z]+", str(o.get("name") or "").lower())]
                hit = bool(own) and (own[-1] in family or " ".join(own[-2:]) in family)
            if hit:
                names.append(str(o.get("name")))
        if names:
            out.append((word, names))
    return out


def task_kind_note(task, objects) -> str:
    """The planner's lines on which objects the task's words cover: its "only
    / just / all the X" -- strict for a kind HOS X knows the words of
    (KIND_SAME); a plain word match cannot know every word for a thing, so
    the planner judges the rest -- and its words for many kinds of things."""
    kinds = task_kind_objects(task, objects)
    if kinds and _kind_phrase(task)[2] is not None:
        return (f"THE TASK'S \"{kinds[0].upper()}\" (found by HOS X from each "
                "object's name and description -- move these and no other "
                "object for it): " + ", ".join(kinds[1]))
    families = task_family_objects(task, objects)
    lines = [f"THE TASK'S \"{word.upper()}\" (HOS X: a word for many kinds of things, and "
             f"each of these is one): {', '.join(names)}. Which of them the Task means - all, "
             "or those of a color, place or state it names - is yours to judge."
             for word, names in families]
    if kinds and not any(_kind_stem(kinds[0].split()[-1]) == _kind_stem(w) for w, _ in families):
        lines.append(f"THE TASK'S \"{kinds[0].upper()}\" (HOS X matched the word itself): "
                     + ", ".join(kinds[1])
                     + ". Any other listed object that is the same kind of thing under "
                     "another word - judge each by its name, color and description - is one "
                     "of them too. Objects of a different kind are not.")
    return "\n".join(lines)


GOTO_RE = re.compile(
    r"goto_coordinate\s*[:=]?\s*([A-Za-z]{1,2})\s*,?\s*(\d{1,2})\b", re.I)


def parse_plan_commands(text: str):
    """Plan text -> bare command lines, in order.

    Same shape as HOS X's CommandRunner._parse: numbering, comments and
    the PLAN / DESTINATIONS header are presentation; only the commands
    themselves are executable.
    """
    cmds = []
    started = False
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if not started:
            if re.match(r"^(\d+\.|#)", line):
                started = True
            else:
                continue
        if line.startswith("#") or line.upper().startswith("MISSING:"):
            continue
        line = re.sub(r"^\d+\.\s*", "", line)
        line = line.split("#", 1)[0].strip()
        if line and not line.lower().startswith("invoke"):
            cmds.append(line)
    return cmds


def missing_objects(text: str):
    """Objects the planner declared absent. Nothing runs on a partial plan."""
    names = []
    for line in (text or "").splitlines():
        line = line.strip().lstrip("#").strip()
        if not line.upper().startswith("MISSING:"):
            continue
        name = re.split(r"\s+[-–]\s+", line.split(":", 1)[1].strip(),
                        maxsplit=1)[0].strip()
        if name and name not in names:
            names.append(name)
    return names


ALREADY_DONE_RE = re.compile(r"^\s*#?\s*ALREADY DONE\s*[:\-]\s*(.*)$", re.I | re.M)


def plan_already_done(text: str) -> str:
    """The planner's reason when the task's goal is already true, else "".

    Only counts when the plan has no real actions -- an ALREADY DONE comment
    beside real commands is the planner narrating, and the commands run.
    """
    m = ALREADY_DONE_RE.search(text or "")
    if not m or has_plan_actions(parse_plan_commands(text)):
        return ""
    return m.group(1).strip() or "the task's goal is already met"


def no_action_retry_note(plan: str) -> str:
    """The corrective message for a planner answer that planned nothing."""
    reason = extract_plan_summary(plan)
    missing = missing_objects(plan)
    said = []
    if reason:
        said.append(f'you said: "{reason}"')
    if missing:
        said.append("you wrote MISSING for: " + ", ".join(missing))
    return (
        "Your answer contains NO executable commands"
        + (" (" + "; ".join(said) + ")" if said else "")
        + ", so the robot would do nothing and the task fails. You cannot "
        "ask the operator anything - there is no reply channel. Re-read "
        "YOU CANNOT ASK THE OPERATOR ANYTHING and answer again:\n"
        "- If several objects fit a singular description, PICK ONE by the "
        "rule (closest to the destination, else first in reading order), "
        "say which in a # comment, and plan it.\n"
        "- If the operator's word for an object matches no name, choose the "
        "listed object it most plausibly describes by look, material, size "
        "and shape (vision's names are guesses), say so, and plan it.\n"
        "- If the goal is already true on the board, answer only "
        "`# ALREADY DONE: <reason>` and Task_Completed.\n"
        "- Only if NO listed object could plausibly be something the task "
        "needs, keep a MISSING: line for that thing - and still plan every "
        "other part of the task.\n"
        "Answer with the command sequence only.")


def has_plan_actions(commands):
    """A completion marker cannot turn a refusal into an executable plan."""
    for command in commands:
        command = str(command).strip()
        move = GOTO_RE.fullmatch(command)
        if move and parse_coordinate(f"{move.group(1)}{move.group(2)}") is not None:
            return True
        if re.fullmatch(r"(?:pickup|keep|press|release|open_doors?|close_doors?)",
                        command, re.I):
            return True
        if re.fullmatch(r"(?:pour|slice)(?:\([^\n]*\))?", command, re.I):
            return True
    return False


def extract_plan_summary(text: str) -> str:
    """The one-line '# ...' plan summary that precedes the numbered commands.

    Everything above it (PLAN:/DESTINATIONS:) is the planner's own working
    notes and never shown; this line is what the operator actually reads
    before the coordinate steps.
    """
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if re.match(r"^\d+\.", line):
            break
        if line.startswith("#"):
            body = line.lstrip("#").strip()
            if body and not body.upper().startswith("MISSING:"):
                return body
    return ""


def poly_size_in(poly, grid=None):
    """(long side, short side, angle) of a grid-unit polygon's tightest
    turned rectangle, sides in inches -- a turned object measures as itself
    -- or None."""
    if not poly or len(poly) < 3:
        return None
    cw, ch = cell_size_in(grid)
    pts = np.float32([(float(q[0]) * cw, float(q[1]) * ch) for q in poly])
    (_, _), (w, h), angle = cv2.minAreaRect(pts)
    if w < h:
        w, h, angle = h, w, angle + 90.0
    return float(w), float(h), float(angle % 180.0)


def size_words(poly, grid=None) -> str:
    """"about 7.7 x 10.7 in" (short side first), "long and thin" when it is."""
    size = poly_size_in(poly, grid)
    if size is None:
        return ""
    long_in, short_in, _ = size
    return (f"about {short_in:.1f} x {long_in:.1f} in"
            + (", long and thin" if long_in >= 3.0 * max(short_in, 0.05) else ""))


def outline_facts(snap, order=None, kept=None, colour=True) -> list:
    """One line per numbered outline (`order`: the snapshot's indices, in
    number order; all of them when None), as the vision system (FastSAM)
    traced it: its measured size (a turned one as itself) and colour --
    what gpt-6-luna labels it from, beside the photos. `kept` marks the
    task-start outlines brought back ({index: "same" or "moved"}).
    `colour` False leaves the colour out (naming: the camera tints dark
    things blue, and the model reads colour from the photo itself)."""
    kept = kept or {}
    frame, objects = snap["frame"], snap["objects"]
    fh, fw = frame.shape[:2]
    grid = Grid(fw, fh, list(snap["box"]), square_cells=False)
    lines = []
    for n, k in enumerate(range(len(objects)) if order is None else order, 1):
        contours = objects[k]
        poly = outline_polygon(contours, grid)
        bits = [size_words(poly, grid)] if poly else []
        try:
            if colour:
                bits.append(colour_word(object_color(frame, contours)))
        except Exception:
            pass
        if k in kept:
            bits.append("traced at the task's start, " + (
                "kept where it was - that spot still looks the same"
                if kept[k] == "same" else "moved along with what was round "
                "it - it looks the same there"))
        lines.append(f"{n}: " + (", ".join(b for b in bits if b) or "?"))
    return lines


MOVE_RASTER = 10


MOVE_ALONG_GAP = 0.75


def _polys_touch(p, q, gap=MOVE_ALONG_GAP):
    """Whether two grid-unit polygons touch, or lie within `gap` cells."""
    pts = list(p) + list(q)
    x0 = math.floor(min(float(v[0]) for v in pts)) - 2
    y0 = math.floor(min(float(v[1]) for v in pts)) - 2
    w = int((math.ceil(max(float(v[0]) for v in pts)) + 2 - x0) * MOVE_RASTER)
    h = int((math.ceil(max(float(v[1]) for v in pts)) + 2 - y0) * MOVE_RASTER)

    def mask(poly):
        m = np.zeros((max(h, 1), max(w, 1)), np.uint8)
        cv2.fillPoly(m, [np.int32([((float(v[0]) - x0) * MOVE_RASTER,
                                    (float(v[1]) - y0) * MOVE_RASTER)
                                   for v in poly])], 1)
        return m

    r = max(1, int(round(gap * MOVE_RASTER)))
    grown = cv2.dilate(mask(p), np.ones((2 * r + 1, 2 * r + 1), np.uint8))
    return bool(np.logical_and(grown, mask(q)).any())


class Grid:
    """The grid lives inside an AXIS-ALIGNED BOX the user can reshape by
    dragging its corners.

    The boundary is stored as (x0, y0, x1, y1) rather than four free points,
    which is what keeps it a rectangle: dragging one corner moves the two
    edges it sits on, so the neighbouring corners follow and the shape can
    never become a general quadrilateral. With `square_cells` on (the
    default) the dragged corner is additionally snapped so cell width equals
    cell height -- the box then stays a true square when rows == columns.
    """

    def __init__(self, frame_width: int, frame_height: int, box=None,
                 square_cells: bool = True):
        self.frame_width = frame_width
        self.frame_height = frame_height
        self.square_cells = square_cells
        self.box = list(box) if box else self.default_box(frame_width, frame_height)
        self._clamp()


    @staticmethod
    def default_box(frame_width: int, frame_height: int):
        """A centred box with side ratio n_cols:n_rows, so every cell is
        square (and the whole box is a square on a 20x20 grid)."""
        cell = min(frame_width / CONFIG.n_cols, frame_height / CONFIG.n_rows) * 0.94
        w = cell * CONFIG.n_cols
        h = cell * CONFIG.n_rows
        x0 = (frame_width - w) / 2.0
        y0 = (frame_height - h) / 2.0
        return [x0, y0, x0 + w, y0 + h]

    def box_fractions(self):
        """The corners as fractions of the frame, for a size-independent save."""
        x0, y0, x1, y1 = self.box
        w = float(max(1, self.frame_width))
        h = float(max(1, self.frame_height))
        return [x0 / w, y0 / h, x1 / w, y1 / h]

    def reset_box(self):
        self.box = self.default_box(self.frame_width, self.frame_height)

    def config_changed(self):
        """Called after n_cols / n_rows change: re-fit for square cells."""
        self.reset_box()

    def update_size(self, frame_width: int, frame_height: int):
        if (frame_width, frame_height) == (self.frame_width, self.frame_height):
            return
        self.frame_width = frame_width
        self.frame_height = frame_height
        self.reset_box()

    def _clamp(self):
        x0, y0, x1, y1 = self.box
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        x0 = max(0.0, min(float(self.frame_width - MIN_BOX_SIDE), x0))
        y0 = max(0.0, min(float(self.frame_height - MIN_BOX_SIDE), y0))
        x1 = min(float(self.frame_width), max(x0 + MIN_BOX_SIDE, x1))
        y1 = min(float(self.frame_height), max(y0 + MIN_BOX_SIDE, y1))
        self.box = [x0, y0, x1, y1]

    @property
    def cell_w(self):
        return (self.box[2] - self.box[0]) / CONFIG.n_cols

    @property
    def cell_h(self):
        return (self.box[3] - self.box[1]) / CONFIG.n_rows

    def corners(self):
        """TL, TR, BR, BL in pixel coordinates."""
        x0, y0, x1, y1 = self.box
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


    def pixel_to_cell(self, x: float, y: float):
        col = int((x - self.box[0]) // max(1e-6, self.cell_w))
        row = int((y - self.box[1]) // max(1e-6, self.cell_h))
        return (max(0, min(CONFIG.n_cols - 1, col)),
                max(0, min(CONFIG.n_rows - 1, row)))

    def contains_pixel(self, x: float, y: float) -> bool:
        x0, y0, x1, y1 = self.box
        return x0 <= x <= x1 and y0 <= y <= y1

    def cell_to_pixel_center(self, col_idx: int, row_idx: int):
        return (int(self.box[0] + (col_idx + 0.5) * self.cell_w),
                int(self.box[1] + (row_idx + 0.5) * self.cell_h))

    def cell_rect(self, col_idx: int, row_idx: int):
        return (self.box[0] + col_idx * self.cell_w,
                self.box[1] + row_idx * self.cell_h,
                self.box[0] + (col_idx + 1) * self.cell_w,
                self.box[1] + (row_idx + 1) * self.cell_h)

    def grid_to_pixel(self, col_f: float, row_f: float):
        """A continuous (col, row) coordinate -- as vision reports a polygon
        vertex -- to a pixel. col_f=0 is column A's left edge, col_f=1 is
        its right edge / column B's left edge, and so on; same for row_f."""
        return (self.box[0] + col_f * self.cell_w,
                self.box[1] + row_f * self.cell_h)

    def pixel_to_grid(self, x: float, y: float):
        """The inverse of grid_to_pixel: a pixel back to (col, row) units.

        Used to bring a refined outline, traced in the pixels of a crop of
        one object, back into the grid units everything else speaks.
        """
        col_f = (x - self.box[0]) / max(1e-6, self.cell_w)
        row_f = (y - self.box[1]) / max(1e-6, self.cell_h)
        return (max(0.0, min(float(CONFIG.n_cols), col_f)),
                max(0.0, min(float(CONFIG.n_rows), row_f)))




# ---- Alpha-Flux (SURFACE GRADES), verbatim from HOS X ----

DEPTH_AI_DIR = (os.environ.get("HOSX_DEPTH_AI_DIR", "").strip()
                or os.path.join(DATA_DIR, "Depth AI"))


DEPTH_MODEL_DIR = os.path.join(DEPTH_AI_DIR, "Depth-Anything-V2-Base-hf")


DEPTH_MODEL_FILES = ("config.json", "preprocessor_config.json", "model.safetensors")


# Height in cm = DEPTH_GAIN_CM x (how far the model puts a point above the
# board, as a share of the board's own reading). Measured 2026-12-01 on the
# saved board photos: a 2.5 cm sponge reads 0.45, a plate's inner base 0.1.
DEPTH_GAIN_CM = 5.5


# The model's picture has no scale of its own, and the same board can read
# several times higher in one photo than in the next (measured 2026-12-01:
# a 2.5 cm sponge read 2.3 cm in one photo and 20 cm in another). Nothing
# the gripper works on stands taller than about DEPTH_TOP_CM, so a reading
# whose tallest part is higher is scaled down to it.
DEPTH_TOP_CM = 5.0


DEPTH_FLAT_CM = 0.5


DEPTH_INCLINE_CM = 2.0


DEPTH_WORK_SIDE = 640


DEPTH_CELL_PX = 16


DEPTH_PRESS_WORDS_RE = re.compile(
    r"\b(press\w*|push\w*|sweep\w*|wip(?:e|es|ed|ing)|scrub\w*|dust\w*|clean\w*|"
    r"rub\w*|polish\w*|mop\w*|brush\w*|stamp\w*|slid(?:e|es|ing)|iron\w*|"
    r"flatten\w*|smooth\w*|wash\w*)\b", re.IGNORECASE)


def depth_model_present() -> bool:
    return all(os.path.isfile(os.path.join(DEPTH_MODEL_DIR, f)) for f in DEPTH_MODEL_FILES)


def depth_floor(depth, exclude=None, rounds=5):
    """The board's own reading under every pixel: a smooth surface through
    the pixels that are board (not in `exclude`, and not standing out above
    the surface found so far). The model's picture of a flat board is not a
    plane -- it bends towards the edges -- so the floor is followed locally."""
    k = 160.0 / max(depth.shape)
    d = cv2.resize(depth, None, fx=k, fy=k, interpolation=cv2.INTER_AREA).astype(np.float32)
    fixed = None
    if exclude is not None:
        fixed = cv2.resize(exclude, (d.shape[1], d.shape[0]),
                           interpolation=cv2.INTER_NEAREST) > 0
    ok = np.ones(d.shape, np.float32)
    if fixed is not None:
        ok[fixed] = 0.0
    if ok.sum() < 0.05 * ok.size:
        ok[:] = 1.0
        fixed = None
    sigma = 0.07 * max(d.shape)
    floor = np.full(d.shape, float(np.median(d)), np.float32)
    for _ in range(rounds):
        num = cv2.GaussianBlur(d * ok, (0, 0), sigma)
        den = cv2.GaussianBlur(ok, (0, 0), sigma)
        base = float(np.median(d[ok > 0]))
        floor = np.where(den > 0.02, num / np.maximum(den, 0.02), base).astype(np.float32)
        res = d - floor
        spread = float(np.median(np.abs(res[ok > 0] - np.median(res[ok > 0])))) + 1e-6
        new = (res < 2.5 * spread).astype(np.float32)
        if fixed is not None:
            new[fixed] = 0.0
        if new.sum() < 0.1 * new.size:
            break
        ok = new
    return cv2.resize(floor, (depth.shape[1], depth.shape[0]), interpolation=cv2.INTER_CUBIC)


def depth_height_cm(depth, exclude=None):
    """The model's picture as heights above the board, in cm (an estimate:
    DEPTH_GAIN_CM sets the scale)."""
    floor = depth_floor(depth, exclude)
    return (DEPTH_GAIN_CM * (depth - floor) / np.maximum(np.abs(floor), 1e-6)).astype(np.float32)


class DepthReading:
    """The board's heights for one task: `board` is cm above the board,
    DEPTH_CELL_PX pixels a cell, column A / row 1 at the top left."""

    def __init__(self, board, took_s=0.0):
        self.board = board.astype(np.float32)
        self.px = DEPTH_CELL_PX
        self.took_s = took_s
        self.at = time.monotonic()
        self.marks = {}
        self.lines = []
        self.verdict = ""
        self.raw = None       # the model's own picture, on the same cells (Alpha-Flux)
        self.alpha = None     # Alpha-Flux's verdicts, kept for this reading

    def _patch(self, board, cell, inner=0.6):
        c, r = cell
        if not (0 <= c < CONFIG.n_cols and 0 <= r < CONFIG.n_rows):
            return None
        pad = int(round(self.px * (1.0 - inner) / 2.0))
        return board[r * self.px + pad:(r + 1) * self.px - pad,
                     c * self.px + pad:(c + 1) * self.px - pad]

    def stats(self, cell, board=None):
        """(level, relief) of a cell in cm: its middle's median height, and
        how much the height changes across it. None off the board."""
        v = self._patch(self.board if board is None else board, cell)
        if v is None or v.size == 0:
            return None
        return float(np.median(v)), float(np.percentile(v, 90) - np.percentile(v, 10))

    def level_at(self, col_f, row_f, board=None):
        """The height at a point given in cell units (half a cell around it)."""
        b = self.board if board is None else board
        x, y = col_f * self.px, row_f * self.px
        h = self.px // 4
        x0, y0 = int(round(x)) - h, int(round(y)) - h
        v = b[max(0, y0):max(0, y0 + 2 * h), max(0, x0):max(0, x0 + 2 * h)]
        if v.size == 0:
            return None
        return float(np.median(v))

    def without(self, polygon):
        """The heights with one object lifted off: where it lay is taken as
        board (what a held tool leaves behind)."""
        if not polygon:
            return self.board
        b = self.board.copy()
        pts = np.array([[p[0] * self.px, p[1] * self.px] for p in polygon], np.float32)
        mask = np.zeros(b.shape, np.uint8)
        cv2.fillPoly(mask, [np.round(pts).astype(np.int32)], 255)
        mask = cv2.dilate(mask, np.ones((self.px // 2 + 1, self.px // 2 + 1), np.uint8))
        b[mask > 0] = 0.0
        return b


def depth_read_board(frame, grid, contours=(), infer=None):
    """Alpha-Flux's reading of one board photo -> DepthReading. `contours` are
    Vision AI's outlines (camera pixels): they are left out when the board's
    own level is found."""
    t0 = time.time()
    depth = (infer or DEPTH_AI.infer)(frame)
    fh, fw = frame.shape[:2]
    k = DEPTH_WORK_SIDE / float(max(fh, fw))
    w, h = max(8, int(round(fw * k))), max(8, int(round(fh * k)))
    depth = cv2.resize(depth, (w, h), interpolation=cv2.INTER_CUBIC)
    depth = cv2.GaussianBlur(depth, (0, 0), 1.2)
    exclude = np.zeros((h, w), np.uint8)
    for obj in contours or ():
        try:
            cv2.drawContours(exclude, [np.round(np.asarray(c, np.float32) * k).astype(np.int32)
                                       for c in obj], -1, 255, -1)
        except Exception:
            continue
    x0, y0, x1, y1 = [v * k for v in grid.box]
    if exclude.any():
        exclude = cv2.dilate(exclude, np.ones((9, 9), np.uint8))
        # Outside the grid is not board either (the frame, the table edge).
        out = np.full((h, w), 255, np.uint8)
        out[max(0, int(y0)):int(math.ceil(y1)), max(0, int(x0)):int(math.ceil(x1))] = 0
        exclude |= out
    height = depth_height_cm(depth, exclude if exclude.any() else None)
    size = (CONFIG.n_cols * DEPTH_CELL_PX, CONFIG.n_rows * DEPTH_CELL_PX)
    M = np.float32([[(x1 - x0) / size[0], 0, x0], [0, (y1 - y0) / size[1], y0]])
    board = cv2.warpAffine(height, M, size, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                           borderMode=cv2.BORDER_REPLICATE)
    top = float(np.percentile(board, 99.5))
    if top > DEPTH_TOP_CM:
        board = board * (DEPTH_TOP_CM / top)
    reading = DepthReading(board, time.time() - t0)
    reading.raw = cv2.warpAffine(depth, M, size, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                 borderMode=cv2.BORDER_REPLICATE)
    return reading


def task_may_press(task) -> bool:
    """Whether a task's words point at pressed work (so Alpha-Flux can look
    while the plan is still being written). The plan itself decides."""
    return bool(DEPTH_PRESS_WORDS_RE.search(str(task or ""))) or is_sweep_task(task)


def depth_grade(relief, step=0.0, limit=None) -> str:
    """Alpha-Flux's only verdict on a cell (user, 2026-12-01: "only take values
    if like flat or not or how much incline, little or too much"): "flat",
    "little" (a little incline) or "too much". The model's heights have no
    dependable scale, so no height is ever reported as a number."""
    limit = DEPTH_INCLINE_CM if limit is None else limit
    worst = max(abs(relief), abs(step))
    return "flat" if worst <= DEPTH_FLAT_CM else "little" if worst <= limit else "too much"


def _flat_level(even, every):
    """The level of a surface's flat part: the level most of its even cells
    share (within DEPTH_FLAT_CM), so a few fringe cells at an object's edge,
    which lie on the board, do not pass for its top. Without an even cell,
    the middle level of all of them."""
    if not even:
        return float(np.median(every)) if every else 0.0
    best = max(even, key=lambda v: (sum(1 for w in even if abs(w - v) <= DEPTH_FLAT_CM), v))
    return float(np.median([w for w in even if abs(w - best) <= DEPTH_FLAT_CM]))


def task_tool_names(task, objects) -> set:
    """The objects a task holds to work with ("dust the plate using the
    sponge", "wipe it with the cloth", "via the brush"): the surface is what
    is pressed ON, the tool need not be flat (user, 2026-12-06)."""
    out = set()
    for o in objects or ():
        name = str(o.get("name") or "").strip().lower()
        if name and re.search(r"\b(?:with|using|use|via|by|holding)\s+(?:the\s+|a\s+|an\s+|my\s+)?"
                              + re.escape(name) + r"\b", task or "", re.I):
            out.add(name)
    return out


def depth_grades_text(reading, objects, task="") -> str:
    """The SURFACE GRADES block for the planner's input: each object's cells
    as FLAT, A LITTLE INCLINE or TOO MUCH INCLINE (never a height). A cell
    is graded by how much it changes across itself and how far it is from
    the level of the object's own flat part. "" with nothing to grade."""
    lines = []
    tools = task_tool_names(task, objects)
    try:
        verdicts = alpha_flux_verdicts(reading, objects)
    except Exception as e:
        verdicts = []
        print(f"[alpha-flux] could not judge the objects ({e})")
    for o in objects or ():
        cells = [c for c in (parse_coordinate(t) for t in _touch_cells(o)) if c is not None]
        if not cells and o.get("polygon"):
            cells = list(polygon_to_cells(o["polygon"])[1])
        stats = {c: reading.stats(c) for c in cells}
        stats = {c: st for c, st in stats.items() if st is not None}
        if not stats:
            continue
        # Alpha-Flux: a FLAT object's cells are graded against the plane of
        # its own top (a tilted but even top is flat); any other object's
        # against the level of its flat part. Its rim is not graded.
        v = alpha_flux_verdict_of(verdicts, o)
        if v is not None and v["flat"]:
            levels = alpha_flux_plane_levels(stats)
        else:
            level = _flat_level([st[0] for st in stats.values() if st[1] <= DEPTH_FLAT_CM],
                                [st[0] for st in stats.values()])
            levels = {c: level for c in stats}
        edge = alpha_flux_edge_cells(stats)
        groups = {"flat": [], "little": [], "too much": [], "edge": []}
        for c, (lvl, relief) in stats.items():
            if c in edge:
                groups["edge"].append(c)
            else:
                groups[depth_grade(relief, lvl - levels[c])].append(c)
        parts = [f"{label}: {compact_cells(groups[key])}"
                 for key, label in (("flat", "FLAT"), ("little", "A LITTLE INCLINE"),
                                    ("too much", "TOO MUCH INCLINE"),
                                    ("edge", "EDGE (its rim, not graded)")) if groups[key]]
        if v is not None:
            sh = v.get("share") or {}
            if sh:
                parts.append(f"PIXELS: {sh.get('flat', 0) * 100:.0f}% flat, "
                             f"{sh.get('slight', 0) * 100:.0f}% slightly not flat, "
                             f"{sh.get('not flat', 0) * 100:.0f}% not flat")
            if str(o.get("name") or "").strip().lower() in tools:
                parts.append(f"{ALPHA_FLUX_NAME}: THE TOOL in this task (held to press "
                             f"with) - its own flatness does not matter, use it")
            else:
                parts.append(f"{ALPHA_FLUX_NAME}: {v['word']}")
        lines.append(f"- {o.get('name')} (CENTER {o.get('center')}): " + "; ".join(parts))
    if not lines:
        return ""
    return ("SURFACE GRADES (Alpha-Flux, from the top camera; the bare board around the "
            "objects is flat). USE THESE ONLY FOR PRESSING: they say where a press "
            "(press, press hard, stamp, push down, flatten on) may land - on FLAT or A "
            "LITTLE INCLINE cells, never on an object Alpha-Flux calls NOT FLAT, and "
            "on a vessel only on its inner base. For "
            "every step that does not press (pick up, move, place, open, pour...) ignore "
            "them completely; never change, refuse or add a step because of them, and "
            "never press just because a surface is flat:\n" + "\n".join(lines))


# ---------------------------------------------------------------- Alpha-Flux
# Alpha-Flux (user, 2026-12-04/05): HOS X's own press-suitability model. It
# grades a board photo (or one task's Alpha-Flux reading) as xy1.py does: the
# board's tilt is taken out, and an object is FLAT when the top of its middle
# rises less than ALPHA_FLUX_RELIEF of its own height above its middle level
# (a gentle tilt of the whole top taken out first; a steep one is a slope).
# Every object gets its own verdict -- FLAT - PRESS OK or NOT FLAT - NO PRESS
# (a vessel: press on its inner base) -- and its cells are graded against its
# OWN surface (a tilted but even top is flat; its rim, the edge cells, is not
# counted). The planner gets the verdicts in SURFACE GRADES and the height
# check refuses a press on a NOT FLAT object. Other Tools > Alpha-Flux
# (Cmd+J), or `S(x)-SRC.py --alpha-flux [image]`, opens its window.
ALPHA_FLUX_NAME = "Alpha-Flux"


ALPHA_FLUX_RELIEF = 0.07          # xy1.py's test


# A top whose own plane rises this share of its height across it is a slope,
# not a flat top. Measured 2026-12-05 on the user's book + cloth photo: the
# flat book 0.04 (photo) and 0.21 (in HOS X, Vision AI's outline), the cloth
# 0.35 and 0.52, a dustpan-like ramp 1.8.
ALPHA_FLUX_MAX_TILT = 0.30


ALPHA_FLUX_EDGE_PX = 7            # the rim left out of an object's middle (at the reference size)


ALPHA_FLUX_REF_SIDE = 1400        # pictures are judged at this long side


ALPHA_FLUX_OK = "FLAT - PRESS OK"


ALPHA_FLUX_NO = "NOT FLAT - NO PRESS"


ALPHA_FLUX_VESSEL = "VESSEL - PRESS ON ITS INNER BASE"


ALPHA_FLUX_VESSEL_RE = re.compile(
    r"\b(?:plates?|platters?|saucers?|dish(?:es)?|trays?|bowls?|dustpans?|pans?|pots?|"
    r"boxe?s?|baskets?|containers?|bins?|cups?|mugs?|buckets?|basins?|tubs?)\b", re.I)


def alpha_flux_flatness(depth, masks):
    """Alpha-Flux's verdict on each mask of one depth picture (any scale:
    bigger = nearer the camera, or heights) -> [{"flat", "relief", "tilt",
    "inside"}]. The board's tilt -- the plane through everything that is not
    an object -- is taken out. An object's middle (its rim left out) is then
    FLAT when, once the plane of its own top is taken out too, its 97th
    percentile is less than ALPHA_FLUX_RELIEF of its median height above its
    median, and that plane rises less than ALPHA_FLUX_MAX_TILT of its height
    across it (a ramp is not flat; a flat top the camera sees tilted is).
    `inside` is the point deepest inside the mask (for its label), in the
    picture's own pixels. The picture is judged at ALPHA_FLUX_REF_SIDE."""
    depth = np.asarray(depth, np.float32)
    h0, w0 = depth.shape[:2]
    f = ALPHA_FLUX_REF_SIDE / float(max(h0, w0))
    if abs(f - 1.0) > 0.02:
        size = (max(8, int(round(w0 * f))), max(8, int(round(h0 * f))))
        depth = cv2.resize(depth, size, interpolation=cv2.INTER_CUBIC)
        masks = [cv2.resize(m, size, interpolation=cv2.INTER_NEAREST) for m in masks]
    else:
        f = 1.0
    h, w = depth.shape
    allm = np.zeros((h, w), np.uint8)
    for m in masks:
        allm |= m
    ys, xs = np.where(cv2.dilate(allm, np.ones((25, 25), np.uint8)) == 0)
    if len(xs) < 100:
        height = depth - float(depth.min())
    else:
        step = max(1, len(xs) // 20000)
        xs, ys = xs[::step], ys[::step]
        A0 = np.c_[xs, ys, np.ones_like(xs)].astype(np.float32)
        z0 = depth[ys, xs]
        keep = np.ones(len(z0), bool)
        for _ in range(5):          # rails, the room, anything not board: dropped
            coef = np.linalg.lstsq(A0[keep], z0[keep], rcond=None)[0]
            r0 = z0 - A0 @ coef
            mad = float(np.median(np.abs(r0[keep] - np.median(r0[keep])))) * 1.4826 + 1e-9
            nk = np.abs(r0) < 2.5 * mad
            if nk.sum() < 100:
                break
            keep = nk
        gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
        height = depth - (coef[0] * gx + coef[1] * gy + coef[2])
    height = cv2.GaussianBlur(height, (0, 0), 3)
    k = np.ones((2 * ALPHA_FLUX_EDGE_PX + 1, 2 * ALPHA_FLUX_EDGE_PX + 1), np.uint8)
    # a pixel is flat when its small neighbourhood is level, whatever its
    # height (a plate's floor and rim are both flat; the slope between is not)
    hs = cv2.GaussianBlur(height, (0, 0), 6)
    slope = np.hypot(cv2.Sobel(hs, cv2.CV_32F, 1, 0, ksize=3),
                     cv2.Sobel(hs, cv2.CV_32F, 0, 1, ksize=3)) / 8.0 * 9
    out = []
    for m in masks:
        if cv2.countNonZero(m) == 0:
            out.append({"flat": True, "relief": 0.0, "inside": (0.0, 0.0),
                        "share": {"flat": 1.0, "slight": 0.0, "not flat": 0.0}})
            continue
        core = cv2.erode(m, k)
        if cv2.countNonZero(core) < 50:
            core = m
        yy, xx = np.where(core > 0)
        v = height[yy, xx]
        base = max(abs(float(np.percentile(v, 50))), 1e-6)
        # The top's own gentle tilt is not unevenness (the camera's angle
        # tilts a flat book's top in the model's picture): the plane through
        # the middle is taken out, and its rise across the object is `tilt`.
        A = np.c_[xx, yy, np.ones_like(xx)].astype(np.float32)
        s = max(1, len(v) // 50000)
        plane = A @ np.linalg.lstsq(A[::s], v[::s], rcond=None)[0]
        tilt = float((np.percentile(plane, 97) - np.percentile(plane, 3)) / base)
        res = v - plane
        relief = float((np.percentile(res, 97) - np.percentile(res, 50)) / base)
        _, _, _, inside = cv2.minMaxLoc(cv2.distanceTransform(m, cv2.DIST_L2, 5))
        px_m = cv2.erode(m, np.ones((7, 7), np.uint8))
        py_, pxx_ = np.where(px_m > 0)
        hv = slope[py_, pxx_] / base if len(pxx_) else np.zeros(1)
        share = {"flat": float((hv < ALPHA_FLUX_RELIEF).mean()),
                 "not flat": float((hv >= 0.10).mean())}
        share["slight"] = max(0.0, 1.0 - share["flat"] - share["not flat"])
        out.append({"flat": relief < ALPHA_FLUX_RELIEF and tilt < ALPHA_FLUX_MAX_TILT,
                    "relief": relief, "tilt": tilt, "share": share,
                    "inside": (inside[0] / f, inside[1] / f)})
    return out


def alpha_flux_is_vessel(o) -> bool:
    """A plate, tray, bowl, dustpan ... : not flat by design; its pressed work
    goes on its inner base (the plate rule), so Alpha-Flux never refuses it."""
    if is_plate(o):
        return True
    aka = o.get("aka") or []
    aka = [aka] if isinstance(aka, str) else list(aka)
    return any(ALPHA_FLUX_VESSEL_RE.search(str(n or ""))
               for n in [o.get("name")] + aka)


def alpha_flux_verdicts(reading, objects):
    """Alpha-Flux's verdict on each of Vision AI's objects for one Alpha-Flux
    reading -> [{"obj", "name", "center", "flat", "relief", "tilt", "vessel", "word",
    "inside"}] (inside: cell units). Judged on the model's own picture of the
    board (DepthReading.raw; the heights when there is none). Kept on the
    reading, so the planner's grades and the height check agree."""
    objs = [o for o in (objects or ()) if o.get("polygon") and len(o["polygon"]) >= 3]
    key = tuple((id(o), str(o.get("name")), str(o.get("center"))) for o in objs)
    cached = getattr(reading, "alpha", None)
    if cached is not None and cached[0] == key:
        return cached[1]
    raw = getattr(reading, "raw", None)
    raw = reading.board if raw is None else raw
    px = float(reading.px)
    masks, owners = [], []
    for o in objs:
        m = np.zeros(raw.shape[:2], np.uint8)
        try:
            pts = np.round(np.asarray(o["polygon"], np.float32) * px).astype(np.int32)
            cv2.fillPoly(m, [pts], 255)
        except Exception:
            continue
        if cv2.countNonZero(m) < 4:
            continue
        masks.append(m)
        owners.append(o)
    out = []
    if masks:
        for o, res in zip(owners, alpha_flux_flatness(raw, masks)):
            vessel = alpha_flux_is_vessel(o)
            word = ALPHA_FLUX_OK if res["flat"] else ALPHA_FLUX_VESSEL if vessel else ALPHA_FLUX_NO
            out.append({"obj": o, "name": str(o.get("name") or "object"),
                        "center": o.get("center"), "flat": bool(res["flat"]),
                        "relief": res["relief"], "tilt": res.get("tilt", 0.0),
                        "share": res.get("share"), "vessel": vessel, "word": word,
                        "inside": (res["inside"][0] / px, res["inside"][1] / px)})
    try:
        reading.alpha = (key, out)
    except Exception:
        pass
    return out


def alpha_flux_verdict_of(verdicts, o):
    return next((v for v in verdicts or () if v["obj"] is o), None)


def alpha_flux_summary(verdicts) -> str:
    """One chat line: every object's verdict, left to right."""
    if not verdicts:
        return ""
    vs = sorted(verdicts, key=lambda v: v["inside"][0])
    return (f"{ALPHA_FLUX_NAME}: "
            + "; ".join(f"{v['name']} {v['word']}" for v in vs))


def alpha_flux_edge_cells(cells) -> set:
    """An area's edge: its cells with a side neighbour outside it. Empty when
    every cell is an edge (a small object is graded whole)."""
    cells = set(cells)
    edge = {(c, r) for c, r in cells
            if any((c + dc, r + dr) not in cells
                   for dc, dr in ((1, 0), (-1, 0), (0, 1), (0, -1)))}
    return set() if edge == cells else edge


def alpha_flux_plane_levels(stats, cells=None):
    """Each cell's level on the plane through an object's own cells (outliers
    dropped, three rounds): a tilted but even top is flat against it.
    stats: {cell: (level, relief)}. -> {cell: level}."""
    members = [c for c in (cells if cells is not None else stats) if stats.get(c) is not None]
    if len(members) < 3:
        lvl = _flat_level([stats[c][0] for c in members if stats[c][1] <= DEPTH_FLAT_CM],
                          [stats[c][0] for c in members])
        return {c: lvl for c in members}
    A = np.array([[c, r, 1.0] for c, r in members])
    z = np.array([stats[m][0] for m in members])
    keep = np.ones(len(members), bool)
    coef = np.linalg.lstsq(A, z, rcond=None)[0]
    for _ in range(3):
        if keep.sum() < 3:
            break
        coef = np.linalg.lstsq(A[keep], z[keep], rcond=None)[0]
        res = z - A @ coef
        spread = max(DEPTH_FLAT_CM, 1.5 * float(np.median(np.abs(res[keep]))))
        keep = np.abs(res) <= spread
    return {m: float(A[i] @ coef) for i, m in enumerate(members)}


# ========================== END EXTRACTED FROM HOS X ==========================
#
# New glue for the standalone tool: the OpenAI call, a minimal FastSAM step,
# one naming call, the planner input/call (same order and text as HOS X's
# AIJob._run), the CLI and a small window.

class ModelError(RuntimeError):
    pass


API_TIMEOUT_S = 90.0
API_RETRIES = 3
API_BACKOFF_S = 1.6
FASTSAM_IMGSZ = 640


def resolve_api_key() -> str:
    """As HOS X: openai.txt in the data folder first, then OPENAI_API_KEY."""
    return read_key_file(OPENAI_KEY_FILE) or os.environ.get("OPENAI_API_KEY", "").strip()


def make_client():
    key = resolve_api_key()
    if not key:
        raise ModelError(f"No OpenAI key: put it in {OPENAI_KEY_FILE} or in the "
                         "OPENAI_API_KEY environment variable.")
    from openai import OpenAI
    return OpenAI(api_key=key, timeout=API_TIMEOUT_S, max_retries=0)


CALLS_MADE = []


def call_model(client, *, model, messages, max_tokens, stage="request", reasoning=None):
    """One chat completion (OpenAI): reasoning effort with fall-back to the
    next value a model refuses, transport faults retried (as HOS X)."""
    efforts = [reasoning] if isinstance(reasoning, str) else list(reasoning or ())
    last = None
    for attempt in range(1, API_RETRIES + 1):
        kwargs = {"reasoning_effort": efforts[0]} if efforts else {}
        try:
            t0 = time.time()
            CALLS_MADE.append(stage)
            resp = client.chat.completions.create(
                model=model, messages=messages, max_completion_tokens=max_tokens, **kwargs)
            text = (resp.choices[0].message.content or "").strip()
            print(f"[timing] {stage} ({model}) took {time.time() - t0:.1f} s")
            if not text:
                raise ModelError(f"{stage}: empty reply "
                                 f"(finish_reason={resp.choices[0].finish_reason})")
            return text
        except ModelError:
            raise
        except Exception as e:
            low = str(e).lower()
            if efforts and "reasoning" in low and ("unsupported" in low or "invalid" in low):
                efforts.pop(0)
                continue
            status = getattr(e, "status_code", None)
            if status is not None and status < 500 and status != 429:
                raise ModelError(f"{stage} failed: {e}")
            last = e
            time.sleep(API_BACKOFF_S ** attempt)
    raise ModelError(f"{stage} failed after {API_RETRIES} tries: {last}")


# ---------------------------------------------------------------- models

def set_data_dir(path):
    """Point every data-folder path (key file, models) at `path`."""
    global DATA_DIR, OPENAI_KEY_FILE, DEPTH_AI_DIR, DEPTH_MODEL_DIR
    DATA_DIR = os.path.abspath(path)
    OPENAI_KEY_FILE = os.path.join(DATA_DIR, "openai.txt")
    DEPTH_AI_DIR = (os.environ.get("HOSX_DEPTH_AI_DIR", "").strip()
                    or os.path.join(DATA_DIR, "Depth AI"))
    DEPTH_MODEL_DIR = os.path.join(DEPTH_AI_DIR, "Depth-Anything-V2-Base-hf")


def ensure_fastsam(weights):
    """The FastSAM weights path; downloaded there (ultralytics' own release
    file "FastSAM-s.pt") the first time when the file is missing."""
    if os.path.isfile(weights):
        return weights
    print(f"[vision] FastSAM weights not found - downloading FastSAM-s.pt to {weights} (one time)")
    os.makedirs(os.path.dirname(os.path.abspath(weights)) or ".", exist_ok=True)
    from ultralytics.utils.downloads import attempt_download_asset
    target = (weights if os.path.basename(weights) == "FastSAM-s.pt"
              else os.path.join(os.path.dirname(os.path.abspath(weights)), "FastSAM-s.pt"))
    got = str(attempt_download_asset(target))
    if os.path.abspath(got) != os.path.abspath(weights):
        import shutil
        shutil.move(got, weights)
    if not os.path.isfile(weights):
        raise ModelError(f"Could not download FastSAM-s.pt to {weights}")
    return weights


class DepthModel:
    """Alpha-Flux's depth model (Depth Anything V2 Base) in this process: read
    from <data>/Depth AI/Depth-Anything-V2-Base-hf, downloaded there from
    Hugging Face the first time (as HOS X's depth worker does)."""

    def __init__(self):
        self.box = None

    def _open(self):
        model_dir = DEPTH_MODEL_DIR
        if not all(os.path.isfile(os.path.join(model_dir, f)) for f in DEPTH_MODEL_FILES):
            print(f"[alpha-flux] depth model not found - downloading {DEPTH_MODEL_ID} "
                  f"to {model_dir} (one time, about 400 MB)")
            from huggingface_hub import snapshot_download
            os.makedirs(model_dir, exist_ok=True)
            snapshot_download(DEPTH_MODEL_ID, local_dir=model_dir,
                              allow_patterns=list(DEPTH_MODEL_FILES))
        os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
        import torch
        from transformers import AutoImageProcessor, AutoModelForDepthEstimation
        processor = AutoImageProcessor.from_pretrained(model_dir, local_files_only=True)
        model = AutoModelForDepthEstimation.from_pretrained(
            model_dir, local_files_only=True).eval()
        device = "mps" if torch.backends.mps.is_available() else "cpu"
        model.to(device)
        self.box = {"torch": torch, "processor": processor, "model": model, "device": device}
        print(f"[alpha-flux] {DEPTH_MODEL_NAME} ready on {device}")

    def infer(self, bgr):
        """The model's raw picture of `bgr` (bigger = nearer), as HOS X."""
        if self.box is None:
            self._open()
        from PIL import Image
        b = self.box
        h, w = bgr.shape[:2]
        k = min(1.0, DEPTH_MAX_SIDE / float(max(h, w)))
        if k < 1.0:
            bgr = cv2.resize(bgr, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA)
        rgb = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
        for _ in range(2):
            try:
                inputs = b["processor"](images=rgb, return_tensors="pt").to(b["device"])
                with b["torch"].no_grad():
                    out = b["model"](**inputs).predicted_depth
                return out.squeeze().float().cpu().numpy().astype(np.float32)
            except Exception:
                if b["device"] == "cpu":
                    raise
                b["device"] = "cpu"
                b["model"].to("cpu")


DEPTH_MODEL_ID = "depth-anything/Depth-Anything-V2-Base-hf"
DEPTH_MODEL_NAME = "Depth Anything V2 Base"
DEPTH_MAX_SIDE = 1036
DEPTH_AI = DepthModel()


def surface_grades(frame, grid, outlines, objects, task):
    """HOS X's SURFACE GRADES block for this picture ("" when Alpha-Flux
    cannot run). HOS X runs Alpha-Flux after Vision AI on every task."""
    try:
        t0 = time.time()
        reading = depth_read_board(frame, grid, outlines or (), infer=DEPTH_AI.infer)
        print(f"[alpha-flux] heights measured in {time.time() - t0:.1f} s")
        grades = depth_grades_text(reading, objects, task)
        af = alpha_flux_summary((getattr(reading, "alpha", None) or (None, []))[1])
        if af:
            print(f"[alpha-flux] {af}")
        return grades
    except Exception as e:
        print(f"[alpha-flux] could not grade the surfaces ({e}) - planner works without them")
        return ""


# ---------------------------------------------------------------- Vision AI

def fastsam_outlines(frame, weights):
    """FastSAM's outlines on the whole picture: one list of contours (picture
    pixels) per object, with HOS X's conf / iou / max-area and its board
    filter (keep_on_board). HOS X runs the same network through Core ML;
    here it runs through ultralytics."""
    from ultralytics import FastSAM
    h, w = frame.shape[:2]
    weights = ensure_fastsam(weights)
    model = FastSAM(weights)
    res = model(frame, imgsz=FASTSAM_IMGSZ, conf=VISION_CONF, iou=VISION_IOU,
                retina_masks=True, verbose=False)[0]
    objects = []
    if res.masks is not None:
        for m in res.masks.data.cpu().numpy():
            m = (m > 0.5).astype(np.uint8)
            if m.shape != (h, w):
                m = cv2.resize(m, (w, h), interpolation=cv2.INTER_NEAREST)
            ys, xs = np.nonzero(m)
            if not len(xs) or (np.ptp(xs) + 1) * (np.ptp(ys) + 1) > VISION_MAX_AREA * w * h:
                continue
            cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            cs = [c for c in cs if cv2.contourArea(c) > 4]
            if cs:
                objects.append(cs)
    return keep_on_board(objects, [0, 0, w, h])


class Names:
    """What planner_objects reads from HOS X's ObjectNamer."""

    def __init__(self):
        self.names, self.info, self.asked, self.left_out = {}, {}, set(), {}


def name_outlines(client, frame, objects, ids, box, offline=False):
    """One naming call, as HOS X's ObjectNamer._prepare/_run with every
    outline pending. Offline: "object N" for every outline, no call."""
    namer = Names()
    if offline:
        for n, tid in enumerate(ids, 1):
            namer.names[tid] = f"object {n}"
            namer.info[tid] = {"color": "", "desc": "", "robot": False,
                               "loose": False, "thing": ""}
        return namer
    full = find_parents(objects)
    pending = list(range(len(objects)))
    part_of = [None if full[i] is None else str(full[i] + 1) for i in pending]
    images = naming_images(frame, objects, full, box,
                           is_part=[p is not None for p in full], max_side=NAMING_MAX_SIDE)
    try:
        facts = outline_facts({"frame": frame, "objects": objects, "box": box},
                              pending, colour=False)
    except Exception as e:
        print(f"[vision] no measured sizes for naming: {e}")
        facts = []
    prompt = naming_prompt_fast(len(pending), part_of, VISION_SCENE_HINT, facts)
    content = [{"type": "text", "text": prompt}] + [
        {"type": "image_url", "image_url": {
            "url": "data:image/jpeg;base64," + base64.b64encode(j).decode(),
            "detail": "high"}} for j in images]
    text = call_model(client, model=NAMER_MODEL, max_tokens=NAMER_MAX_TOKENS,
                      stage="Naming", reasoning=NAMER_REASONING,
                      messages=[{"role": "user", "content": content}])
    got = parse_naming_reply(text, len(ids))
    for n, entry in got.items():
        tid = ids[n - 1]
        namer.info[tid] = {k: entry.get(k, "") for k in
                           ("color", "desc", "robot", "loose", "thing")}
        namer.names[tid] = entry["name"]
    namer.asked.update(ids)
    print(f"[vision] named {len(got)} of {len(ids)}: "
          + ", ".join(namer.names[ids[n - 1]] for n in sorted(got)))
    return namer


def read_board(frame, client=None, offline=False, weights=None):
    """(objects, grid): the planner's object list for the whole picture, as
    AIJob._read_board_now + the post-processing at the top of AIJob._run."""
    fh, fw = frame.shape[:2]
    box = [0.0, 0.0, float(fw), float(fh)]
    grid = Grid(fw, fh, box, square_cells=False)
    t0 = time.time()
    outlines = fastsam_outlines(frame, weights)
    print(f"[vision] FastSAM: {len(outlines)} outline(s) in {time.time() - t0:.1f} s")
    if not outlines:
        raise ModelError("Vision AI found no objects in the picture.")
    ids = list(range(1, len(outlines) + 1))
    snap = {"frame": frame, "box": box, "objects": outlines, "ids": ids,
            "parents": find_parents(outlines)}
    namer = name_outlines(client, frame, outlines, ids, box, offline=offline)
    objects = planner_objects(snap, namer, grid)
    if not objects:
        raise ModelError("Vision AI found no objects to work with.")
    read_board.last_outlines = outlines
    return objects, grid


def finish_objects(objects, task, history=""):
    """The object post-processing AIJob._run does before planning."""
    resolve_overlaps(objects)
    disambiguate_names(objects)
    effective_task = (task if is_fold_task(task) or not is_fold_task(history)
                      else f"{task} (fold, per: {history})")
    if is_fold_task(effective_task):
        objects = add_cloth_corners(objects)
    objects = add_derived_parts(objects, fold=is_fold_task(effective_task))
    add_contact_notes(objects)
    return objects, effective_task


def planner_input(objects, task, history="", effective_task=None, grid=None, grades=""):
    """(system, user, sweep): the planner's messages, built in the same order
    and with the same blocks as AIJob._run, including Alpha-Flux's SURFACE
    GRADES (`grades`). Left out (they need HOS X's live robot state): OUT OF
    REACH, saved lessons."""
    effective_task = effective_task or task
    history_note = f"CONVERSATION SO FAR:\n{history}\n\n" if history else ""
    recipes = ""
    if is_fold_task(task) or is_fold_task(history):
        try:
            recipes = fold_recipe_text(objects, grid)
        except Exception as e:
            print(f"[fold] recipe failed ({e}) - planner works from parts")
    sweep = None
    if is_sweep_task(task):
        try:
            sweep = sweep_recipe(objects)
        except Exception as e:
            print(f"[sweep] recipe failed ({e}) - planner works from the shapes")
        if sweep and sweep.get("lines"):
            recipes = (recipes + "\n\n" if recipes else "") + sweep_recipe_text(sweep)
    plate_note = plate_contact_text(objects, effective_task)
    if plate_note:
        recipes = (recipes + "\n\n" if recipes else "") + plate_note
    try:
        dust_note = dust_area_text(objects, effective_task)
    except Exception as e:
        dust_note = ""
        print(f"[dust] area failed ({e}) - planner works from TOUCHES")
    if dust_note:
        recipes = (recipes + "\n\n" if recipes else "") + dust_note
    if grades:
        recipes = (recipes + "\n\n" if recipes else "") + grades
    if planner_prompt_kind(task, history) == "full":
        try:
            place = placement_recipe_text(objects, placement_task_text(task, history))
        except Exception as e:
            place = ""
            print(f"[placement] failed ({e}) - planner works from EDGES")
        if place:
            recipes = (recipes + "\n\n" if recipes else "") + place
    kind_note = task_kind_note(task, objects)
    kind_note = f"{kind_note}\n\n" if kind_note else ""
    user = (f"{history_note}"
            f"OBJECT LIST:\n{object_list_text(objects)}\n\n"
            + kind_note
            + (f"{recipes}\n\n" if recipes else "")
            + f"Task: {task}")
    system = build_planner_system(planner_prompt_kind(task, history))
    return system, user, sweep


def plan_task(objects, task, client, model=None, effort=None, history="", grid=None,
              grades=""):
    """The planner call(s) of AIJob._run: the plan (one retry without actions)."""
    model = model or PLANNER_MODEL
    effort = effort or PLANNER_EFFORT
    objects, eff = finish_objects(objects, task, history)
    system, user, sweep = planner_input(objects, task, history, eff, grid, grades)
    recipe_plan = recipe_is_the_plan(sweep, task, history)
    if recipe_plan:
        print("[sweep] the recipe is the whole plan - the planner was not called")
        return recipe_plan, objects, user
    plan = call_model(client, model=model, max_tokens=PLANNER_MAX_TOKENS,
                      stage="Planner", reasoning=effort,
                      messages=[{"role": "system", "content": system},
                                {"role": "user", "content": user}])
    if sweep and sweep.get("lines") and not sweep_followed(plan, sweep):
        print("[sweep] the plan's strokes differ from the measured sweep - using the recipe")
        plan = sweep_plan_text(sweep)
    if not has_plan_actions(parse_plan_commands(plan)) and not plan_already_done(plan):
        note = no_action_retry_note(plan)
        print("[planner] no actions - retrying once")
        retry = call_model(client, model=model, max_tokens=PLANNER_MAX_TOKENS,
                           stage="Planner (retry)", reasoning=effort,
                           messages=[{"role": "system", "content": system},
                                     {"role": "user", "content": user},
                                     {"role": "assistant", "content": plan},
                                     {"role": "user", "content": note}])
        if has_plan_actions(parse_plan_commands(retry)) or plan_already_done(retry):
            plan = retry
        elif missing_objects(retry) and not missing_objects(plan):
            plan = retry
    return plan, objects, user


def plan_report(plan) -> str:
    cmds = parse_plan_commands(plan)
    out = ["=== PLAN ===", plan.strip(), "", "=== SUMMARY ===",
           extract_plan_summary(plan) or "(none)", "", "=== PARSED COMMANDS ==="]
    out += [f"{i + 1:3d}. {c}" for i, c in enumerate(cmds)] or ["(no commands)"]
    done = plan_already_done(plan)
    if done:
        out.append(f"(already done: {done})")
    miss = missing_objects(plan)
    if miss:
        out.append("MISSING: " + ", ".join(miss))
    return "\n".join(out)


# ---------------------------------------------------------------- picture

def grab_camera(index):
    cap = cv2.VideoCapture(int(index))
    try:
        frame = None
        for _ in range(10):
            ok, f = cap.read()
            if ok:
                frame = f
        if frame is None:
            raise ModelError(f"Camera {index} gave no picture.")
        return frame
    finally:
        cap.release()


def load_objects_json(path):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    data = data.get("objects", data) if isinstance(data, dict) else data
    objs = []
    for d in data:
        d = dict(d)
        d.setdefault("aka", [])
        d.setdefault("components", [])
        d.setdefault("touches", d.get("center", ""))
        d.setdefault("color", "?")
        d.setdefault("size", "medium")
        d.setdefault("desc", "")
        if d.get("polygon"):
            d["polygon"] = [tuple(p) for p in d["polygon"]]
        objs.append(d)
    return objs


def save_objects_json(objects, path):
    def clean(o):
        if isinstance(o, dict):
            return {k: clean(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [clean(v) for v in o]
        if isinstance(o, (np.integer,)):
            return int(o)
        if isinstance(o, (np.floating,)):
            return float(o)
        return o
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(clean(objects), fh, indent=1)


def draw_overlay(frame, objects, plan=""):
    """The picture with the grid, every object's outline + name, and the
    plan's goto cells numbered in order."""
    img = frame.copy()
    h, w = img.shape[:2]
    cw, ch = w / CONFIG.n_cols, h / CONFIG.n_rows
    for c in range(CONFIG.n_cols + 1):
        cv2.line(img, (int(c * cw), 0), (int(c * cw), h), (255, 255, 255), 1)
    for r in range(CONFIG.n_rows + 1):
        cv2.line(img, (0, int(r * ch)), (w, int(r * ch)), (255, 255, 255), 1)
    fs = max(0.3, min(cw, ch) / 60)
    for c, letter in enumerate(CONFIG.columns):
        cv2.putText(img, letter, (int(c * cw + 2), int(ch * 0.4)),
                    cv2.FONT_HERSHEY_SIMPLEX, fs, (255, 255, 0), 1)
    for r in CONFIG.rows:
        cv2.putText(img, str(r), (2, int(r * ch - 3)),
                    cv2.FONT_HERSHEY_SIMPLEX, fs, (255, 255, 0), 1)
    for o in objects:
        poly = o.get("polygon")
        if poly:
            pts = np.array([(x * cw, y * ch) for x, y in poly], np.int32)
            cv2.polylines(img, [pts], True, (0, 255, 0), 2)
        cell = parse_coordinate(o.get("center", "") or "")
        if cell:
            x, y = int((cell[0] + 0.5) * cw), int((cell[1] + 0.5) * ch)
            label = f"{o['name']} ({o['center']})"
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, fs * 1.4, 1)
            x = max(2, min(x, w - tw - 4))
            cv2.rectangle(img, (x - 2, y - th - 4), (x + tw + 2, y + 3), (0, 0, 0), -1)
            cv2.putText(img, label, (x, y), cv2.FONT_HERSHEY_SIMPLEX, fs * 1.4,
                        (0, 255, 0), 1)
    stops = []
    for cmd in parse_plan_commands(plan or ""):
        m = re.search(r"\b([A-Z])\s*,?\s*(\d{1,2})\b", str(cmd))
        if m and str(cmd).lower().startswith("goto"):
            cell = parse_coordinate(m.group(1) + m.group(2))
            if cell:
                stops.append((int((cell[0] + 0.5) * cw), int((cell[1] + 0.5) * ch)))
    for i, p in enumerate(stops):
        if i:
            cv2.arrowedLine(img, stops[i - 1], p, (0, 0, 255), 2, tipLength=0.08)
        cv2.circle(img, p, max(6, int(min(cw, ch) / 3)), (0, 0, 255), -1)
        cv2.putText(img, str(i + 1), (p[0] - 5, p[1] + 5), cv2.FONT_HERSHEY_SIMPLEX,
                    fs * 1.3, (255, 255, 255), 2)
    return img


# ---------------------------------------------------------------- run

def run(frame, task, objects=None, offline=False, model=None, effort=None,
        weights=None, log=print, alpha_flux=True):
    """(objects, user_input, plan or "") for one picture + task. Alpha-Flux
    (local, no paid call) grades the surfaces when there is a real picture."""
    client = None if offline else make_client()
    fh, fw = frame.shape[:2]
    grid = Grid(fw, fh, [0.0, 0.0, float(fw), float(fh)], square_cells=False)
    outlines = ()
    if objects is None:
        objects, _ = read_board(frame, client, offline=offline, weights=weights)
        outlines = getattr(read_board, "last_outlines", ())
    log("=== OBJECT LIST (Vision AI) ===\n" + object_list_text(objects))
    grades = surface_grades(frame, grid, outlines, objects, task) if alpha_flux else ""
    if offline:
        objs, eff = finish_objects(objects, task)
        system, user, _ = planner_input(objs, task, effective_task=eff, grid=grid,
                                        grades=grades)
        log(f"=== PLANNER SYSTEM PROMPT ({len(system)} chars, kind "
            f"{planner_prompt_kind(task)}, model {model or PLANNER_MODEL}, effort "
            f"{effort or PLANNER_EFFORT}) ===\n{system[:400]}...\n")
        log("=== PLANNER INPUT ===\n" + user)
        return objs, user, ""
    plan, objs, user = plan_task(objects, task, client, model=model, effort=effort, grid=grid,
                                 grades=grades)
    log("=== PLANNER INPUT ===\n" + user)
    log(plan_report(plan))
    return objs, user, plan


def window(frame=None, task="", args=None):
    """A small bench window: pick a picture / camera, type the task, plan."""
    import tkinter as tk
    from tkinter import filedialog, scrolledtext
    from PIL import Image, ImageTk

    root = tk.Tk()
    root.title("HOS X - Task planner (standalone)")
    state = {"frame": frame, "objects": None, "plan": "", "photo": None}
    top = tk.Frame(root)
    top.pack(fill="x", padx=6, pady=6)
    task_var = tk.StringVar(value=task)
    tk.Label(top, text="Task:").pack(side="left")
    tk.Entry(top, textvariable=task_var, width=50).pack(side="left", padx=4)
    offline_var = tk.BooleanVar(value=bool(args and args.dry_run))
    body = tk.Frame(root)
    body.pack(fill="both", expand=True)
    canvas = tk.Label(body)
    canvas.pack(side="left", padx=6, pady=6)
    text = scrolledtext.ScrolledText(body, width=70, height=40, font=("Menlo", 11))
    text.pack(side="left", fill="both", expand=True, padx=6, pady=6)
    status = tk.StringVar(value="Open a picture or grab a camera frame, type a task, press Plan.")
    tk.Label(root, textvariable=status, anchor="w").pack(fill="x", padx=6)

    def show():
        if state["frame"] is None:
            return
        img = draw_overlay(state["frame"], state["objects"] or [], state["plan"])
        h, w = img.shape[:2]
        k = min(1.0, 640 / max(h, w))
        img = cv2.resize(img, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA)
        state["photo"] = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
        canvas.configure(image=state["photo"])

    def say(s):
        root.after(0, lambda: (text.insert("end", s + "\n"), text.see("end")))

    def open_image():
        p = filedialog.askopenfilename(filetypes=[("Pictures", "*.png *.jpg *.jpeg *.bmp")])
        if p:
            state.update(frame=cv2.imread(p), objects=None, plan="")
            show()

    def camera():
        try:
            state.update(frame=grab_camera(args.camera if args and args.camera is not None else 0),
                         objects=None, plan="")
            show()
        except Exception as e:
            status.set(str(e))

    def plan():
        if state["frame"] is None and state["objects"] is None:
            status.set("No picture yet.")
            return
        t = task_var.get().strip()
        if not t:
            status.set("Type a task first.")
            return
        text.delete("1.0", "end")
        status.set("Working..." + (" (dry run, no calls)" if offline_var.get() else ""))

        def work():
            try:
                objs, _, p = run(state["frame"], t, objects=state.get("given"),
                                 offline=offline_var.get(),
                                 model=args.model if args else None,
                                 effort=args.effort if args else None,
                                 weights=args.weights if args else None, log=say,
                                 alpha_flux=not (args and args.no_alpha_flux))
                state.update(objects=objs, plan=p)
                root.after(0, show)
                root.after(0, lambda: status.set("Done." if p else "Dry run done."))
            except Exception as e:
                msg = str(e)
                root.after(0, lambda: status.set(f"Error: {msg}"))
        threading.Thread(target=work, daemon=True).start()

    tk.Button(top, text="Open picture...", command=open_image).pack(side="left")
    tk.Button(top, text="Camera", command=camera).pack(side="left")
    tk.Checkbutton(top, text="Dry run", variable=offline_var).pack(side="left")
    tk.Button(top, text="Plan", command=plan).pack(side="left", padx=4)
    if args and args.objects:
        state["given"] = load_objects_json(args.objects)
        state["objects"] = state["given"]
    show()
    root.lift()
    root.attributes("-topmost", True)               # come to the front once
    root.after(600, lambda: root.attributes("-topmost", False))
    if task and (state["frame"] is not None or state["objects"] is not None):
        root.after(300, plan)       # a picture and a task given: plan straight away
    if args and args.close_after:
        root.after(int(args.close_after * 1000), root.destroy)
    root.mainloop()


def main(argv=None):
    global OPENAI_KEY_FILE
    ap = argparse.ArgumentParser(description="HOS X task planner (standalone).")
    ap.add_argument("--image", help="picture of the board (the whole picture is the board)")
    ap.add_argument("--camera", type=int, help="grab one frame from camera N")
    ap.add_argument("--task", default="", help="the task, in plain words")
    ap.add_argument("--objects", help="object list JSON instead of Vision AI + naming")
    ap.add_argument("--dry-run", "--offline", dest="dry_run", action="store_true",
                    help="no paid calls: print the exact planner input")
    ap.add_argument("--no-window", action="store_true", help="print only, no window")
    ap.add_argument("--out", help="write the plan (and PLAN.png, PLAN.objects.json)")
    ap.add_argument("--grid", default=f"{DEFAULT_N_COLS}x{DEFAULT_N_ROWS}",
                    help="COLSxROWS (HOS X default 20x20)")
    ap.add_argument("--model", default=None, help=f"planner model (default {PLANNER_MODEL})")
    ap.add_argument("--effort", default=None, help=f"reasoning effort (default {PLANNER_EFFORT})")
    ap.add_argument("--data-dir", help="the S1-data folder (models, openai.txt)")
    ap.add_argument("--weights", help="FastSAM weights (default <data>/Vision AI/FastSAM-s.pt)")
    ap.add_argument("--key-file", help="read the OpenAI key from this file instead")
    ap.add_argument("--no-alpha-flux", action="store_true",
                    help="skip Alpha-Flux (no SURFACE GRADES block)")
    ap.add_argument("--close-after", type=float, default=0,
                    help="close the window after N seconds (for tests)")
    args = ap.parse_args(argv)

    if args.data_dir:
        set_data_dir(args.data_dir)
    if args.key_file:
        OPENAI_KEY_FILE = os.path.abspath(args.key_file)
    args.weights = args.weights or os.path.join(DATA_DIR, "Vision AI", "FastSAM-s.pt")
    m = re.fullmatch(r"(\d+)\s*[xX]\s*(\d+)", args.grid.strip())
    if not m:
        ap.error("--grid wants COLSxROWS, e.g. 20x20")
    CONFIG.n_cols, CONFIG.n_rows = min(26, int(m.group(1))), int(m.group(2))

    frame = None
    if args.image:
        frame = cv2.imread(args.image)
        if frame is None:
            ap.error(f"cannot read {args.image}")
    elif args.camera is not None:
        frame = grab_camera(args.camera)
    given = load_objects_json(args.objects) if args.objects else None

    if not args.no_window:
        window(frame, args.task, args)
        return 0
    if not args.task:
        ap.error("--task is needed with --no-window")
    if frame is None and given is None:
        ap.error("give --image, --camera or --objects")
    blank = frame is None
    if blank:
        frame = np.full((800, 800, 3), 60, np.uint8)
    objs, user, plan = run(frame, args.task, objects=given, offline=args.dry_run,
                           model=args.model, effort=args.effort, weights=args.weights,
                           alpha_flux=not args.no_alpha_flux and not blank)
    print(f"[calls] paid calls made: {len(CALLS_MADE)} {CALLS_MADE}")
    if args.out:
        base = os.path.splitext(args.out)[0]
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(("=== PLANNER INPUT ===\n" + user + "\n\n")
                     + (plan_report(plan) if plan else "(dry run - no plan)") + "\n")
        cv2.imwrite(base + ".png", draw_overlay(frame, objs, plan))
        save_objects_json(objs, base + ".objects.json")
        print(f"[out] wrote {args.out}, {base}.png, {base}.objects.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
