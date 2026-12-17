#!/usr/bin/env python3
"""Error-Rebounds-AI.py -- HOS X's Error Rebounds AI (ERR), standalone.

ERR is HOS X's final before/after check: it gets the task, the board photo
at planning time (INITIAL), optionally the photo just before execution
(EXECUTION-START), the finished board (FINAL), the object lists and what HOS X
measured, and answers

    VERDICT: Done_correctly | Done_wrong,_redo | Cannot_verify
    OBJECTS: name=ok|wrong|unverified; ...
    REASON: ...
    NEXT: ...

HOS X then applies its own rules to the reply (hold-to-task: objects the task
leaves alone are not "wrong" for staying put; the verdict follows the
OBJECTS line by precedence; surface-cleaning tasks are "cannot verify").
The prompt, request, parsing and rules here are copied from HOS X's
S(x)-SRC.py (ErrorReboundJob, ERR3_PROMPT, err_hold_to_task, ...). This file
does not import or run HOS X.

Modes
  Replay (like S(x) --err-replay): judge saved checks again. Each check is a
  folder with check.json (+ before.jpg, start.jpg, after.jpg).
      python Error-Rebounds-AI.py --replay [--checks DIR_OR_FOLDER ...] [--live N]
  Without --live nothing is sent: each check's saved reply goes through the
  rules again. --live N sends at most N checks to the model (paid calls).

  Judge: one new check from two photos (one paid call).
      python Error-Rebounds-AI.py --before B.jpg --after A.jpg --task "put the
          sponge on the plate" [--start S.jpg] [--plan PLAN.txt]
          [--objects LIST.txt] [--out RESULT.json] [--save]
  --camera N grabs the AFTER photo from camera N.

  Window (default with no mode, or --window): pick a saved check, or before/
  after images, see the photos and the verdict.

  --close-after SEC closes the window by itself after SEC seconds.

Run (this file sits in "Individual models/" of the repo):
    cd "Individual models"
    python Error-Rebounds-AI.py --replay          # offline, no calls
    HOS_DATA_DIR=/path/to/S1-data python Error-Rebounds-AI.py

Data folder (key, saved checks, lessons): env HOS_DATA_DIR, else
<this file's folder>/Other/S1-data, else <this file's folder>/../Other/S1-data.
ERR uses no local models, so nothing is downloaded.
Saved checks: <data>/err-checks (override with --checks).
OpenAI key (same order as HOS X): --key-file FILE if given, else
<data>/openai.txt (first non-comment line), else env OPENAI_API_KEY.
Operator lessons (optional), first found wins:
  1. --lessons FILE (JSON list, or a dict with "judgment_lessons")
  2. <data>/err-lessons.json
  3. a HOS X source file: --hosx FILE, env HOSX_SRC, else auto-found next to
     this file (../Software/S(x)-Src-Preview-*.py newest, ../S1/S(x)-SRC.py,
     ../../S1/S(x)-SRC.py). It is read as TEXT: the HOSX_EMBEDDED_STATE_B64
     line is decoded (base64 JSON, "judgment_lessons"); it is never imported
     or run.
Each lesson is {"text", "source", "task", "timestamp"}; only source
"operator" goes into the prompt, as in S(x).
Model: env HOS_ERR_MODEL (default gpt-6.2-sol), reasoning low.

Needs: pip install opencv-python numpy openai pillow  (tkinter for the window)
"""
import argparse
import base64
import datetime
import json
import os
import re
import threading
import time

import cv2

try:
    from openai import OpenAI
except Exception:  # only needed for live calls
    OpenAI = None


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
ERR_CHECKS_DIR = os.path.join(DATA_DIR, "err-checks")
OPENAI_KEY_FILE = os.path.join(DATA_DIR, "openai.txt")
LESSONS_FILE = os.path.join(DATA_DIR, "err-lessons.json")
API_TIMEOUT_S = 90.0
API_RETRIES = 3
API_BACKOFF_S = 1.6
LESSON_SHOW = 8
LESSONS = None  # loaded on first use


# ------------------------------------------------------------ key + model
def read_key_file(path=None) -> str:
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


KEY_FILE_OVERRIDE = None  # set by --key-file


def resolve_api_key() -> str:
    """--key-file, then <data>/openai.txt, then env OPENAI_API_KEY (as HOS X)."""
    if KEY_FILE_OVERRIDE:
        return read_key_file(KEY_FILE_OVERRIDE)
    return read_key_file() or os.environ.get("OPENAI_API_KEY", "").strip()


def model_label(spec) -> str:
    return str(spec)


def make_client():
    key = resolve_api_key()
    if not key:
        raise ModelError(f"No API key: put it in {OPENAI_KEY_FILE} "
                         "or set OPENAI_API_KEY.")
    if OpenAI is None:
        raise ModelError("The 'openai' package is not installed (pip install openai).")
    return OpenAI(api_key=key, timeout=API_TIMEOUT_S, max_retries=0)


def call_model(client, *, model, messages, max_tokens, stage="request",
               reasoning=None, **_ignored):
    """One chat completion with bounded retries (trimmed from S(x)'s
    call_model: OpenAI only, no priority tier / cache key)."""
    last = None
    for attempt in range(1, API_RETRIES + 1):
        try:
            kwargs = {"reasoning_effort": reasoning} if reasoning else {}
            cap = "max_completion_tokens"
            while True:
                try:
                    resp = client.chat.completions.create(
                        model=model, messages=messages, **{cap: max_tokens}, **kwargs)
                    break
                except Exception as e:
                    low = str(e).lower()
                    if "reasoning_effort" in kwargs and "reasoning" in low:
                        kwargs.pop("reasoning_effort")
                    elif cap == "max_completion_tokens" and "max_completion_tokens" in low:
                        cap = "max_tokens"
                    else:
                        raise
            try:
                text = (resp.choices[0].message.content or "").strip()
                finish = resp.choices[0].finish_reason
            except (AttributeError, IndexError):
                text, finish = "", None
            if finish == "length":
                raise ModelError(f"{stage}: the model hit its {max_tokens}-token cap.")
            if not text:
                raise ModelError(f"{stage}: the model returned nothing.")
            return text
        except ModelError:
            raise
        except Exception as e:
            last = e
            if getattr(e, "status_code", None) in (401, 403, 404, 429):
                raise ModelError(f"{stage}: {type(e).__name__}: {str(e)[:200]}")
            if attempt < API_RETRIES:
                time.sleep(API_BACKOFF_S * attempt)
    raise ModelError(f"{stage} failed after {API_RETRIES} attempts "
                     f"({type(last).__name__}: {str(last)[:120]})")


# ---------------------------------------------------------------- lessons
LESSONS_FROM = ""
_STATE_RE = re.compile(r'^HOSX_EMBEDDED_STATE_B64 = "([A-Za-z0-9+/=]*)"', re.MULTILINE)


def _lessons_from_json(path):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    items = data.get("judgment_lessons", []) if isinstance(data, dict) else data
    return [it for it in items or [] if isinstance(it, dict)]


def _lessons_from_hosx(path):
    """Decode HOS X's embedded state line. Text only: never imported or run."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        m = _STATE_RE.search(fh.read())
    if not m:
        raise ValueError("no HOSX_EMBEDDED_STATE_B64 line")
    data = json.loads(base64.b64decode(m.group(1)).decode("utf-8"))
    items = data.get("judgment_lessons", []) if isinstance(data, dict) else []
    return [it for it in items or [] if isinstance(it, dict)]


def find_hosx_source():
    import glob
    previews = glob.glob(os.path.join(HERE, "..", "Software", "S(x)-Src-Preview-*.py"))
    def num(p):
        m = re.search(r"Preview-(\d+)", p)
        return (int(m.group(1)) if m else -1, os.path.getmtime(p))
    for cand in sorted(previews, key=num, reverse=True) + [
            os.path.join(HERE, "..", "S1", "S(x)-SRC.py"),
            os.path.join(HERE, "..", "..", "S1", "S(x)-SRC.py")]:
        if os.path.isfile(cand):
            return os.path.normpath(cand)
    return None


def load_lessons(path=None, hosx=None, verbose=True):
    """--lessons FILE, else <data>/err-lessons.json, else a HOS X source."""
    global LESSONS, LESSONS_FROM
    tries = []
    if path:
        tries.append(("json", path))
    else:
        if os.path.isfile(LESSONS_FILE):
            tries.append(("json", LESSONS_FILE))
        src = hosx or os.environ.get("HOSX_SRC", "").strip() or find_hosx_source()
        if src:
            tries.append(("hosx", src))
    LESSONS, LESSONS_FROM = [], "none found"
    for kind, p in tries:
        try:
            LESSONS = _lessons_from_json(p) if kind == "json" else _lessons_from_hosx(p)
            LESSONS_FROM = os.path.normpath(p)
            break
        except (OSError, ValueError) as exc:
            if verbose:
                print(f"Lessons: could not read {p}: {exc}")
    if verbose:
        ops = sum(1 for it in LESSONS if it.get("source") == "operator")
        print(f"Lessons: {len(LESSONS)} loaded ({ops} operator) from {LESSONS_FROM}")
    return LESSONS


def _lesson_norm(text) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def _lesson_related(lesson_task, task) -> bool:
    left = _lesson_norm(lesson_task)
    right = _lesson_norm(task)
    if not left or not right:
        return False
    if left in right or right in left:
        return True
    words = lambda s: {w for w in re.findall(r"[a-z0-9']+", s) if len(w) > 3}
    shared = words(left) & words(right)
    return len(shared) >= 2


def lesson_block(task="", sources=None) -> str:
    """Up to LESSON_SHOW lessons, operator corrections and this task first."""
    lessons = LESSONS if LESSONS is not None else load_lessons()
    picked = [it for it in lessons or [] if isinstance(it, dict)
              and (sources is None or it.get("source") in sources)
              and str(it.get("text") or "").strip()]
    if not picked:
        return ""

    def rank(pair):
        index, item = pair
        return (1 if item.get("source") == "operator" else 0,
                1 if _lesson_related(item.get("task"), task) else 0, index)

    chosen = [it for _, it in sorted(enumerate(picked), key=rank)[-LESSON_SHOW:]]
    chosen.sort(key=lambda it: str(it.get("timestamp") or ""))
    return "LESSONS FROM EARLIER RUNS:\n" + "\n".join(f"- {it['text']}" for it in chosen)


# ------------------------------------------- extracted from HOS X S(x)-SRC.py
DECISIONS_MODEL = "gpt-6-luna"


ERR_MODEL = os.environ.get("HOS_ERR_MODEL", "gpt-6.2-sol")


ERR_REASONING = "low"


ERR_MAX_TOKENS = 2500


class ModelError(RuntimeError):
    """Carries a message already phrased for the operator."""


def encode_jpeg_b64(bgr, quality=94):
    ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        return None
    return base64.b64encode(buf.tobytes()).decode()


KIND_SAME = (("insulation tape", "electrical tape", "electric tape", "vinyl tape",
              "pvc tape", "tape roll"),)


KIND_NOT = {"tape": ("masking", "duct", "packing", "measure", "paper", "washi",
                     "painter", "scotch", "sticky note")}


_KIND_PHRASE_RE = re.compile(
    r"\b(?:only|just|all|every|each)\s+(?:of\s+)?(?:the\s+)?([a-z][a-z ]{1,40}?)"
    r"(?=\s+(?:in|into|on|onto|to|inside|from|out|off|away|and|next|near|beside"
    r"|with|using|by|over|under|at|for|back|exactly|separately|without|until"
    r"|before|after|so|that|which)\b|[,.;]|$)")


def _kind_words(o):
    text = " ".join(str(o.get(k) or "") for k in ("name", "desc")).lower()
    return " ".join(re.findall(r"[a-z]+", text))


ERR3_PROMPT = """
You are ERR, the final error-response check for a robot task: after the
robot has run its plan, you tell the operator whether the task was done
properly.

INPUTS
- Task description
- Initial image: the board at planning time (same grid on all images)
- Final image: the board after execution (the gripper parked out of the
  camera's way when it could be)
- Optional: execution-start image (fresh scene captured just before execution)
- Optional: BEFORE OBJECT LIST - every object at planning time, by name,
  with its cells (from Vision AI; fallible)
- Optional: AFTER OBJECT LIST - the same objects after execution under the
  SAME names, with their cells now, and which of them could not be seen
  (from gpt-6-luna, which named each outline in the final image only from
  the BEFORE list; fallible)
- Optional: MEASURED BY HOS X - for every object in the lists, its outline
  before against its outline after: the cell then and now, how far its
  centre moved, how far it turned, how much its outline still overlaps where
  it was, HOS X's call (MOVED, MOVED WITH another object, STAYED, NOT SEEN or
  OUT OF REACH), and whether the plan picks it up or slides it
- Optional: execution events (grasp result, drops, collisions, gripper
  release, contact or charging sensor readings)

ONE 2D VIEW FROM ABOVE - NOTHING LEAVES THE BOARD
The camera sees the board only from above, in 2D. Nobody removes objects
from the board. An object that was on the board before and cannot be seen
now is STILL on the board: under or inside another object (stacked on,
covered by, or put in it) or hidden by the gripper. Never call an object
missing, lost or removed. Decide whether that hidden place fits the task:
under or inside the object the task named (a stack, "put X in Y") can be
success; under the wrong object is wrong; when the place cannot be told,
mark the object unverified rather than wrong. Heights and stacking are not
seen directly: read them from what covers what, the outlines and the lists.

GOAL
Decide whether the task goal was achieved AND no constraints were violated,
using only visible or logged evidence. Do not infer hidden success from
position alone. Base the answer only on the task and the provided inputs.
Do not include chain-of-thought.

OUTPUT FORMAT
Return exactly these lines, with no other text, markdown, or punctuation
changes. Choose exactly ONE verdict value:

VERDICT: Done_correctly
OBJECTS: <name>=ok; <name>=ok
REASON: <short factual explanation>

VERDICT: Done_wrong,_redo
OBJECTS: <name>=ok|wrong|unverified; ...
REASON: <short factual explanation>
NEXT: FIX: <correction for ONLY the wrong objects, based on the current scene
      in the final image; do not touch objects marked ok>
      [add "RETAKE: <what is needed>" on the same line if any object is
      unverified]

VERDICT: Cannot_verify
OBJECTS: <name>=ok|unverified; ...
REASON: <short factual explanation>
NEXT: RETAKE: <view, angle, gripper clearance, or sensor evidence needed>

OBJECTS has one entry for EVERY object in the BEFORE OBJECT LIST - the
task's own objects first, then every other object - even for a task about
one object; without a list, one entry per named object or subtask.

RULES

1. SUCCESS CONDITIONS
Derive explicit conditions from the task: correct object, correct destination
or container, object released by the gripper, desired final state. Verify each
individually. Require a visible change between images only if the goal needs
one. If the goal was already satisfied at the start and remains satisfied
with no constraint violated, output Done_correctly.

2. UNREADABLE IMAGE
If the final image is blurred, obstructed, or taken from an angle where grid
coordinates or object positions cannot be reliably read, output Cannot_verify
with a RETAKE request. Never output Done_wrong,_redo merely because the image
is unreadable. Minor camera shifts that do not affect readability are ignored.

3. OCCLUSION
If an object is hidden inside a container, under another object, or behind the
gripper and cannot be individually confirmed, mark it unverified - unless the
task itself puts it there (stacking, "put X in Y") and the covering object is
the right one, which is evidence of success (see ONE 2D VIEW above). Use
logged placement evidence if provided. Otherwise request RETAKE (move the
gripper clear or use another view). Do not guess.

4. HIDDEN OUTCOMES
When the goal itself depends on a state not visible from position (charging,
a clean surface, firm seating), require task-appropriate evidence: an
indicator, contact/force reading, or close inspection. If none is available,
mark the object unverified and name the evidence needed. Do not demand extra
evidence when the goal is simply an object's position.

5. PER-OBJECT REPORTING
Judge each named object independently. Never recommend redoing objects marked
ok.

6. OVERLAPPING OBJECTS
If objects share a coordinate, verify each by name against its own target.
The presence of some object at a coordinate does not satisfy the requirement.

7. OBJECT LISTS ARE FALLIBLE
The object lists are evidence, not truth. Compare the BEFORE list with the
initial image and the AFTER list with the final image. If they disagree,
decide by what is visible; if that cannot be resolved, mark the affected
objects unverified. Track each object's identity from initial to final
image: the AFTER list's names are the BEFORE list's names.

8. STALE START STATE
Applies only if an execution-start image is provided. If it differs materially
from the initial image (object moved, added, or missing beyond the task), say
so in REASON and output Cannot_verify with NEXT: RETAKE: regenerate the plan
from the current scene.

9. EQUIPMENT AND CONTAINERS
The arm, gripper, and AprilTag are equipment, not task objects. An object
still held or not released is a failure when the task puts it down or leaves
it somewhere. When the task is only to pick it up, holding it at the end is
the goal: the pickup having run, and the object no longer sitting where it
started, is success even when the gripper hides it. A gripper covering some
other result makes that result unverified (rule 3). Containers are NOT
ignorable when the task names one: confirm the object is in the correct
container. Differences in lighting, shadows, and background are ignorable.

10. NATURAL STATE CHANGES
Cooking, melting, blending, or crushing that the task implies are expected and
are not errors.

11. CONSTRAINTS PRESERVED
A correct final appearance is not enough. Using events (if provided) and the
images, confirm that no object was dropped, no collision occurred, and no
unrelated object was displaced or damaged. An object hidden under another is
not "dropped" or "removed" by itself (ONE 2D VIEW above). A violated constraint means
Done_wrong,_redo even if the arrangement looks right. If events are not
provided, judge from the images alone.
When MEASURED BY HOS X is given, use it for every object, as it is:
- MOVED, and the plan does not pick it up or slide it, and the task does not
  ask to change it: it was displaced - mark it wrong.
- MOVED WITH an object the plan moves (attached to it or lying on it, it went
  just where that object's move carried it): it went along with that object -
  ok, unless the task says it must stay put or be parted from it.
- NUDGED: shifted a little (under two cells) though the plan does not move
  it - a bump or the outline wobbling between photos, not a displacement:
  ok.
- STAYED: ok, unless the task needed it to move.
- NOT SEEN: follow ONE 2D VIEW above and rule 3.
Only an object whose label is plainly wrong in the FINAL image (a different
thing entirely) may be marked unverified instead of following HOS X's call.

12. VERDICT PRECEDENCE
- Any condition clearly unmet or any constraint violated -> Done_wrong,_redo
  (even if other objects are unverified; list those with RETAKE in NEXT).
- Otherwise, any condition not confirmable -> Cannot_verify.
- Otherwise, every condition verified with evidence and no constraint
  violated -> Done_correctly.
Prefer Cannot_verify over guessing in either direction. HOS X holds your
VERDICT to this precedence over your OBJECTS line.

13. ONLY WHAT THE TASK NAMES
"Only", "just" and "all the" are strict. Judge the task that was asked, not
a wider one. A word in the task covers an object whose name, colour or
description is that kind of thing: "insulation tape", "electrical tape" and
"electric tape" are the SAME thing (a plain ring-shaped roll of vinyl tape,
any colour), so "the electric tapes" means every insulation tape. A different
kind that only shares a word is NOT covered: masking tape, duct tape, packing
tape, a tape measure and paper tape are not electric tapes. An object the
task does not ask to move is ok when it stayed where it was. Do not mark it
wrong for not being at the destination the task gave the named objects, and
do not put it in FIX. Mark it wrong only if it was displaced (MEASURED BY
HOS X says MOVED and the plan does not move it) or damaged.

14. A TASK THAT POINTS BACK
"try again", "again", "redo", "retry" and "do it again" are not a missing
goal. The TASK line is the earlier task those words point at. Judge that
goal. Never output Cannot_verify only because the operator's own words did
not repeat the destination. When EARLIER CHECK is given, it is what the last
check of this same task reported, including what it said was still undone.
That check can be wrong. The images and MEASURED BY HOS X decide. Use the
earlier check only to see what this run still had to finish.

15. ON MEANS ON IT
"On", "onto" and "in" mean the object's outline overlaps the named object.
Beside it, next to it, or only in a neighbouring cell is not on it or in it.
"All" of it means no part of its outline still outside. A plain "in" or "on"
is met by an object resting in or on it with an edge over the rim. The named
surface or container is wrong only when MEASURED BY HOS X says MOVED (not
NUDGED) and the task did not ask to move it.

16. A WRONG NEEDS PROOF
Mark an object wrong only when the FINAL image plainly shows it: the object
the task names is visibly not where the task puts it, or HOS X says MOVED for
an object nobody was to move. A doubt is unverified, never wrong. Judge the
task as the operator would: when the named objects are where the task puts
them and nothing was knocked away, it is Done_correctly.
""".strip()


ERR_FINAL_NAME = "Error Rebounds AI"


ERR_HARM_RE = re.compile(r"\b(drop|fell|fall|collid|collision|knock|damag|"
                         r"broke|spill|still (?:held|holding|in the gripper))",
                         re.IGNORECASE)


ERR_PHOTO_PX = 1024


ERR_JPEG_Q = 85


def shrink_for_err(img):
    """A board photo at most ERR_PHOTO_PX on its longest side."""
    if img is None:
        return img
    h, w = img.shape[:2]
    k = ERR_PHOTO_PX / float(max(h, w))
    if k >= 1.0:
        return img
    return cv2.resize(img, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA)


ERR_SAVE_CHECKS = False  # standalone: only --save writes a check


class ErrorReboundJob:
    """ERR, the final before/after check, on a worker thread.

    Same shape as AIJob so the loop can poll it the same way: the thread
    writes only to its own fields, and a failure lands in `error` without
    disturbing the board. `after_list` is gpt-6-luna's object list
    of the finished board (the task's own names) and `unseen` the task's
    objects it could not see -- under or inside something, since nothing
    leaves the board.
    """

    def __init__(self, task: str, before_bgr, after_bgr, object_list: str = "",
                 start_source=None, events: str = "", after_list: str = "",
                 unseen=(), moves: str = "", earlier: str = "",
                 asked: str = "", goal: str = ""):
        self.task = task
        self.asked = asked or task
        self.goal = goal or task
        self.earlier = earlier or ""
        self.before = before_bgr
        self.after = after_bgr
        self.object_list = object_list or ""
        self.after_list = after_list or ""
        self.unseen = [str(u) for u in (unseen or ()) if str(u).strip()]
        self.moves = moves or ""
        self.start_img = None
        self.save = ERR_SAVE_CHECKS
        self.version = ERR_FINAL_NAME
        self.start_source = start_source
        self.events = events or ""
        self._lock = threading.Lock()
        self.stage = (f"{ERR_FINAL_NAME} - checking the finished task "
                      f"({model_label(ERR_MODEL)})...")
        self.verdict = ""
        self.model_verdict = ""
        self.reason = ""
        self.objects = []
        self.next = ""
        self.raw = ""
        self.error = ""
        self.done = False
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()
        return self

    def snapshot(self):
        with self._lock:
            return self.stage, self.done

    def _run(self):
        try:
            if self.before is None or self.after is None:
                raise ModelError("Need both a before photo and an after photo.")
            b64_before = encode_jpeg_b64(shrink_for_err(self.before), ERR_JPEG_Q)
            b64_after = encode_jpeg_b64(shrink_for_err(self.after), ERR_JPEG_Q)
            if not b64_before or not b64_after:
                raise ModelError("Could not encode the before/after photos.")
            b64_start = None
            if self.start_img is not None:
                b64_start = encode_jpeg_b64(shrink_for_err(self.start_img),
                                            ERR_JPEG_Q)

            messages = self._messages(b64_before, b64_after, b64_start)
            client = make_client()
            print(f"\n=== {self.version} INPUT ===")
            print(messages[1]["content"][0]["text"])
            self.raw = call_model(
                client, model=ERR_MODEL, max_tokens=ERR_MAX_TOKENS,
                reasoning=ERR_REASONING,
                stage=self.version, messages=messages)
            print(f"\n=== {self.version} ===")
            print(self.raw)
            (self.verdict, self.objects, self.reason,
             self.next) = self._parse(self.raw)
            self.model_verdict = self.verdict
            held, note, nxt = err_hold_to_task(
                self.task, self.objects, self.object_list, self.moves)
            self.objects = held
            if note:
                self.reason = f"{self.reason} {note}".strip()
                self.next = nxt or ""
            base = self.verdict
            if (self.objects and not any(str(s).lower().startswith("wrong")
                                         for _, s in self.objects)
                    and (note or not ERR_HARM_RE.search(self.reason or ""))):
                base = "done correctly"
            self.verdict = err_verdict_from_objects(base, self.objects)
            if self.verdict != self.model_verdict:
                print(f"[err] the reply said {self.model_verdict!r}; its "
                      f"OBJECTS line makes it {self.verdict!r}")
            if (ERR_SURFACE_TASK_RE.search(self.task or "")
                    and self.verdict in ("done correctly", "done wrongly")):
                # a camera cannot see dust, sweeping or mopping results
                self.reason = ("A surface-cleaning task (dusting, sweeping, "
                               "mopping, wiping...): the camera cannot "
                               "show whether the surface is clean. "
                               + (self.reason or "")).strip()
                self.verdict = "cannot verify"
        except Exception as e:
            self.error = str(e)
        finally:
            if self.save:
                save_err_check(self)
            with self._lock:
                self.done = True

    def _messages(self, b64_before, b64_after, b64_start=None):
        """The request: every picture labelled in front of it (initial,
        execution-start, final -- in the order they were taken), the object
        list as the fallible evidence the prompt's rules expect, and the
        execution events this app logs.
        """
        def picture(b64):
            return {"type": "image_url", "image_url": {
                "url": f"data:image/jpeg;base64,{b64}", "detail": "high"}}

        parts = [f"TASK:\n{self.task}"]
        if self.object_list.strip():
            parts.append("BEFORE OBJECT LIST (Vision AI at planning time -- "
                         f"fallible):\n{self.object_list}")
        if self.after_list.strip():
            parts.append(f"AFTER OBJECT LIST ({DECISIONS_MODEL} on the "
                         "finished board, the gripper parked out of view; the "
                         f"same names -- fallible):\n{self.after_list}")
        if self.unseen:
            parts.append("NOT SEEN AFTER (still on the board -- nothing leaves "
                         "it -- so under or inside another object, or "
                         "hidden): " + ", ".join(self.unseen))
        if self.moves.strip():
            parts.append("MEASURED BY HOS X (each object's outline before against "
                         "its outline after -- use these as they are):\n"
                         + self.moves)
        parts.append("EXECUTION EVENTS:\n" + (
            self.events.strip() or "None logged -- judge from the images."))
        if self.earlier.strip():
            parts.append(self.earlier.strip())
        lessons = lesson_block(self.goal or self.task, sources=("operator",))
        if lessons:
            parts.append(lessons)
        parts.append("Images follow, each after its label. The board images "
                     "show the same board with the same lettered/numbered "
                     "grid.")
        content = [{"type": "text", "text": "\n\n".join(parts)},
                   {"type": "text", "text": "INITIAL IMAGE (the board at "
                                            "planning time):"},
                   picture(b64_before)]
        if b64_start:
            content += [{"type": "text", "text": "EXECUTION-START IMAGE "
                                                 "(fresh scene captured just "
                                                 "before execution):"},
                        picture(b64_start)]
        content += [{"type": "text", "text": "FINAL IMAGE (the board after "
                                             "execution):"},
                    picture(b64_after)]
        return [{"role": "system", "content": ERR3_PROMPT},
                {"role": "user", "content": content}]

    @staticmethod
    def _parse(raw: str):
        """(verdict, [(object, status)], reason, next) from the reply.

        Read leniently -- a stray brace, backtick or case change does not
        turn a clear verdict into no verdict, and a NEXT or REASON that wraps
        onto further lines is kept whole -- but a verdict that was never
        actually given comes back "unknown" with the whole reply as its
        reason rather than being guessed.
        """
        fields, key = {}, None
        for line in (raw or "").splitlines():
            s = line.strip()
            m = re.match(r"^\W*(VERDICT|OBJECTS|REASON|NEXT)\W*:\s*(.*)$", s,
                         re.IGNORECASE)
            if m:
                key = m.group(1).upper()
                fields[key] = m.group(2).strip()
            elif key and s:
                fields[key] = f"{fields[key]} {s}".strip()
        token = re.sub(r"[^a-z_,]", "", fields.get("VERDICT", "").lower()
                       .replace(" ", "_"))
        if token.startswith("done_correct"):
            verdict = "done correctly"
        elif token.startswith("done_wrong"):
            verdict = "done wrongly"
        elif token.startswith("cannot_verif"):
            verdict = "cannot verify"
        else:
            verdict = "unknown"
        objects = []
        for item in fields.get("OBJECTS", "").split(";"):
            name, sep, status = item.partition("=")
            if sep and name.strip():
                objects.append((name.strip(), status.strip().lower()))
        reason = fields.get("REASON", "")
        if verdict == "unknown" and not reason:
            reason = (raw or "").strip()
        return verdict, objects, reason, fields.get("NEXT", "")


ERR_SEVERITY = {"unknown": 0, "done correctly": 1, "cannot verify": 2,
                "done wrongly": 3}


def objects_from_err_list(text):
    """OBJECT lines -> the name, description and colour task_kind_objects reads."""
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line.upper().startswith("OBJECT:"):
            continue
        fields = {}
        for part in re.split(r"\s{2,}", line):
            key, sep, val = part.partition(":")
            if sep:
                fields[key.strip().upper()] = val.strip()
        name = fields.get("OBJECT", "")
        if not name:
            continue
        out.append({"name": name, "desc": fields.get("DESC", ""),
                    "color": fields.get("COLOR", ""),
                    "aka": [a.strip() for a in fields.get("ALSO_KNOWN_AS", "").split(",")
                            if a.strip()]})
    return out


def _displaced_names(moves):
    """Names MEASURED BY HOS X says moved, that the plan itself does not move.

    The call is the word after the dash ("-- MOVED"). "centre moved 0.2
    cells" is the measurement and is there on a STAYED line too, so a
    search of the whole line would call every object displaced.
    """
    names = set()
    for line in (moves or "").splitlines():
        m = re.match(r"^-\s*([^:]+):", line.strip())
        if not m or "--" not in line:
            continue
        call = line.upper().split("--", 1)[1]
        if "MOVED WITH" in call:
            continue
        if re.search(r"\bMOVED\b", call) and "DOES NOT MOVE" in call:
            names.add(m.group(1).strip().lower())
    return names


def _quiet_names(moves):
    """Names MEASURED BY HOS X says STAYED or were only NUDGED, that the plan
    does not move: nothing the robot did can have made them wrong."""
    names = set()
    for line in (moves or "").splitlines():
        m = re.match(r"^-\s*([^:]+):", line.strip())
        if not m or "--" not in line:
            continue
        call = line.upper().split("--", 1)[1]
        if (re.match(r"\s*(STAYED|NUDGED)\b", call)
                and "DOES NOT MOVE" in call):
            names.add(m.group(1).strip().lower())
    return names


_MENTION_SKIP = {"the", "a", "an", "of", "and", "with", "small", "large",
                 "big", "little", "object", "thing", "piece", "part"}


def _word_stems(text):
    return {w[:-1] if w.endswith("s") and len(w) > 3 else w
            for w in re.findall(r"[a-z]+", str(text or "").lower())
            if len(w) > 2 and w not in _MENTION_SKIP}


def task_mentions(task, obj) -> bool:
    """The task's words name this object (its name or another name for it):
    "the red tape" mentions a "red tape roll", "the tapes" any tape."""
    words = _word_stems(obj.get("name"))
    for aka in obj.get("aka") or ():
        words |= _word_stems(aka)
    return bool(words & _word_stems(task))


def task_leaves_object(task, obj) -> bool:
    """The task's "only / just / all the X" does not name this object, and it
    is a different kind -- masking tape is not an electric tape. Colour and
    description count, the same way the planner's WHICH OBJECTS rule does."""
    low = (task or "").lower()
    found = _KIND_PHRASE_RE.search(low)
    if not found:
        return False
    phrase = " ".join(w for w in found.group(1).split() if w not in ("the", "a", "an"))
    sing = " ".join(w[:-1] if w.endswith("s") and len(w) > 3 else w
                    for w in phrase.split())
    if not sing:
        return False
    group = next((g for g in KIND_SAME if any(
        sing.endswith(x) or (x.endswith(sing) and len(sing.split()) > 1)
        for x in g)), None)
    if group is None:
        return False
    head = sing.split()[-1]
    words = (_kind_words(obj) + " " + str(obj.get("color") or "")).lower()
    return any(bad in words for bad in KIND_NOT.get(head, ()))


def err_hold_to_task(task, objects, before_text, moves):
    """(objects, note, next or None) with the task's own kinds applied.

    An object the task told the robot to leave (masking tape, on "keep all
    the electric tapes ...") is not wrong for staying put, and it is not a
    FIX. Nor is one the task never mentions that HOS X measured STAYED or
    NUDGED and the plan does not move. A measured displacement still
    stands. `next` is None when nothing
    was changed, so a reply that already followed the task is kept whole.
    """
    listed = {o["name"].strip().lower(): o for o in objects_from_err_list(before_text)}
    displaced = _displaced_names(moves)
    quiet = _quiet_names(moves)
    changed, out = [], []
    for name, status in objects or ():
        key = str(name).strip().lower()
        obj = listed.get(key)
        if not str(status).lower().startswith("wrong"):
            out.append((name, status))
        elif ((obj is not None and task_leaves_object(task, obj)
               and key not in displaced)
              or (key in quiet and not task_mentions(task, obj or {"name": name}))):
            out.append((name, "ok"))
            changed.append(str(name))
        else:
            out.append((name, status))
    if not changed:
        return out, "", None
    note = ("Not wrong -- left where they were, and the task does not ask "
            "to move them: " + ", ".join(changed) + ".")
    wrongs = [n for n, s in out if str(s).lower().startswith("wrong")]
    unver = [n for n, s in out
             if not str(s).lower().startswith(("ok", "wrong"))]
    parts = []
    if wrongs:
        parts.append("FIX: correct only " + ", ".join(wrongs) + ".")
    if unver:
        parts.append("RETAKE: show " + ", ".join(unver) + " clearly.")
    return out, note, " ".join(parts)


ERR_SURFACE_TASK_RE = re.compile(
    r"\b(dust(?:ing|ed)?|sweep(?:ing|s)?|swept|mop(?:ping|s|ped)?|"
    r"wip(?:e|es|ing|ed)|scrub(?:bing|bed)?|polish(?:ing|ed)?|"
    r"vacuum(?:ing|ed)?|clean(?:ing|ed)?|brush(?:ing|ed)?)\b",
    re.IGNORECASE)


def err_verdict_from_objects(verdict, objects):
    """ERR's verdict, kept to its own precedence (rule 12) over its OBJECTS
    line: any object wrong -> done wrongly; otherwise any unverified ->
    cannot verify; otherwise done correctly. A stricter verdict the reply
    gave itself stands (it may have seen a collision); with no OBJECTS, the
    reply's verdict."""
    if not objects:
        return verdict
    marks = [str(st).strip().lower() for _, st in objects]
    if any(m.startswith("wrong") for m in marks):
        derived = "done wrongly"
    elif any(not m.startswith("ok") for m in marks):
        derived = "cannot verify"
    else:
        derived = "done correctly"
    return max((verdict, derived), key=lambda v: ERR_SEVERITY.get(v, 0))


class _Canned:
    """A client whose every chat call answers with one saved reply."""

    def __init__(self, text):
        import types
        msg = types.SimpleNamespace(content=text, refusal=None)
        resp = types.SimpleNamespace(
            choices=[types.SimpleNamespace(message=msg, finish_reason="stop")],
            usage=None)
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(
            create=lambda **kw: resp))


# ------------------------------------------------------- saving + replay
ERR_SAVE_FIELDS = ("task", "asked", "goal", "earlier", "object_list",
                   "after_list", "unseen", "moves", "events")


def save_err_check(job, folder=None):
    """Write one finished check to ERR_CHECKS_DIR/<time>/ (S(x)'s format).
    Returns the folder, or None. Never raises."""
    if not job.save and folder is None:
        return None
    try:
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        folder = folder or os.path.join(ERR_CHECKS_DIR, stamp)
        os.makedirs(folder, exist_ok=True)
        for name in ("before", "start", "after"):
            img = getattr(job, "start_img" if name == "start" else name, None)
            if img is not None:
                cv2.imwrite(os.path.join(folder, f"{name}.jpg"), img,
                            [cv2.IMWRITE_JPEG_QUALITY, 92])
        record = {k: getattr(job, k, "") for k in ERR_SAVE_FIELDS}
        record.update(
            model=ERR_MODEL, reasoning=ERR_REASONING,
            raw=job.raw, error=job.error, model_verdict=job.model_verdict,
            verdict=job.verdict, reason=job.reason, next=job.next,
            objects=[f"{o}={st}" for o, st in job.objects],
            timestamp=datetime.datetime.now().isoformat(timespec="seconds"))
        with open(os.path.join(folder, "check.json"), "w", encoding="utf-8") as fh:
            json.dump(record, fh, indent=1, ensure_ascii=False)
        print(f"[err] check saved to {folder}")
        return folder
    except Exception as e:
        print(f"[err] could not save the check: {e}")
        return None


def check_folders(roots):
    """Every check folder under the given roots (a check, or a folder of them)."""
    out = []
    for root in roots:
        if os.path.isfile(os.path.join(root, "check.json")):
            out.append(root)
        elif os.path.isdir(root):
            out += sorted(os.path.join(root, d) for d in os.listdir(root)
                          if os.path.isfile(os.path.join(root, d, "check.json")))
    return out


def job_from_folder(folder):
    """An ErrorReboundJob set up from one saved check, not yet run."""
    with open(os.path.join(folder, "check.json"), encoding="utf-8") as fh:
        rec = json.load(fh)

    def img(name):
        path = os.path.join(folder, f"{name}.jpg")
        return cv2.imread(path) if os.path.isfile(path) else None

    job = ErrorReboundJob(
        rec.get("task", ""), img("before"), img("after"),
        rec.get("object_list", ""), events=rec.get("events", ""),
        after_list=rec.get("after_list", ""), unseen=rec.get("unseen") or (),
        moves=rec.get("moves", ""), earlier=rec.get("earlier", ""),
        asked=rec.get("asked", ""), goal=rec.get("goal", ""))
    job.save = False
    job.start_img = img("start")
    return job, rec


def rejudge(folder, live=False):
    """Judge a saved check again: live = a paid call; else its saved reply
    through the rules (no network). Returns (job, record)."""
    global make_client
    job, rec = job_from_folder(folder)
    if live:
        job._run()
        return job, rec
    canned = _Canned(rec.get("raw", ""))
    real = make_client
    make_client = lambda: canned
    try:
        job._run()
    finally:
        make_client = real
    return job, rec


def job_verdict(job):
    return job.error and f"error: {job.error}" or job.verdict


def run_replay(roots, live=0):
    folders = check_folders(roots)
    if not folders:
        print(f"No saved checks in {', '.join(roots)}.")
        return {}
    tally, changed, sent = {}, 0, 0
    for folder in folders:
        use_live = bool(live and sent < live)
        sent += use_live
        job, rec = rejudge(folder, live=use_live)
        verdict = job_verdict(job)
        tally[verdict] = tally.get(verdict, 0) + 1
        then = rec.get("verdict", "")
        mark = "" if verdict == then else f"   (was: {then})"
        changed += bool(mark)
        print(f"{os.path.basename(folder)}  {rec.get('goal') or rec.get('task')!r}"
              f"\n    -> {verdict}{mark}\n    objects: "
              + "; ".join(f"{o}={st}" for o, st in job.objects)
              + (f"\n    why: {job.reason}" if job.reason else ""))
    print(f"\n{len(folders)} checks, {sent} sent to {ERR_MODEL}, {changed} "
          f"changed: " + ", ".join(f"{v} {n}" for v, n in sorted(tally.items())))
    return tally


def read_text(path):
    if not path:
        return ""
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def grab_camera(index):
    cap = cv2.VideoCapture(int(index))
    try:
        frame = None
        for _ in range(10):  # let exposure settle
            ok, f = cap.read()
            if ok:
                frame = f
        if frame is None:
            raise SystemExit(f"Camera {index} gave no frame.")
        return frame
    finally:
        cap.release()


def judge(task, before, after, start=None, plan="", object_list="",
          after_list="", moves="", save=False):
    """One live ERR check. `plan` goes in as EXECUTION EVENTS (S(x) logs the
    plan's steps there)."""
    job = ErrorReboundJob(task, before, after, object_list, events=plan,
                          after_list=after_list, moves=moves)
    job.start_img = start
    job.save = save
    job._run()
    return job


def result_dict(job):
    return {"verdict": job_verdict(job), "model_verdict": job.model_verdict,
            "objects": [f"{o}={st}" for o, st in job.objects],
            "reason": job.reason, "next": job.next, "raw": job.raw,
            "model": ERR_MODEL}


# ----------------------------------------------------------------- window
def run_window(checks_root, close_after=None):
    import tkinter as tk
    from tkinter import filedialog, ttk
    from PIL import Image, ImageTk

    root = tk.Tk()
    root.title("Error Rebounds AI")
    root.geometry("1300x820")
    ui = {"photos": [], "before": None, "after": None, "start": None, "busy": False}
    side = ttk.Frame(root, padding=10)
    side.pack(side="left", fill="y")
    ttk.Label(side, text="Saved checks", font=("Helvetica", 13, "bold")).pack(anchor="w")
    lb = tk.Listbox(side, width=34, height=16)
    lb.pack(fill="y")
    folders = check_folders([checks_root])[::-1]
    for f in folders:
        try:
            rec = json.load(open(os.path.join(f, "check.json"), encoding="utf-8"))
            lb.insert("end", f"{os.path.basename(f)[:13]}  {(rec.get('goal') or rec.get('task'))[:30]}")
        except Exception:
            lb.insert("end", os.path.basename(f))
    live_var = tk.BooleanVar(value=False)
    ttk.Checkbutton(side, text="Live (paid call)", variable=live_var).pack(anchor="w", pady=4)
    ttk.Button(side, text="Judge selected check", command=lambda: run_check()).pack(fill="x")
    ttk.Separator(side).pack(fill="x", pady=8)
    ttk.Label(side, text="New check", font=("Helvetica", 13, "bold")).pack(anchor="w")
    for key in ("before", "start", "after"):
        ttk.Button(side, text=f"Open {key} image...",
                   command=lambda k=key: open_img(k)).pack(fill="x", pady=1)
    task_var = tk.StringVar(value="put the sponge on the plate")
    ttk.Entry(side, textvariable=task_var, width=34).pack(fill="x", pady=4)
    ttk.Button(side, text="Judge (paid call)", command=lambda: run_new()).pack(fill="x")
    status = tk.StringVar(value=f"{len(folders)} checks in {checks_root}")
    ttk.Label(side, textvariable=status, wraplength=250).pack(anchor="w", pady=8)
    main = ttk.Frame(root, padding=6)
    main.pack(side="left", fill="both", expand=True)
    pics = ttk.Frame(main)
    pics.pack(fill="x")
    labels = [ttk.Label(pics) for _ in range(3)]
    for l in labels:
        l.pack(side="left", padx=3)
    out = tk.Text(main, wrap="word", font=("Menlo", 12))
    out.pack(fill="both", expand=True, pady=6)

    def show(imgs):
        ui["photos"] = []
        for l, (name, img) in zip(labels, imgs + [("", None)] * 3):
            if img is None:
                l.configure(image="", text="")
                continue
            rgb = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
            rgb.thumbnail((330, 330))
            ph = ImageTk.PhotoImage(rgb)
            ui["photos"].append(ph)
            l.configure(image=ph, text=name, compound="top")

    def write(text):
        out.delete("1.0", "end")
        out.insert("end", text)

    def report(job, rec=None):
        lines = [f"TASK: {job.goal or job.task}", f"VERDICT: {job_verdict(job)}"]
        if rec is not None:
            lines.append(f"(saved verdict: {rec.get('verdict', '')})")
        lines += ["OBJECTS: " + "; ".join(f"{o}={s}" for o, s in job.objects),
                  f"REASON: {job.reason}", f"NEXT: {job.next}", "", "--- reply ---", job.raw]
        return "\n".join(lines)

    def in_thread(fn):
        if ui["busy"]:
            return
        ui["busy"] = True
        status.set("Judging...")

        def work():
            try:
                text = fn()
            except Exception as e:
                text = f"Error: {e}"
            root.after(0, lambda: (write(text), status.set("Done."),
                                   ui.__setitem__("busy", False)))
        threading.Thread(target=work, daemon=True).start()

    def selected():
        sel = lb.curselection()
        return folders[sel[0]] if sel else None

    def on_pick(_=None):
        f = selected()
        if not f:
            return
        job, rec = job_from_folder(f)
        show([("before", job.before), ("start", job.start_img), ("after", job.after)])
        write(json.dumps({k: rec.get(k) for k in ("task", "verdict", "objects", "reason")},
                         indent=1, ensure_ascii=False))

    def run_check():
        f = selected()
        if f:
            live = live_var.get()
            in_thread(lambda: report(*rejudge(f, live=live)))

    def open_img(key):
        p = filedialog.askopenfilename(filetypes=[("Images", "*.jpg *.jpeg *.png"), ("All", "*")])
        if p:
            ui[key] = cv2.imread(p)
            show([(k, ui[k]) for k in ("before", "start", "after")])

    def run_new():
        if ui["before"] is None or ui["after"] is None:
            status.set("Open a before and an after image first.")
            return
        task = task_var.get()
        in_thread(lambda: report(judge(task, ui["before"], ui["after"], ui["start"])))

    lb.bind("<<ListboxSelect>>", on_pick)
    if close_after:
        root.after(int(close_after * 1000), root.destroy)
    root.mainloop()


# ------------------------------------------------------------------- main
def main(argv=None):
    global ERR_CHECKS_DIR
    ap = argparse.ArgumentParser(description="HOS X Error Rebounds AI (standalone)")
    ap.add_argument("--replay", action="store_true", help="judge saved checks again")
    ap.add_argument("--checks", nargs="*", help="check folder(s) or folder of checks")
    ap.add_argument("--live", type=int, default=0, help="send at most N checks (paid)")
    ap.add_argument("--before", help="INITIAL photo")
    ap.add_argument("--after", help="FINAL photo")
    ap.add_argument("--start", help="EXECUTION-START photo (optional)")
    ap.add_argument("--camera", type=int, help="grab the FINAL photo from camera N")
    ap.add_argument("--image", help="same as --after")
    ap.add_argument("--task", help="the task text")
    ap.add_argument("--plan", help="text file: the plan / execution events")
    ap.add_argument("--objects", help="text file: BEFORE OBJECT LIST")
    ap.add_argument("--after-objects", help="text file: AFTER OBJECT LIST")
    ap.add_argument("--moves", help="text file: MEASURED BY HOS X block")
    ap.add_argument("--lessons", help="JSON file of lessons (default <data>/err-lessons.json)")
    ap.add_argument("--hosx", help="HOS X source file to read lessons from (text only)")
    ap.add_argument("--key-file", help="OpenAI key file (default <data>/openai.txt)")
    ap.add_argument("--close-after", type=float, help="close the window after SEC seconds")
    ap.add_argument("--out", help="write the result as JSON here")
    ap.add_argument("--save", action="store_true", help="save the new check to the checks dir")
    ap.add_argument("--window", action="store_true", help="open the window")
    ap.add_argument("--no-window", action="store_true", help="never open the window")
    a = ap.parse_args(argv)
    global KEY_FILE_OVERRIDE
    if a.key_file:
        KEY_FILE_OVERRIDE = a.key_file
    load_lessons(a.lessons, hosx=a.hosx)
    roots = a.checks or [ERR_CHECKS_DIR]
    if a.checks and len(a.checks) == 1 and not os.path.isfile(
            os.path.join(a.checks[0], "check.json")):
        ERR_CHECKS_DIR = a.checks[0]
    after_path = a.after or a.image
    if a.replay:
        tally = run_replay(roots, live=a.live)
        if a.out:
            with open(a.out, "w", encoding="utf-8") as fh:
                json.dump(tally, fh, indent=1)
        return
    if after_path or a.camera is not None:
        if not (a.before and a.task):
            ap.error("judge mode needs --before, --after (or --camera) and --task")
        before = cv2.imread(a.before)
        after = grab_camera(a.camera) if a.camera is not None else cv2.imread(after_path)
        start = cv2.imread(a.start) if a.start else None
        if before is None or after is None:
            ap.error("could not read the before/after image")
        job = judge(a.task, before, after, start, plan=read_text(a.plan),
                    object_list=read_text(a.objects),
                    after_list=read_text(a.after_objects),
                    moves=read_text(a.moves), save=a.save)
        res = result_dict(job)
        print(json.dumps({k: v for k, v in res.items() if k != "raw"}, indent=1,
                         ensure_ascii=False))
        if a.out:
            with open(a.out, "w", encoding="utf-8") as fh:
                json.dump(res, fh, indent=1, ensure_ascii=False)
        return
    if a.no_window:
        ap.print_help()
        return
    run_window(roots[0], close_after=a.close_after)


if __name__ == "__main__":
    main()
