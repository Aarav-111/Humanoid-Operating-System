"""Scene description for gpt-6-luna and plan parsing (K9D planner on the real LIBERO / LIBERO-Pro simulator).

The planner sees: the instruction, every object and fixture with its type, position, size and what it rests on
or is inside, open/closed and on/off states, and the named places of the scene. It never sees the goal."""
import json, os, re, time, urllib.request, ssl
import numpy as np

from skills import Geo, cloud

MODEL = os.environ.get("K9D_MODEL", "gpt-6-luna")      # the planner; gpt-6.2-sol only where the user allowed it
CALL_LOG = os.environ.get("K9D_CALL_LOG", "/home/claude/k9d_tests/live2/calls.txt")
USAGE_LOG = os.environ.get("K9D_USAGE_LOG", "/home/claude/libero/k9lp/usage.jsonl")
REPLY_LOG = os.environ.get("K9D_REPLY_LOG", "/home/claude/libero/k9lp/replies.txt")


def words(cls):
    return re.sub(r"(?<!^)(?=[A-Z])", " ", cls).lower().replace("  ", " ").strip()


def cm(v):
    return f"({v[0] * 100:.0f}, {v[1] * 100:.0f}, {v[2] * 100:.0f})"


def describe(env, ep_id):
    E = env.env
    geo = Geo(env)
    lines = [f"### EPISODE {ep_id}", f"INSTRUCTION: {env.language_instruction.strip()}"]
    lines.append("OBJECTS (movable; position = center of the bottom in cm; size = width x depth x height cm):")
    boxes = {}
    for n in list(E.objects_dict) + list(E.fixtures_dict):
        P = cloud(geo, n, 3)
        boxes[n] = (P.min(0), P.max(0), P)
    sites = {k: v for k, v in E.object_sites_dict.items()}
    for n in E.objects_dict:
        lo, hi, P = boxes[n]
        ctr = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
        rel = []
        # rests on: another object or fixture just under this one
        foot = P[P[:, 2] < lo[2] + 0.01][:, :2]
        for m, (lo2, hi2, P2) in boxes.items():
            if m == n:
                continue
            near = P2[(np.abs(P2[:, 2] - lo[2]) < 0.025)]
            if len(near) and len(foot):
                d = np.min(np.linalg.norm(near[:, None, :2] - foot[None, :: max(1, len(foot) // 40), :], axis=2))
                if d < 0.01 and hi2[2] < hi[2]:
                    rel.append(f"on {m}")
        pos = E.sim.data.body_xpos[E.obj_body_id[n]]
        for s, so in sites.items():
            if "init_region" in s or not hasattr(so, "in_box"):
                continue
            try:
                sid = E.sim.model.site_name2id(s)
                inside = so.in_box(E.sim.data.site_xpos[sid], E.sim.data.site_xmat[sid].reshape(3, 3), pos)
            except Exception:
                inside = False
            if inside and ("contain" in s or "region" in s) and ("drawer" in s or "contain" in s or "heating" in s or s.endswith(("top_region", "middle_region", "bottom_region"))):
                rel.append(f"inside {s}")
        size = (hi - lo) * 100
        lines.append(f"- {n}: {words(type(E.objects_dict[n]).__name__)}, at {cm(ctr)}, size {size[0]:.0f}x{size[1]:.0f}x{size[2]:.0f}"
                     + (f", {'; '.join(sorted(set(rel)))}" if rel else ""))
    lines.append("FIXTURES (do not move):")
    for n in E.fixtures_dict:
        lo, hi, P = boxes[n]
        ctr = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
        st = []
        os_ = E.object_states_dict.get(n)
        o = E.fixtures_dict[n]
        if hasattr(o, "turn_on"):
            st.append("ON" if os_.turn_on() else "OFF")
        if type(o).__name__ == "Microwave":
            st.append("door OPEN" if os_.is_open() else "door CLOSED")
        size = (hi - lo) * 100
        lines.append(f"- {n}: {words(type(o).__name__)}, at {cm(ctr)}, size {size[0]:.0f}x{size[1]:.0f}x{size[2]:.0f}" + (f", {', '.join(st)}" if st else ""))
    lines.append("PLACES (named spots; center in cm):")
    init_zones = {a[2] for a in E.parsed_problem.get("initial_state", []) if len(a) == 3 and a[0].lower() == "on"}
    for s, so in sites.items():
        if "init_region" in s:
            continue
        if getattr(so, "parent_name", None) is None and s in init_zones:
            continue                                     # where objects were placed at the start: not a goal spot
        try:
            sid = E.sim.model.site_name2id(s)
            p = E.sim.data.site_xpos[sid]
        except Exception:
            continue
        extra = ""
        if getattr(so, "joints", None):
            stt = E.object_states_dict[s]
            extra = ", drawer OPEN" if stt.is_open() else ", drawer CLOSED"
        lines.append(f"- {s}: at {cm(p)}{extra}")
    return "\n".join(lines)


SYSTEM = """You plan for a Franka Panda arm with a two-finger gripper working at a table in a simulator.
You get one or more EPISODES. Each has an INSTRUCTION and the exact scene: every movable object, every fixture,
their positions (x grows away from the robot, y grows to the robot's left, z is height; all in cm), what each
object rests on or is inside, open/closed and on/off states, and the named PLACES of the scene.
Your job is only to choose the steps; the robot's own controller does all motion.

Steps (one per line, each in braces, names copied exactly from the scene):
{pick(OBJECT)}                 grasp a movable object (the hand must be empty)
{place_on(TARGET)}             put the held object on an object or on a named PLACE
{place_in(TARGET)}             put the held object into a container PLACE (basket, drawer, microwave, caddy compartment)
{open(DRAWER_PLACE)}           open a drawer, named by its place, e.g. wooden_cabinet_1_top_region
{close(DRAWER_PLACE or DOOR)}  close a drawer (its place) or a door (the microwave name)
{turn_on(STOVE)} / {turn_off(STOVE)}
{push(OBJECT, PLACE)}          slide a plate along the table to a place (plates cannot be lifted)

Rules:
R1. Do exactly what the instruction asks, in a sensible order, and nothing else. Read the instruction literally:
    it may ask for a different object, drawer, place or state than the scene suggests is usual.
R2. Match each thing the instruction names to the scene by its type words (a "bowl" is an object whose type says
    bowl; "the cabinet" is the cabinet fixture; "the stove" is the stove). Words like big, yellow, red, white,
    akita may be part of a type; a single object of the named kind is the one meant.
R3. Spatial words decide between objects of the same kind: use the "on ..." / "inside ..." facts first, then the
    coordinates ("between A and B" = the one whose x,y lies between them; "next to A" = the closest one to A;
    "table center" = the one nearest the middle of the objects; "not between ..." = the other one).
    LEFT/RIGHT in instructions are as seen by the camera that faces the robot across the table: "left" means the
    smaller y, "right" the larger y (the camera's left is the robot's right).
R4. Containers: "in/into/inside" a basket, drawer, microwave or caddy compartment -> place_in with that container's
    place. "on/onto/on top of" -> place_on with the object, or with the place that names that surface (a stove's
    cook_region, a cabinet's top_side, a rack's top_region, a table's ..._region for "front of", "left of", "right of").
R5. A closed drawer must be opened before something is put into it. Close a drawer or door only if asked.
    Always write an open step before putting something into a drawer (it is skipped if the drawer is already open).
R6. "Turn on/switch on" -> turn_on; "turn off/switch off" -> turn_off. Always write the step the instruction asks
    for, even if the scene already shows that state: the same plan is reused on other starting scenes, and the
    controller skips a step that is already done.
R7. Plates are moved with push(plate, place) when they must slide along the table; to put a plate on top of
    something else, use pick and place_on.
R8. Two objects onto the same place: place each with its own place_on step; the controller spreads them out.
R9. Never leave out a step because a named object seems missing. Scenes are sometimes changed: an object can be
    swapped for one with another color, size or shape while the instruction keeps the old words. Then the object
    meant is the movable object that stands in for it: the same kind if there is one (e.g. "the yellow and white
    mug" -> the only mug-like object left), otherwise the movable object the rest of the instruction does not use.
R10. When several objects fit the words, prefer the one whose type adds no color the instruction does not say
    ("the white mug" is a plain porcelain mug, not a "white yellow mug").

Answer format: for every episode, a line "### EPISODE <id>" followed by its steps, nothing else."""


def parse_plans(text):
    out = {}
    parts = re.split(r"^\s*#+\s*EPISODE\s+(\S+)\s*$", text or "", flags=re.M)
    for k in range(1, len(parts) - 1, 2):
        steps = []
        for cmd in re.findall(r"\{([^{}]+)\}", parts[k + 1]):
            m = re.match(r"\s*([a-z_]+)\s*\((.*)\)\s*$", cmd)
            if not m:
                continue
            args = [a.strip().strip("'\"") for a in m.group(2).split(",") if a.strip()]
            steps.append([m.group(1)] + args)
        out[parts[k]] = steps
    return out


VALID = {"pick": 1, "place_on": 1, "place_in": 1, "open": 1, "close": 1, "turn_on": 1, "turn_off": 1, "push": 2}


def check_plan(env, steps):
    E = env.env
    names = set(E.objects_dict) | set(E.fixtures_dict) | set(E.object_sites_dict)
    errs = []
    held = None
    for i, st in enumerate(steps):
        op, args = st[0], st[1:]
        if op not in VALID or len(args) != VALID[op]:
            errs.append(f"step {i + 1} {st}: unknown step or wrong number of names")
            continue
        for a in args:
            if a not in names:
                errs.append(f"step {i + 1}: '{a}' is not in the scene")
        if op == "pick":
            if held:
                errs.append(f"step {i + 1}: the hand already holds {held}")
            held = args[0]
        elif op in ("place_on", "place_in"):
            if not held:
                errs.append(f"step {i + 1}: nothing is held")
            held = None
        elif held:
            errs.append(f"step {i + 1}: {op} needs an empty hand (holding {held})")
    if held:
        errs.append(f"the plan ends still holding {held}")
    return errs


def _count_call():
    try:
        n = int(open(CALL_LOG).read().strip() or 0)
    except Exception:
        n = 0
    open(CALL_LOG, "w").write(str(n + 1))
    return n + 1


def ask(system, user, max_tokens=32000, effort="medium", timeout=420):
    # (2 Dec 2026: every luna call must go through vplan_ff.ask, which counts it against the user's $2 / 300-call budget)
    raise RuntimeError("lpplan.ask is retired: planner calls go through vplan_ff.ask (budget-guarded)")
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("OPENAI_API_KEY is not set")
    body = {"model": MODEL, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_completion_tokens": max_tokens, "reasoning_effort": effort}
    n = _count_call()
    req = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"}, method="POST")
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read())
    u = data.get("usage") or {}
    rec = {"call": n, "seconds": round(time.time() - t0, 1), "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
           "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens"), "effort": effort,
           "finish": data["choices"][0].get("finish_reason"), "phase": "libero-pro-real", "model": MODEL}
    with open(USAGE_LOG, "a") as f:
        f.write(json.dumps(rec) + "\n")
    text = data["choices"][0]["message"].get("content") or ""
    with open(REPLY_LOG, "a") as f:
        f.write(f"\n===== call {n} ({rec['seconds']} s)\n{text}\n")
    return text, rec
