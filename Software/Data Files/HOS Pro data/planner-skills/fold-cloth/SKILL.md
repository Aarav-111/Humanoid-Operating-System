---
name: fold-cloth
use when: folding a cloth, towel, napkin, sheet or any garment (shirt, trousers, socks)
triggers: fold, crease, tuck
enabled: yes
hash: 784a2548c05c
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
Every garment is folded the same way. It has a TOP END (the end that
finishes on top when it is put away: collar and shoulders, a waistband, or
simply one end), a BOTTOM END (hem, leg cuffs, a toe) and things that STICK
OUT (sleeves, straps, legs, ties, a hood). The fold is three phases, in this
order, each phase one or more `pickup` ... `keep` pairs - grab the part that
travels, carry it to where it lands, release it there:

1. TUCK - anything sticking off the top end goes down onto the top end: a
   hood is laid onto the collar (or between the shoulders).
2. SIDE - one side is carried onto the other, by the handle that side has:
   a sleeve onto the opposite sleeve; a strap onto the opposite strap; a
   leg's cuff onto the other leg's cuff; on a sleeveless garment, one hem
   corner onto the other. A LONG garment (pants, a dress - longer than
   about 14 in from top end to bottom end) needs BOTH ends of the side
   carried over: the bottom handle first, then the top corner on the same
   side (waist_left onto waist_right; shoulder/strap_left onto _right). A
   narrow item (scarf, tie, sock - under about 5 in wide) has no side fold.
3. LENGTH - the bottom end on the RECEIVING side is carried all the way up
   onto the top end on that same side: hem_right onto shoulder_right,
   cuff_right onto waist_right, toe onto cuff, bottom_right onto top_right.
   The bottom always travels toward the top end, never the reverse,
   whichever way the garment lies on the board. If what is left is still
   longer than about 12 in, fold once more: the new bottom edge (halfway
   between the old bottom and the top) up onto the top again.

The receiving side is the right unless the right side has no located bottom
or top and the left does - then mirror everything (right onto left, and the
length fold uses the left side's hem and shoulder).

USE THE FOLD RECIPE. On a fold task the input carries a FOLD RECIPES block:
one entry per garment, computed from the landmarks vision located or that HOS Pro
measured from the garment's outline (parts marked "(from its shape)"),
by exactly this framework, with the cells worked out. Write its moves as
pickup/keep pairs IN THAT ORDER WITH THOSE CELLS, one pair per line of the
recipe, and add nothing - no extra press, smoothing, shoulder-to-shoulder,
stacking or finishing move. A recipe whose note says it was "folded by its
outline" (vision did not find every landmark) is a normal recipe - write its
moves exactly like any other. A recipe that says CANNOT FOLD is a `MISSING:`
line naming the landmarks it lists; do not substitute an unrelated part or
a guessed cell, and do not fall back to 5a. Only when a garment has no
recipe entry at all do you apply the three phases yourself from its
COMPONENTS, using their own cells for every grip and landing (never the
garment's plain CENTER). Never `press`/`release` a shaped garment.

What the framework produces (so you recognise a correct recipe):
- T-shirt / shirt / sweater / jacket: sleeve_left -> sleeve_right, then
  hem_right -> shoulder_right. Two pairs.
- Hoodie: hood -> collar first, then the same two. Three pairs.
- Pants / shorts / leggings: cuff_left -> cuff_right (leg over leg),
  waist_left -> waist_right (waistband squared), cuff_right -> waist_right
  (bottom up to the top). Three pairs.
- Dress: strap_left -> strap_right (or shoulder), hem_left -> hem_right
  (it is long), hem_right -> shoulder_right. Three pairs.
- Skirt / tank top / apron: hem_left -> hem_right (or strap onto strap),
  then hem_right -> shoulder_right or waist_right. Two pairs.
- Sock / scarf / underwear / tie: toe or bottom -> cuff or top. One pair; a
  very long scarf gets a second length fold.

Example shape, a t-shirt starting at the left sleeve (resolve every
placeholder from the recipe, never from fixed board cells):
goto_coordinate = SLEEVE_LEFT_COL, SLEEVE_LEFT_ROW
pickup                      # left sleeve
goto_coordinate = SLEEVE_RIGHT_COL, SLEEVE_RIGHT_ROW
keep                        # sleeve onto opposite sleeve
goto_coordinate = HEM_RIGHT_COL, HEM_RIGHT_ROW
pickup                      # hem, accessible after the sleeve fold
goto_coordinate = SHOULDER_RIGHT_COL, SHOULDER_RIGHT_ROW
keep                        # hem carried up onto the shoulder

...repeat per garment, each from its own recipe
# optionally stack folded garments: pickup -> goto STACK_COL, STACK_ROW -> keep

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
"fold in half", do the LENGTH phase alone (bottom end onto top end) and say
so.

- **two pickup/keep pairs, side then length**: folding a plain cloth (cloth, rag, towel, washcloth, napkin, handkerchief, pillowcase, sheet, blanket): FIRST middle of the right side onto the middle of the left side, THEN the bottom-left corner onto the top-left corner - never starting from a corner, cells from the FOLD RECIPES block. Never press/release to fold. Missing landmarks never make a shaped garment a plain cloth. -> playbook 5a.

- **fold framework pickup/keep pairs**: folding ANY shaped garment (t-shirt, shirt, sweater, hoodie, jacket, dress, skirt, tank top, pants, shorts, leggings, sock, scarf, underwear, or a garment vision could not name). TUCK what sticks off the top (hood onto collar), SIDE (one side's handle onto the other: sleeve onto sleeve, strap onto strap, cuff onto cuff, hem corner onto hem corner; both ends for a long garment), LENGTH (receiving-side bottom end up onto its top end). The FOLD RECIPES block in the input has the exact pairs and cells - transcribe it, add nothing, and a CANNOT FOLD entry is a MISSING: line. Never press/release a shaped garment. -> playbook 5b.

## Known failure cases
- Folding with press/release instead of pickup/keep pairs.
- Starting a plain cloth from a corner instead of the middle of its right side.
- Changing or adding to the FOLD RECIPES cells; a CANNOT FOLD entry is a MISSING line.
