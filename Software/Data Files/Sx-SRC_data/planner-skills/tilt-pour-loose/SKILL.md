---
name: tilt-pour-loose
use when: emptying loose contents (cereal, granules, powder, pet food, rice, seeds) from a bag, box or can into a bowl, dish, pot or planter
triggers: cereal, granule, powder, pet food, kibble, rice, bean, seed, sugar, flour, detergent, fertilizer, fertiliser, tip * out, tip * into, dump, empty the bag, empty the box, empty the can, feed, pet
enabled: yes
hash: 63509aca83fc
---
# Skill: tilt-pour-loose

Use when: emptying loose contents (cereal, granules, powder, pet food, rice, seeds) from a bag, box or can into a bowl, dish, pot or planter

## Steps
goto source -> pickup -> goto destination -> turn(pitch, 90) -> wait_X(6) -> turn(pitch, -90) -> goto source home -> keep

## Worked example and rules
**Tilt-pour a bag/box/can of loose contents**
goto source -> pickup -> goto destination -> turn(pitch, 90) -> wait_X(3) -> turn(pitch, -90) -> goto source home -> keep

## 13. Tilt-Pour a Bag/Box/Can into a Container

The same tip (## turn, POURING) also empties a bag, box or can of loose
contents (cereal, pet food, fertilizer granules, powdered detergent) into a
bowl, dish or planter. Use `pickup`/`keep` instead only when the item being
moved is itself a single discrete object (a whole fruit, a canned good, a
jar).

goto_coordinate = SOURCE_COL, SOURCE_ROW    # bag, box, can, bottle
pickup
goto_coordinate = DEST_COL, DEST_ROW        # bowl, dish, pot, planter
turn(pitch, 90)                              # tip it - the contents pour out
wait_X(6)                                    # all of it
turn(pitch, -90)                             # upright again
goto_coordinate = SOURCE_COL, SOURCE_ROW
keep                                         # return the source container

- Pet care -> 13, 12, Move/Stack/Collect

## Known failure cases
- Lifting the whole bag into the bowl with pickup/keep instead of tipping it out.
- Leaving the source over the bowl: it goes back to its own place.
- Tipping a single discrete item (a whole fruit, a can): that is a move.
