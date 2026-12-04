"""Detailed PDF report of the official LIBERO-PRO run of camera-only K9D (run with system python3: reportlab + matplotlib)."""
import json, sys, os, collections, hashlib, datetime
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image, PageBreak, KeepTogether

RES, MAN, PLANS, DEV, OUT = sys.argv[1:6]
SUITES = [("libero_goal", "LIBERO-Goal"), ("libero_spatial", "LIBERO-Spatial"), ("libero_10", "LIBERO-10"), ("libero_object", "LIBERO-Object")]
SETS = [("Obj", "_object"), ("Pos", "_swap"), ("Sem", "_lan"), ("Task", "_task"), ("Env", "_env")]
BOARD = {"Pi0.5": 0.53, "OpenVLA": 0.52, "x-VLA": 0.46, "Pi0": 0.44, "Molmoact": 0.41, "NORA": 0.40}

rows = [json.loads(l) for l in open(RES)]
man = json.load(open(MAN))
plans = json.load(open(PLANS))
dev = json.load(open(DEV))
cell = collections.defaultdict(lambda: [0, 0])
task = collections.defaultdict(lambda: [0, 0])
instr = {}
errs = collections.Counter()
errs_suite = collections.defaultdict(collections.Counter)
secs = []
for r in rows:
    cell[r["suite"]][0] += r["success"]; cell[r["suite"]][1] += 1
    task[(r["suite"], r["task"])][0] += r["success"]; task[(r["suite"], r["task"])][1] += 1
    instr[(r["suite"], r["task"])] = r.get("instruction", "")
    secs.append(r.get("secs") or 0)
    if not r["success"]:
        e = (r.get("error") or "unknown")
        k = ("could not grasp" if "could not grasp" in e else "goal not met when the plan ended" if "goal not met" in e
             else "out of steps" if "out of steps" in e else "drawer did not open" if "could not open" in e
             else "object not found" if "not found" in e else "microwave door (not supported)" if "microwave" in e
             else "crash" if e.startswith("crash") else e.split(":")[0])
        errs[k] += 1
        errs_suite[next(b for b, _ in SUITES if r["suite"].startswith(b))][k] += 1
cells = {}
for b, _ in SUITES:
    for n, sfx in SETS:
        s, t = cell[b + sfx]
        cells[(b, n)] = (s / t if t else None, s, t)
have = [v[0] for v in cells.values() if v[0] is not None]
total = sum(have) / len(have) if have else 0.0
n_ep = len(rows)
complete = n_ep == 10000

ss = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=ss["Heading1"], fontSize=17, spaceAfter=6)
H2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=13, spaceBefore=8, spaceAfter=4)
B = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9.5, leading=13)
S = ParagraphStyle("s", parent=ss["BodyText"], fontSize=8, leading=10, textColor=colors.HexColor("#444444"))
TS = TableStyle([("FONT", (0, 0), (-1, -1), "Helvetica", 8.5), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5),
                 ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#bbbbbb")), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee")),
                 ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (1, 0), (-1, -1), "CENTER")])
story = []
now = datetime.datetime.now().strftime("%d %b %Y")
story += [Paragraph("K9D on LIBERO-PRO: camera-only results under the official protocol", H1),
          Paragraph(f"Prolabs Robotics &middot; report generated {now} &middot; run started {man.get('created', '')}", S), Spacer(1, 8)]
BIG = ParagraphStyle("big", parent=B, fontSize=26, leading=32, spaceAfter=2)
story.append(Paragraph(f"<b>Total {total:.3f}</b>", BIG))
story.append(Paragraph(f"Mean of {len(have)} of 20 suite x perturbation cells, {n_ep:,} episodes{'' if complete else ' so far; run not complete'}.", B))
story.append(Spacer(1, 6))
story.append(Paragraph(
    "K9D was run on the official LIBERO-PRO benchmark with the evaluation loop of the official instructions (LIBERO-PRO README with "
    "openvla-oft run_libero_eval.py): 4 suites x 5 perturbations x 10 tasks x 50 trials, each trial on the task's official init state, "
    "10 waiting steps, the suite's step limit, success taken from the environment's own done flag. The policy used only the two "
    "benchmark cameras (with depth), the robot's own joint angles and model, and the instruction. It read no simulator object "
    "positions, shapes, names or goals.", B))
story.append(Spacer(1, 6))
lb = [["Model", "LIBERO-PRO Total", "Source"]] + [["K9D (camera-only, this run)", f"{total:.2f}", "this report"]] + \
     [[k, f"{v:.2f}", "LIBERO-PRO leaderboard"] for k, v in BOARD.items()]
t = Table(lb, colWidths=[70 * mm, 35 * mm, 55 * mm]); t.setStyle(TS)
t.setStyle(TableStyle([("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#e3eefc")), ("FONT", (0, 1), (-1, 1), "Helvetica-Bold", 8.5)]))
story += [t, Spacer(1, 4), Paragraph("Leaderboard values from github.com/Zxy-MLlab/LIBERO-PRO (README, Model Leaderboard; Total = mean of the 20 cells). "
                                     "Unlike those models, K9D also uses the cameras' depth channel and a planning model; see section 5.", S)]

# ---- results by cell
story += [PageBreak(), Paragraph("1. Results by suite and perturbation", H2)]
hdr = ["Suite"] + [n for n, _ in SETS] + ["Mean"]
data = [hdr]
for b, name in SUITES:
    vals = [cells[(b, n)][0] for n, _ in SETS]
    known = [v for v in vals if v is not None]
    data.append([name] + [f"{v:.2f}" if v is not None else "-" for v in vals] + [f"{sum(known) / len(known):.2f}" if known else "-"])
colm = []
for n, _ in SETS:
    known = [cells[(b, n)][0] for b, _ in SUITES if cells[(b, n)][0] is not None]
    colm.append(f"{sum(known) / len(known):.2f}" if known else "-")
data.append(["Mean"] + colm + [f"{total:.3f}"])
t = Table(data, colWidths=[34 * mm] + [20 * mm] * 6); t.setStyle(TS)
t.setStyle(TableStyle([("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 8.5), ("FONT", (-1, 0), (-1, -1), "Helvetica-Bold", 8.5)]))
story += [t, Spacer(1, 4), Paragraph("Obj = objects replaced, Pos = positions swapped, Sem = instruction reworded, Task = new tasks in the same scenes, "
                                     "Env = different environment. Each cell = successes / episodes over its 10 tasks.", S)]
fig, ax = plt.subplots(figsize=(7.2, 2.8), dpi=150)
w = 0.16
for j, (n, _) in enumerate(SETS):
    xs = [i + (j - 2) * w for i in range(4)]
    ys = [cells[(b, n)][0] or 0 for b, _ in SUITES]
    ax.bar(xs, ys, w, label=n)
ax.set_xticks(range(4)); ax.set_xticklabels([nm for _, nm in SUITES], fontsize=8)
ax.set_ylim(0, 1.05); ax.set_ylabel("success rate", fontsize=8); ax.tick_params(axis="y", labelsize=7)
ax.axhline(total, color="#333333", lw=0.8, ls="--"); ax.text(3.45, total + 0.02, f"Total {total:.2f}", fontsize=7, ha="right")
ax.legend(fontsize=7, ncol=5, loc="lower center", bbox_to_anchor=(0.5, -0.32), frameon=False)
ax.spines[["top", "right"]].set_visible(False)
fig.tight_layout(); fig.savefig("/tmp/k9d_cells.png"); plt.close(fig)
story += [Spacer(1, 6), Image("/tmp/k9d_cells.png", width=170 * mm, height=66 * mm)]

# ---- per task
story += [PageBreak(), Paragraph("2. Successes per task (out of 50 trials each)", H2)]
data = [["Suite", "Task"] + [n for n, _ in SETS]]
for b, name in SUITES:
    for i in range(10):
        line = [name if i == 0 else "", str(i)]
        for n, sfx in SETS:
            s, t_ = task.get((b + sfx, i), [0, 0])
            line.append(f"{s}/{t_}" if t_ else "-")
        data.append(line)
t = Table(data, colWidths=[30 * mm, 12 * mm] + [24 * mm] * 5, repeatRows=1); t.setStyle(TS)
story += [t, Spacer(1, 4), Paragraph("Instructions for every cell and task are listed in the appendix.", S)]

# ---- failures
story += [PageBreak(), Paragraph("3. Why episodes failed", H2)]
nf = sum(errs.values())
data = [["Failure type", "Episodes", "Share of failures"]] + [[k, str(v), f"{v / nf:.0%}" if nf else "-"] for k, v in errs.most_common()]
t = Table(data, colWidths=[80 * mm, 30 * mm, 35 * mm]); t.setStyle(TS)
story += [t, Spacer(1, 6)]
data = [["Suite"] + [k for k, _ in errs.most_common(6)]]
for b, name in SUITES:
    data.append([name] + [str(errs_suite[b][k]) for k, _ in errs.most_common(6)])
t = Table(data, colWidths=[30 * mm] + [24 * mm] * min(6, len(errs))); t.setStyle(TS)
t.setStyle(TableStyle([("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 7)]))
story += [t, Spacer(1, 4), Paragraph(
    "\"Goal not met when the plan ended\" means every step ran but the benchmark's success check was false (wrong object named by the "
    "planner, an object placed off its target, or a goal the instruction does not state). Per-episode reasons are in the evaluation log.", S)]
avg = sum(secs) / len(secs) if secs else 0
story.append(Paragraph(f"Average wall time per episode (policy part): {avg:.1f} s on a 2-CPU machine without a GPU.", B))

# ---- protocol and fairness
story += [PageBreak(), Paragraph("4. Protocol (as in the official instructions)", H2)]
p = man.get("protocol", {})
for line in [f"Trials per task: {p.get('trials_per_task')}; init states: {p.get('init_states')}.",
             f"Environment: {p.get('env')}.",
             f"Waiting steps: {p.get('wait_steps')} with the dummy action {p.get('dummy_action')}; step limits: {p.get('max_steps')}.",
             f"Success: {p.get('success')}; Total: {p.get('total')}.",
             "Suites: libero_goal, libero_spatial, libero_10, libero_object, each in the perturbed versions _object, _swap, _lan, _task, _env "
             "(official LIBERO-PRO bddl and init files; the _env init files hold 50 states generated with the official perturbation code).",
             "The env does not render camera images at every step (pure compute saving); the policy renders the same two cameras, "
             "at the same 256 x 256 resolution, whenever it looks. Rendering does not change the physics."]:
    story.append(Paragraph("&bull; " + line, B))
story += [Paragraph("5. What the policy uses, and how it differs from the VLA evaluations", H2)]
for line in ["<b>Uses at test time:</b> the two benchmark cameras (agentview and wrist), colour and depth; camera calibration; the robot's own "
             "model and joint angles (for its own position and to remove itself from the camera points); the instruction's plan.",
             "<b>Never uses:</b> simulator object poses, collision shapes, segmentation, object or fixture names, regions, BDDL goals, "
             "or success checks. A text search of the evaluation code path for simulator state access is included in the proof pack.",
             "<b>Depth:</b> K9D uses the depth channel of the same cameras; the leaderboard VLAs use colour images only.",
             "<b>Practice look:</b> before a task's 50 trials, K9D looks once at a practice setup of that task (the simulator's own random "
             "setup from the task file, never one of the 50 official init states) and gpt-6-luna names the objects and writes the steps. "
             "In every trial K9D finds those objects again with its cameras.",
             "<b>Reference cards:</b> the planner sees one picture of each product named in the original LIBERO tasks (built once from the "
             "original LIBERO scenes, the scenes VLA models are trained on), so it can tell, for example, ketchup from barbecue sauce.",
             f"<b>Planning models:</b> {man.get('plans_file')} holds the 200 plans, all fixed before the run started. gpt-6-luna wrote "
             "196 of them (10 tasks per call, majority of several samples). For 4 cells where luna's plan named the wrong object in "
             "development runs, the user allowed gpt-6.2-sol, and one call with the same prompt re-planned them: "
             + ", ".join((man.get("planner_models") or {}).get("gpt-6.2-sol", [])) + ". "
             "No model is called during the run, and no plan was changed after it started. "
             "API calls including development: see the proof pack (usage.jsonl, with the model of each call).",
             "<b>Skills:</b> hand-written grasp, place, drawer, knob and slide skills on measured 3D points; no learning from demonstrations.",
             "<b>Development:</b> skills were tuned on random setups of the same task files (not the official init states). An earlier, "
             "non-fair phase of this project used simulator state and tasks' init states 0 to 39; this run's code was rebuilt camera-only."]:
    story.append(Paragraph("&bull; " + line, B))
story += [Paragraph("6. Development test rounds (random setups, not the official ones)", H2)]
data = [["Round", "Result", "Changes after it"]] + [[str(d["round"]), d["result"], d["changes"]] for d in dev]
t = Table(data, colWidths=[16 * mm, 24 * mm, 125 * mm]); t.setStyle(TS)
t.setStyle(TableStyle([("ALIGN", (2, 1), (2, -1), "LEFT")]))
story.append(t)

# ---- reproducibility
story += [PageBreak(), Paragraph("7. Reproducibility and proof", H2)]
for line in [f"LIBERO-PRO commit: {man.get('libero_pro_commit')}; python {man.get('python')}; mujoco {man.get('mujoco')}; robosuite {man.get('robosuite')}; "
             f"numpy {man.get('numpy')}; {man.get('platform')}; {man.get('cpus')} CPUs.",
             f"Plans file SHA-256: {man.get('plans_sha256')}.", f"Practice data SHA-256 (all files): {man.get('practice_sha256')}.",
             f"Results file SHA-256: {hashlib.sha256(open(RES, 'rb').read()).hexdigest()}.",
             "Command (run_official.sh): OMP_NUM_THREADS=1 K9D_EPISODE_LOGS=results_official/episode_logs python official_eval.py "
             f"--plans {man.get('plans_file')} --out results_official/official_eval.jsonl --workers 2",
             "Code: github.com/Zxy-MLlab/LIBERO-PRO at the commit above (the same as the repository's HEAD when the run started); task "
             "and init files from huggingface.co/datasets/zhouxueyang/LIBERO-Pro.",
             "Not evaluated: LIBERO-Pro2.0 (a separate, newer benchmark). Its standard policy observation is two colour images plus joint "
             "and gripper state, without depth or camera calibration, which this camera-geometry system needs."]:
    story.append(Paragraph("&bull; " + line, B))
data = [["Code file", "SHA-256 at run start"]] + [[k, v[:32] + "..."] for k, v in man.get("code", {}).items()]
t = Table(data, colWidths=[45 * mm, 120 * mm]); t.setStyle(TS); t.setStyle(TableStyle([("ALIGN", (1, 1), (1, -1), "LEFT"), ("FONT", (0, 1), (-1, -1), "Courier", 7.5)]))
story += [Spacer(1, 4), t]

# ---- appendix: instructions
story += [PageBreak(), Paragraph("Appendix: instruction of every task in every cell", H2)]
data = [["Cell", "Task", "Instruction", "Successes"]]
for b, name in SUITES:
    for n, sfx in SETS:
        for i in range(10):
            s, t_ = task.get((b + sfx, i), [0, 0])
            data.append([f"{name} {n}" if i == 0 else "", str(i), Paragraph(instr.get((b + sfx, i), "")[:110], S), f"{s}/{t_}"])
t = Table(data, colWidths=[30 * mm, 10 * mm, 110 * mm, 18 * mm], repeatRows=1); t.setStyle(TS)
t.setStyle(TableStyle([("FONT", (0, 1), (-1, -1), "Helvetica", 7.5), ("ALIGN", (2, 1), (2, -1), "LEFT")]))
story.append(t)

doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                        title="K9D on LIBERO-PRO: official protocol results", author="Prolabs Robotics")
doc.build(story)
print("written", OUT, f"total {total:.4f} over {n_ep} episodes")
