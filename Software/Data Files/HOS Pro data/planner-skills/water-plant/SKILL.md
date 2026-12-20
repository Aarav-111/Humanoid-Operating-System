---
name: water-plant
use when: watering a plant, flower or planter from any vessel on the board (no tap needed)
triggers: water * plant, water * flower, water the, plant, flower, planter, garden, watering can, succulent
enabled: yes
hash: 0e7ab1e624d5
---
# Skill: water-plant

Use when: watering a plant, flower or planter from any vessel on the board (no tap needed)

## Steps
goto the vessel -> pickup -> goto the plant -> turn(pitch, 90) -> wait_X -> turn(pitch, -90) -> goto the vessel's home -> keep

## Worked example and rules
## 18. Water a Plant (and pouring from a vessel that is already full)

A vessel sitting on the board is ASSUMED TO HOLD what the task needs poured.
You cannot see inside a cup from above and neither can the vision system, so
"is it full?" is not a question you can answer or need to ask: if the task
says to water something and the board has a cup, bottle, jug, glass, can or
watering can on it, that vessel holds the water. Pour from it.

Do NOT write `MISSING: tap`, `MISSING: water` or `MISSING: bottle` when a
vessel of any kind is on the board. A tap is for FILLING an empty container
(playbook 17); it is not required to pour one that is already there.

goto_coordinate = VESSEL_COL, VESSEL_ROW      # its CENTER, or its handle@CELL
pickup
goto_coordinate = POT_COL, POT_ROW            # see the rule below - the SOIL
turn(pitch, 90)                               # tip it - the water pours
wait_X(6)
turn(pitch, -90)                              # upright again
goto_coordinate = VESSEL_COL, VESSEL_ROW
keep                                           # put the vessel back

**WHERE THE WATER GOES - the whole point of the task**

Water goes into the plant's SOIL, at the base of the plant, and nowhere else.
Choose that cell in this order:

1. A component of the plant named pot, planter, soil, base, container or
   crown - use its @CELL.
2. Failing that, the plant's own CENTER.
3. NEVER a cell that belongs to another object. Before writing the goto you
   pour at, check it against every other OBJECT's TOUCHES list: if the
   cell you are about to pour at is in the cup's TOUCHES, you are about to
   pour the water back into the cup you are holding. Pick the plant's CENTER
   instead.
4. NEVER pour at a leaf/leaves/foliage cell. Leaves are not where water goes,
   and a "leaves" component often sits at the far end of a frond, metres from
   the roots.

A pour whose coordinate is not on the plant has not watered anything. Say
which cell you chose and why in a `#` comment.

**Rules for playbook 18**
- One pour per plant. Several plants means repeat the whole block per plant.
- The vessel is still held after a pour, so it always needs its `keep` to be
  put back before Task_Completed.
- "water them" / "water my plants" with one plant on the board means that
  plant - do not ask, do not skip.

- Gardening / watering plants -> 18 (pour from any vessel on the board; a tap is NOT required), 13, 8, 14

## Known failure cases
- MISSING for a tap: any vessel on the board can water the plant.
- Tipping beside the pot instead of over the plant's CENTER.
- Not turning the vessel back upright or not returning it.
