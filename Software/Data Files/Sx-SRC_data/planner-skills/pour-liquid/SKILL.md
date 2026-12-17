---
name: pour-liquid
use when: pouring a liquid, or part of it, from a bottle, jug, jar, cup or kettle into another container
triggers: pour, decant, top up, splash, drizzle, fill * from, empty * into, serve, half of
enabled: yes
hash: e670bd519a97
---
# Skill: pour-liquid

Use when: pouring a liquid, or part of it, from a bottle, jug, jar, cup or kettle into another container

## Steps
goto source -> pickup -> goto destination -> turn(pitch, 90) -> wait_X(3) -> turn(pitch, -90) -> goto source home -> keep

## Worked example and rules
**Pour liquid** (pouring is a turn - see POURING)
goto source -> pickup -> goto destination -> turn(pitch, 90) -> wait_X(3) -> turn(pitch, -90) -> goto source home -> keep

**Pour only part of a source**
goto source -> pickup -> goto destination -> turn(pitch, 90) -> wait_X(1 for a splash, 3 for half) -> turn(pitch, -90) -> goto source home -> keep

## 7. Pour Liquid (bottle/jar -> container)

Pouring is a turn of the held source (## turn, POURING): tip it over the
container, wait while it pours, turn it back upright, return it.

goto_coordinate = SOURCE_COL, SOURCE_ROW
pickup
goto_coordinate = DEST_COL, DEST_ROW
turn(pitch, 90)          # tip it over the container
wait_X(3)                # let it pour - 1-2 a splash, 3 half, 6 all of it
turn(pitch, -90)         # upright again
goto_coordinate = SOURCE_COL, SOURCE_ROW
keep

- **pickup source -> goto destination -> turn (tip) -> wait_X -> turn back -> return source**: pouring any liquid or granular/solid substance into a container, and watering any plant. -> playbooks 7, 13, 18.

## Known failure cases
- Putting the source down in or on the destination instead of tipping it over it.
- Carrying it home before turning it upright again.
- Tipping beside the target: the destination goto is the container's CENTER.
