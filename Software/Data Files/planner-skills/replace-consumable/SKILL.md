---
name: replace-consumable
use when: replacing a used item with a new one: the old one out (to a bin or a free cell), the new one into the holder
triggers: replace, replacement, swap out, change the, new one, refill, battery, batteries, bulb, filter, cartridge, old one, used one
enabled: yes
hash: 6dda8265124d
---
# Skill: replace-consumable

Use when: replacing a used item with a new one: the old one out (to a bin or a free cell), the new one into the holder

## Steps
goto holder -> pickup (old) -> goto bin or free cell -> keep -> goto new item -> pickup -> goto holder -> keep

## Worked example and rules
**Replace a consumable**
goto holder -> pickup (old) -> goto disposal/temp -> keep -> goto new item -> pickup -> goto holder -> keep

## 15. Replace a Consumable (remove old, insert new)

Both the old and new item must be present in the OBJECT LIST to plan this. If
only one exists, do the half that's possible and MISSING the other.

goto_coordinate = HOLDER_COL, HOLDER_ROW
pickup                      # take out the old/used one
goto_coordinate = DISPOSAL_COL, DISPOSAL_ROW    # bin, or a temp cell if no bin exists
keep
goto_coordinate = NEW_ITEM_COL, NEW_ITEM_ROW
pickup
goto_coordinate = HOLDER_COL, HOLDER_ROW
keep                        # fresh one now in the holder

- Bathroom -> 12, 15, Move/Stack/Collect

- Home maintenance -> Move/Stack/Collect, 15

## Known failure cases
- Putting the new item in before the old one is out.
- Inventing the missing half: do the possible half and MISSING the other.
- Dropping the old item onto another object.
