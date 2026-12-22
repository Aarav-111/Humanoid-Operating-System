---
name: cut-slice
use when: cutting, slicing, chopping or halving food or material with a knife
triggers: cut, cutting, slice, chop, dice, halve, knife, knives, mince, trim, pieces
enabled: yes
hash: 8922725d0064
---
# Skill: cut-slice

Use when: cutting, slicing, chopping or halving food or material with a knife

## Steps
goto the knife -> pickup -> goto the object's CENTER -> slice(NAME, N) -> goto the knife's home -> keep

## Worked example and rules
**Slice**
goto the knife -> pickup -> goto object -> slice(NAME, N) -> goto the knife's home -> keep

## 4. Cut / Slice

The robot cuts with a knife it HOLDS. Every cutting plan is: pick up the knife,
`goto` the object, `slice(NAME, N)`, put the knife back where it was.

`slice(NAME, N)` is ONE LINE for all the cuts of one object. HOS Pro writes the
real cuts from it, measured on the object's outline: for each cut the blade
goes to its coordinate on the object, presses down and lifts clear, spread
evenly along it. You write one line and nothing else.

Cuts always go ACROSS the object's long side. Most things lie with their long
side left to right, so they are cut up and down, one cut beside the other along
their row. HOS Pro does that itself; never plan a cut along the long side.

- The knife is in the claws from before the first slice line until after the
  last one. A slice, or a `press` on food, with nothing held cuts nothing:
  first pick up the knife, then slice.
- The knife is the listed knife or cutter (or the tool the operator names).
  When nothing on the board can cut, write `MISSING: knife`; never press on
  food with the bare claws.
- Write no `press`, no `release` and no `goto` for the single cuts: HOS Pro
  adds them.
- Do NOT wrap it in `keep` / `pickup`. `keep` before a slice puts the knife on
  the table; that is wrong.
- Call it ONCE per object. Never twice for the same object, and never once
  per cell of its TOUCHES list. However many cells an object occupies, and
  however finely the board is divided, one object gets exactly ONE slice line.
- More than one cut is expressed by N inside the brackets, never by repeating
  the line. Three cuts is `slice(carrot, 3)` - not `slice(carrot, 1)` written
  three times.
- The robot must be above the object first, so `goto` its CENTER cell (its
  CENTER, not each of its TOUCHES cells) immediately before the slice line.
- After the cuts the object lies in pieces where it was. When the task also
  moves it (into a bowl, onto a plate), put the knife back first, then write
  ONE normal move of the object: HOS Pro makes it one move for each piece.

goto_coordinate = KNIFE_COL, KNIFE_ROW
pickup
goto_coordinate = VEG1_CENTER_COL, VEG1_CENTER_ROW
slice(VEG1_NAME, N)
goto_coordinate = VEG2_CENTER_COL, VEG2_CENTER_ROW
slice(VEG2_NAME, N)
...one goto + one slice line per object, and no more
goto_coordinate = KNIFE_HOME_COL, KNIFE_HOME_ROW
keep                        # return knife to its original cell

Worked example - "slice the banana into many parts", banana CENTER I12, knife
at N11. Six lines, whatever the banana's TOUCHES list looks like and whatever
size the board is:

goto_coordinate = N, 11
pickup
goto_coordinate = I, 12
slice(banana, every)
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
| "slice it", "into slices", "into many parts", "chop it", "cut it up", "dice it" - no number said | every |

The rule in one line: a count of PIECES becomes N = pieces - 1; a count of
CUTS is already N and is written exactly as the operator said it; no count at
all is `every`, one cut at every coordinate along the object. Before
writing the slice line, state to yourself how many pieces they want and how
many cuts that takes - an off-by-one here is the most common slicing error
there is, and "quarter the tomato" is slice(tomato, 3), never slice(tomato, 2)
and never slice(tomato, 4).

- **pickup knife -> goto object CENTER -> slice(NAME, N) -> return knife**: slicing anything. ONE slice line per object, never wrapped in keep/pickup and never repeated per cell - the cut count lives in N (`every` when no number was said). HOS Pro makes it the real cuts: goto, press, lift at each coordinate. -> playbook 4.

## Known failure cases
- Slicing or pressing on food without the knife in the claws: pick up the knife first.
- N is the number of cuts, not pieces: 4 pieces is slice(NAME, 3); no number said is slice(NAME, every).
- More than one slice line per object, or a slice wrapped in keep/pickup.
- Writing the single cuts as press and release lines: HOS Pro writes them.
- Not returning the knife.
