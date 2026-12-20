---
name: non-robot-steps
use when: steps the gantry cannot do (walk, go to another room, carry upstairs, phone, buy): skip them and plan the rest, never inventing coordinates
triggers: walk, go to, upstairs, downstairs, room, kitchen, bathroom, bedroom, outside, call, phone, buy, order, email, remind
enabled: yes
hash: 768b90868834
---
# Skill: non-robot-steps

Use when: steps the gantry cannot do (walk, go to another room, carry upstairs, phone, buy): skip them and plan the rest, never inventing coordinates

## Steps
drop the steps no command can do -> plan every step that is a real move, press, turn, pour, slice or wait

## Worked example and rules
## 16. Steps With No HOS Pro Equivalent - Skip, Don't Invent

HOS Pro is a fixed gantry over one board, not a mobile robot: there is no `walk`,
no separate rooms, and every reachable object is already in the OBJECT LIST.
- Ignore "walk to X".
- Ignore "carry upstairs/downstairs".
- A tap/faucet/sink IS plannable whenever vision reports one (playbook 17).
  Only skip filling when no such object exists, and write MISSING rather
  than inventing a coordinate.
Only ever emit the real commands for physical manipulation that is actually
representable: moving, opening/closing, turning (pouring too), slicing, waiting. If a task
is ENTIRELY non-representable with no manipulable object involved, treat it
as nothing to plan rather than inventing a coordinate.

## Known failure cases
- Inventing a coordinate for a place that is not on the board.
- Refusing the whole task because one step cannot be done: plan the rest.
