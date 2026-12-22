---
name: fold-cloth
use when: folding a cloth, towel, napkin, sheet or any garment (shirt, trousers, socks)
triggers: fold, crease, tuck
enabled: yes
hash: 6e19edf3e6f1
---
# Skill: fold-cloth

Use when: folding a cloth, towel, napkin, sheet or any garment (shirt, trousers, socks)

## Steps
transcribe the FOLD RECIPES pairs: pickup at each grip cell -> goto its target cell -> keep, in order

## Worked example and rules
## 5. Fold Laundry

Choose the fold shape by what the item IS: a plain piece of cloth is folded
side-then-length from its own middle and corner points (5a); every garment
with a shape is folded by the FOLD FRAMEWORK (5b), whatever it is called -
shirt, pants, hoodie, dress, skirt, tank top, scarf, sock, or something
vision could only call "gray garment". Fold only items that are not
already folded (check DESC). Never mix the two shapes for one item.
Nothing is ever folded with press/release.

**5a. Plain cloth - two pickup/keep pairs, in this order, never any other.**
A cloth, rag, towel, washcloth, tea towel, napkin, handkerchief, pillowcase,
sheet or blanket is folded in exactly TWO moves, always these two, always
in this order:
1. SIDE - pick up the MIDDLE OF ITS RIGHT SIDE and keep it on the MIDDLE OF
   ITS LEFT SIDE - the right half laid over onto the left half (the G2
   gripper comes from the right);
2. LENGTH - pick up its BOTTOM-LEFT CORNER and keep it on its TOP-LEFT
   CORNER - the bottom brought up onto the top.
Start from the middle of the side, not a corner: the fold's first move
grips the right side's own midpoint, never the top-right or bottom-right
corner - there is no move that touches either of those two corners at
all. Its COMPONENTS are exactly these four grip points, named
right_mid/left_mid/bottom_left/top_left - never the raw top-right or
bottom-right corners, which the fold never touches and which are not
COMPONENTS at all. The FOLD RECIPES block gives the exact cell for all
four points - write them exactly as given. Never use this shape for a
garment with a shape (anything with sleeves, legs, straps, a hood, a
collar, a waistband or a hem), even one whose landmarks were not found.

goto_coordinate = RIGHT_MID_COL, RIGHT_MID_ROW
pickup                      # middle of the cloth's right side
goto_coordinate = LEFT_MID_COL, LEFT_MID_ROW
keep                        # onto the middle of its left side
goto_coordinate = BOTTOM_LEFT_COL, BOTTOM_LEFT_ROW
pickup                      # bottom-left corner
goto_coordinate = TOP_LEFT_COL, TOP_LEFT_ROW
keep                        # onto the top-left corner
...repeat per cloth

**5b. Shaped garment - THE FOLD FRAMEWORK.**
Every garment has a TOP END (the end that finishes on top when it is put
away: collar and shoulders, a waistband, or simply one end), a BOTTOM END
(hem, leg cuffs, a toe) and things that STICK OUT (sleeves, straps, legs,
ties, a hood). Each kind of clothing is folded its own way, out of the
moves below. A move is one `pickup` ... `keep` pair - grab the part that
travels, carry it to where it lands, release it there:

- TUCK - what sticks out is laid in first: a hood down onto the collar (or
  between the shoulders); a LONG sleeve in onto the body, one sleeve at a
  time. Short sleeves stay out: the later folds take them along.
- UP - the bottom end is carried all the way up onto the top end, gripped
  by the MIDDLE of its bottom edge so that both corners follow. Long legs go
  up one after the other, each cuff onto the waistband (together, in one
  move, when they lie against each other). The bottom always travels toward
  the top end, never the reverse, whichever way the garment lies on the
  board.
- OVER - one half is laid over the other, gripped by the middle of that
  side. The side that travels is the gripper's own side.

UP comes before OVER, and OVER is left out when what UP leaves is small
already (under about 6.5 in across: the claws would only drag it round).
Only what is wider than long (a wide skirt) and shorts go OVER first and UP
after.

USE THE FOLD RECIPE. On a fold task the input carries a FOLD RECIPES block:
one entry per garment, computed from the landmarks vision located or that HOS Pro
measured from the garment's outline (parts marked "(from its shape)"),
by exactly this framework, with the cells worked out. Write its moves as
pickup/keep pairs IN THAT ORDER WITH THOSE CELLS, one pair per numbered line
of the recipe, and add nothing - no extra press, smoothing, shoulder-to-shoulder,
stacking or finishing move. A recipe whose note says it was "folded by its
outline" (vision did not find every landmark) is a normal recipe - write its
moves exactly like any other. A recipe that says CANNOT FOLD is a `MISSING:`
line naming the landmarks it lists; do not substitute an unrelated part or
a guessed cell, and do not fall back to 5a. Only when a garment has no
recipe entry at all do you make the moves above yourself from its
COMPONENTS, using their own cells for every grip and landing (never the
garment's plain CENTER). Never `press`/`release` a shaped garment.

What the framework produces (so you recognise a correct recipe):
- T-shirt / short-sleeved shirt / polo: the middle of its hem -> its collar,
  then one half over the other. Two pairs.
- Sweater / long-sleeved shirt / jacket: one sleeve in onto the body, the
  other sleeve in, then the middle of its hem -> its collar. Three pairs; a
  fourth, one half over the other, only when it is still wide.
- Hoodie: hood -> collar first, then as a sweater.
- Pants / leggings: one cuff -> the waistband, the other cuff -> the
  waistband (both in one move when the legs lie against each other), then
  one half over the other when it is still wide.
- Shorts: one half over the other (by the middle of the side), then the
  bottom -> the waistband. Two pairs.
- Dress / tank top / apron: the middle of its bottom edge -> its top, then
  one half over the other when it is still wide.
- Skirt: as a dress; when it is wider than long, one half over the other
  first and the bottom up after. Two pairs.
- Sock / scarf / tie: toe or bottom -> cuff or top. One pair; a
  very long scarf gets a second length fold.
- Underwear (briefs, boxers, panties): as it lies on the board, whatever
  its shape - FIRST its bottommost part straight up -> its topmost part;
  THEN its leftmost part -> its rightmost part, on the cells the recipe
  gives. Two pairs, in that order, and nothing after them.

Example shape, a t-shirt (resolve every placeholder from the recipe, never
from fixed board cells):
goto_coordinate = HEM_MIDDLE_COL, HEM_MIDDLE_ROW
pickup                      # middle of the hem
goto_coordinate = COLLAR_COL, COLLAR_ROW
keep                        # the bottom laid up onto the collar
goto_coordinate = SIDE_MIDDLE_COL, SIDE_MIDDLE_ROW
pickup                      # middle of one side
goto_coordinate = OTHER_SIDE_COL, OTHER_SIDE_ROW
keep                        # one half laid over the other

...repeat per garment, each from its own recipe
# only if the task puts it away or stacks it: pickup at the cell its recipe
# gives for its middle once folded -> goto TARGET_COL, TARGET_ROW -> keep

FOLD DIRECTION IS READ, NOT ASSUMED. The recipe already says which way the
garment lies ("top end toward row 1" / "toward column A") and its cells
follow from that; the hem always travels toward the collar/shoulder or
waistband end, the cuffs toward the waist, even for a garment lying
sideways. Never invent a rotation: the gripper cannot turn a garment, only
carry a part of it to another cell. Do not demand a new observation of a
future fabric position before producing the plan: this planner receives one
pre-fold scene, not feedback between folds; the recipe's later cells were
already worked out from the earlier folds.

If a garment is already folded, leave it. If the operator asks only to
"fold in half", do the UP move alone (bottom end onto top end) and say so.

- **two pickup/keep pairs, side then length**: folding a plain cloth (cloth, rag, towel, washcloth, napkin, handkerchief, pillowcase, sheet, blanket): FIRST middle of the right side onto the middle of the left side, THEN the bottom-left corner onto the top-left corner - never starting from a corner, cells from the FOLD RECIPES block. Never press/release to fold. Missing landmarks never make a shaped garment a plain cloth. -> playbook 5a.

- **fold framework pickup/keep pairs**: folding ANY shaped garment (t-shirt, shirt, sweater, hoodie, jacket, dress, skirt, tank top, pants, shorts, leggings, sock, scarf, underwear, or a garment vision could not name). Each kind its own way: TUCK what sticks out (hood onto the collar, long sleeves in onto the body), UP (the bottom end onto the top end by the middle of its edge; long legs one after the other), OVER (one half over the other by the middle of its side); shorts and what is wider than long go OVER first. Underwear: as it lies on the board, its bottommost part straight up onto its topmost part FIRST, then its leftmost part onto its rightmost part - two folds, nothing more. The FOLD RECIPES block in the input has the exact pairs and cells - transcribe it, add nothing, and a CANNOT FOLD entry is a MISSING: line. Never press/release a shaped garment. -> playbook 5b.

## Known failure cases
- Folding with press/release instead of pickup/keep pairs.
- Starting a plain cloth from a corner instead of the middle of its right side.
- Changing or adding to the FOLD RECIPES cells; a CANNOT FOLD entry is a MISSING line.
