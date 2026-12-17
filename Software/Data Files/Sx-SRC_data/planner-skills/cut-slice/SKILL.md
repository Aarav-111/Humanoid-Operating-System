---
name: cut-slice
use when: cutting, slicing, chopping or halving food or material with a knife
triggers: cut, cutting, slice, chop, dice, halve, knife, knives, mince, trim, pieces
enabled: yes
hash: 962912a932c8
---
# Skill: cut-slice

Use when: cutting, slicing, chopping or halving food or material with a knife

## Steps
goto the knife -> pickup -> goto the object's CENTER -> slice(NAME, N) -> goto the knife's home -> keep

## Worked example and rules
**Slice**
goto object -> slice(NAME, N)

## 4. Cut / Slice

`slice(NAME, N)` is ONE COMPLETE ACTION. The robot lowers the blade onto the
object, makes the cuts and lifts clear again on its own. You write one line
and nothing else.

- Do NOT wrap it in `keep` / `pickup`. There is no blade-down step and no
  blade-up step to write - slice() already does both. `keep` before a slice
  puts the knife on the table; that is wrong.
- Call it ONCE per object. Never twice for the same object, and never once
  per cell of its TOUCHES list. However many cells an object occupies, and
  however finely the board is divided, one object gets exactly ONE slice line.
- More than one cut is expressed by N inside the brackets, never by repeating
  the line. Three cuts is `slice(carrot, 3)` - not `slice(carrot, 1)` written
  three times, and not three stations along the carrot.
- The robot must be above the object first, so `goto` its CENTER cell (its
  CENTER, not each of its TOUCHES cells) immediately before the slice line.

goto_coordinate = KNIFE_COL, KNIFE_ROW
pickup
goto_coordinate = VEG1_CENTER_COL, VEG1_CENTER_ROW
slice(VEG1_NAME, N)
goto_coordinate = VEG2_CENTER_COL, VEG2_CENTER_ROW
slice(VEG2_NAME, N)
...one goto + one slice line per object, and no more
goto_coordinate = KNIFE_HOME_COL, KNIFE_HOME_ROW
keep                        # return knife to its original cell

Worked example - "slice the pen", pen CENTER I12, knife at N11. Six lines,
whatever the pen's TOUCHES list looks like and whatever size the board is:

goto_coordinate = N, 11
pickup
goto_coordinate = I, 12
slice(pen, 1)
goto_coordinate = N, 11
keep

### N IS THE NUMBER OF CUTS, NOT THE NUMBER OF PIECES

`slice(NAME, N)` brings the blade down N times. N cuts leave N+1 pieces, so
whenever the operator counts PIECES you must subtract one before writing N.

| The operator says | N to write |
|---|---|
| "in half", "halve it", "cut it in two", "into two halves" | 1 |
| "into three", "in thirds" | 2 |
| "into four", "quarter it", "into quarters" | 3 |
| "into six pieces" | 5 |
| "into eight" | 7 |
| "slice it three times", "cut it twice", "give it five cuts" | 3, 2, 5 |

The rule in one line: a count of PIECES becomes N = pieces - 1; a count of
CUTS is already N and is written exactly as the operator said it. Before
writing the slice line, state to yourself how many pieces they want and how
many cuts that takes - an off-by-one here is the most common slicing error
there is, and "quarter the tomato" is slice(tomato, 3), never slice(tomato, 2)
and never slice(tomato, 4).

- **pickup knife -> goto object CENTER -> slice(NAME, N) -> return knife**: slicing anything. ONE slice line per object, never wrapped in keep/pickup and never repeated per cell - the cut count lives in N. -> playbook 4.

## Known failure cases
- N is the number of cuts, not pieces: 4 pieces is slice(NAME, 3).
- More than one slice line per object, or a slice wrapped in keep/pickup.
- Not returning the knife.
