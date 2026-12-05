"""K9D-Sim object catalog.

Two sources of objects, every one a real rigid body in MuJoCo (mass, friction, contacts; nothing is ever moved by script):

  1. the LIBERO object meshes (the same files LIBERO-PRO uses), each at several scales;
  2. procedural objects built from parameters: boxes, blocks, cans, bottles, bowls, plates, mugs, cups, trays, pucks,
     each over a grid of sizes, in a palette of colours, with a material (density, friction) per family.

A catalog entry is a short id string (e.g. "box-w45-d35-h100-red"); its MJCF file is written the first time a scene
uses it (assets/<id>/<id>.xml), so the full catalog costs no disk until used.
"""
import os, re, itertools, math
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.environ.get("K9DSIM_ASSETS", os.path.join(HERE, "assets"))

# colour palette: name -> rgba
PALETTE = {
    "red": (0.80, 0.10, 0.10), "dark-red": (0.50, 0.05, 0.05), "orange": (0.95, 0.50, 0.10),
    "yellow": (0.95, 0.85, 0.15), "lime": (0.60, 0.85, 0.20), "green": (0.15, 0.60, 0.20),
    "dark-green": (0.05, 0.35, 0.12), "teal": (0.10, 0.55, 0.55), "cyan": (0.20, 0.80, 0.90),
    "sky-blue": (0.45, 0.70, 0.95), "blue": (0.15, 0.30, 0.85), "navy": (0.08, 0.12, 0.40),
    "purple": (0.50, 0.20, 0.70), "violet": (0.70, 0.45, 0.90), "pink": (0.95, 0.55, 0.70),
    "magenta": (0.85, 0.15, 0.60), "brown": (0.45, 0.28, 0.12), "tan": (0.80, 0.65, 0.45),
    "beige": (0.90, 0.85, 0.70), "white": (0.93, 0.93, 0.92), "light-gray": (0.75, 0.75, 0.75),
    "gray": (0.50, 0.50, 0.52), "dark-gray": (0.25, 0.25, 0.27), "black": (0.07, 0.07, 0.08),
}
COLOURS = list(PALETTE)

# family -> (kind word the planner uses, size grid, material)
#   sizes in millimetres; density kg/m^3 of the walls/solid; friction (slide)
FAMILIES = {
    "box":    dict(kind="box",    grid=dict(w=range(35, 71, 5), d=range(25, 61, 5), h=range(40, 141, 20)),
                   density=250, friction=1.0),
    "block":  dict(kind="block",  grid=dict(s=range(30, 66, 5)), density=600, friction=0.9),
    "can":    dict(kind="can",    grid=dict(r=range(20, 38, 3), h=range(50, 131, 15)), density=700, friction=0.9),
    "bottle": dict(kind="bottle", grid=dict(r=range(22, 38, 3), h=range(90, 171, 20)), density=500, friction=0.9),
    "bowl":   dict(kind="bowl",   grid=dict(r=range(40, 71, 5), h=range(35, 66, 10)), density=1500, friction=1.0),
    "plate":  dict(kind="plate",  grid=dict(r=range(60, 96, 5)), density=1800, friction=1.0),
    "mug":    dict(kind="mug",    grid=dict(r=range(30, 46, 5), h=range(70, 111, 10)), density=1500, friction=1.0),
    "cup":    dict(kind="cup",    grid=dict(r=range(25, 41, 5), h=range(60, 111, 10)), density=1200, friction=1.0),
    "tray":   dict(kind="tray",   grid=dict(w=range(140, 221, 20), d=range(100, 161, 20)), density=900, friction=1.0),
    "puck":   dict(kind="puck",   grid=dict(r=range(25, 46, 5), h=range(15, 31, 5)), density=800, friction=0.9),
}


def _box_ok(p):
    # the hand opens 8 cm: one horizontal side must be graspable; keep w >= d (no duplicates)
    return p["w"] >= p["d"] and p["d"] <= 65


def family_variants(fam):
    g = FAMILIES[fam]["grid"]
    keys = sorted(g)
    for vals in itertools.product(*[list(g[k]) for k in keys]):
        p = dict(zip(keys, vals))
        if fam == "box" and not _box_ok(p):
            continue
        yield p


def proc_id(fam, p, colour):
    return fam + "-" + "-".join(f"{k}{p[k]}" for k in sorted(p)) + "-" + colour


def parse_id(oid):
    m = re.match(r"^([a-z]+)-(.*)-([a-z-]+)$", oid)
    fam = oid.split("-")[0]
    rest = oid[len(fam) + 1:]
    parts = rest.split("-")
    p, colour = {}, []
    for x in parts:
        mm = re.match(r"^([a-z])(\d+)$", x)
        if mm and not colour:
            p[mm.group(1)] = int(mm.group(2))
        else:
            colour.append(x)
    return fam, p, "-".join(colour)


# LIBERO meshes (movable things only) at several scales
LIBERO_OBJECTS = {
    # name: kind
    "akita_black_bowl": "bowl", "white_bowl": "bowl", "plate": "plate", "red_coffee_mug": "mug",
    "white_yellow_mug": "mug", "porcelain_mug": "mug", "alphabet_soup": "can", "tomato_sauce": "can",
    "ketchup": "bottle", "bbq_sauce": "bottle", "salad_dressing": "bottle", "milk": "box", "orange_juice": "box",
    "butter": "box", "cream_cheese": "box", "chocolate_pudding": "box", "cookies": "box", "popcorn": "box",
    "macaroni_and_cheese": "box", "wine_bottle": "bottle", "moka_pot": "pot", "glazed_rim_porcelain_ramekin": "ramekin",
    "black_book": "book", "yellow_book": "book", "chefmate_8_frypan": "frypan", "basket": "basket",
}
LIBERO_SCALES = (0.85, 0.92, 1.0, 1.08, 1.15)


def all_ids():
    out = []
    for fam in FAMILIES:
        for p in family_variants(fam):
            for c in COLOURS:
                out.append(proc_id(fam, p, c))
    for n in LIBERO_OBJECTS:
        for s in LIBERO_SCALES:
            out.append(f"libero:{n}@{s:.2f}")
    return out


def kind_of(oid):
    if oid.startswith("libero:"):
        return LIBERO_OBJECTS[oid[7:].split("@")[0]]
    return FAMILIES[oid.split("-")[0]]["kind"]


def colour_of(oid):
    if oid.startswith("libero:"):
        return None
    return parse_id(oid)[2]


def describe(oid):
    """Words for the instruction: 'red box', 'blue bowl', 'ketchup'."""
    if oid.startswith("libero:"):
        return oid[7:].split("@")[0].replace("_", " ")
    return f"{colour_of(oid).replace('-', ' ')} {kind_of(oid)}"


# ---------------------------------------------------------------------------------------------------------------- MJCF
def _f(*a):
    return " ".join(f"{x:.5f}" for x in a)


def _lathe_obj(path, prof, n=40, close_bottom=True):
    """A surface of revolution (z up) through the profile points (r, z), written as an OBJ mesh."""
    V, F = [], []
    for (r, z) in prof:
        for k in range(n):
            a = 2 * math.pi * k / n
            V.append((r * math.cos(a), r * math.sin(a), z))
    rows = len(prof)
    for i in range(rows - 1):
        for k in range(n):
            a, b = i * n + k, i * n + (k + 1) % n
            c, d = (i + 1) * n + (k + 1) % n, (i + 1) * n + k
            F.append((a, b, c)); F.append((a, c, d))
    if close_bottom and prof[0][0] > 1e-6:
        V.append((0.0, 0.0, prof[0][1])); ci = len(V) - 1
        for k in range(n):
            F.append((ci, (k + 1) % n, k))
    with open(path, "w") as f:
        for v in V:
            f.write("v %.6f %.6f %.6f\n" % v)
        for t in F:
            f.write("f %d %d %d\n" % (t[0] + 1, t[1] + 1, t[2] + 1))


def _ring_boxes(r_mid, z0, z1, thick, n, tilt=0.0):
    """Collision boxes standing round a circle (the wall of a bowl, cup, plate rim): (pos, quat, half sizes)."""
    out = []
    half_len = r_mid * math.tan(math.pi / n) * 1.08
    hz = (z1 - z0) / 2 / max(math.cos(tilt), 0.3)
    for k in range(n):
        a = 2 * math.pi * k / n
        pos = (r_mid * math.cos(a), r_mid * math.sin(a), (z0 + z1) / 2)
        # yaw a about z, then tilt outward about the box's own tangent axis
        qz = (math.cos(a / 2), 0, 0, math.sin(a / 2))
        qt = (math.cos(-tilt / 2), 0, math.sin(-tilt / 2), 0)
        q = _qmul(qz, qt)
        out.append((pos, q, (thick / 2, half_len, hz)))
    return out


def _qmul(a, b):
    w1, x1, y1, z1 = a; w2, x2, y2, z2 = b
    return (w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2)


def radius_of(oid):
    """Horizontal radius (m) the placement uses (the same number the object's MJCF reports)."""
    if oid.startswith("libero:"):
        import xml.etree.ElementTree as ET
        nm, sc = oid[7:].split("@")
        return max(LIBERO_RADIUS.get(nm, 0.0), LIBERO_FOOTPRINT.get(nm, 0.07)) * float(sc)
    fam, p, _ = parse_id(oid)
    mm = 0.001
    if fam == "box":
        return math.hypot(p["w"], p["d"]) * mm / 2
    if fam == "block":
        return math.hypot(p["s"], p["s"]) * mm / 2
    if fam in ("can", "puck", "bottle", "bowl", "cup", "plate"):
        return p["r"] * mm
    if fam == "mug":
        return p["r"] * mm + 0.03
    if fam == "tray":
        return math.hypot(p["w"], p["d"]) * mm / 2
    return 0.06


LIBERO_RADIUS = {}
# footprints (m) measured on the LIBERO meshes; their own "horizontal radius" sites are often far too small (the
# basket reports 2.5 cm), and placement by them puts things inside each other
LIBERO_FOOTPRINT = {
    "akita_black_bowl": 0.075, "white_bowl": 0.075, "plate": 0.105, "red_coffee_mug": 0.07, "white_yellow_mug": 0.07,
    "porcelain_mug": 0.07, "alphabet_soup": 0.045, "tomato_sauce": 0.045, "ketchup": 0.05, "bbq_sauce": 0.05,
    "salad_dressing": 0.05, "milk": 0.05, "orange_juice": 0.05, "butter": 0.055, "cream_cheese": 0.055,
    "chocolate_pudding": 0.055, "cookies": 0.085, "popcorn": 0.07, "macaroni_and_cheese": 0.065, "wine_bottle": 0.05,
    "moka_pot": 0.07, "glazed_rim_porcelain_ramekin": 0.06, "black_book": 0.11, "yellow_book": 0.11,
    "chefmate_8_frypan": 0.16, "basket": 0.14,
}


def _libero_radius_init():
    """The horizontal radius each LIBERO object reports (read from its own registered class)."""
    if LIBERO_RADIUS:
        return
    try:
        from libero.libero.envs.base_object import OBJECTS_DICT
        for nm in LIBERO_OBJECTS:
            if nm in OBJECTS_DICT:
                try:
                    LIBERO_RADIUS[nm] = float(OBJECTS_DICT[nm]().horizontal_radius)
                except Exception:
                    pass
    except Exception:
        pass


def write_libero_scaled(oid):
    """A LIBERO object at another size: its own MJCF with every length scaled (mesh scales, geom sizes and positions,
    sites); meshes and textures are the original files. Returns (xml path, the original object instance)."""
    import xml.etree.ElementTree as ET
    from libero.libero.envs.base_object import OBJECTS_DICT
    nm, sc = oid[7:].split("@")
    sc = float(sc)
    orig = OBJECTS_DICT[nm]()
    src = orig.file
    d = os.path.join(ASSETS, f"libero_{nm}_s{int(round(sc * 100))}")
    xml = os.path.join(d, os.path.basename(src))
    if os.path.exists(xml):
        return xml, orig
    os.makedirs(d, exist_ok=True)
    tree = ET.parse(src)
    root = tree.getroot()
    base = os.path.dirname(src)
    comp = root.find("compiler")
    for el in root.iter():
        if "file" in el.attrib and not os.path.isabs(el.attrib["file"]):
            for dd in ([comp.attrib.get("meshdir"), comp.attrib.get("texturedir")] if comp is not None else []) + [None]:
                cand = os.path.join(base, dd, el.attrib["file"]) if dd else os.path.join(base, el.attrib["file"])
                if os.path.exists(cand):
                    el.attrib["file"] = os.path.abspath(cand)
                    break
        if el.tag == "mesh" and "scale" in el.attrib:
            el.attrib["scale"] = " ".join(f"{float(v) * sc:.6g}" for v in el.attrib["scale"].split())
        elif el.tag == "mesh":
            el.attrib["scale"] = f"{sc:.6g} {sc:.6g} {sc:.6g}"
        if el.tag in ("geom", "site", "body") and "pos" in el.attrib:
            el.attrib["pos"] = " ".join(f"{float(v) * sc:.6g}" for v in el.attrib["pos"].split())
        if el.tag in ("geom", "site") and "size" in el.attrib and el.attrib.get("type", "sphere" if el.tag == "site" else "") != "mesh":
            el.attrib["size"] = " ".join(f"{float(v) * sc:.6g}" for v in el.attrib["size"].split())
    if comp is not None:
        comp.attrib.pop("meshdir", None)
        comp.attrib.pop("texturedir", None)
    tree.write(xml)
    return xml, orig


def write_proc(oid):
    """Write the MJCF (and meshes) of a procedural object; returns the xml path."""
    fam, p, colour = parse_id(oid)
    d = os.path.join(ASSETS, oid)
    xml = os.path.join(d, oid + ".xml")
    if os.path.exists(xml):
        return xml
    os.makedirs(d, exist_ok=True)
    F = FAMILIES[fam]
    rgb = PALETTE[colour]
    rgba = f"{rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} 1"
    dens, fr = F["density"], F["friction"]
    phys = f'solimp="0.998 0.998 0.001" solref="0.001 1" density="{dens}" friction="{fr} 0.3 0.1"'
    vis = 'conaffinity="0" contype="0" group="1" material="mat"'
    col = 'group="0" rgba="0.8 0.8 0.8 0"'
    geoms, meshes = [], []
    mm = 0.001
    if fam in ("box", "block"):
        w, dd, h = (p["w"], p["d"], p["h"]) if fam == "box" else (p["s"], p["s"], p["s"])
        hs = (w * mm / 2, dd * mm / 2, h * mm / 2)
        geoms.append(f'<geom type="box" size="{_f(*hs)}" {vis}/>')
        geoms.append(f'<geom type="box" size="{_f(*hs)}" {phys} {col}/>')
        H, R = h * mm, math.hypot(w, dd) * mm / 2
    elif fam in ("can", "puck"):
        r, h = p["r"] * mm, p["h"] * mm
        geoms.append(f'<geom type="cylinder" size="{_f(r, h / 2)}" {vis}/>')
        geoms.append(f'<geom type="cylinder" size="{_f(r, h / 2)}" {phys} {col}/>')
        H, R = h, r
    elif fam == "bottle":
        r, h = p["r"] * mm, p["h"] * mm
        hb = 0.72 * h
        rn, hn = max(0.009, 0.38 * r), h - hb
        prof = [(r, -h / 2), (r, -h / 2 + hb * 0.92), (r * 0.8, -h / 2 + hb), (rn, -h / 2 + hb + 0.25 * hn), (rn, h / 2), (0.0, h / 2)]
        _lathe_obj(os.path.join(d, "vis.obj"), prof)
        meshes.append('<mesh file="vis.obj" name="vis"/>')
        geoms.append(f'<geom type="mesh" mesh="vis" {vis}/>')
        geoms.append(f'<geom type="cylinder" size="{_f(r, hb / 2)}" pos="{_f(0, 0, -h / 2 + hb / 2)}" {phys} {col}/>')
        geoms.append(f'<geom type="cylinder" size="{_f(rn, hn / 2)}" pos="{_f(0, 0, h / 2 - hn / 2)}" {phys} {col}/>')
        H, R = h, r
    elif fam in ("bowl", "cup", "mug"):
        r, h = p["r"] * mm, p["h"] * mm
        t = 0.004 if fam != "bowl" else 0.005
        rb = r * (0.55 if fam == "bowl" else 0.9)                   # floor radius
        if fam == "bowl":
            prof_o = [(rb, -h / 2), (rb + 0.55 * (r - rb), -h / 2 + 0.35 * h), (r * 0.97, -h / 2 + 0.75 * h), (r, h / 2)]
        else:
            prof_o = [(rb, -h / 2), (r, h / 2)]
        prof_i = [(rr - t, z) for (rr, z) in reversed(prof_o)]
        prof = prof_o + [(r - t * 0.5, h / 2 + 0.001)] + prof_i + [(0.0, -h / 2 + t)]
        _lathe_obj(os.path.join(d, "vis.obj"), [(0.0, -h / 2)] + prof, close_bottom=False)
        meshes.append('<mesh file="vis.obj" name="vis"/>')
        geoms.append(f'<geom type="mesh" mesh="vis" {vis}/>')
        geoms.append(f'<geom type="cylinder" size="{_f(rb, t / 2)}" pos="{_f(0, 0, -h / 2 + t / 2)}" {phys} {col}/>')
        n = 16
        tilt = math.atan2(r - rb, h) if fam != "bowl" else math.atan2(r - rb, h) * 0.9
        for (pos, q, hs) in _ring_boxes((r + rb) / 2 - t / 2, -h / 2 + t, h / 2, t, n, tilt=tilt):
            geoms.append(f'<geom type="box" pos="{_f(*pos)}" quat="{_f(*q)}" size="{_f(*hs)}" {phys} {col}/>')
        if fam == "mug":
            # the handle: three boxes on the +x side
            hw, ht = 0.006, 0.0045
            x0 = r + 0.012
            for (pos, hs) in (((x0, 0, h * 0.18), (0.012, hw, ht)), ((x0, 0, -h * 0.18), (0.012, hw, ht)),
                              ((x0 + 0.010, 0, 0), (ht, hw, h * 0.18 + ht))):
                pos = (pos[0], pos[1], pos[2] + 0.0)
                geoms.append(f'<geom type="box" pos="{_f(*pos)}" size="{_f(*hs)}" {vis}/>')
                geoms.append(f'<geom type="box" pos="{_f(*pos)}" size="{_f(*hs)}" {phys} {col}/>')
        H, R = h, r + (0.03 if fam == "mug" else 0)
    elif fam == "plate":
        r = p["r"] * mm
        h = 0.016
        rf = 0.62 * r
        prof = [(0.0, -h / 2), (rf, -h / 2), (r, h / 2), (r - 0.003, h / 2 + 0.001), (rf - 0.002, -h / 2 + 0.004), (0.0, -h / 2 + 0.004)]
        _lathe_obj(os.path.join(d, "vis.obj"), prof, close_bottom=False)
        meshes.append('<mesh file="vis.obj" name="vis"/>')
        geoms.append(f'<geom type="mesh" mesh="vis" {vis}/>')
        geoms.append(f'<geom type="cylinder" size="{_f(rf, 0.002)}" pos="{_f(0, 0, -h / 2 + 0.002)}" {phys} {col}/>')
        tilt = math.atan2(h, r - rf)
        for (pos, q, hs) in _ring_boxes((r + rf) / 2, -h / 2, h / 2, 0.004, 12, tilt=math.pi / 2 - tilt):
            geoms.append(f'<geom type="box" pos="{_f(*pos)}" quat="{_f(*q)}" size="{_f(*hs)}" {phys} {col}/>')
        H, R = h, r
    elif fam == "tray":
        w, dd = p["w"] * mm, p["d"] * mm
        h, t = 0.03, 0.005
        boxes = [((0, 0, -h / 2 + t / 2), (w / 2, dd / 2, t / 2)),
                 ((w / 2 - t / 2, 0, 0), (t / 2, dd / 2, h / 2)), ((-w / 2 + t / 2, 0, 0), (t / 2, dd / 2, h / 2)),
                 ((0, dd / 2 - t / 2, 0), (w / 2, t / 2, h / 2)), ((0, -dd / 2 + t / 2, 0), (w / 2, t / 2, h / 2))]
        for pos, hs in boxes:
            geoms.append(f'<geom type="box" pos="{_f(*pos)}" size="{_f(*hs)}" {vis}/>')
            geoms.append(f'<geom type="box" pos="{_f(*pos)}" size="{_f(*hs)}" {phys} {col}/>')
        H, R = h, math.hypot(w, dd) / 2
    else:
        raise ValueError(fam)
    Hm = H if H < 1 else H     # (H already in metres)
    spec = 0.35 if fam in ("bowl", "plate", "mug", "cup") else 0.15
    body = "\n        ".join(geoms)
    txt = f"""<mujoco model="{oid}">
  <asset>
    <material name="mat" rgba="{rgba}" specular="{spec}" shininess="0.4" reflectance="0.05"/>
    {' '.join(meshes)}
  </asset>
  <worldbody>
    <body>
      <body name="object">
        {body}
      </body>
      <site rgba="0 0 0 0" size="0.005" pos="0 0 {-Hm / 2:.5f}" name="bottom_site"/>
      <site rgba="0 0 0 0" size="0.005" pos="0 0 {Hm / 2:.5f}" name="top_site"/>
      <site rgba="0 0 0 0" size="0.005" pos="{R:.5f} {R:.5f} 0" name="horizontal_radius_site"/>
    </body>
  </worldbody>
</mujoco>
"""
    with open(xml, "w") as f:
        f.write(txt)
    return xml


if __name__ == "__main__":
    ids = all_ids()
    fams = {}
    for i in ids:
        k = "libero" if i.startswith("libero:") else i.split("-")[0]
        fams[k] = fams.get(k, 0) + 1
    print(len(ids), "catalog entries:", fams)
