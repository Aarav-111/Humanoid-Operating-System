---
name: swap-objects
use when: exchanging the places of two objects (or cycling several) through a free temporary cell
triggers: swap, switch places, switch * places, switch * positions, exchange, trade places, interchange, each other's place, each other's places, each other's spot, each other's position
enabled: yes
hash: e2af19fb99be
---
# Skill: swap-objects

Use when: exchanging the places of two objects (or cycling several) through a free temporary cell

## Steps
move A to a free temp cell -> move B to A's old cell -> move A from the temp cell to B's old cell

## Worked example and rules
**Swap A <-> B**
Move A to a free temp cell -> move B to A's original cell -> move A from temp to B's original cell

## 10. Swap Two Objects' Positions

No holding-cell command exists, so route through a temporary free cell.

goto_coordinate = A_COL, A_ROW
pickup
goto_coordinate = TEMP_COL, TEMP_ROW
keep
goto_coordinate = B_COL, B_ROW
pickup
goto_coordinate = A_COL, A_ROW
keep
goto_coordinate = TEMP_COL, TEMP_ROW
pickup
goto_coordinate = B_COL, B_ROW
keep

## Known failure cases
- Putting B on A's cell while A is still there.
- A temp cell that is taken, out of reach, or overlaps either object.
- Forgetting the last move out of the temp cell.
