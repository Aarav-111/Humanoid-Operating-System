"""LIBERO-PRO evaluation exactly as in the official protocol (LIBERO-PRO README + openvla-oft run_libero_eval.py):
OffScreenRenderEnv per task with 256x256 cameras, env.seed(0), 50 trials per task on the task's own init states
(episode k uses init state k, in order, in the same env), 10 waiting steps with the dummy action [0,0,0,0,0,0,-1],
then at most TASK_MAX_STEPS policy steps; success = the env's done flag. The only change to the env: the cameras
also return depth (camera_depths=True). The policy is K9D-V (cameras + depth + own joints + instruction)."""
import os, sys, json, time, argparse, traceback
os.environ.setdefault("MUJOCO_GL", "egl")
import numpy as np
import multiprocessing as mp

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

TASK_MAX_STEPS = {"libero_goal": 300, "libero_spatial": 220, "libero_10": 520, "libero_object": 280, "libero_90": 400}
NUM_STEPS_WAIT = 10
NUM_TRIALS = 50
DUMMY = [0, 0, 0, 0, 0, 0, -1]
SETS = {"orig": "", "obj": "_object", "pos": "_swap", "sem": "_lan", "task": "_task", "env": "_env"}


def base_suite(name):
    for b in TASK_MAX_STEPS:
        if name.startswith(b):
            return b
    raise KeyError(name)


def _place_watched(sk, log, do, redo_pick=False, after_slip=None):
    """Put the held thing down; if it slips out of the fingers on the way, find it, pick it up once more, go on.
    redo_pick: the step itself picks the thing up (a push done as lift-and-place, a microwave or rack put): after
    finding it again the whole step is done once more."""
    from skills import Slipped, SkillError
    hname = sk.held["name"] if sk.held else None
    g_ = (sk.held or {}).get("grasp") or {}
    if (sk.held and g_.get("kind") == "rim" and not sk.arm.slip_watch and float(sk.held.get("open0", 0)) > 0.003
            and os.environ.get("K9D_SLIP_FLOOR", "1") != "0"):
        # v2 (general): a thin rim (a plate's, a bowl's) reads 3-10 mm while held and 1-2 mm once the fingers have shut
        # on nothing: while it is carried, the hand is watched for that every step (seen: a plate dropped at t=132 and
        # the empty hand carried on to the cabinet top until t=210; the episode then ran out of steps)
        sk.arm.slip_floor = float(os.environ.get("K9D_SLIP_FLOOR_MM", "1.6")) / 1000.0
    try:
        return do()
    except Slipped:
        hname = hname or getattr(sk, "_carrying", None)
        if not hname:
            raise
        log(f"  {hname} slipped out of the hand on the way: finding it and picking it up again")
        sk.held = None
        sk.arm.tilt = 0.0
        sk.arm.set_grip(False, 4)
        cur = sk.arm.pos()
        lost_at = cur[:2].copy()                # it fell from the hand here: look near here
        Rc = sk.arm.rot()
        tilt_now = float(np.degrees(np.arccos(np.clip(-Rc[2, 2], -1.0, 1.0))))
        if tilt_now > 30.0 and os.environ.get("K9D_SLIP_KEEP_TURN", "1") != "0":
            # v2 (general): the hand was turned far from pointing down (laying a bottle down, 70 deg) when it slipped:
            # turning it straight back down right there, far out, jammed the arm twice (178 steps, seen). Up and in
            # toward the base first, still turned as it is; the next moves turn it down where that is easy
            sk.arm.goto(cur + np.array([0, 0, 0.04]), R=Rc, tol=0.02, max_n=8, rtol=0.5)
            r_ = cur[:2] - sk.base_xy
            if hasattr(sk, "reach") and sk.reach(cur[:2], cur[2]) > 0.55:
                p_in = sk.arm.pos() + np.array([*(-r_ / (np.linalg.norm(r_) + 1e-9) * 0.10), 0.04])
                sk.arm.goto(p_in, R=Rc, tol=0.03, max_n=12, rtol=0.5)
        else:
            sk.arm.goto(cur + np.array([0, 0, 0.04]), tol=0.02, max_n=10, rtol=0.4)
        if hasattr(sk, "clear_view"):
            sk.clear_view()                     # v2: the arm out of the fixed camera's way before looking again
        sk.refresh(moved=(hname,))
        if hasattr(sk, "find_again") and sk.find_again(hname, near=lost_at, radius=0.30):
            log(f"  {hname} found again")
        aim = getattr(sk, "_place_aim", None)
        if (aim is not None and aim.get("name") == hname and aim.get("mode") == "in" and hasattr(sk, "placed_ok")
                and os.environ.get("K9D_SLIP_IN_OK", "1") != "0"):
            # v2 (general): it slipped out right over where it was going (a bottle being laid down in a drawer fell
            # the rest of the way and lay flat in it - and was then picked out again and the time ran out, seen):
            # if the cameras now see it in there, the put is done
            try:
                tgt_ = aim["target"]
                kind_t = sk.ent[tgt_].kind.lower() if tgt_ in sk.ent else ""
                if "drawer" in kind_t and hasattr(sk, "drawer_inside"):
                    # in a drawer anywhere counts (not just the spot it was aimed at): within the open part's
                    # floor as the cameras see it, lying on that floor
                    sk.relocate(hname)
                    P_ = sk.ent[hname].P
                    ctr_, half_, floor_, Q_ = sk.drawer_inside(tgt_)
                    ok_ = False
                    if len(P_) >= 10 and len(Q_) > 20:
                        # in the drawer's own frame: across it within its seen width; along it from its handle side
                        # back past the cabinet's face (the drawer goes on in there, under the cabinet's top)
                        c0_, n_, face_, _v, _b = sk.drawer_geom(tgt_)
                        t_ = np.array([-n_[1], n_[0]])
                        c_ = np.median(P_[:, :2], 0)
                        latQ = (Q_[:, :2] - c0_[:2]) @ t_
                        alQ = Q_[:, :2] @ n_
                        l_lo, l_hi = np.percentile(latQ, [2, 98])
                        a_hi = float(np.percentile(alQ, 98))
                        lat_c, al_c = float((c_ - c0_[:2]) @ t_), float(c_ @ n_)
                        zb_ = float(np.percentile(P_[:, 2], 5))
                        back_ = float(os.environ.get("K9D_DRAWER_BACK", "0.12"))
                        # (its middle as fitted can sit off the real one: the model fitted is the thing standing, the
                        # thing now lies; 2 cm across is allowed - beside the drawer, on the table, its middle would be
                        # at least its own half width plus the drawer's wall beyond the floor's edge)
                        ok_ = bool(l_lo - 0.02 <= lat_c <= l_hi + 0.02 and face_ - back_ <= al_c <= a_hi + 0.005
                                   and zb_ < floor_ + 0.03)
                        log(f"  check {hname} in {tgt_} (anywhere inside): across {lat_c:.3f} in {l_lo:.3f}..{l_hi:.3f}, along "
                            f"{al_c:.3f} in {face_ - back_:.3f}..{a_hi:.3f}, bottom {zb_:.3f} vs floor {floor_:.3f}: "
                            f"{'in' if ok_ else 'not in'}")
                else:
                    ok_ = sk.placed_ok(hname, tgt_, aim["mode"])
                if ok_:
                    log(f"  {hname} fell into {tgt_} anyway: the put is done")
                    if (os.environ.get("K9D_FELL_IN_DRAWER", "0") != "0" and tgt_ in sk.ent
                            and "drawer" in sk.ent[tgt_].kind.lower()):
                        # v2 (general): remember what is in the drawer also when it fell in (the jam check after a
                        # stalled close looks for that thing sticking up; it found "nothing of None", seen)
                        sk._in_drawer = getattr(sk, "_in_drawer", {})
                        sk._in_drawer[tgt_] = hname
                    if getattr(sk, "_laying", None) == hname:
                        # it slipped while being laid down: it lies there now (its model, fitted standing, does not)
                        sk._placed_at = dict(name=hname, xy=np.median(sk.ent[hname].P[:, :2], 0), surf=float(aim["surf"]),
                                             height=0.0, laid=True)
                        sk._placed_at["height"] = float(sk._own_height(hname, 1.0, True)) if hasattr(sk, "_own_height") else 0.05
                    return hname
            except Exception as ex:
                log(f"  ({hname}: could not check where it fell: {ex})")
        if after_slip is not None and os.environ.get("K9D_AFTER_SLIP", "1") != "0":
            # v2 (general): a plate that slipped out of a rim pinch would most likely slip again: move it the other
            # way (pressed on its floor and dragged along the table) from where it fell (seen: lifted twice, slipped
            # twice, out of steps; dragging works on most tables, lifting on the rest - so lift first, drag after)
            sk.held = None
            log(f"  {hname}: dragging it along the table instead of lifting it again")
            try:
                if after_slip():
                    return True
            except SkillError as ex:
                log(f"  {hname}: the drag did not work ({ex})")
        if not redo_pick:
            sk.pick(hname)
        return do()


def plan_repair(sk, steps, log):
    """v2: a drawer must be open before something is put into it. When the plan puts something into a drawer it never
    opened, open it first (before the pick, while the hand is empty); open() skips a drawer that is fully open."""
    steps = [list(s) for s in steps]
    if os.environ.get("K9D_PLAN_REPAIR", "1") != "1":
        return steps
    if os.environ.get("K9D_PLAN_MODE", "1") != "0":
        # v2 (general): the place step must match what the target is (the planner's list says so too): things go INTO
        # a drawer, a basket, a microwave or a caddy's compartment, and ON a plate, a burner or a cabinet's top. A step
        # with the other word is turned round (put "on" a basket, the thing would be let go on its rim)
        IN_K, ON_K = ("drawer", "basket", "microwave", "compartment"), ("plate", "stove_burner", "burner", "cabinet_top")
        for st in steps:
            if st[0] in ("place_on", "place_in") and len(st) > 1 and st[1] in sk.ent:
                k_ = sk.ent[st[1]].kind.lower()
                if "door" in k_:
                    continue
                want = "place_in" if any(w in k_ for w in IN_K) else ("place_on" if any(w in k_ for w in ON_K) else st[0])
                if want != st[0]:
                    log(f"  plan: {st[0]}({st[1]}) -> {want}({st[1]}) ({st[1]} is a {k_})")
                    st[0] = want
    for j, st in enumerate(list(steps)):
        if st[0] == "place_in" and len(st) > 1 and st[1] in sk.ent and "drawer" in sk.ent[st[1]].kind.lower():
            if not any(s[0] == "open" and len(s) > 1 and s[1] == st[1] for s in steps[:steps.index(st)]):
                k = steps.index(st)
                at = k - 1 if k > 0 and steps[k - 1][0] == "pick" else k
                steps.insert(at, ["open", st[1]])
                log(f"  plan: {st[1]} is never opened before something goes in: open({st[1]}) added")
    if os.environ.get("K9D_PACK_ORDER", "1") != "0":
        steps = pack_order(sk, steps, log)
    return steps


def pack_order(sk, steps, log):
    """v2 (general packing): several things, one after the other, into the same open container (a basket, a tray, a
    box) that is too small for them to stand side by side: the low ones go in first and the tall one last. What ends up
    underneath then lifts the others least (a flat box under a can lifts the can 2 cm and both are well inside; the can
    under the box lifts the box to the container's rim - seen: 'in' missed by 2 mm, every time). Things that do fit
    side by side, or that are about equally tall, stay in the planner's order."""
    i = 0
    while i + 3 < len(steps):
        def pair(k):
            return (k + 1 < len(steps) and steps[k][0] == "pick" and steps[k + 1][0] == "place_in" and len(steps[k]) > 1
                    and len(steps[k + 1]) > 1 and steps[k][1] in sk.ent and steps[k + 1][1] in sk.ent)
        if not (pair(i) and any(w in sk.ent[steps[i + 1][1]].kind.lower() for w in ("basket", "tray", "box", "bin", "crate"))):
            i += 1
            continue
        tgt = steps[i + 1][1]
        run = [i]
        k = i + 2
        while pair(k) and steps[k + 1][1] == tgt:
            run.append(k)
            k += 2
        if len(run) > 1:
            try:
                names = [steps[q][1] for q in run]
                wid = [float(np.max(np.ptp(sk.ent[n].P[:, :2], axis=0))) for n in names]
                hgt = [float(np.ptp(sk.ent[n].P[:, 2])) for n in names]
                _, half, _, _ = sk.target_surface(tgt, "in")
                room = 2 * float(np.max(np.asarray(half) + 0.045 - 0.012))        # the floor's long side, inside the walls
                pf_ = os.environ.get("K9D_PACK_FIRST", "low")
                if pf_ == "big" or (pf_ == "auto" and min(hgt) > float(os.environ.get("K9D_PACK_TALL", "0.05"))):
                    # (DEV option "big": the one needing the most floor first, standing; the smaller ones then fill round
                    # it. v2 option "auto": only when none of them is flat - a can set on another can stands its full
                    # height above it, out of the container (seen: a 12.5 cm can on an 8 cm can, 15 cm up, every time);
                    # standing on the floor first, the wide one keeps the floor and the other leans on it)
                    order = sorted(range(len(run)), key=lambda q: -wid[q])
                else:
                    order = sorted(range(len(run)), key=lambda q: hgt[q])
                if (sum(wid) + 0.018 > room and order != list(range(len(run)))
                        and max(hgt[a] - hgt[b] for a in range(len(run)) for b in range(a + 1, len(run))) > 0.03):
                    new = []
                    for q in order:
                        new += [steps[run[q]], steps[run[q] + 1]]
                    steps[i:k] = new
                    log(f"  plan: {', '.join(names)} do not fit side by side in {tgt} ({100 * sum(wid):.0f} cm of things, "
                        f"{100 * room:.0f} cm of floor): {'widest' if order == sorted(range(len(run)), key=lambda q: -wid[q]) else 'lowest'} "
                        f"first ({', '.join(names[q] for q in order)}; widths {', '.join(f'{100 * w:.1f}' for w in wid)} cm, "
                        f"heights {', '.join(f'{100 * h:.1f}' for h in hgt)} cm)")
            except Exception as ex:
                log(f"  (packing order not checked: {ex})")
        i = k
    return steps


# v2: the steps a plan step usually takes (median over three development rounds on other layouts, about 1300 steps
# of plans), for telling whether the rest of a plan is short of time
STEP_COST = {"pick": 80, "place_on": 68, "place_in": 77, "place_next_to": 41, "open": 75, "close": 89, "turn_on": 150,
             "turn_off": 74, "push": 187}


def _hurry(sk, steps, j, log, why=""):
    """v2 (general): when the rest of the plan usually takes more steps than are left, the few moves that have a faster
    variant (same end pose within 7 mm / 5 deg) use it from here on (sk.hurry). With steps to spare they do not: the
    faster variants changed outcomes both ways on tasks that had time (seen: a full round with them always on lost 2
    of 154, gained none), and only paid off where time ran out (seen: 2 of 4 layouts saved). The margin (1.15) makes
    it start where a plan has run about 15% slower than usual so far (a drawer task after moving a bowl aside: 18 of
    20 vs 16 of 20 on the same layouts, none lost)."""
    if os.environ.get("K9D_HURRY", "1") == "0" or not hasattr(sk, "hurry"):
        return
    left = sk.arm.max_steps - sk.arm.t
    est = sum(STEP_COST.get(x[0], 80) for x in steps[j:])
    h = est * float(os.environ.get("K9D_HURRY_F", "1.15")) > left
    if h != sk.hurry:
        sk.hurry = h
        log(f"  [t={sk.arm.t}] {'short of time' if h else 'back on time'}{why}: the rest of the plan usually takes "
            f"{est} steps, {left} are left{': the faster moves from here' if h else ''}")


def vexec(sk, steps, log):
    from skills import SkillError
    steps = plan_repair(sk, steps, log)
    for st in steps:                     # holders with compartments: a look from above first, while the hand is empty
        if st[0] == "place_in" and len(st) > 1 and "compartment" in sk.ent[st[1]].kind.lower() and hasattr(sk, "survey"):
            sk.survey(st[1])
            break
    skip = set()
    for j, st in enumerate(steps):
        op, args = st[0], st[1:]
        if j in skip:
            continue
        log(f"  [t={sk.arm.t}] {op}({', '.join(args)})")
        _hurry(sk, steps, j, log)
        nxt = steps[j + 1] if j + 1 < len(steps) else None
        if (op == "pick" and nxt and nxt[0] in ("place_on", "place_in") and len(nxt) > 1 and nxt[1] in sk.ent
                and sk.ent[nxt[1]].kind.lower() == "microwave" and hasattr(sk, "microwave_put")):
            doors = [a for st2 in steps for a in st2[1:] if a in sk.ent and "door" in sk.ent[a].kind.lower()]
            log(f"  [t={sk.arm.t}] {nxt[0]}({nxt[1]}) together with the pick: in through the microwave's opening")
            try:
                sk._carrying = args[0]
                _place_watched(sk, log, lambda a=args, b=nxt, d=doors: sk.microwave_put(a[0], b[1], d[0] if d else None), redo_pick=True)
                sk._carrying = None
                sk._micro_in = getattr(sk, "_micro_in", 0) + 1
            except SkillError as ex:
                if not getattr(sk, "_micro_in", 0):
                    raise
                log(f"  {args[0]}: {ex}; one thing is in already, going on with the plan")
            skip.add(j + 1)
            continue
        if (op in ("close", "open") and args and args[0] in sk.ent and "microwave" in sk.ent[args[0]].kind.lower()
                and op == "close" and hasattr(sk, "microwave_close")):
            mws = [a for st2 in steps for a in st2[1:] if a in sk.ent and sk.ent[a].kind.lower() == "microwave"]
            sk.microwave_close(args[0], mws[0] if mws else None)
            continue
        if (op == "pick" and nxt and nxt[0] in ("place_on", "place_in") and len(nxt) > 1 and nxt[1] in sk.ent
                and "rack" in sk.ent[nxt[1]].kind.lower() and hasattr(sk, "rack_place")):
            log(f"  [t={sk.arm.t}] {nxt[0]}({nxt[1]}) together with the pick: laid on the rack's shelf")
            sk._carrying = args[0]
            _place_watched(sk, log, lambda a=args, b=nxt: sk.rack_place(a[0], b[1]), redo_pick=True)
            sk._carrying = None
            skip.add(j + 1)
            continue
        if (op == "pick" and nxt and nxt[0] == "place_next_to" and len(nxt) > 2 and "plate" in sk.ent[args[0]].kind.lower()
                and hasattr(sk, "slide_to")):
            # a plate moved next to something on the same table: slide it there (lifting a plate by its rim is the
            # riskier way)
            log(f"  [t={sk.arm.t}] place_next_to({nxt[1]}, {nxt[2]}) together with the pick: the plate is slid there")
            if (sk.drag_to if os.environ.get("K9D_PLATE_MOVE", "slide") == "drag" else sk.slide_to)(args[0], nxt[1], nxt[2]):
                skip.add(j + 1)
                continue
        if op == "pick":
            sk.next_target = nxt[1] if nxt and nxt[0] in ("place_on", "place_in") and len(nxt) > 1 else None
            if (getattr(sk, "rgbd", None) is not None and sk.next_target in sk.ent and hasattr(sk, "look_at_entity")
                    and os.environ.get("K9D_RGB_PRELOOK", "1") != "0"):
                # colour version: where it goes, looked at first while the hand is empty
                sk.look_at_entity(sk.next_target, why="before taking what goes there")
            side = sk.enclosure(nxt[1]) if nxt and nxt[0] == "place_in" and hasattr(sk, "enclosure") else None
            try:
                sk.pick(args[0], insert_side=side)
            except SkillError as ex:
                # v2 (general): both tries failed but most of the episode is left (seen: given up at step 168 of 520).
                # Ending here fails the task for sure; look again from clear of it (its shape slid to where it fits
                # the fresh view) and try once more
                if ("could not grasp" not in str(ex) or getattr(sk, "held", None)
                        or os.environ.get("K9D_PICK_AGAIN", "1") == "0"
                        or sk.arm.max_steps - sk.arm.t < int(os.environ.get("K9D_PICK_AGAIN_STEPS", "120"))
                        or args[0] in getattr(sk, "_picked_again", set())):
                    raise
                sk._picked_again = getattr(sk, "_picked_again", set()) | {args[0]}
                log(f"  [t={sk.arm.t}] {ex}: {sk.arm.max_steps - sk.arm.t} steps are left: looking again from clear of it, "
                    f"then once more")
                if hasattr(sk, "clear_view"):
                    sk.clear_view()
                sk.refresh(moved=(args[0],))
                if hasattr(sk, "relocate"):
                    sk.relocate(args[0])
                sk.pick(args[0], insert_side=side)
        elif op in ("place_on", "place_in"):
            # v2: will this container be shut after? (then what goes in must lie level, below its rim)
            sk.close_after = any(x[0] == "close" and len(x) > 1 and x[1] == args[0] for x in steps[j + 1:])
            same = [q for q, x in enumerate(steps) if x[0] == op and len(x) > 1 and x[1] == args[0]]
            # v2: how wide each thing going to this same place is (the one before each place step), for packing them
            wid = []
            for q in same:
                nm = steps[q - 1][1] if q > 0 and steps[q - 1][0] == "pick" and len(steps[q - 1]) > 1 else None
                Pq = sk.ent[nm].P if nm in sk.ent else None
                wid.append(float(np.max(np.ptp(Pq[:, :2], axis=0))) if Pq is not None and len(Pq) > 5 else 0.06)
            placed = _place_watched(sk, log, lambda: sk.place(args[0], mode=op[6:], slot=(same.index(j), len(same), wid) if len(same) > 1 else None))
            # version 2: a thing that stands too tall in a drawer that is to be shut next is pushed over to lie in it
            if (op == "place_in" and nxt and nxt[0] == "close" and len(nxt) > 1 and nxt[1] == args[0] and placed
                    and hasattr(sk, "too_tall_for") and os.environ.get("K9D_TIP_OVER", "1") != "0"
                    and sk.too_tall_for(placed, args[0]) > 0):
                sk.tip_over(placed, args[0])
        elif op == "place_next_to":
            hn_ = sk.held["name"] if sk.held else None
            plate_ = bool(hn_) and "plate" in sk.ent[hn_].kind.lower() and hasattr(sk, "drag_to")
            _place_watched(sk, log, lambda: sk.place(args[0], mode="on", rel=args[1]),
                           after_slip=(lambda h=hn_, a=args: sk.drag_to(h, a[0], a[1])) if plate_ else None)
        elif op == "push":
            mover = (sk.drag_to if os.environ.get("K9D_PLATE_MOVE", "slide") == "drag" else sk.slide_to) if hasattr(sk, "drag_to") else None
            plate_ = "plate" in sk.ent[args[0]].kind.lower()
            if not (plate_ and mover and mover(args[0], args[1], args[2])):
                sk._carrying = args[0]

                def lift_and_place(a=args):
                    sk.pick(a[0])
                    sk.place(a[1], mode="on", rel=a[2])
                _place_watched(sk, log, lift_and_place, redo_pick=True,
                               after_slip=(lambda a=args: sk.drag_to(a[0], a[1], a[2])) if (plate_ and hasattr(sk, "drag_to")) else None)
                sk._carrying = None
        elif op in ("open", "close", "turn_on", "turn_off") and hasattr(sk, op):
            if op == "open":
                # v2: what the plan puts into this drawer later (open() pulls a part-open drawer on only if they need it)
                into = [steps[q - 1][1] for q in range(j + 1, len(steps)) if steps[q][0] == "place_in" and len(steps[q]) > 1
                        and steps[q][1] == args[0] and steps[q - 1][0] == "pick" and len(steps[q - 1]) > 1]
                if not hasattr(sk, "_open_for"):
                    sk._open_for = {}
                sk._open_for[args[0]] = into
                # anything to be picked later that lies under where this drawer slides out is moved aside first
                for x in dict.fromkeys(st2[1] for st2 in steps[j + 1:] if st2[0] in ("pick", "push") and len(st2) > 1):
                    if sk.sweep_blocked(args[0], x):
                        if not (hasattr(sk, "pickable_after_open") and sk.pickable_after_open(args[0], x)):
                            sk.set_aside(x, args[0])
                            _hurry(sk, steps, j, log, why=" after moving that aside")
            getattr(sk, op)(args[0])
        else:
            raise SkillError(f"unknown step {op}")
    # the plan is done but the episode goes on: look whether the last thing put down really is where it should be,
    # and if the cameras see it is not, do that pick and place once more (time permitting)
    last = next((j for j in range(len(steps) - 1, -1, -1) if steps[j][0] in ("place_on", "place_in")), None)
    if (last is not None and last > 0 and steps[last - 1][0] == "pick" and last == len(steps) - 1
            and hasattr(sk, "placed_ok") and sk.arm.max_steps - sk.arm.t > 110):
        obj, tgt, mode = steps[last - 1][1], steps[last][1], steps[last][0][6:]
        sk.arm.hold(12)                        # first let it settle (a goal that is just met can register)
        if obj in sk.ent and tgt in sk.ent and not sk.placed_ok(obj, tgt, mode):
            log(f"  [t={sk.arm.t}] {obj} is not {mode} {tgt}: once more")
            sk.pick(obj)
            _place_watched(sk, log, lambda: sk.place(tgt, mode=mode))


def k9d_policy(env, obs, plan, refs, max_steps, log):
    """Everything the policy uses: obs (camera images + depth), the robot's own state, the instruction's plan."""
    import vscene, vground, ksense, kobserve
    import perceive as pc
    from vskills import VSkills
    from skills import Arm
    sim = env.env.sim
    pc.SENSE = ksense.of(env)
    kobserve.new_episode(env)
    Arm(env, max_steps, log)             # the robot's own shape at its worked-out joint angles (picture masks)
    sc = vscene.Scene(sim, vscene.observe(sim, obs=obs)).segment()
    ents = vground.transfer(refs, sc, log=log)
    ents = vground.fix_parts(ents, plan["steps"], sc, refs, log=log)
    from skills import SkillError
    for st in plan["steps"]:
        for a in st[1:]:
            if a not in ("left", "right", "front", "back") and a not in ents:
                raise SkillError(f"entity {a} not found")
    sk = VSkills(env, max_steps, sc, ents, obs, log=log)
    sk.instruction = env.language_instruction       # the task's own words (for "back", "left", ... within an object)
    try:
        vexec(sk, plan["steps"], log)
        sk.arm.hold(15)                 # keep still: a goal that is just met can register
    finally:
        log(f"  steps used {sk.arm.t}")


def k9d_policy_rgb(env, obs, plan, max_steps, log, ffdir, key, holder):
    """K9D-v2 (colour only): everything the policy uses is the two colour cameras, the end-effector pose, the finger
    positions, the robot's own model (fixed facts), and the plan the planner made from the task's first frame. Depth comes from the hand camera's own pictures
    (rgbdepth); the plan's marks (in the first frame) are lifted to 3D after a first look around (rgbground)."""
    import vscene, vground, rgbdepth, rgbground
    import perceive as pc
    from vskills import VSkills
    from skills import Arm, SkillError
    sim = env.env.sim
    import ksense
    pc.SENSE = ksense.of(env)            # the only inputs: two colour cameras, end-effector pose, finger positions
    import kobserve
    kobserve.new_episode(env)            # joint angles are worked out afresh each episode (the arm starts at home)
    arm0 = Arm(env, max_steps, log)      # (also gives the robot's own shape at its worked-out joint angles)
    rd = rgbdepth.RGBDepth(env, log)
    va0 = rgbdepth.view_of(env, rgbdepth.AGENT, obs["agentview_image"])
    vw0 = rgbdepth.view_of(env, rgbdepth.WRIST, obs["robot0_eye_in_hand_image"])
    vw0["rob"] = rd.mask_robot(vw0)
    vw0["t"], vw0["epoch"] = 0, 0
    import rgbmarks
    va0["robpx"] = rgbmarks.robot_pixels(sim, va0)   # the arm where it was in the first frame (it moves from here on)
    rd.frames.append(vw0)
    dev_dt = None
    if os.environ.get("K9D_DEV_DEPTH_CHECK"):
        # DEVELOPMENT ONLY (never used by the policy): the simulator's depth of the first hand-camera picture, rendered
        # now (same pose as the picture), to score the colour depth below
        _, dev_dt = sim.render(camera_name=rgbdepth.WRIST, width=vw0["W"], height=vw0["H"], depth=True)
        dev_dt = pc._real_depth(sim, dev_dt[::-1].astype(np.float64))
    prev_cb = Arm.frame_cb
    Arm.frame_cb = (lambda a, o: (prev_cb(a, o), rd.on_step(a, o))) if prev_cb else rd.on_step
    try:
        rad = float(os.environ.get("K9D_RGB_SCAN_R", "0.05"))
        rd.scan(arm0, radius=rad, n=int(os.environ.get("K9D_RGB_SCAN_N", "6")))
        d0 = rd.depth(vw0, strict=True)
        if d0 is None:
            raise SkillError("no depth from the first look around")
        rd.fuse(vw0, d0)
        log(f"  first look around: {arm0.t} steps, {len(rd.frames)} pictures, {int((d0 > 0).sum())} pixels measured, "
            f"table at z {rd.table_z:.3f}")
        h_cam = float(vw0["T"][2, 3]) - rd.table_z
        far = float(os.environ.get("K9D_RGB_FAR", "0.5"))
        if rd.table_z is not None and h_cam > far:
            # a low table (the camera 0.75 m above it): depth from pictures so far away is too coarse (it grows with the
            # square of the distance). Go down to 0.4 m above the table and look around again there
            p0 = arm0.pos()
            arm0.goto(p0 - np.array([0, 0, h_cam - 0.40]), tol=0.02, max_n=40)
            v1 = rd.add(arm0.t)
            rd.scan(arm0, radius=rad, n=int(os.environ.get("K9D_RGB_SCAN_N", "6")))
            d1 = rd.depth(v1, strict=True)
            if d1 is not None:
                rd.fuse(v1, d1)
            log(f"  the table is {100 * h_cam:.0f} cm below the camera: looked again from 40 cm above it (t={arm0.t})")
        vw0d = dict(vw0)
        vw0d["depth"] = d0
        if os.environ.get("K9D_DEV_DEPTH_CHECK"):
            # DEVELOPMENT ONLY (never used by the policy): how far the colour depth of the first hand-camera picture is
            # from the simulator's depth render, per entity's marks (to judge the stereo on each kind of thing)
            try:
                dt = dev_dt
                Zm = np.load(os.path.join(ffdir, key + ".rgbmarks.npz"))
                okall = (d0 > 0) & ~vw0["rob"]
                ea = np.abs(d0[okall] - dt[okall])
                log(f"  (dev) depth check, whole picture: measured {100 * okall.mean():.0f}%, median error {1000 * np.median(ea):.1f} mm, "
                    f"p90 {1000 * np.percentile(ea, 90):.1f} mm, >1 cm {100 * np.mean(ea > 0.01):.0f}%")
                for nm_, e_ in plan["entities"].items():
                    m_ = np.isin(Zm["mk1"], e_["marks"]) & ~vw0["rob"]
                    if m_.sum() < 5:
                        continue
                    ok_ = m_ & (d0 > 0)
                    err = np.abs(d0[ok_] - dt[ok_]) if ok_.any() else np.zeros(1)
                    log(f"  (dev) depth check {nm_} ({e_['kind']}): {int(m_.sum())} px, measured {100 * ok_.sum() / m_.sum():.0f}%, "
                        f"median error {1000 * np.median(err):.1f} mm, p90 {1000 * np.percentile(err, 90):.1f} mm, "
                        f">1 cm {100 * np.mean(err > 0.01):.0f}%")
            except Exception as ex_:
                log(f"  (dev) depth check failed: {ex_}")
        sc = vscene.Scene(sim, [vw0d], extra=(rd.P, rd.C)).segment()
        rd.table_z = sc.table_z
        if holder.get("refs") is None:
            Z = np.load(os.path.join(ffdir, key + ".rgbmarks.npz"))
            mks = [Z["mk0"], Z["mk1"]]
            va0["rob"] = None

            def first_depths():
                # depth of both first-frame pictures from the point map (all looks so far; nearer looks replaced
                # farther ones), the hand camera's own first depth where the map has nothing
                zw = rd.zbuffer(vw0, rad=1)
                return [rd.zbuffer(va0, rad=1), np.where(zw > 0, zw, d0)]
            refs = rgbground.reference(plan, mks, [va0, vw0], first_depths(), sc.table_z, log=log)
            # things the first look did not reach: go and look where their marks point
            for name, xy in list(rgbground.missing_where(plan, mks, [va0, vw0], sc.table_z, refs).items())[:3]:
                p = arm0.pos()
                h = max(0.28, float(p[2]) - sc.table_z)
                tgt = np.array([xy[0], xy[1], sc.table_z + h])
                log(f"  {name}: not measured yet; looking near ({xy[0]:.2f},{xy[1]:.2f})")
                arm0.goto(tgt, tol=0.02, max_n=40)
                hp = arm0.pos()
                log(f"    hand at ({hp[0]:.2f},{hp[1]:.2f},{hp[2]:.2f}) for the look (t={arm0.t})")
                v = rd.add(arm0.t)
                rd.scan(arm0, radius=rad, n=5)
                d = rd.depth(v, strict=True)
                if d is not None:
                    rd.fuse(v, d)
                refs = rgbground.reference(plan, mks, [va0, vw0], first_depths(), sc.table_z, log=log)
                if name not in refs or rgbground.under_measured(refs[name]):
                    # still nothing on its marks from the first frame's view (hidden there by the arm or the hand):
                    # the piece near where its marks point whose colour is the marks' colour
                    sc_n = vscene.Scene(sim, [], table_z=sc.table_z, extra=(rd.P, rd.C)).segment()
                    nn_ = int((np.linalg.norm(sc_n.P[:, :2] - np.asarray(xy)[None], axis=1) < 0.12).sum()) if len(sc_n.P) else 0
                    log(f"    {nn_} scene points within 12 cm of there, {len(sc_n.segs)} segments in all")
                    r = rgbground.by_colour(plan["entities"][name], mks, [va0, vw0], sc_n, xy, log=log)
                    if r is not None:
                        refs[name] = r
            # each thing completed from the point map (its marks gave the side one camera saw)
            sc_g = vscene.Scene(sim, [], table_z=sc.table_z, extra=(rd.P, rd.C)).segment()
            for k_, r_ in refs.items():
                if any(w in r_["kind"] for w in ("drawer", "knob", "door", "compartment")):
                    continue                    # parts of fixtures stay what their marks are
                P_ = rgbground.grow_by_segments(r_["P"], sc_g, r_["kind"], log=log, name=k_)
                if len(P_) > len(r_["P"]):
                    from scipy.spatial import cKDTree as _KD
                    _, jj_ = _KD(sc_g.P).query(P_, k=1)
                    r_["P"] = P_
                    r_["L"] = vscene.lab(sc_g.C[jj_])
            holder["refs"] = refs
        refs = holder["refs"]
        if arm0.t > 0:
            v = rd.add(arm0.t)
        sc = vscene.Scene(sim, [], table_z=rd.table_z, extra=(rd.P, rd.C)).segment()
        if holder.get("refs_episode") is None:
            holder["refs_episode"] = id(rd)
        if holder.get("refs_episode") == id(rd):
            # the entities were measured in this very episode: they are where they were measured (no search for a
            # better fit, which can slide a half-seen bowl onto its neighbour)
            from vskills import Entity
            ents = {k: Entity(k, r["kind"], r["P"], C=None) for k, r in refs.items()}
            for k, r in refs.items():
                log(f"  {k} ({r['kind']}): {len(r['P'])} points as measured")
        else:
            ents = vground.transfer(refs, sc, log=log)
        ents = vground.fix_parts(ents, plan["steps"], sc, refs, log=log)
        for st in plan["steps"]:
            for a in st[1:]:
                if a not in ("left", "right", "front", "back") and a not in ents:
                    raise SkillError(f"entity {a} not found")
        if os.environ.get("K9D_DEBUG_RGB"):           # DEVELOPMENT ONLY: what the colour version measured
            np.savez(os.environ["K9D_DEBUG_RGB"], mapP=rd.P, mapC=rd.C, d0=d0, **{f"ent_{k}": v.P for k, v in ents.items()})
        sk = VSkills(env, max_steps, sc, ents, obs, log=log)
        sk.arm.t = arm0.t
        pass  # (joint angles: shared joint observer, kobserve)          # the worked-out joint angles carry on from the first look's moves
        sk.rgbd = rd
        if holder.get("first") is None and os.path.exists(os.path.join(ffdir, key + ".rgbmarks.npz")):
            Z = np.load(os.path.join(ffdir, key + ".rgbmarks.npz"))
            holder["first"] = dict(mks=[Z["mk0"], Z["mk1"]], views=[va0, vw0],
                                   marks={k: v["marks"] for k, v in plan["entities"].items()})
        sk.first_frame = holder.get("first")
        rd.held_fn = lambda: (sk.held_points() if sk.held else None)
        sk.instruction = env.language_instruction
        try:
            vexec(sk, plan["steps"], log)
            sk.arm.hold(15)
        finally:
            log(f"  steps used {sk.arm.t}")
    finally:
        Arm.frame_cb = prev_cb


def _dev_positions(env):
    """DEVELOPMENT ONLY: where the task's file put every object at reset (before any physics step)."""
    E = env.env
    return {n: E.sim.data.body_xpos[i].copy() for n, i in E.obj_body_id.items()}


def _dev_thrown(env, p_reset, limit=0.05):
    """DEVELOPMENT ONLY: an object that now lies more than 5 cm (sideways) from where the reset put it was thrown
    by the simulator (it started inside something). Returns a note naming it, or ''."""
    if not p_reset or os.environ.get("K9D_DEV_THROWN", "1") == "0":
        return ""
    E = env.env
    for n, i in E.obj_body_id.items():
        if n in p_reset:
            d = float(np.linalg.norm(E.sim.data.body_xpos[i][:2] - p_reset[n][:2]))
            if d > limit:
                return f"{n} moved {100 * d:.0f} cm on its own"
    return ""


def _dev_setup_ok(env):
    """DEVELOPMENT ONLY: does the scene stay put on its own for 15 steps? (The state is put back afterwards.)"""
    E = env.env
    sim = E.sim
    st = sim.get_state().flatten().copy()
    ts, dn = getattr(E, "timestep", None), getattr(E, "done", None)
    ids = [i for i in E.obj_body_id.values()]
    p0 = np.array([sim.data.body_xpos[i].copy() for i in ids])
    ok = True
    try:
        for _ in range(15):
            env.step(DUMMY)
        p1 = np.array([sim.data.body_xpos[i].copy() for i in ids])
        ok = bool(np.all(np.isfinite(p1)) and (len(ids) == 0 or float(np.max(np.linalg.norm(p1 - p0, axis=1))) < 0.05))
    except Exception:
        ok = False
    sim.set_state_from_flattened(st)
    sim.forward()
    if ts is not None:
        E.timestep = ts
    if dn is not None:
        E.done = dn
    return ok


def run_task(job):
    suite, task, episodes, plans_file, practice_dir, dev_seed, verbose = job
    from libero.libero import benchmark, get_libero_path
    from libero.libero.envs import OffScreenRenderEnv
    from skills import Done, OutOfTime, SkillError
    import vground
    logdir = os.environ.get("K9D_EPISODE_LOGS")
    # (official_run.py resumes a task at its first unfinished episode: its log then goes on in the same file)
    lf = (open(os.path.join(logdir, f"{suite}-{task}.log"), "a" if os.environ.get("K9D_LOG_APPEND") == "1" else "w")
          if logdir else None)
    ep_jsonl = os.environ.get("K9D_EPISODE_JSONL")   # (official_run.py: each episode's result as soon as it is known)
    import krecord
    sink = {}

    def log(*a):
        if verbose:
            print(*a)
        if lf:
            lf.write(" ".join(str(x) for x in a) + "\n")
        if sink.get("rec") is not None:
            sink["rec"].on_log(" ".join(str(x) for x in a))
    out = []
    s = benchmark.get_benchmark_dict()[suite]()
    t = s.get_task(task)
    bddl = os.path.join(get_libero_path("bddl_files"), t.problem_folder, t.bddl_file)
    import repairs                        # (only with K9D_REPAIRED=1: the separately reported repaired-tasks set)
    bddl = repairs.bddl_for(f"{suite}-{task}", bddl)
    if repairs.active() and f"{suite}-{task}" in repairs.REPAIRS:
        log(f"  (REPAIRED TASK, not the official task file: {repairs.REPAIRS[f'{suite}-{task}']['why']})")
    import perceive as pc
    RGB = pc.RGB_ONLY                     # K9D-v2: colour cameras only (no depth camera in the env at all)
    env = OffScreenRenderEnv(bddl_file_name=bddl, camera_heights=256, camera_widths=256, camera_depths=not RGB)
    env.seed(0 if dev_seed is None else dev_seed)
    import perceive as pc
    pc.quiet_cameras(env)                  # compute only: the policy renders the same cameras when it looks
    inits = s.get_task_init_states(task)
    key = f"{suite}-{task}"
    # rule 1, capture mode: save the first episode's first camera frame for the planner and run nothing else
    ff_dir = os.environ.get("K9D_FIRST_FRAME_DIR")
    plans = json.load(open(plans_file)) if plans_file and not ff_dir else {}
    plan = plans.get(key)
    refs = (vground.reference(os.path.join(practice_dir, key + ".npz"), plan) if plan and not RGB else None)
    holder = {}                         # colour only: the entities' points from the first episode (for the others)
    max_steps = TASK_MAX_STEPS[base_suite(suite)]
    for ep in episodes:
        env.reset()
        p_reset = _dev_positions(env) if dev_seed is not None else None
        obs = env.set_init_state(inits[ep]) if dev_seed is None else env.env._get_observations()
        repairs.after_init(env, key, log)     # (repaired-tasks set only; nothing otherwise)
        for _ in range(NUM_STEPS_WAIT):
            obs, reward, done, info = env.step(DUMMY)
        if dev_seed is not None and os.environ.get("K9D_DEV_VALID", "1") != "0":
            # DEVELOPMENT ONLY: a random setup can start with things inside each other; the simulator then throws them
            # apart (seen: books at z = 10 m after two steps). Such a setup tests nothing: draw another one. The
            # official run uses the benchmark's own init states and never comes here.
            # (Also when a thing was thrown during the first steps and already lies still again, far from where the
            # task's own file put it - seen: "the bowl between the plate and the ramekin" lying 15 cm away from both.)
            for k in range(6):
                thrown = _dev_thrown(env, p_reset)
                if _dev_setup_ok(env) and not thrown:
                    break
                log(f"  (dev) random setup {dev_seed + 1000 * k} is unstable (things fly apart on their own"
                    + (f"; {thrown}" if thrown else "") + "): drawing another")
                env.seed(dev_seed + 1000 * (k + 1))
                env.reset()
                p_reset = _dev_positions(env)
                repairs.after_init(env, key, log)
                for _ in range(NUM_STEPS_WAIT):
                    obs, reward, done, info = env.step(DUMMY)
        obs = pc.render_obs(env)            # what the cameras see at the first policy step
        if ff_dir:
            import vfirst
            meta = (vfirst.save_first_frame_rgb if RGB else vfirst.save_first_frame)(env, obs, key, ff_dir)
            log(f"=== {key}: first frame saved for the planner ({meta['nseg']} segments, {meta['frame_sha'][:12]})")
            out.append(dict(suite=suite, task=task, episode=ep, success=False, error="first frame only", captured=True,
                            frame_sha=meta["frame_sha"], instruction=meta["instruction"]))
            break
        res = dict(suite=suite, task=task, episode=ep, success=False, error=None, instruction=env.language_instruction,
                   init_state_index=ep if dev_seed is None else None,
                   repaired=bool(repairs.active() and key in repairs.REPAIRS))
        log(f"=== {key} episode {ep} | {env.language_instruction}")
        if ep == episodes[0]:
            import vfirst                   # rule 1: is this the frame the planner saw?
            same = vfirst.check_frame(obs, practice_dir, key)
            res["first_frame_match"] = same
            if same is not None:
                log(f"  first frame {'is' if same else 'is NOT'} the frame the planner saw")
        t0 = time.time()
        from skills import Arm as _Arm
        prev_cb = _Arm.frame_cb
        if krecord.enabled():
            # the video of this episode (read-only renders of the benchmark's camera and the wrist camera; nothing the
            # policy sees or does changes)
            rec = krecord.Recorder(env, key, ep, env.language_instruction,
                                   outdir=os.path.join(os.environ["K9D_RECORD_DIR"], key))
            sink["rec"] = rec
            _Arm.frame_cb = (lambda a, o, _p=prev_cb, _r=rec: (_p(a, o), _r.on_step(a, o))) if prev_cb else rec.on_step
        if plan is None:
            res["error"] = "no plan"
        else:
            try:
                if RGB:
                    k9d_policy_rgb(env, obs, plan, max_steps, log, practice_dir, key, holder)
                else:
                    k9d_policy(env, obs, plan, refs, max_steps, log)
                res["error"] = "plan finished, goal not met"
            except Done:
                res["success"] = True
            except OutOfTime:
                res["error"] = "out of steps"
            except SkillError as e:
                res["error"] = f"skill: {e}"
            except Exception as e:
                res["error"] = f"crash: {type(e).__name__}: {e}"
                res["trace"] = traceback.format_exc()[-1200:]
        _Arm.frame_cb = prev_cb
        if sink.get("rec") is not None:
            sink["rec"].finish(res["success"], res["error"])
            res["video"] = os.path.relpath(sink["rec"].path, os.environ["K9D_RECORD_DIR"])
            sink["rec"] = None
        res["secs"] = round(time.time() - t0, 1)
        log(f"{key} ep {ep}: {'OK' if res['success'] else 'FAIL'} {res['error'] or ''} (policy steps used: see above, {res['secs']} s)")
        if lf:
            lf.flush()
        if ep_jsonl:
            with open(ep_jsonl, "a") as fj:
                r_ = dict(res)
                r_.pop("trace", None)
                fj.write(json.dumps(r_) + "\n")
        out.append(res)
    env.close()
    if lf:
        lf.close()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sets", default="obj,pos,sem,task,env")
    ap.add_argument("--suites", default="libero_goal,libero_spatial,libero_10,libero_object")
    ap.add_argument("--tasks", default="")
    ap.add_argument("--episodes", default=f"0-{NUM_TRIALS - 1}")
    ap.add_argument("--plans", required=True)
    ap.add_argument("--practice", default=os.path.join(HERE, "practice"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--dev_seed", type=int, default=None, help="DEVELOPMENT: random setups from this seed instead of the official init states")
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    lo, hi = [int(x) for x in a.episodes.split("-")]
    eps = list(range(lo, hi + 1))
    done_keys = set()
    if os.path.exists(a.out):
        for line in open(a.out):
            r = json.loads(line)
            done_keys.add((r["suite"], r["task"], r["episode"]))
    jobs = []
    for i in ([int(x) for x in a.tasks.split(",")] if a.tasks else range(10)):      # round-robin over the cells
        for st in a.sets.split(","):
            for su in a.suites.split(","):
                name = su + SETS[st]
                done_here = [e for e in eps if (name, i, e) in done_keys]
                if len(done_here) == len(eps):
                    continue
                # a task's episodes always run in order in one env (the env's random state follows the sequence)
                jobs.append((name, i, eps, a.plans, a.practice, a.dev_seed, a.v))
                for e in done_here:
                    done_keys.discard((name, i, e))
    if os.path.exists(a.out):
        redo = {(j[0], j[1]) for j in jobs}
        keep = [l for l in open(a.out) if (json.loads(l)["suite"], json.loads(l)["task"]) not in redo]
        open(a.out, "w").writelines(keep)
    t0 = time.time()
    n = 0
    with open(a.out, "a") as f:
        # v2: workers are started fresh ("spawn"), not forked from this process: a fork taken while the pool's own
        # threads hold a lock left a worker stuck before its first step (seen in development runs)
        ctx = mp.get_context(os.environ.get("K9D_MP_START", "spawn"))
        it = map(run_task, jobs) if a.workers <= 1 else ctx.Pool(a.workers, maxtasksperchild=1).imap_unordered(run_task, jobs)
        for res in it:
            for r in res:
                r.pop("trace", None) if not a.v else None
                f.write(json.dumps(r) + "\n")
            f.flush()
            n += 1
            ok = sum(r["success"] for r in res)
            print(f"[{time.time() - t0:6.0f}s] {n}/{len(jobs)} {res[0]['suite']}[{res[0]['task']}] {ok}/{len(res)}"
                  + ("" if ok == len(res) else f"  e.g. {next(r['error'] for r in res if not r['success'])}"), flush=True)


if __name__ == "__main__":
    main()
