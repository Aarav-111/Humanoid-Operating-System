"""(prompt v4) gpt-6-luna plans from the cameras: per task, it sees the instruction and two camera images of a practice setup with
numbered segments (set-of-marks) plus what the depth camera measured for each segment. It names the entities by
segment numbers and lists the steps. It never sees simulator state, object names or goals."""
import os, sys, re, json, base64, argparse
import cv2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lpplan import ask

HERE = os.path.dirname(os.path.abspath(__file__))
PRACTICE = os.path.join(HERE, "practice")

KINDS = ("bowl, plate, mug, cup, ramekin, bottle, can, box, carton, jar, book, moka_pot, pan, fruit, other_object, "
         "basket, tray, caddy_compartment, cabinet_top, drawer, stove_burner, stove_knob, microwave, microwave_door, rack, table_spot")

SYSTEM = f"""You plan for a Franka Panda arm with a two-finger gripper at a table. The robot's own controller does all motion;
you only choose the steps and say which things they apply to.

For every TASK you get the instruction and what the robot's cameras see in a practice setup of that task:
IMAGE 1: the fixed camera that faces the robot across the table (the robot is at the top of this image).
IMAGE 2: the camera on the robot's hand, looking straight down (the top of this image is the far side of the table,
away from the robot, so it is turned 180 degrees from IMAGE 1).
IMAGE 3 (when given): close-up views of single objects (two views of each, side by side), taken by the hand camera;
use them to read labels and recognise objects. The numbers are the same segments. Products here need not look like
the real brands: compare with the REFERENCE CARDS (label colours, text, cap, shape, size) and decide from that.
Both images show the same numbered segments (marks), outlined, found by the robot's depth camera. A segment can be a
whole object or only part of one (a bowl's rim and its inside, the faces of a box, a drawer handle, a stove's burner
and knob). A table lists for each segment its colour, centre (cm, x grows toward the camera of IMAGE 1, y grows to
the right of IMAGE 1), height above the table and extent.

Answer for each task: first a line "SEEN:" naming every object in IMAGE 3 by its marks with what you can read or see
on it (e.g. "SEEN: 16 can, blue label, text 'SOUP'; 12 grey bottle, green cap; ..."), then the entities the steps
need, then the steps.
Entity line:  NAME = KIND: mark, mark, ...      (NAME is a capital letter; list every mark that belongs to that thing)
KIND is one of: {KINDS}.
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
3. Use the images to recognise things; use the table to check sizes and positions (between, next to, on top of, left of).
   An object resting on another (a bowl on a box, a mug on a plate) is a separate entity: give only its own marks.
4. A drawer must be opened before something is put into it: write {{open(D)}} before {{place_in(D)}}, even if it looks
   open (the step is skipped if it is). Close a drawer or door only if asked; then write {{close(...)}} at the end.
5. "Turn on/off the stove" -> turn_on/turn_off with the knob. Always write the step asked for.
6. "On the stove" means on its burner (stove_burner). "On top of the cabinet" (or "of the drawer") -> cabinet_top: the
   flat horizontal top face of the cabinet itself (the table lists it as a flat horizontal surface at the cabinet's
   full height), never a rack or anything standing behind or on the cabinet.
   A drawer entity is that drawer's handle marks (plus its front panel if it is a separate mark), not the cabinet body.
   "In the top/middle/bottom layer (or drawer) of the cabinet" means inside that drawer: the object's top is lower
   than the cabinet's top surface. "On (top of) the cabinet" means resting on the cabinet's top surface: the object's
   bottom is at the cabinet's top height. Use the heights in the table to tell them apart.
7. Two objects into or onto the same place: one place step each; the controller spreads them out.
8. If a named object seems missing, the scene may have changed: an object can be swapped for one of another colour,
   size or shape while the instruction keeps the old words. Then use the object that stands in for it (same kind if
   possible, otherwise the movable object the rest of the instruction does not use). Never leave out a step.
   Colours can be changed on purpose (a sauce bottle may come green, a box red): name products by their shape, size
   (the table's height and extents) and label text first, and by colour only last. Compare sizes with the reference
   cards: e.g. a BBQ sauce bottle is short and slim, a salad dressing bottle is taller and wider, ketchup is in between.
   An object that clearly matches the reference card of a product the instruction does NOT name is that product, not
   a stand-in: the stand-in for the named product is the object of the same kind that matches none of the other
   products' cards (e.g. if the instruction names a mug and one mug looks exactly like the "white mug" card while
   another mug looks new, the new-looking mug is the one meant, unless the white mug is the one named).
   A name joining colours ("yellow and white mug", "red and white box") is ONE object with those colours, not two.
9. Fixtures (cabinet, stove, rack, microwave, basket, caddy) are not picked up.
10. Containers with parts (a caddy's compartments, a rack's slots): give only the marks of the part meant (e.g. the
   back compartment's own walls and floor; the rack's topmost bar where a bottle would rest).
11. A thing to pick is a separate object standing on the table or on or in something else, never a piece of a fixture
   (a caddy's walls or compartments, a cabinet's side, a drawer front, the stove's body). If the named object is not
   there, rule 8 applies: use the free-standing object that stands in for it.
12. The marks of each entity must be exactly the marks your SEEN line gives that object (or that fixture part).

Answer format: for every task a line "### TASK <id>", then its SEEN line, its entity lines, its steps. Nothing else."""


def img_url(path, q=90):
    im = cv2.imread(path)
    ok, buf = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, q])
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode()


CATALOG = os.path.join(HERE, "catalog", "catalog.png")


def build_user(keys):
    content = []
    if os.path.exists(CATALOG):
        content.append({"type": "text", "text": "REFERENCE CARDS: how the products named in instructions look in this simulator "
                        "(two views each, from the original training scenes; other objects may also appear in the pictures)."})
        content.append({"type": "image_url", "image_url": {"url": img_url(CATALOG), "detail": "high"}})
    content.append({"type": "text", "text": f"{len(keys)} tasks follow."})
    for k in keys:
        meta = json.load(open(os.path.join(PRACTICE, k + ".json")))
        nimg = 3 if os.path.exists(os.path.join(PRACTICE, f"{k}-v2.png")) else 2
        content.append({"type": "text", "text": f"### TASK {k}\nINSTRUCTION: {meta['instruction']}\nIMAGE 1, IMAGE 2" + (", IMAGE 3:" if nimg == 3 else ":")})
        for vi in range(nimg):
            content.append({"type": "image_url", "image_url": {"url": img_url(os.path.join(PRACTICE, f"{k}-v{vi}.png")), "detail": "high"}})
        content.append({"type": "text", "text": "SEGMENTS (number: colour, centre x,y cm, top height, extents):\n" + meta["table"]})
    return content


def seen_groups(body):
    """The SEEN line as groups of marks (one group per thing named)."""
    m = re.search(r"^\s*SEEN:\s*(.+)$", body, flags=re.M)
    if not m:
        return []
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
        for m in re.finditer(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*([a-z_ ]+?)\s*:\s*([\d,\s]+)\s*$", body, flags=re.M):
            ents[m.group(1)] = dict(kind=m.group(2).strip(), marks=[int(x) for x in re.findall(r"\d+", m.group(3))])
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
    # a thing to pick must be one thing of the SEEN line (its marks all inside one named group)
    groups = [set(g) for g in plan.get("seen", [])]
    if groups:
        for st in plan["steps"]:
            if st[0] == "pick" and st[1] in plan["entities"]:
                mk = set(plan["entities"][st[1]]["marks"])
                if not any(mk <= g for g in groups):
                    errs.append(f"{st[1]}'s marks {sorted(mk)} are not one object of the SEEN line")
    return errs


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--keys", required=True, help="comma list of suite-task keys")
    ap.add_argument("--out", required=True)
    ap.add_argument("--effort", default="medium")
    a = ap.parse_args()
    keys = a.keys.split(",")
    text, rec = ask(SYSTEM, build_user(keys), max_tokens=32000, effort=a.effort, timeout=900)
    plans = parse(text)
    allp = json.load(open(a.out)) if os.path.exists(a.out) else {}
    for k in keys:
        p = plans.get(k)
        if p is None:
            print(k, "MISSING")
            continue
        p["errors"] = check(p)
        allp[k] = p
        print(k, p["entities"], p["steps"], p["errors"] or "")
    json.dump(allp, open(a.out, "w"), indent=1)
    print("call", rec["call"], rec["seconds"], "s", rec["prompt_tokens"], "in", rec["completion_tokens"], "out")
