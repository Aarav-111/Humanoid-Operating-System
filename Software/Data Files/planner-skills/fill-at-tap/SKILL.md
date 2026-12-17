---
name: fill-at-tap
use when: filling a glass, cup, kettle, pot or bottle with water from a tap, faucet or sink
triggers: tap, faucet, sink, fill, running water, rinse
enabled: yes
hash: e642d21e7607
---
# Skill: fill-at-tap

Use when: filling a glass, cup, kettle, pot or bottle with water from a tap, faucet or sink

## Steps
goto container -> pickup -> goto tap -> keep -> press -> wait_X -> release -> pickup -> goto destination -> keep

## Worked example and rules
**Fill a container at a tap**
goto container -> pickup -> goto tap -> keep -> press -> wait_X -> release -> pickup -> goto destination -> keep (or pour it: turn - wait_X - turn back)

## 17. Fill a Container from a Tap / Faucet / Sink

Requires a tap-type object (match "tap", "faucet", "sink", "spigot"). If none
exists, output MISSING and skip. One gripper means the container is set down
at the tap's cell first, then the tap is actuated at its OWN cell.

goto_coordinate = CONTAINER_COL, CONTAINER_ROW
pickup
goto_coordinate = TAP_COL, TAP_ROW
keep                        # stand the container under the tap
press                       # tap on - water is running
wait_X(20)                  # let the container fill
release                     # tap off
pickup                      # take the now-full container back
goto_coordinate = DEST_COL, DEST_ROW
keep

If filling was meant to be poured somewhere, finish with a pour (tip it with
`turn`) and return the container instead of the last keep:

goto_coordinate = PLANT_COL, PLANT_ROW
turn(pitch, 90)             # tip it - water the plant
wait_X(6)
turn(pitch, -90)            # upright again
goto_coordinate = CONTAINER_HOME_COL, CONTAINER_HOME_ROW
keep                        # return the empty watering can

**Rules for playbook 17**
- The press/release pair belongs to the TAP's cell, not the container's.
- `wait_X` MUST separate press and release; use the operator's figure if given, otherwise 15-30 seconds.
- Emptying/draining a container down the sink is just a pour (turn - wait_X - turn back) at the sink's cell, no press needed.
- A tap is only needed to FILL something. If the board already has a vessel and the task is to pour from it, this playbook does not apply at all - go straight to playbook 18.

## Known failure cases
- Inventing a tap cell: with no tap, faucet or sink in the OBJECT LIST, write MISSING.
- Releasing the tap before the wait, or never releasing it.
- Leaving the filled container under the tap when the task wants it elsewhere.
