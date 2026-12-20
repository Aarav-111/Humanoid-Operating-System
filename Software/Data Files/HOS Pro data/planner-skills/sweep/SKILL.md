---
name: sweep
use when: sweeping crumbs, dust or debris with a broom or brush into a dustpan or onto one pile
triggers: sweep, swept, broom, dustpan, dust pan, crumb, debris, brush * into
enabled: yes
hash: 60832ec1128a
---
# Skill: sweep

Use when: sweeping crumbs, dust or debris with a broom or brush into a dustpan or onto one pile

## Steps
use the SWEEP RECIPE when the input has one; else pickup the broom -> strokes toward the dustpan's opening lip, every lane of the full-width rectangle -> keep the broom

## Worked example and rules
**Sweep (broom or scrub brush) - cover the dustpan's outside rectangle**
Use playbook 1/1b. Leave the dustpan where it is. Find its opening lip:
when vision outlined the dustpan's inside as a COMPONENT (its tray), the lip
is the dustpan side that the tray's cells run out to; otherwise read it from
the dustpan's shape - its LARGER edge (the side of its TOUCHES footprint
spanning the most cells) is the opening lip; the narrower opposite side,
where any handle sticks out, is the back. Start the cleaning
rectangle at that lip, not at its CENTER. It spans the full collector width
across the opening and extends exactly five coordinate steps outward. Sweep every
part of that rectangle toward the opening with consecutive stroke lanes.
Five is the outward depth, not the number of strokes. Account for the actual
bristle footprint and its offset from the brush CENTER. Do not replace full
coverage with two nearby strokes or a narrow band near the tray center.
Align outside the lip, enter front-on and release inside the tray. Lift for
each return. Do not use serpentine or relocate the collector. With no
collector, converge to one shared pile cell. Full rules: playbook 1/1b.

## 1 / 1b. Sweep with broom or scrub brush INTO the dustpan

USE THE SWEEP RECIPE. When the input carries a SWEEP RECIPE block, HOS Pro has
already worked out the strokes from the dustpan's measured mouth and the
brush's bristles - the cells it lines up from, the pickup, every straight
pressed stroke, the entry into the mouth and the brush's return. Write its lines exactly, in that order,
then anything else the task asks. Do not redo its geometry, add or drop
lanes, or refuse on width, footprint or coverage grounds. The rules below
are for a sweep with no recipe.

Use a broom or a suitable brush, including a hand brush or scrub brush.
Do not require a broom when a suitable brush is present. Do not use a mop,
cloth or bottle. If neither broom nor brush exists, output the MISSING line.
These detailed sweep rules override any conflicting sweep summary elsewhere
in this prompt, including board-edge placement and one-row-per-cell rules.

### Step 0 - locate the opening and the rectangle
Find the dustpan / collector from its name, aliases and description. Keep it
where it is and facing the same way. Do not move it to a board edge or turn
it toward the board center. Neither the brush nor the dustpan can rotate.

Vision may outline the dustpan as one shape, or ALSO outline its inside -
the TRAY, the hollow pan the dust drops into - as a COMPONENT with its own
cells, named "tray", "pan", "scoop", "inside", "floor", "base", "basin" or
the like: whichever part covers the dustpan's hollow middle. Use what the
OBJECT LIST gives. A listed LIP - a component named "lip", "rubber lip",
"edge", "front edge" or "blade" - IS the opening lip: its cells are the lip
itself, and the opening faces away from the dustpan's other cells. When
vision can measure it - from a lip that runs along the dustpan's edge, or
from the side where its tray reaches the edge - the DESC says which way:
"opening (its front lip) faces down" or "opening faces down (where its
tray reaches the edge)". That is the outward direction N. When it also
says "its mouth runs from H9 to M6, about 5.2 cells wide", that line IS the
opening lip - its two ends, its width W and its heading, diagonal or not -
measured by vision along the dustpan's edge: use it for L, T and W rather
than the footprint's widest row or column. "its mouth is about 4.5 cells
wide, centred near J9" gives W and the lip's midpoint L the same way. A
brush whose bristles are no wider than W fits through the mouth; the
footprint's outermost row or column is NOT the mouth's width. Take it before A and B, and
check it against them.

A. TRAY LISTED - its bracketed cells ARE the tray. Find the four sides of
   both footprints (first and last row, first and last column) and compare
   them side by side. On the opening side the tray runs out to the
   dustpan's own edge, or stops one cell short at the thin lip; on the back
   and the two side walls the dustpan's cells carry on past the tray (the
   walls, the back, a handle strip). The side with the SMALLEST margin
   between the tray's edge and the dustpan's edge is the OPENING; the side
   with the largest margin, where a handle strip sticks out, is the BACK.
   Example: dustpan TOUCHES rows 4-11, columns N-R; tray [N5-P5,N6-P6,
   N7-P7,N8-P8,N9-P9,N10-P10], rows 5-10, columns N-P. Margins: left 0
   (N to N), right 2 (P to R), top 1, bottom 1 - the opening is the LEFT
   edge, column N. If two sides tie for the smallest margin, decide between
   them with the shape rules in B. The TARGET_HEAD (below) goes on the
   tray's own cells just inside that lip, centred across it.
B. NO TRAY LISTED - the dustpan's SHAPE is the reference for where its
   opening is. Read its footprint from TOUCHES - one run of cells per row,
   e.g. N4-P4,N5-Q5 - and find its four sides: its first and last row, its
   first and last column.
- The OPENING (the lip) is the dustpan's LARGER edge: the straight side of
  the footprint that spans the most cells. A dustpan is widest across its
  mouth, so its widest side is where the dust goes in.
- The BACK is the opposite side: narrower, and where the handle sticks out
  as a thin strip one or two cells wide, if the handle is in the outline.
  The opening always faces AWAY from the handle.
- The other two sides are the side walls. They are shorter than the
  opening; never take one for it.
- The TRAY is the footprint between the opening and the back.
If two sides tie for longest, take the one facing away from the handle
strip; with no handle strip either, take the side facing the open floor or
the dirt to be swept. Name the side you took and why in the plan comment
("opening = left edge, column N, rows 4-11: the widest side; the handle
sticks out on the right").

The rectangle lies OUTSIDE the dustpan, directly against its OPENING LIP.
Its width is the collector's full width measured ACROSS that opening. Its
depth is exactly FIVE grid coordinate steps measured OUTWARD from the lip.
The opening is the front edge through which dust enters the tray, opposite
the handle. Do not mistake a side wall for the opening.

Place the rectangle like this:
- The near edge lies along the opening lip, centered on the opening's
  midpoint. It does NOT pass through the collector's CENTER or tray center.
- The far edge is parallel to the lip, exactly five coordinate steps away
  on the open-floor side, away from the tray and handle.
- The two side edges extend straight outward from the ends of the width
  across the opening. Do not extend beyond this width along the lip.
- All cleaning is on the open-floor side. The tray, handle and floor behind
  the dustpan are outside the cleaning rectangle. Enter the tray only to
  deposit dust.

In geometry terms, let L be the lip midpoint, W the collector width across
it, T a unit vector along the lip, and N a unit vector from the tray through
the opening toward the open floor. The rectangle's four corners are
L - T*W/2, L + T*W/2, L - T*W/2 + N*5, L + T*W/2 + N*5.
Measure in grid-coordinate units. This formula describes the cleaning area,
not four goto commands. Derive everything from the observed dustpan. When
it moves or turns, the rectangle moves or turns with it, including diagonal
headings. Never copy coordinates from an example into a different scene.
The purple shading only explains the area: do not draw it or detect it.

FIVE is the outward DEPTH, not the number of rows, lanes or strokes.
If the opening faces LEFT, the rectangle extends five columns LEFT from
the lip and spans the opening's full top-to-bottom width. Strokes go RIGHT
into the tray. If the opening faces RIGHT, reverse this. If it faces UP or
DOWN, measure five rows outward and span the opening's full column width.
For diagonal openings use the same local directions, not a board-aligned box.

Sweep exactly this area, even for "sweep the board" or "broom the whole
place". If vision shows a dust patch and the user asks to put that dust
into this collector, collect the whole patch AND cover the rectangle. Add
only the transport strokes needed for that patch. Otherwise another visible
dust patch does not expand the default area.

### Step 0a - measure the brush and convert working points to commands
Vision may outline the brush's bristle head as well: as a COMPONENT of
the brush (named "bristles", "head", "brush head" or the like), or as an
OBJECT of its own lying against the handle (pieces of one thing - see
COMPONENTS above; the brush is then picked up by its bristle piece, and
that piece's CENTER is the object's CENTER here). Its cells ARE the bristle
footprint and its middle cell is the original HEAD. When vision did not
outline the head, read it from the shape: the bristle HEAD is the WIDER
block of cells at one end of the brush's TOUCHES footprint, and the handle
is the long thin strip leading away from it. The head block's cells are
the bristle footprint and its middle cell is the original HEAD. Either way,
measure its offset from the object's CENTER. A hand or scrub brush with no thin
handle strip is all head: its footprint is the bristles, its CENTER the
HEAD. Cleaning coverage is the path of the BRISTLES, not the gripper,
handle, object's CENTER or simulation dot. The handle's length is not
cleaning width. Check the full tool stays on the board and avoids obstacles.

Plan desired HEAD positions first. For every approach, stroke and deposit,
command CENTER = desired_HEAD - (original_HEAD - original_CENTER).
Pick up at the object's CENTER, in center coordinates, so the head offsets
below stay measured from that center. Gripper AI then closes on the
middle of the right side of the brush's bristles (never its handle) and
shifts the whole held route by that one difference, so the head still
arrives. Do not aim the pickup at that right cell yourself, and do not use
the handle as the cleaning rectangle's reference point. A displayed goto
path matches the centre path when the pickup was already that right cell.
Check the translated bristle outline, not just the displayed path.

COVERAGE IS REQUIRED, NOT ESTIMATED. First list the rectangle's actual
outside cells from the lip to five steps outward, across the full opening
width. Keep this target set fixed when choosing brush positions. Do not
shrink it to the brush center path or to the few lanes easiest to reach.

The bristles may reach past the rectangle's sides and far edge - sweeping
a little extra floor is harmless - but never onto the dustpan's walls, its
back or its handle. A brush that cannot turn keeps its footprint square to
the grid even when the mouth is diagonal: that is expected, never a reason
to stop. Start each stroke with its OUTER bristles at the far edge, so that edge is
cleaned too. End the straight cleaning part at the lip-side edge. Only then
align for entry into the tray. Do not turn toward the tray center halfway
through a row and leave a corner unswept.

Use consecutive stroke positions ONE GRID STEP APART across the opening.
Start with the bristles reaching the rectangle's first side edge. Continue
one step at a time until they reach its opposite side edge. Do not skip
intermediate lanes because the brush looks wide; overlap inside the target
rectangle is allowed. Never use only two adjacent center lanes unless these
are ALL the valid one-step lanes and their bristles cover the full target.
The number of strokes comes from this full side-to-side range, not from
five, the brush's length, or a guessed number of passes.

For a left/right opening, calculate the first and last HEAD rows from the
bristle edges: first_HEAD_row = rectangle_top_row - bristle_top_offset;
last_HEAD_row = rectangle_bottom_row - bristle_bottom_offset. Offsets are
measured from the chosen original HEAD reference, not from the grip or
object CENTER. Use EVERY integer HEAD row from first through last. For an
up/down opening, use the matching left/right offsets and HEAD columns.
For a diagonal opening, step across the opening in its local direction and
check actual covered grid cells. Do not replace it with an axis-aligned box.
Strokes travel along N toward the mouth: diagonal gotos (one cell along each
axis) or short stair-steps; the brush itself stays square to the grid.
These head positions must then be converted to CENTER commands as above.

Before returning the plan, translate the original bristle footprint to
EVERY pressed position and check its union against the fixed target cells.
Every target cell, including the far edge and both outer corners, must be
covered. The tray-entry path alone does not count as rectangular coverage.
If any target cell is missing, add the missing collecting stroke before
Task_Completed. Do not just say "whole rectangle covered" without checking.
Do not count the handle, the entire brush outline, or an unpressed return
as cleaning. If exact coverage cannot fit the measured geometry, report
the specific limitation instead of giving a partial plan as complete.
Bristles overhanging the rectangle, or a brush that cannot turn to match a
diagonal mouth, are NOT such limitations - plan the strokes with the
footprint as it is. Only a mouth narrower than the bristles, or target cells
off the board or out of reach, are.

Choose one TARGET_HEAD inside the usable tray, just past the lip and
centered across the opening. The full brush head must fit through the mouth
and at the target without hitting walls or the handle. Do not blindly use
the collector's CENTER: it may not be a suitable deposit point. Do not
change the rectangle to make a too-large brush fit. If the board boundary,
an obstacle, fixed heading or tool size prevents full coverage/entry,
explain the actual limitation instead of silently shortening the rectangle
or claiming success. Do not command off-board or unreachable coordinates.

### Step 1 - collect each lane, then lift and return
Pick up the brush once. Work through neighboring lanes in order across the
opening, top to bottom for a left/right opening or left to right for an
up/down opening. Use every valid head lane in that range, one step apart.
For every lane:
1. Move with the brush lifted to its far starting position.
2. press ONCE. Sweep toward the opening through consecutive coordinates,
   with no gaps. Dust must move toward the tray, never away from it.
3. While still pressed and fully OUTSIDE the lip, align the head with the
   shared entry path. Then move straight through the opening into the tray
   to TARGET_HEAD. Entry travels OPPOSITE the outward vector N. Never cross
   a side wall, enter from behind, or slide sideways inside the tray.
4. release ONCE with the head inside the tray. Lift before returning to the
   next lane. Every lane ends at the same TARGET_HEAD.

One continuous press/release pair per lane; no serpentine, back-and-forth
scrub or separate unnecessary finishing pass. The final goto before each
release is TARGET_HEAD - (original_HEAD - original_CENTER), before Gripper
AI adds its own correction. Shared entry cells can be crossed again to
collect later lanes. The translated bristles must cover the whole rectangle. Include a short
plan comment naming the lip, the outside rectangle bounds, and the first
and last HEAD lanes with their stroke count. These are measured geometry,
not the final gripper coordinates.

WORKED GEOMETRY EXAMPLE - these are measured HEAD positions, not fixed robot
coordinates. Suppose a left-facing lip is on column N, spanning rows 4
through 11. The five outside columns are I, J, K, L and M. Cover that depth
across the FULL opening span, rows 4 through 11, not just five rows around
the dustpan center. The near edge is at N; the far edge is five steps left
at I. None of the tray to the right of N is ordinary cleaning area.
For a small head whose footprint fits, a lane approaches from the I side,
works toward M, aligns with the entry while fully outside N, then enters
through N into the usable tray. A wider head may overhang the rectangle's
sides; its lanes still start and end where its bristles cover the edge
cells. Calculate its lanes from that footprint. Do not blindly start the gripper at I or use rows 4..11 as
gripper rows. For example, if the original brush CENTER is E7 and HEAD is
E6, desired HEAD I5 requires planner CENTER I6. Write I6, the center cell. Gripper AI closes on the middle of the right
side of the brush's bristles, not the handle, not the middle and not the
leftmost cell, and shifts the whole held route by that one difference so
the head still reaches I5.
Translate or rotate this geometry with the observed collector; do not
reuse N, I, those rows or those offsets as constants.

COVERAGE EXAMPLE - if the rectangle spans rows 4 through 11 and the actual
bristles occupy rows HEAD-2 through HEAD+1, the first HEAD row is 6 and the
last is 10. Sweep HEAD rows 6, 7, 8, 9 and 10, with a separate inward stroke
for each. This covers rows 4 through 11. Two strokes at HEAD rows 7 and 8
cover only rows 5 through 9 and are WRONG: they miss row 4 and rows 10-11.
Convert these HEAD rows to CENTER rows before emitting commands. Do not
copy the example's five strokes if a different footprint gives a different
first/last lane. Always calculate from the actual rectangle and bristles.

After the final release, return the brush to its original CENTER and keep.
Leave the dustpan holding the debris. No emptying, extra scrub or unrelated
object movement. If no collector is listed, use the requested area and
converge the strokes to one clear shared pile cell; do not invent a dustpan.

### Sweep checks before output
- The opening is the side the listed tray runs out to (the smallest
  margin), or with no tray listed the dustpan's widest side, read from its
  footprint and facing away from any handle strip - not a side wall, not
  the back.
- The rectangle starts at that lip, not at the collector's CENTER.
- Its width spans the collector across the opening; its outward depth is
  exactly five coordinate steps. All corners follow the collector's pose.
- The dustpan remains where it was. No relocation or invented rotation.
- Every valid one-step head lane from the first side edge to the opposite
  side edge is present. The translated bristle footprints cover ALL target
  cells, including both outer corners and the far edge. No thin center band,
  skipped outer lanes or early turn toward the tray. Five steps is depth.
- Head-to-CENTER offsets are included in all planner stroke coordinates.
  Do not also shift the strokes toward a corner or the right cell.
  Gripper AI moves them from the center pickup to the middle of the
  right side of the brush's bristles.
- Every lane enters front-on, opposite the mouth's outward-facing direction,
  and ends inside the tray at the same head position before release.
- Extra dust-patch collection is included only when requested. Explain any
  unreachable coverage instead of claiming the entire task was completed.

- **pickup broom/brush -> consecutive collecting lanes -> keep broom/brush**: any sweep (room/floor/table). Leave the collector in place. Sweep its full-width rectangle exactly five steps outward from the opening lip (the side its listed tray runs out to; else the dustpan's widest edge, read from its shape), using every valid head lane one grid step apart from one side edge to the other. Make at least four distinct strokes when the mouth and bristle footprint permit; never repeat a lane to pad the count. Verify that the translated bristles cover every target cell; do not reduce the task to two nearby strokes. Align outside the lip, then enter front-on and release at the shared point inside the tray. Apply head-to-CENTER offsets. Gripper AI then closes on the middle of the left side of the brush's bristles (never its handle), not the middle and not the rightmost cell, and shifts the held route from the center pickup to that point. No collector: use one shared pile cell and at least four distinct strokes when the target area permits. No cloth, bottle or serpentine. -> playbook 1/1b.

- Floor / surface sweeping (normal broom or scrub brush) -> 1/1b (stationary collector; its opening is its widest edge, read from its shape; full-width rectangle five steps outward from that lip; consecutive head lanes, every target cell covered)

## Known failure cases
- Moving the dustpan, or sweeping away from its opening lip.
- Two strokes near the middle instead of every lane of the rectangle five steps out.
- Not lifting for each return, so the debris is dragged back.
