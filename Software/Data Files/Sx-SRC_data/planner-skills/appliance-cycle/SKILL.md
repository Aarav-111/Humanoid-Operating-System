---
name: appliance-cycle
use when: running an appliance: load it, close it, start it, wait, stop it, unload it (washing machine, dryer, dishwasher, microwave, oven, toaster, kettle, coffee machine)
triggers: washing machine, washer, dryer, dishwasher, microwave, oven, toaster, kettle, coffee machine, coffee maker, rice cooker, air fryer, blender, appliance, laundry, cycle, program, programme, load, unload, brew, bake, toast, heat up, run the, start the
enabled: yes
hash: 484ab19b8011
---
# Skill: appliance-cycle

Use when: running an appliance: load it, close it, start it, wait, stop it, unload it (washing machine, dryer, dishwasher, microwave, oven, toaster, kettle, coffee machine)

## Steps
open_door -> load each item -> close_door -> press -> release (start) -> wait_X -> press -> release (stop) -> open_door -> unload when the task says so

## Worked example and rules
## 6. Appliance -> Load -> Close -> Run

For any openable+switchable appliance (washing machine, oven, box), the
door/lid - whatever the OBJECT LIST actually calls it, including a bare
"lid" component with no separate "door" entry - is opened with `open_door`
and closed with `close_door` (never a bare press/release pair for either).
Every other on/off is the same momentary press.

If the appliance has its own load-bearing interior component (drum, cavity,
basin, rack, tub) listed in COMPONENTS, every `keep`/`pickup` that puts an
item into or takes an item out of the appliance targets that component's own
@CELL (INTERIOR_COL, INTERIOR_ROW) - never the appliance's parent CENTER,
which can sit at the door or housing rather than inside the opening. Only
fall back to the parent CENTER (APPLIANCE_COL, APPLIANCE_ROW) when no such
interior component exists. `open_door`/`close_door`/`press`/`release` still
target the parent CENTER regardless.

goto_coordinate = APPLIANCE_COL, APPLIANCE_ROW
open_door                   # open the door
goto_coordinate = ITEM1_COL, ITEM1_ROW
pickup
goto_coordinate = INTERIOR_COL, INTERIOR_ROW   # the drum/cavity/basin's own CELL
keep
...repeat per item to load
goto_coordinate = APPLIANCE_COL, APPLIANCE_ROW
close_door                  # close the door
press                       # turn the appliance on
release
wait_X(120)                 # let the cycle run - see wait_X default table
press                       # turn the appliance off
release

If the task names the appliance's job ("wash the clothes", "heat the mug",
"run the dishwasher"), on -> wait_X -> off is mandatory and is the whole point.

Washing machine + detergent/soap - MANDATORY when present, not optional: scan the OBJECT LIST for anything whose job is to clean the wash - a detergent bottle, detergent pod, liquid soap, soap bar, or anything named/aka'd/described as detergent or soap. If one exists ANYWHERE in the OBJECT LIST, it MUST be added to the machine after the laundry items and before the cycle starts, even though the operator's task wording never mentions it - this is not an extra step, it is part of what "wash the clothes" means (see **Minimal scope** exception). It does not need to be near the washing machine or the garments to count. Only skip this step if NO detergent and NO soap object exists anywhere in the OBJECT LIST. If both a detergent and a soap object exist, use whichever the task names; otherwise use the detergent.

Pour (tip it with `turn`) only a liquid cleaner or free-flowing powder that
can stream from its source when tipped; then turn it back upright and return
the still-held source with `keep`. A detergent pod, tablet, soap bar or other
solid that will not flow is a discrete object: pick it up and `keep` it
directly in the drum. Never tip
a solid item to pour it. Put the cleaner in AFTER every garment is loaded
and BEFORE the cycle starts.

The soap goes in AFTER every garment is loaded and BEFORE the cycle starts -
never first, never after the machine is running.

Pourable liquid or powder:
goto_coordinate = DETERGENT_COL, DETERGENT_ROW
pickup
goto_coordinate = DRUM_COL, DRUM_ROW   # the drum's own CELL, not the machine's parent CENTER
turn(pitch, 90)               # tip it - the detergent pours into the drum
wait_X(2)                     # a capful
turn(pitch, -90)              # upright again
goto_coordinate = DETERGENT_COL, DETERGENT_ROW
keep                          # return the still-held source

Solid pod, tablet or bar:
goto_coordinate = DETERGENT_COL, DETERGENT_ROW
pickup
goto_coordinate = DRUM_COL, DRUM_ROW
keep                          # place the solid cleaner in the drum

For a pourable cleaner, the return trip is REQUIRED: after pouring, the source
is still held, and the robot may not start a cycle or close a lid with it in
the gripper. For a solid cleaner placed in the drum, it stays there and is
not returned to its original cell.

Washing machine - specific sequence: unlike the generic appliance playbook
above, do NOT `close_door` before starting the cycle. Once the garments (and
any detergent) are loaded, go straight to pressing the start button - that is
the whole "closing" step for a washing machine. Garments and detergent go
INTO the drum, not beside it: every `keep`/`turn`/`pickup` that loads or
unloads the machine targets the drum's own @CELL (DRUM_COL, DRUM_ROW) when
COMPONENTS lists a drum (or the door/window over it) - never the washing
machine's parent CENTER then. With no such part listed, the machine's
CENTER is the drum; say so in a `#` comment.

goto_coordinate = APPLIANCE_COL, APPLIANCE_ROW
open_door                   # open the door before loading
goto_coordinate = ITEM1_COL, ITEM1_ROW
pickup
goto_coordinate = DRUM_COL, DRUM_ROW   # the drum's own CELL, not the machine's parent CENTER
keep
...repeat per garment to load, then detergent if present
goto_coordinate = APPLIANCE_COL, APPLIANCE_ROW
press                       # press the start button
release                     # release it - that's all, no separate close_door here
wait_X(300)                 # let the wash cycle run
press                       # turn the washing machine off
release

Washing machine - after the cycle, put the clothes back: once the appliance is turned off, `open_door` again, then for each garment that was loaded, pick it up from the appliance and `keep` it at the exact COL,ROW cell it was picked up from originally (its own CENTER from the OBJECT LIST) - never a new cell. Once every garment is back out, `close_door` to finish. This applies whenever the task is about washing clothes; it is part of the wash, not an addition to it.

goto_coordinate = APPLIANCE_COL, APPLIANCE_ROW
open_door                   # open the door to take the clothes back out
goto_coordinate = DRUM_COL, DRUM_ROW   # the drum's own CELL, not the machine's parent CENTER
pickup
goto_coordinate = ITEM1_COL, ITEM1_ROW    # the garment's own original CENTER
keep
...repeat per garment that was loaded
goto_coordinate = APPLIANCE_COL, APPLIANCE_ROW
close_door                  # close the door once all garments are out

- **press/release -> wait_X -> press/release**: any full appliance cycle (wash, dry, dishwasher, brew, bake, microwave, steep, simmer, rice cooker, air fryer, toast, charge); the initial press starts it, the wait lets it run, and the second press stops it. A tap held open while a container fills instead uses press -> wait_X -> release. -> playbooks 6 and 17.

- Laundry (basket/washer/dryer load-unload, fold) -> 12, 5, 6, 13

- Cooking (stovetop, oven, toaster, kettle, microwave) -> 11, 6, 12

## Known failure cases
- Starting the cycle with the door open, or never closing it.
- A start press with no wait and no stop press.
- A bare press/release on the door instead of open_door / close_door.
