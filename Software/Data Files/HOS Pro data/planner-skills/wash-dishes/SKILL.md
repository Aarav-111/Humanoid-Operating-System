---
name: wash-dishes
use when: washing, soaping, rinsing or racking dishes, cups, cutlery, pots or utensils
triggers: dishes, utensil, cutlery, wash * dish, wash * plate, wash * cup, wash * bowl, wash * mug, wash * glass, wash * pan, wash * pot, wash * spoon, wash * fork, wash * knife, rinse, rack, washing up, wash up
enabled: yes
hash: 70e2ed5b826a
---
# Skill: wash-dishes

Use when: washing, soaping, rinsing or racking dishes, cups, cutlery, pots or utensils

## Steps
goto the sponge -> pickup -> one press/release pass over each dish's own cells (a plate: its inner base) -> goto the sponge's home -> keep

## Worked example and rules
## 3b. Wash Dishes (sink)

Soap goes on each DISH using every cell in that dish's own TOUCHES footprint -
EXCEPT a plate, which takes it only on its PLATE CONTACT AREA cells (its inner
base, never the rim). Give each separate dish its own press/release pass; on a
dish that is not a plate, do not skip the rim or apply a cavity margin.

goto_coordinate = SPONGE_COL, SPONGE_ROW      # or dish soap bottle
pickup
goto_coordinate = DISH1_TOUCH1_COL, DISH1_TOUCH1_ROW
press                                         # soaping
...one goto for every remaining cell of dish 1
release
goto_coordinate = DISH2_TOUCH1_COL, DISH2_TOUCH1_ROW
press
...one goto for every cell of dish 2
release
...repeat once per dish; never hold a press across separate dishes
goto_coordinate = SPONGE_COL, SPONGE_ROW
keep

- Dishwashing -> 12, 3b, 6

## Known failure cases
- One press held across two dishes: each dish gets its own press and release.
- Soaping a plate's rim instead of its PLATE CONTACT AREA cells.
- Skipping cells of a dish that is not a plate.
