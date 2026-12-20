---
name: move-objects
use when: moving, placing, carrying, stacking, collecting, sorting or lining up objects on cells, other objects or containers
triggers: put, putting, place, move, bring, take, carry, stack, pile, collect, gather, sort, line * up, arrange, transfer, set, drop, return, group, separate, next to, beside, on top of, onto, into, relocate, shift, hand, apart, far * from, away from, spread * out, spread out, scatter, space * out, keep * on, keep * in, keep * away, keep * to, keep * at
enabled: yes
hash: 0224a93c19d8
---
# Skill: move-objects

Use when: moving, placing, carrying, stacking, collecting, sorting or lining up objects on cells, other objects or containers

## Steps
a thing lying on a wanted one (LIES ON) first: goto it -> pickup -> goto its free cell -> keep; then for each wanted object: goto the object's CENTER -> pickup -> goto the cell its CENTER should end on -> keep; finish one object before the next; a stack reuses one destination cell

## Worked example and rules
**Move / Stack / Collect**
goto object's CENTER -> pickup -> goto destination -> keep
(For stacking: repeat with the SAME destination cell for every object.)

## 8. Collect / Stack Multiple Objects at One Cell

To collect (spread across a target area) versus stack (same exact cell), use
the same pattern; stacking simply reuses one identical destination cell for
every object instead of a shared area.

goto_coordinate = OBJECT1_COL, OBJECT1_ROW
pickup
goto_coordinate = TARGET_COL, TARGET_ROW
keep
goto_coordinate = OBJECT2_COL, OBJECT2_ROW
pickup
goto_coordinate = TARGET_COL, TARGET_ROW
keep
...repeat per object, finishing one object's move fully before starting the next

- Food preparation -> 12, 13, Move/Stack/Collect

- Home office -> 12, Move/Stack/Collect, 14

## Known failure cases
- A pickup on a corner, edge or part cell instead of the object's CENTER: HOS Pro shifts the grip itself, so a chosen corner is shifted twice.
- A destination other than the PLACEMENTS cell for that place, or a free cell you chose in the out-of-reach zone.
- Starting the next object before the one held is put down.
- Picking a thing up from under another (LIES ON), or putting the upper one at the Task's destination: it goes to its own free cell first.
- Taking along a thing of another color than the Task says because its description names that color for its neighbour.
