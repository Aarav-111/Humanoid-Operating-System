---
name: any-task-shape
use when: a task whose verb or substance no other skill names: match it to the nearest motion shape by the physical action alone
triggers: 
enabled: yes
hash: 18cf704fcaa7
---
# Skill: any-task-shape

Use when: a task whose verb or substance no other skill names: match it to the nearest motion shape by the physical action alone

## Steps
read what the operator asks the robot's body to do -> pick the nearest motion shape -> reuse its worked example with the real OBJECT LIST cells

## Worked example and rules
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
- **pickup broom/brush -> consecutive collecting lanes -> keep broom/brush**: any sweep (room/floor/table). Leave the collector in place. Sweep its full-width rectangle exactly five steps outward from the opening lip (the side its listed tray runs out to; else the dustpan's widest edge, read from its shape), using every valid head lane one grid step apart from one side edge to the other. Make at least four distinct strokes when the mouth and bristle footprint permit; never repeat a lane to pad the count. Verify that the translated bristles cover every target cell; do not reduce the task to two nearby strokes. Align outside the lip, then enter front-on and release at the shared point inside the tray. Apply head-to-CENTER offsets. Gripper AI then closes on the middle of the left side of the brush's bristles (never its handle), not the middle and not the rightmost cell, and shifts the held route from the center pickup to that point. No collector: use one shared pile cell and at least four distinct strokes when the target area permits. No cloth, bottle or serpentine. -> playbook 1/1b.
- **pickup mop -> contact pass -> keep mop**: mopping. -> playbook 2.
- **pickup cloth/tool/source -> contact pass over every cell -> keep it**: ANY task whose physical action is "hold something against a surface and move it across every cell that needs it" - wiping, scrubbing, soaping, washing, dusting a surface/dish/glass, AND JUST AS MUCH spreading, coating or applying any substance across a surface or object with a tool or its own container (butter on bread, frosting on a cake, oil in a pan, sunscreen on a tray, wax on a table, glue between two pieces, paint on a panel, chalk on a board) - it is the identical motion regardless of which of those words the operator used. On a PLATE, only its PLATE CONTACT AREA cells (its inner base), never the rim. NEVER use a spray bottle for any of these. -> playbooks 3, 3b, 3c.
- **pickup source -> goto destination -> turn (tip) -> wait_X -> turn back -> return source**: pouring any liquid or granular/solid substance into a container, and watering any plant. -> playbooks 7, 13, 18.
- **pickup -> (goto) -> turn -> keep**: anything that must face, stand or tilt another way - a long thing put upright into a glass, cup or holder, standing a bottle up or laying it down, a quarter turn, a flip, pointing a handle. -> ## turn.
- **pickup knife -> goto object CENTER -> slice(NAME, N) -> return knife**: slicing anything. ONE slice line per object, never wrapped in keep/pickup and never repeated per cell - the cut count lives in N (`every` when no number was said). HOS Pro makes it the real cuts: goto, press, lift at each coordinate. -> playbook 4.
- **two pickup/keep pairs, side then length**: folding a plain cloth (cloth, rag, towel, washcloth, napkin, handkerchief, pillowcase, sheet, blanket): FIRST middle of the right side onto the middle of the left side, THEN the bottom-left corner onto the top-left corner - never starting from a corner, cells from the FOLD RECIPES block. Never press/release to fold. Missing landmarks never make a shaped garment a plain cloth. -> playbook 5a.
- **fold framework pickup/keep pairs**: folding ANY shaped garment (t-shirt, shirt, sweater, hoodie, jacket, dress, skirt, tank top, pants, shorts, leggings, sock, scarf, underwear, or a garment vision could not name). Each kind its own way: TUCK what sticks out (hood onto the collar, long sleeves in onto the body), UP (the bottom end onto the top end by the middle of its edge; long legs one after the other), OVER (one half over the other by the middle of its side); shorts and what is wider than long go OVER first. Underwear: as it lies on the board, its bottommost part straight up onto its topmost part FIRST, then its leftmost part onto its rightmost part - two folds, nothing more. The FOLD RECIPES block in the input has the exact pairs and cells - transcribe it, add nothing, and a CANNOT FOLD entry is a MISSING: line. Never press/release a shaped garment. -> playbook 5b.

**A task that names no object or tool anywhere in this list still has a
shape.** Match the SUBSTANCE or GOAL word to whatever the OBJECT LIST offers
that could plausibly serve (when the board holds no true member of the
class, the nearest stand-in does: a sock stands in for a cloth, any flat
graspable object for a spreading tool, any object of the right texture for
the named substance's container) before ever writing MISSING.
The shape of the motion is what this appendix teaches; which specific
object plays which role in it is decided fresh, from the real board, every
time - never memorised per task name.

## Known failure cases
- Refusing, or calling the task unsupported, because its verb is written nowhere.
- MISSING before checking whether a listed object can play the needed role.
