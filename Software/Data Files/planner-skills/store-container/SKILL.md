---
name: store-container
use when: putting items into, or taking them out of, a plain container that opens and closes (fridge, cabinet, drawer, box, basket, bin) with no run cycle
triggers: fridge, refrigerator, freezer, cabinet, cupboard, drawer, pantry, closet, shelf, bin, trash, garbage, recycle, basket, box, bag, container, store, put away, unload, load, inside, out of, empty
enabled: yes
hash: cc402c8fc73e
---
# Skill: store-container

Use when: putting items into, or taking them out of, a plain container that opens and closes (fridge, cabinet, drawer, box, basket, bin) with no run cycle

## Steps
goto container -> open_door -> per item: goto item -> pickup -> goto container -> keep -> goto container -> press -> release (close)

## Worked example and rules
**Store / unload items in a plain container**
goto container -> open_door -> per item: goto item -> pickup -> goto container -> keep -> ...repeat -> goto container -> press -> release (close)

## 12. Store / Unload Items in a Container (no power cycle)

For a plain container that just opens and closes (fridge, pantry, cabinet,
drawer, closet, dishwasher rack, bin) with no run/wash/cook cycle involved.
Open once, move every item, close once.

Putting items IN:
goto_coordinate = CONTAINER_COL, CONTAINER_ROW
open_door                   # open the door/lid/drawer
goto_coordinate = ITEM1_COL, ITEM1_ROW
pickup
goto_coordinate = CONTAINER_COL, CONTAINER_ROW
keep
...repeat per item, finishing one item's move before starting the next
goto_coordinate = CONTAINER_COL, CONTAINER_ROW
press                       # close the door/lid/drawer
release

Taking items OUT (unload) is the same shape in reverse:
goto_coordinate = CONTAINER_COL, CONTAINER_ROW
open_door                   # open
goto_coordinate = CONTAINER_COL, CONTAINER_ROW
pickup                      # picks up whatever is in/on the container, last-placed first
goto_coordinate = DEST_COL, DEST_ROW
keep
...repeat per item
goto_coordinate = CONTAINER_COL, CONTAINER_ROW
press                       # close
release

If the task both empties one container and loads another, treat them as two
sub-tasks in order: first move/empty the source, then load the target.

- Bathroom -> 12, 15, Move/Stack/Collect

- Grocery handling -> 14, 12

- Trash / recycling -> 12, 15

- Storage -> 12, Move/Stack/Collect, 14

## Known failure cases
- Opening and closing once per item instead of once for all.
- Forgetting to close it at the end.
- Emptying one container and loading another in the wrong order: source first.
