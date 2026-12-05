"""K9D-Sim scenes: a LIBERO BDDL problem file with many catalog objects on a kitchen table, plus a task.

The scene is an ordinary LIBERO problem (same physics, robot, controller, cameras as LIBERO-PRO); the objects come
from the K9D-Sim catalog (procedural objects are registered with LIBERO's object registry before the env is built).
"""
import os, re, math, json, random
import numpy as np
import catalog

TABLE_X = (-0.40, 0.42)       # table-relative x range used for placing things (the table is 1.0 x 1.2 m)
TABLE_Y = (-0.52, 0.52)
BASE_XY = np.array([-0.66, 0.0])  # the arm's base (LIBERO kitchen scenes)
REACH = (0.36, 0.66)          # where the hand works comfortably (from the base)


def big_contact_buffer(n=12000):
    """K9D-Sim scenes hold 10x the things of a benchmark scene, and flat faces get several contact points each: the
    world's contact buffer (robosuite's 5000) overflows. Raised for this process only (the benchmark is untouched)."""
    import robosuite.models.world as W
    from robosuite.utils.mjcf_utils import find_elements
    if getattr(W.MujocoWorldBase, "_k9dsim_patched", False):
        return
    orig = W.MujocoWorldBase.__init__

    def init(self, *a, **k):
        orig(self, *a, **k)
        sz = find_elements(root=self.root, tags="size", attribs=None, return_first=True)
        if sz is not None:
            sz.set("nconmax", str(n))
            sz.set("njmax", str(n))
    W.MujocoWorldBase.__init__ = init
    W.MujocoWorldBase._k9dsim_patched = True


def register(ids):
    """Make LIBERO know the procedural objects (category name per catalog id); returns {id: category}."""
    from libero.libero.envs.base_object import OBJECTS_DICT
    from libero.libero.envs.objects.self_designed_object import CustomObjects
    cats = {}
    for oid in ids:
        if oid.startswith("libero:"):
            nm, sc = oid[7:].split("@")
            if abs(float(sc) - 1.0) < 1e-6:
                cats[oid] = nm
                continue
            xml, orig = catalog.write_libero_scaled(oid)
            cname = f"ksim_{nm}_s{int(round(float(sc) * 100))}"
            if cname not in OBJECTS_DICT:
                def _init_l(self, name=cname, obj_name=cname, _xml=xml, _rot=orig.rotation, _ax=orig.rotation_axis,
                            _iq=getattr(orig, "init_quat", None)):
                    CustomObjects.__init__(self, custom_path=_xml, name=name, obj_name=obj_name)
                    self.category_name = cname
                    self.rotation, self.rotation_axis = _rot, _ax
                    if _iq is not None:
                        self.init_quat = _iq
                cls = type("Ksim_" + re.sub(r"[^a-z0-9]", "", cname), (CustomObjects,), {"__init__": _init_l})
                OBJECTS_DICT[cname] = cls
            cats[oid] = cname
            continue
        xml = catalog.write_proc(oid)
        cname = "ksim_" + re.sub(r"[^a-z0-9]", "_", oid)
        if cname not in OBJECTS_DICT:
            def _init(self, name=cname, obj_name=cname, _xml=xml):
                CustomObjects.__init__(self, custom_path=_xml, name=name, obj_name=obj_name)
                self.category_name = cname
                # (LIBERO writes the sampler's (x, y, z, w) quaternion straight into the free joint's (w, x, y, z):
                # its "x" axis setting is what gives an upright thing a random turn about the vertical)
                self.rotation = (0.0, 2 * math.pi)
                self.rotation_axis = "x"
            cls = type("Ksim_" + re.sub(r"[^a-z0-9]", "", oid), (CustomObjects,), {"__init__": _init})
            OBJECTS_DICT[cname] = cls
        cats[oid] = cname
    return cats


def _reach(xy):
    return float(np.linalg.norm(np.asarray(xy) - BASE_XY))


def parse_h(oid):
    return catalog.parse_id(oid)[1].get("h", 0)


def _pack(rng, items, placed, area, tries=4000, gap=0.008):
    """Random non-overlapping spots (by horizontal radius + a gap): items [(oid, R, reach_band or None)]."""
    out = {}
    for oid, R, band in items:
        for _ in range(tries):
            x = rng.uniform(area[0][0] + R, area[0][1] - R)
            y = rng.uniform(area[1][0] + R, area[1][1] - R)
            if band is not None and not (band[0] < _reach((x, y)) < band[1]):
                continue
            if all(math.hypot(x - q[0], y - q[1]) > R + q[2] + gap for q in placed):
                out[oid] = (x, y)
                placed.append((x, y, R))
                break
    return out


def make_scene(seed, n_objects=40, n_task=2, cell=None, receptacle="basket", families=None, libero_share=0.3):
    """Pick objects, lay them out at random spots that do not overlap (random yaw), choose a task. Returns a dict with
    the BDDL text, the instruction, the objects used and the task."""
    rng = random.Random(seed)
    catalog._libero_radius_init()
    fams = families or [f for f in catalog.FAMILIES if f not in ("tray",)]
    area = (TABLE_X, TABLE_Y)
    chosen, seen_names = [], set()
    allfam = {f: list(catalog.family_variants(f)) for f in fams}
    while len(chosen) < n_objects:
        if rng.random() < libero_share:
            nm = rng.choice([k for k, v in catalog.LIBERO_OBJECTS.items() if v not in ("basket", "frypan", "pot", "book") and k not in ("plate", "basket")])
            oid = f"libero:{nm}@{rng.choice(catalog.LIBERO_SCALES):.2f}"
        else:
            f = rng.choice(fams)
            p = rng.choice(allfam[f])
            oid = catalog.proc_id(f, p, rng.choice(catalog.COLOURS))
        nm = catalog.describe(oid)
        if nm in seen_names:                 # every thing has its own name in the scene (the task words must be clear)
            continue
        seen_names.add(nm)
        chosen.append(oid)
    graspable = [o for o in chosen if catalog.kind_of(o) in ("box", "block", "can", "bottle", "mug", "cup", "bowl")
                 and catalog.radius_of(o) < 0.075 and not (o.startswith("box-") and parse_h(o) > 110)]
    if len(graspable) < n_task:
        graspable = [o for o in chosen if catalog.kind_of(o) in ("box", "block", "can", "bottle", "mug", "cup", "puck", "bowl")]
    task = rng.sample(graspable, min(n_task, len(graspable)))
    placed = []
    recs = ["basket", "plate"] if receptacle == "both" else [receptacle]
    rec_cells = {}
    for rk in recs:
        rec_R = catalog.LIBERO_FOOTPRINT.get(rk, 0.12)
        rec = _pack(rng, [(rk, rec_R + 0.02, (REACH[0] + 0.10, REACH[1] - 0.02))], placed, ((-0.30, 0.10), (-0.32, 0.32)))
        rec_cells[rk] = rec.get(rk, (-0.05, 0.25 * (len(rec_cells) * 2 - 1)))
        if rk not in rec:
            placed.append((rec_cells[rk][0], rec_cells[rk][1], rec_R))
    # the things of the task: within easy reach, not at the table's far corners, with room round them for the fingers
    layout = _pack(rng, [(o, catalog.radius_of(o) + 0.035, (REACH[0] + 0.03, REACH[1] - 0.03)) for o in task], placed,
                   ((TABLE_X[0], 0.15), (-0.35, 0.35)))
    rest = sorted([o for o in chosen if o not in task], key=lambda o: -catalog.radius_of(o))
    layout.update(_pack(rng, [(o, catalog.radius_of(o), None) for o in rest], placed, area))
    task = [o for o in task if o in layout]
    objs = [o for o in chosen if o in layout]
    if int(os.environ.get("K9DSIM_CONBUF", "0")) > 0:
        big_contact_buffer(int(os.environ["K9DSIM_CONBUF"]))
    cats = register(objs)
    # BDDL
    names, regions, init = {}, [], []
    count = {}
    for oid in objs:
        cat = cats[oid]
        count[cat] = count.get(cat, 0) + 1
        names[oid] = f"{cat}_{count[cat]}"
    j = 0.012
    for i, oid in enumerate(objs):
        x, y = layout[oid]
        regions.append(f"""      (r{i}_region
          (:target kitchen_table)
          (:ranges (
              ({x - j:.4f} {y - j:.4f} {x + j:.4f} {y + j:.4f})
            )
          )
          (:yaw_rotation (
              (0.0 6.283)
            )
          )
      )""")
        init.append(f"    (On {names[oid]} kitchen_table_r{i}_region)")
    goals, dest = [], {}
    for k, rk in enumerate(recs):
        x, y = rec_cells[rk]
        regions.append(f"""      (rec{k}_region
          (:target kitchen_table)
          (:ranges (
              ({x - 0.005:.4f} {y - 0.005:.4f} {x + 0.005:.4f} {y + 0.005:.4f})
            )
          )
          (:yaw_rotation (
              (0.0 0.0)
            )
          )
      )""")
        init.append(f"    (On {rk}_1 kitchen_table_rec{k}_region)")
        if rk == "basket":
            regions.append(f"""      (contain_region
          (:target {rk}_1)
      )""")
    for i, o in enumerate(task):
        rk = recs[i % len(recs)]
        dest[o] = rk
        goals.append(f"(In {names[o]} {rk}_1_contain_region)" if rk == "basket" else f"(On {names[o]} {rk}_1)")
    goal = " ".join(goals)
    if len(recs) == 1:
        where = "in the basket" if recs[0] == "basket" else f"on the {recs[0]}"
        words = [f"the {catalog.describe(o)}" for o in task]
        instr = "put " + (" and ".join(words) if len(words) <= 2 else ", ".join(words[:-1]) + " and " + words[-1]) + " " + where
    else:
        parts = [f"the {catalog.describe(o)} " + ("in the basket" if dest[o] == "basket" else f"on the {dest[o]}") for o in task]
        instr = "put " + " and ".join(parts)
    obj_lines = "\n".join(f"    {names[o]} - {cats[o]}" for o in objs) + "".join(f"\n    {rk}_1 - {rk}" for rk in recs)
    rec_name = " ".join(f"{rk}_1" for rk in recs)
    bddl = f"""(define (problem LIBERO_Kitchen_Tabletop_Manipulation)
  (:domain robosuite)
  (:language {instr})
    (:regions
{chr(10).join(regions)}
    )

  (:fixtures
    kitchen_table - kitchen_table
  )

  (:objects
{obj_lines}
  )

  (:obj_of_interest
{chr(10).join('    ' + names[o] for o in task)}
{chr(10).join('    ' + rk + '_1' for rk in recs)}
  )

  (:init
{chr(10).join(init)}
  )

  (:goal
    (And {goal})
  )

)
"""
    return dict(seed=seed, bddl=bddl, instruction=instr, objects=objs, names=names, task=task, receptacles=recs,
                dest=dest, layout={o: list(layout[o]) for o in objs}, receptacle_cells={k: list(v) for k, v in rec_cells.items()})
