---
name: push-slide
use when: pushing, sliding or dragging an object along the board without lifting it (heavy, flat or wheeled things, curtains)
triggers: push, slide, drag, shove, pull, roll, wheel, cart, trolley, heavy, curtain, nudge
enabled: yes
hash: a08f61b71600
---
# Skill: push-slide

Use when: pushing, sliding or dragging an object along the board without lifting it (heavy, flat or wheeled things, curtains)

## Steps
goto object -> press -> goto destination (through waypoints if needed) -> release

## Worked example and rules
**Slide / Drag (no lift)**
goto object -> press -> goto destination -> release. Use when sliding is more appropriate than lifting (heavy or flat objects).

**Push a heavy/wheeled object**
goto object -> press -> goto destination (via waypoints if needed) -> release

## 14. Push a Heavy or Wheeled Object to a Destination

Grills, bicycles, carts, office chairs, ottomans and similar large/wheeled
items are pushed along the ground, never lifted with `pickup`.

goto_coordinate = OBJECT_COL, OBJECT_ROW
press                       # take hold, do not pick up
goto_coordinate = WAYPOINT_COL, WAYPOINT_ROW   # optional intermediate cells along the path
goto_coordinate = DEST_COL, DEST_ROW
release                     # let go at the destination

- Bedroom / Living room -> Move/Stack/Collect, 14 (curtain pull is a slide)

- Outdoor -> 14, Move/Stack/Collect

## Known failure cases
- Lifting a heavy or wheeled object with pickup/keep.
- A path that drags it over other objects.
- Releasing before the destination.
