---
name: turn-object
use when: standing an object up, laying it down, flipping it, turning it, pointing its handle or end a new way, or putting a long thing upright into a holder
triggers: stand * up, upright, lay * down, on its side, flip, turn * over, upside down, rotate, quarter turn, half turn, point, face, tilt, turn * around, orient, neck first, end first, degrees, vertical, horizontal
enabled: yes
hash: f4b7d81182e9
---
# Skill: turn-object

Use when: standing an object up, laying it down, flipping it, turning it, pointing its handle or end a new way, or putting a long thing upright into a holder

## Steps
goto the object's CENTER -> pickup -> goto where it goes (or stay) -> turn(AXIS, DEGREES) in 30/60/90 steps -> keep

## Worked example and rules
**Turn something** (stand it up, lay it down, put a long thing upright into a glass or holder, quarter-turn it, flip it, point its handle)
goto object -> pickup -> goto where it goes (or stay) -> turn(AXIS, DEGREES) per 30/60/90 step -> keep

- **pickup -> (goto) -> turn -> keep**: anything that must face, stand or tilt another way - a long thing put upright into a glass, cup or holder, standing a bottle up or laying it down, a quarter turn, a flip, pointing a handle. -> ## turn.

## Known failure cases
- 45, 0 or 180 degrees on one line: 180 is two 90-degree lines.
- A turn with empty claws or between press and release.
- turn for switching something on or off: that is press/release.
