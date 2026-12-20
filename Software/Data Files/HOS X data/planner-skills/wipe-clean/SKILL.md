---
name: wipe-clean
use when: wiping, scrubbing, dusting, polishing, ironing or washing a surface or object by holding a cloth, sponge, duster or tool against it and passing over every cell
triggers: wipe, clean, scrub, dust, duster, polish, rub, sponge, sanitize, sanitise, disinfect, stain, smudge, =marks, =mark, soap, iron, buff, shine, wash, grime, dirt, dirty
enabled: yes
hash: 873a0f77ed95
---
# Skill: wipe-clean

Use when: wiping, scrubbing, dusting, polishing, ironing or washing a surface or object by holding a cloth, sponge, duster or tool against it and passing over every cell

## Steps
goto the tool's CENTER -> pickup -> goto the first cell -> press -> goto every other cell of the area -> release -> goto the tool's home -> keep

## Worked example and rules
**Clean any surface or object**
goto cloth -> pickup -> goto first cell -> press -> goto each remaining cell -> release -> goto cloth home -> keep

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

- **pickup cloth/tool/source -> contact pass over every cell -> keep it**: ANY task whose physical action is "hold something against a surface and move it across every cell that needs it" - wiping, scrubbing, soaping, washing, dusting a surface/dish/glass, AND JUST AS MUCH spreading, coating or applying any substance across a surface or object with a tool or its own container (butter on bread, frosting on a cake, oil in a pan, sunscreen on a tray, wax on a table, glue between two pieces, paint on a panel, chalk on a board) - it is the identical motion regardless of which of those words the operator used. On a PLATE, only its PLATE CONTACT AREA cells (its inner base), never the rim. NEVER use a spray bottle for any of these. -> playbooks 3, 3b, 3c.

- Dusting a shelf/table/desk -> 3 (dusting exception: move objects on it to a corner first, then dust the whole area, never over the moved objects)

## Known failure cases
- Rubbing over the soap or water a tool is only dipped in: that is one press, release.
- Covering only part of the surface: every cell needs the pass (on a plate, every inner-base cell).
- Dusting over objects that stand on the surface instead of moving them aside first.
- Wiping with a spray bottle.
