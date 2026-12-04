"""K9D-v2 planner, rules 1 and 2: gpt-6-luna plans each task from the test's FIRST camera frame only.

Per task it sees the instruction and the first frame of the task's first test episode (vfirst.py): the fixed camera and
the hand camera, each as taken and with numbered segments, plus what the depth camera measured per segment (RGB-D
version) or the segments' places in the pictures (colour-only version, --rgb). As in K9D-v1 it also sees the product
reference cards (catalog/catalog.png: one picture of each product named in the ORIGINAL LIBERO tasks, built once from
those training scenes, none of the LIBERO-PRO test scenes; K9D_FF_CARDS=0 leaves them out). Nothing else: no other
setup, no object names in the scene, no simulator state, no goal. One planner only: gpt-6-luna.

  python vplan_ff.py --dir FIRST_FRAME_DIR --keys k1,k2,... --out plans.json [--rgb]
"""
import os, sys, re, json, time, base64, argparse, urllib.request, urllib.error
import numpy as np
import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.environ.get("K9D_PLANNER", "gpt-6-luna")       # rule 2: the one planner (one model for every task of a run)
# (Claude API prices per million tokens, for the run's cost cap: input, output)
CLAUDE_PRICE = {"claude-sonnet-5-5": (2.0, 10.0)}
COST_CAP = float(os.environ.get("K9D_COST_CAP_USD", "40"))   # stop planning once this much has been spent (Claude)
LOG_DIR = os.environ.get("K9D_FF_LOG_DIR", HERE)
COST_LOG = os.path.join(LOG_DIR, "planner_cost.json")
USAGE_LOG = os.path.join(LOG_DIR, "ff_planner_usage.jsonl")
REPLY_LOG = os.path.join(LOG_DIR, "ff_planner_replies.txt")
CALLS = os.path.join(LOG_DIR, "ff_planner_calls.txt")
CALL_CAP = int(os.environ.get("K9D_FF_CALL_CAP", "158"))  # planner calls the user allowed for v2 (both versions)
# The user's budget for every gpt-6-luna call from 2 Dec 2026 17:53 IST on (dev tuning and the official run together):
# $2 and 300 calls, 10 tasks a call. Counted in one file outside every run folder, so all runs share it. Prices: OpenAI
# list price for gpt-6-luna per 1M tokens (input, cached input, output). A call is refused unless the money left covers it
# at its largest possible size, with room kept for the calls already on their way
LUNA_PRICE = (0.10, 0.01, 0.50)
LUNA_BUDGET = os.environ.get("K9D_LUNA_BUDGET_FILE", "/home/claude/k9d/luna_budget.json")
LUNA_USD_CAP = min(2.0, float(os.environ.get("K9D_LUNA_USD_CAP", "1.8")))   # 10% kept back under the $2 (price drift)
LUNA_CALL_CAP = min(300, int(os.environ.get("K9D_LUNA_CALL_CAP", "300")))
LUNA_CALL_MAX_USD = 0.05          # kept back for each call on its way (a call's most so far: 74k in + 10k out = $0.012)

KINDS = ("bowl, plate, mug, cup, ramekin, bottle, can, box, carton, jar, book, moka_pot, pan, fruit, other_object, "
         "basket, tray, caddy_compartment, cabinet_top, drawer, stove_burner, stove_knob, microwave, microwave_door, rack, table_spot")

VIEWS_RGBD = """IMAGE 1: the fixed camera that faces the robot across the table (the robot is at the top of this image).
IMAGE 2: the camera on the robot's hand, looking down at the table from the robot's start pose (the top of this image
is the far side of the table, away from the robot, so it is turned 180 degrees from IMAGE 1).
Each image: on the left the picture as the camera took it, on the right the same picture with numbered segments
(marks) outlined. Both images show the same numbered segments, found with the robot's depth camera. A segment can be a
whole object or only part of one (a bowl's rim and its inside, the faces of a box, a drawer handle, a stove's burner
and knob). The robot arm itself is not marked. A table lists for each segment its colour, centre (cm, x grows toward
the camera of IMAGE 1, y grows to the right of IMAGE 1), height above the table and extent."""

VIEWS_RGB = """IMAGE 1: the fixed camera that faces the robot across the table (the robot is at the top of this image).
IMAGE 2: the camera on the robot's hand, looking down at the table from the robot's start pose (the top of this image
is the far side of the table, away from the robot, so it is turned 180 degrees from IMAGE 1).
Each image: on the left the picture as the camera took it, on the right the same picture with numbered segments
(marks) outlined. The cameras are colour cameras only (no depth). Segments were found from colour alone, separately in
each image: marks 1-199 are in IMAGE 1, marks 201-399 in IMAGE 2. A segment can be a whole object or only part of one
(a bowl's rim and its inside, the faces of a box, a drawer handle, a stove's burner and knob), and one object can have
marks in both images. The robot arm itself is not marked. A table lists for each segment its image, colour, centre in
the picture (column, row as a percentage of the width and height, from the top left) and size in pixels."""

RULES = """Answer for each task: first a line "SEEN:" naming the objects and fixtures you can see, each with its marks and
what you see on it (shape, colour, label), e.g. "SEEN: 16 can, blue label; 12, 13 grey bottle, green cap; 4-9 wooden
cabinet with three drawers; ...", then the entities the steps need, then the steps.
Entity line:  NAME = KIND: mark, mark, ...      (NAME is a capital letter; list every mark that belongs to that thing)
KIND is one of: {kinds}.
Steps (one per line, in braces):
{{pick(X)}}                  grasp movable object X (the hand must be empty)
{{place_on(Y)}}              put the held object on Y (plate, bowl, tray, stove_burner, cabinet_top, rack, another object)
{{place_in(Y)}}              put the held object into container Y (basket, bowl, drawer, microwave, caddy_compartment)
{{place_next_to(Y, DIR)}}    put the held object on the table beside Y; DIR is left, right, front or back
{{open(D)}} / {{close(D)}}     D is a drawer (its front and handle marks) or a microwave_door
{{turn_on(K)}} / {{turn_off(K)}} K is the stove_knob of the stove
{{push(X, Y, DIR)}}          move X along the table to the DIR side of Y (the controller may lift it)

Rules:
1. Do exactly what the instruction asks, in a sensible order, nothing else. Read it literally: it may ask for a
   different object, drawer, place or state than the scene suggests is usual.
2. Directions are as seen in IMAGE 1: left/right are IMAGE 1's left/right; front means nearer the camera of IMAGE 1
   (lower in that image); back/behind means farther from it (toward the robot). "Left plate" = the plate on the left
   of IMAGE 1. Drawers: top, middle, bottom by height.
3. Use the pictures to recognise things{table_use}. An object resting on another (a bowl on a box, a mug on a plate) is a
   separate entity: give only its own marks.
4. A drawer must be opened before something is put into it: write {{open(D)}} before {{place_in(D)}}, even if it looks
   open (the step is skipped if it is). Close a drawer or door only if asked; then write {{close(...)}} at the end.
5. "Turn on/off the stove" -> turn_on/turn_off with the knob. Always write the step asked for.
6. "On the stove" means on its burner (stove_burner). "On top of the cabinet" (or "of the drawer") -> cabinet_top: the
   flat horizontal top face of the cabinet itself{lid_hint}, never a rack or anything standing behind or on the cabinet.
   A drawer entity is that drawer's handle marks (plus its front panel if it is a separate mark), not the cabinet body.
   "In the top/middle/bottom layer (or drawer) of the cabinet" means inside that drawer{layer_hint}
7. Two objects into or onto the same place: one place step each; the controller spreads them out.
8. If a named object seems missing, the scene may have changed: an object can be swapped for one of another colour,
   size or shape while the instruction keeps the old words. Then use the object that stands in for it (same kind if
   possible, otherwise the movable object the rest of the instruction does not use). Never leave out a step.
   Colours can be changed on purpose (a sauce bottle may come green, a box red): name products by their shape, size
   {size_hint}and label first, and by colour only last.{cards_rule} A name joining colours ("yellow and white mug", "red and white
   box") is ONE object with those colours, not two.
9. Fixtures (cabinet, stove, rack, microwave, basket, caddy) are not picked up.
10. Containers with parts (a caddy's compartments, a rack's slots): give only the marks of the part meant (e.g. the
   back compartment's own walls and floor; the rack's topmost bar where a bottle would rest).
11. A thing to pick is a separate object standing on the table or on or in something else, never a piece of a fixture
   (a caddy's walls or compartments, a cabinet's side, a drawer front, the stove's body). If the named object is not
   there, rule 8 applies: use the free-standing object that stands in for it.
12. The marks of each entity must be exactly the marks your SEEN line gives that object (or that fixture part).{rgb_rule}

Answer format: for every task a line "### TASK <id>", then its SEEN line, its entity lines, its steps. Nothing else."""


CATALOG = os.path.join(HERE, "catalog", "catalog.png")


def use_cards():
    return os.environ.get("K9D_FF_CARDS", "1") != "0" and os.path.exists(CATALOG)


CARDS_RULE = """ Compare shapes, sizes and labels with the reference cards:
   e.g. a BBQ sauce bottle is short and slim, a salad dressing bottle is taller and wider, ketchup is in between. An
   object that clearly matches the reference card of a product the instruction does NOT name is that product, not a
   stand-in: the stand-in for the named product is the object of the same kind that matches none of the other
   products' cards (e.g. if the instruction names a mug and one mug looks exactly like the "white mug" card while
   another mug looks new, the new-looking mug is the one meant, unless the white mug is the one named)."""


def system_prompt(rgb):
    head = ("You plan for a Franka Panda arm with a two-finger gripper at a table. The robot's own controller does all "
            "motion;\nyou only choose the steps and say which things they apply to.\n\n"
            "For every TASK you get the instruction and the robot's FIRST camera frame of that test, taken before the "
            "robot moves:\n")
    rules = RULES.format(
        kinds=KINDS,
        cards_rule=(CARDS_RULE if use_cards() else ""),
        # K9D-v1's height hints (depth version: the table gives each segment's height)
        lid_hint=("" if rgb else " (the table lists it as a flat horizontal surface at the cabinet's\n   full height)"),
        layer_hint=(";\n   \"on (top of) the cabinet\" means resting on the cabinet's top surface." if rgb else
                    ": the object's top is lower\n   than the cabinet's top surface. \"On (top of) the cabinet\" means resting on the cabinet's top surface: the object's\n"
                    "   bottom is at the cabinet's top height. Use the heights in the table to tell them apart."),
        size_hint=("" if rgb else "(the table's height and extents) "),
        table_use=("; use the table to check sizes and positions (between, next to, on top of, left of)" if not rgb
                   else "; use the table to find marks and to compare sizes in the same picture"),
        rgb_rule=("" if not rgb else "\n13. Give each entity's marks in IMAGE 1 (it shows the whole scene and is the view the "
                  "instruction's directions refer to). Add marks from IMAGE 2 only for the very same object, when you are "
                  "sure (IMAGE 2 is turned 180 degrees and shows only part of the table; two objects of the same kind are "
                  "easy to mix up there). If the object is not visible in IMAGE 1 at all, give its IMAGE 2 marks."))
    return head + (VIEWS_RGB if rgb else VIEWS_RGBD) + "\n\n" + rules


def img_url(path, q=90):
    im = cv2.imread(path)
    ok, buf = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, q])
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode()


def build_user(keys, ffdir, rgb):
    content = []
    if use_cards():
        # K9D-v1's reference cards: how the products named in the ORIGINAL LIBERO instructions look in this simulator
        content.append({"type": "text", "text": "REFERENCE CARDS: how the products named in instructions look in this simulator "
                        "(two views each, from the original training scenes; other objects may also appear in the pictures)."})
        content.append({"type": "image_url", "image_url": {"url": img_url(CATALOG), "detail": "high"}})
    content.append({"type": "text", "text": f"{len(keys)} tasks follow."})
    for k in keys:
        meta = json.load(open(os.path.join(ffdir, k + ".json")))
        content.append({"type": "text", "text": f"### TASK {k}\nINSTRUCTION: {meta['instruction']}\nIMAGE 1, IMAGE 2:"})
        for vi in range(2):
            content.append({"type": "image_url", "image_url": {"url": img_url(os.path.join(ffdir, f"{k}-v{vi}.png")), "detail": "high"}})
        head = ("SEGMENTS (mark: image, colour, centre column %, row %, size px):\n" if rgb else
                "SEGMENTS (number: colour, centre x,y cm, top height, extents):\n")
        content.append({"type": "text", "text": head + meta["table"]})
    return content


def _count():
    try:
        n = int(open(CALLS).read().strip() or 0)
    except Exception:
        n = 0
    return n


import threading
_LOCK = threading.Lock()


def _to_claude(user):
    """The same message in the Claude API's form: pictures as base64 image blocks, at most 1568 px on the long side
    (larger ones the API scales down itself; doing it here keeps the marks' numbers sharp and the cost known)."""
    out = []
    for c in user:
        if c.get("type") == "image_url":
            url = c["image_url"]["url"]
            raw = base64.b64decode(url.split(",", 1)[1])
            im = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
            h, w = im.shape[:2]
            sc_ = 1568.0 / max(h, w)
            if sc_ < 1.0:
                im = cv2.resize(im, (int(w * sc_), int(h * sc_)), interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 92])
            out.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                    "data": base64.b64encode(buf.tobytes()).decode()}})
        else:
            out.append({"type": "text", "text": c["text"]})
    return out


def _luna_budget():
    try:
        B = json.load(open(LUNA_BUDGET))
    except Exception:
        B = {}
    B.setdefault("calls", 0)
    B.setdefault("usd", 0.0)
    return B


def _luna_budget_save(B):
    B["cap_usd"], B["cap_calls"] = LUNA_USD_CAP, LUNA_CALL_CAP
    with open(LUNA_BUDGET + ".tmp", "w") as f:
        json.dump(B, f, indent=1)
    os.replace(LUNA_BUDGET + ".tmp", LUNA_BUDGET)


def _spent():
    try:
        return float(json.load(open(COST_LOG)).get("usd", 0.0))
    except Exception:
        return 0.0


def ask_claude(system, user, max_tokens=None, timeout=1200):
    """One planner call to Claude (Messages API). The key is read from the environment only (ANTHROPIC_API_KEY)."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY is not set")
    with _LOCK:
        n = _count()
        if n >= CALL_CAP:
            raise RuntimeError(f"planner call budget used up ({n} of {CALL_CAP})")
        if _spent() >= COST_CAP:
            raise RuntimeError(f"planner budget used up (${_spent():.2f} of ${COST_CAP:.2f})")
        with open(CALLS, "w") as f:
            f.write(str(n + 1))
    # (16k output tokens: the planner's answers for 10 tasks ran 3-10k tokens with gpt-6-luna; a request that may run
    # very long without streaming can be refused, so not the model's maximum)
    mt = int(max_tokens or os.environ.get("K9D_CLAUDE_MAX_TOKENS", "16000"))
    content = _to_claude(user)
    t0 = time.time()
    data, last = None, None
    for k in range(4):
        body = {"model": MODEL, "max_tokens": mt, "system": system, "messages": [{"role": "user", "content": content}]}
        req = urllib.request.Request(os.environ.get("K9D_CLAUDE_URL", "https://api.anthropic.com/v1/messages"), data=json.dumps(body).encode(),
                                     headers={"content-type": "application/json", "x-api-key": key,
                                              "anthropic-version": "2023-06-01"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read())
            break
        except urllib.error.HTTPError as ex:
            try:
                msg = ex.read().decode("utf-8", "replace")[:300]
            except Exception:
                msg = ""
            last = f"HTTP {ex.code}: {msg}"
            if ex.code == 400 and "max_tokens" in msg and mt > 8192:
                mt = 8192                          # the model allows less: once more with fewer
                continue
            if ex.code in (429, 500, 502, 503, 504, 529) and k < 3:
                time.sleep(20 * (k + 1))           # busy or rate-limited: wait and try again (same call, not counted again)
                continue
            raise RuntimeError(f"Claude API error {last}")
        except (urllib.error.URLError, TimeoutError) as ex:
            last = f"{type(ex).__name__}: {ex}"
            if k < 3:
                time.sleep(20 * (k + 1))
                continue
            raise RuntimeError(f"Claude API unreachable ({last})")
    if data is None:
        raise RuntimeError(f"Claude API: no answer ({last})")
    u = data.get("usage") or {}
    pin, pout = CLAUDE_PRICE.get(MODEL, (2.0, 10.0))
    usd = ((u.get("input_tokens") or 0) * pin + (u.get("output_tokens") or 0) * pout
           + (u.get("cache_creation_input_tokens") or 0) * pin * 1.25 + (u.get("cache_read_input_tokens") or 0) * pin * 0.1) / 1e6
    with _LOCK:
        tot = _spent() + usd
        json.dump({"usd": round(tot, 4), "model": MODEL}, open(COST_LOG, "w"))
    rec = {"call": n + 1, "seconds": round(time.time() - t0, 1), "prompt_tokens": u.get("input_tokens"),
           "completion_tokens": u.get("output_tokens"), "usd": round(usd, 4), "usd_total": round(tot, 4),
           "finish": data.get("stop_reason"), "model": data.get("model", MODEL)}
    with open(USAGE_LOG, "a") as f:
        f.write(json.dumps(rec) + "\n")
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    with open(REPLY_LOG, "a") as f:
        f.write(f"\n===== call {n + 1} ({rec['seconds']} s)\n{text}\n")
    return text, rec


def ask(system, user, max_tokens=32000, effort="medium", timeout=900):
    """One planner call (OpenAI chat completions, or Claude when K9D_PLANNER names a Claude model). The key is read
    from the environment only."""
    if MODEL.startswith("claude"):
        return ask_claude(system, user)
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("OPENAI_API_KEY is not set")
    if MODEL != "gpt-6-luna":
        raise RuntimeError(f"only gpt-6-luna may plan (asked for {MODEL})")
    with _LOCK:
        n = _count()
        if n >= CALL_CAP:
            raise RuntimeError(f"planner call budget used up ({n} of {CALL_CAP})")
        B = _luna_budget()
        if B["calls"] >= LUNA_CALL_CAP:
            raise RuntimeError(f"luna budget used up ({B['calls']} of {LUNA_CALL_CAP} calls)")
        if B["usd"] + (B.get("in_flight", 0) + 1) * LUNA_CALL_MAX_USD > LUNA_USD_CAP:
            raise RuntimeError(f"luna budget used up (${B['usd']:.3f} spent, ${LUNA_USD_CAP:.2f} cap)")
        B["calls"] += 1
        B["in_flight"] = B.get("in_flight", 0) + 1
        _luna_budget_save(B)
        with open(CALLS, "w") as f:
            f.write(str(n + 1))
    body = {"model": MODEL, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_completion_tokens": max_tokens, "reasoning_effort": effort}
    req = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"}, method="POST")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except Exception:
        with _LOCK:                       # (a failed call is not billed; its place is freed)
            B = _luna_budget()
            B["in_flight"] = max(0, B.get("in_flight", 0) - 1)
            B["failed"] = B.get("failed", 0) + 1
            _luna_budget_save(B)
        raise
    u = data.get("usage") or {}
    pt, ct = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
    cached = int((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    usd = ((pt - cached) * LUNA_PRICE[0] + cached * LUNA_PRICE[1] + ct * LUNA_PRICE[2]) / 1e6
    with _LOCK:
        B = _luna_budget()
        B["in_flight"] = max(0, B.get("in_flight", 0) - 1)
        B["usd"] = round(B["usd"] + usd, 6)
        B["tokens_in"] = B.get("tokens_in", 0) + pt
        B["tokens_out"] = B.get("tokens_out", 0) + ct
        _luna_budget_save(B)
    rec = {"call": n + 1, "seconds": round(time.time() - t0, 1), "usd": round(usd, 5), "prompt_tokens": u.get("prompt_tokens"),
           "completion_tokens": u.get("completion_tokens"),
           "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens"), "effort": effort,
           "finish": data["choices"][0].get("finish_reason"), "model": data.get("model", MODEL)}
    with open(USAGE_LOG, "a") as f:
        f.write(json.dumps(rec) + "\n")
    text = data["choices"][0]["message"].get("content") or ""
    with open(REPLY_LOG, "a") as f:
        f.write(f"\n===== call {n + 1} ({rec['seconds']} s)\n{text}\n")
    return text, rec


def _nums(txt):
    nums = set()
    for a, b in re.findall(r"(\d+)\s*[\-–]\s*(\d+)", txt):
        nums.update(range(int(a), int(b) + 1))
    nums.update(int(x) for x in re.findall(r"\d+", re.sub(r"\d+\s*[\-–]\s*\d+", "", txt)))
    return nums


def seen_groups(body):
    """The things the planner says it sees, as groups of marks. Two forms occur: "name (marks); ..." and
    "marks: name; ...". In the first form each bracket is one thing (a part named inside another's entry, e.g. a knob
    of a stove, is its own thing)."""
    m = re.search(r"^\s*SEEN:\s*(.+)$", body, flags=re.M)
    if not m:
        return []
    paren = re.findall(r"\(([\d,\s\-–]+)\)", m.group(1))
    if paren:
        return [g for g in (_nums(x) for x in paren) if g]
    groups = []
    for part in re.split(r";", m.group(1)):
        lead = re.match(r"\s*([\d,\s\-–]+)", part)
        if not lead:
            continue
        nums = set()
        for a, b in re.findall(r"(\d+)\s*[\-–]\s*(\d+)", lead.group(1)):
            nums.update(range(int(a), int(b) + 1))
        nums.update(int(x) for x in re.findall(r"\d+", re.sub(r"\d+\s*[\-–]\s*\d+", "", lead.group(1))))
        if nums:
            groups.append(nums)
    return groups


def parse(text):
    out = {}
    parts = re.split(r"^\s*#+\s*TASK\s+(\S+)\s*$", text or "", flags=re.M)
    for k in range(1, len(parts) - 1, 2):
        body = parts[k + 1]
        ents, steps = {}, []
        for m in re.finditer(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*([a-z_ ]+?)\s*:\s*([\d,\s\-–]+)\s*$", body, flags=re.M):
            nums = set()
            for a, b in re.findall(r"(\d+)\s*[\-–]\s*(\d+)", m.group(3)):
                nums.update(range(int(a), int(b) + 1))
            nums.update(int(x) for x in re.findall(r"\d+", re.sub(r"\d+\s*[\-–]\s*\d+", "", m.group(3))))
            ents[m.group(1)] = dict(kind=m.group(2).strip(), marks=sorted(nums))
        for cmd in re.findall(r"\{([^{}]+)\}", body):
            mm = re.match(r"\s*([a-z_]+)\s*\((.*)\)\s*$", cmd)
            if mm:
                steps.append([mm.group(1)] + [a.strip().strip("'\"") for a in mm.group(2).split(",") if a.strip()])
        out[parts[k]] = dict(entities=ents, steps=steps, seen=[sorted(g) for g in seen_groups(body)])
    return out


ARGS = {"pick": 1, "place_on": 1, "place_in": 1, "place_next_to": 2, "open": 1, "close": 1, "turn_on": 1, "turn_off": 1, "push": 3}


def check(plan):
    errs, held = [], None
    for st in plan["steps"]:
        op, args = st[0], st[1:]
        if op not in ARGS or len(args) != ARGS[op]:
            errs.append(f"bad step {st}")
            continue
        for a in args:
            if a not in ("left", "right", "front", "back") and a not in plan["entities"]:
                errs.append(f"step {st}: unknown entity {a}")
        if op == "pick":
            if held:
                errs.append(f"pick while holding {held}")
            held = args[0]
        elif op.startswith("place"):
            if not held:
                errs.append(f"{op} with empty hand")
            held = None
        elif held and op != "push":
            errs.append(f"{op} while holding {held}")
    if held:
        errs.append("ends holding")
    groups = [set(g) for g in plan.get("seen", [])]
    if groups:
        # one mark is one thing: a mark the SEEN line gives to two different things is a mix-up (seen: a stove's
        # knob and a dark bottle both given the bottle's mark; the knob was then looked for at the bottle)
        for nm, e in plan["entities"].items():
            for mk in e["marks"]:
                if sum(mk in g for g in groups) > 1:
                    errs.append(f"{nm}'s mark {mk} is given to more than one thing in SEEN")
        for st in plan["steps"]:
            if st[0] == "pick" and st[1] in plan["entities"]:
                mk = set(plan["entities"][st[1]]["marks"])
                if not any(mk <= g for g in groups):
                    errs.append(f"{st[1]}'s marks {sorted(mk)} are not one object of the SEEN line")
    return errs


def plan_batch(keys, ffdir, out, rgb=False, effort="medium"):
    text, rec = ask(system_prompt(rgb), build_user(keys, ffdir, rgb), effort=effort)
    plans = parse(text)
    allp = json.load(open(out)) if os.path.exists(out) else {}
    for k in keys:
        p = plans.get(k)
        if p is None:
            print(k, "MISSING", flush=True)
            continue
        p["errors"] = check(p)
        p["planner"] = dict(model=rec["model"], call=rec["call"], frame=json.load(open(os.path.join(ffdir, k + ".json"))).get("frame_sha"))
        allp[k] = p
        print(k, p["entities"], p["steps"], p["errors"] or "", flush=True)
    tmp = out + ".tmp"
    json.dump(allp, open(tmp, "w"), indent=1)
    os.replace(tmp, out)
    print("call", rec["call"], rec["seconds"], "s", rec["prompt_tokens"], "in", rec["completion_tokens"], "out", rec["finish"], flush=True)
    return plans


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--keys", required=True, help="comma list of suite-task keys (one call per --batch keys)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--rgb", action="store_true")
    ap.add_argument("--batch", type=int, default=10)
    ap.add_argument("--effort", default="medium")
    a = ap.parse_args()
    keys = a.keys.split(",")
    for i in range(0, len(keys), a.batch):
        plan_batch(keys[i:i + a.batch], a.dir, a.out, rgb=a.rgb, effort=a.effort)
