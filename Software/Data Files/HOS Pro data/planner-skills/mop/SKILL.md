---
name: mop
use when: mopping a floor, or wiping away marks or a spill with a mop
triggers: mop, puddle, spill, wet, floor
enabled: yes
hash: ae651fe9e763
---
# Skill: mop

Use when: mopping a floor, or wiping away marks or a spill with a mop

## Steps
goto the mop -> pickup -> goto the first cell -> press -> goto every other cell -> release -> goto the mop's home -> keep

## Worked example and rules
## 2. Mop a Floor (after sweeping)

Requires a mop object. If none exists, output the MISSING line and skip. HOS Pro has no fill/bucket-solution tracking; mop directly. If the same task also asks for sweeping, list that step first and finish it completely (release + keep the broom) before picking up the mop.

The floor/area being mopped defines MOP_REGION - the full reachable working
area if the operator named no specific surface. This is ONE continuous
contact pass under a SINGLE press/release. "Continuous" means EVERY SINGLE
CELL of MOP_REGION gets its own goto_coordinate line while the mop is down -
adjacent cells only, one step apart, never a gap. The mop only actually
touches the exact cells it is sent to: a jump from column A to column E, or
from row 1 to row 3, drags the mop through the air over B/C/D or row 2 and
leaves them completely unmopped, not lightly mopped. This is the single most
common mistake in this playbook - do not sample or skip cells to shorten the
plan, even though that makes the correct plan long.

COMPLETE WORKED EXAMPLE - a MOP_REGION that is only 4 columns (A-D) by 3
rows (1-3), EVERY cell written out with NO abbreviation, so the pattern
below is the literal shape to repeat, column by column and row by row, for
however many columns and rows MOP_REGION actually has (do not stop early
just because this example is short):

goto_coordinate = MOP_COL, MOP_ROW
pickup
goto_coordinate = A, 1
press                      # mop down - stays down until every cell below is done
goto_coordinate = B, 1
goto_coordinate = C, 1
goto_coordinate = D, 1     # row 1 done, left to right - now step down ONE row and reverse
goto_coordinate = D, 2
goto_coordinate = C, 2
goto_coordinate = B, 2
goto_coordinate = A, 2     # row 2 done, right to left - now step down ONE row and reverse again
goto_coordinate = A, 3
goto_coordinate = B, 3
goto_coordinate = C, 3
goto_coordinate = D, 3     # row 3 done, left to right - this was the last row of MOP_REGION
release                    # only now, after literally every cell has appeared above
goto_coordinate = MOP_COL, MOP_ROW
keep

For a real MOP_REGION of, say, columns C-Q (15 columns) by rows 1-13 (13
rows): the SAME shape, but row 1 has 15 goto_coordinate lines (C,1 through
Q,1), then row 2 has 15 more (Q,2 back down to C,2), and so on for all 13
rows - roughly 15x13 = 195 goto_coordinate lines between press and release.
A plan with far fewer than that for a region that size has skipped cells.

- **pickup mop -> contact pass -> keep mop**: mopping. -> playbook 2.

- Floor mopping / wipe a spill -> 2, 3

## Known failure cases
- Mopping only part of the area.
- Dragging the mop through the air over cells that are not part of the area.
- Not returning the mop.
