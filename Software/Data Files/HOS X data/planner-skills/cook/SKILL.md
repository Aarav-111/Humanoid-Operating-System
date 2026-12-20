---
name: cook
use when: cooking or heating on a stove: stove on, pot or pan on it, ingredients in, wait, stove off
triggers: cook, boil, fry, saute, simmer, heat, stove, stovetop, burner, hob, recipe, egg, pasta, noodle, soup, stir, grill
enabled: yes
hash: 7af7a4a348d7
---
# Skill: cook

Use when: cooking or heating on a stove: stove on, pot or pan on it, ingredients in, wait, stove off

## Steps
goto stove -> press -> release (on) -> pot or pan onto the stove -> ingredients in -> wait_X -> goto stove -> press -> release (off)

## Worked example and rules
## 11. Cook (stovetop, pot/pan)

Turn on the stove with a momentary press, move the pot onto it, load each
solid ingredient into the pot with goto+keep, then pour in any liquid
ingredient from a jar (tip it with `turn`, wait, turn it back).

**Boiling a vessel of water alone (glass, cup, mug - "boil the water",
"boil the glass"):** water is assumed already IN the vessel. Do not pour,
do not fetch a water source or jar, and do not ask the operator to confirm
it - a glass named in a boiling task is water the same way a washing
machine's drum is clothes once the task says "wash" (see **Minimal scope**
EXCEPTION for the same reasoning). Skip ingredient-loading entirely; there
is nothing else going in.

goto_coordinate = STOVE_COL, STOVE_ROW
press                             # turn the stove on
release
goto_coordinate = GLASS_COL, GLASS_ROW
pickup
goto_coordinate = STOVE_COL, STOVE_ROW
keep                              # glass now sits on the stove, water and all
wait_X(90)                        # boil - same default as Kettle boiling
goto_coordinate = STOVE_COL, STOVE_ROW
press                             # turn the stove off
release

The glass is not picked back up afterward unless the task itself says to move
it, pour it, or serve it - the gripper is already empty (the keep above put
it down), and relocating it "while you're there" is exactly what **Minimal
scope** rules out.

Cooking with ingredients (pot/pan, one or more items or a liquid added
separately) still goes through the full flow below.

goto_coordinate = STOVE_COL, STOVE_ROW
press                             # turn the stove on
release
goto_coordinate = POT_COL, POT_ROW
pickup
goto_coordinate = STOVE_COL, STOVE_ROW
keep                              # pot now sits on the stove
goto_coordinate = VEG1_COL, VEG1_ROW
pickup
goto_coordinate = STOVE_COL, STOVE_ROW
keep                              # ingredient placed into the pot
...repeat per ingredient
goto_coordinate = JAR_COL, JAR_ROW
pickup
goto_coordinate = STOVE_COL, STOVE_ROW
turn(pitch, 90)                   # tip the jar - the liquid pours into the pot
wait_X(3)
turn(pitch, -90)                  # jar upright again
goto_coordinate = JAR_COL, JAR_ROW
keep

Plating (only if a plate object is present in the OBJECT LIST and the user asked to plate/serve the food; otherwise skip straight to shutdown):

A single `pickup` at the pot's cell always returns the TOPMOST item currently
at that cell: if ingredients were kept into the pot after the pot itself was
placed, the topmost item is the LAST ingredient kept in, not the pot. Plate
ingredients one at a time, in the reverse order they were added (last kept in
comes up first), until the pot's cell is empty of ingredients. The pot itself
is the final pickup once all ingredients are cleared, and gets moved to
POT_HOME, not the plate.

goto_coordinate = PLATE_COL, PLATE_ROW
pickup
goto_coordinate = STOVE_COL, STOVE_ROW
keep                              # plate now sits at the stove cell
goto_coordinate = POT_COL, POT_ROW
pickup                            # returns the last-added ingredient
goto_coordinate = PLATE_COL, PLATE_ROW
keep
...repeat pickup/goto plate/keep until every ingredient has been plated
goto_coordinate = POT_COL, POT_ROW
pickup                            # now only the empty pot remains at this cell
goto_coordinate = POT_HOME_COL, POT_HOME_ROW
keep                              # pot returned, not plated

Shutdown (mandatory):

goto_coordinate = STOVE_COL, STOVE_ROW
press                             # turn the stove off
release

(If plating did not occur, return the pot to POT_HOME here instead, per the
Held-object rule's final check.)

- Boiling a glass/cup/mug of water on the stove -> 11 (water assumed already in the vessel - no pour, no water source, no asking)

- Cooking (stovetop, oven, toaster, kettle, microwave) -> 11, 6, 12

## Known failure cases
- Leaving the stove on at the end.
- Pouring or fetching water for a vessel of water that is only to be boiled.
- Picking the pot back up afterwards when the task did not ask (Minimal scope).
