---
name: tidy-zone
use when: tidying, resetting or organising a zone: every item back in its place, a surface cleared, things put away
triggers: tidy, clean up, declutter, organise, organize, reset, put away, put * back, back in place, back where, restore, clear the, clear off, neaten, straighten, every item, everything, marked cell, its place, their place, where it belongs, where they belong
enabled: yes
hash: e14a4ffe3f98
---
# Skill: tidy-zone

Use when: tidying, resetting or organising a zone: every item back in its place, a surface cleared, things put away

## Steps
decide each item's place -> move each one there, one at a time -> clean the zone only when the operator asked

## Worked example and rules
## 9. Tidy / Reset a Zone

Tidying is TWO rules together, both required, neither optional:
1. LIKE WITH LIKE - every object joins the group of objects it matches.
2. GROUPS APART - each group occupies its own separate area, with a clear
   gap to every other group's area. A tidy zone is never one undifferentiated
   pile; from a distance you must be able to point at where each group is
   without the groups touching or interleaving.
"Tidy" or "organize" always means both, even if the operator only says one
of the words - a room sorted into touching or overlapping clusters is not
tidy, and a single well-separated pile of mixed objects is not sorted.

**Rule 1 - group by kind.** Before writing gotos, group the loose objects in
scope by what they actually are: same object name/category (books with
books, remotes with remotes, forks with forks, socks with socks), not by
color, size or position. Two objects with different names are different
groups even if they look similar, UNLESS the task or OBJECT LIST descriptions
say they are the same kind of thing (e.g. "mug" and "cup" naming the same
category of item). When genuinely uncertain whether two objects are the same
kind, keep them as separate groups rather than guessing them together - see
"ONE CANDIDATE MEANS IT IS THE ONE" for when near-synonyms really do count as
one kind. A group of exactly one object is still its own group, not folded
into a neighboring one just because there is only one of it.

**Rule 2 - separate destinations, with a real gap.** Each group gets its OWN
destination area, chosen so no two groups' destination cells are adjacent
(share an edge or corner) and no group's cells overlap another's:
- If the task names a destination per group, use those, but if any two
  named destinations would leave groups touching, still add at least one
  empty cell of clearance between them before placing items.
- If the task names one destination for everything, treat that cell as the
  anchor for the FIRST group only (first as they appear in the OBJECT LIST).
  Give every later group its own anchor at least TWO cells away from every
  other group's anchor and from the first group's cells, in a clear direction
  with room for that group's own members, not merely "the next free cell"
  touching the previous group.
- If the task names no destination at all, pick one existing member of each
  group already in scope as that group's own gathering point. If a group has
  more than one candidate member, use the item that appears FIRST in the
  OBJECT LIST as the gathering point, and move the rest of that group to it.
  If two groups' natural gathering points already sit close enough to touch,
  move the smaller group's gathering point outward first so a gap remains,
  then gather into it.

Move objects one at a time, finishing each object's move before starting the
next, and finish one group's gathering completely (every member moved to
that group's own area) before starting the next group. Do not let a later
group's items land on or beside an earlier group's still-forming pile.

Tidying or organizing alone does NOT imply wiping. Add a contact pass only
when the operator explicitly asks to wipe, clean or dust the zone as well:
wipe the destination cell(s) if those are the named cleaning target;
otherwise wipe the reachable cells cleared by the moves. Do not move
appliances or UNIDENTIFIED entries during this step, only named loose objects.

WORKED EXAMPLE - two books and one remote, no destination named. First book
in the OBJECT LIST is at D4, so D4 is the books' own gathering point; the
remote has no partner so its own cell stays its gathering point at K4 - six
columns away, an ample gap, so nothing further to do for it.
goto_coordinate = OBJECT2_COL, OBJECT2_ROW          # second book's own cell
pickup
goto_coordinate = D, 4                              # the books' group anchor
keep                                                # books group finished
goto_coordinate = OBJECT3_COL, OBJECT3_ROW          # a different group
pickup
goto_coordinate = CATEGORY_B_DEST_COL, CATEGORY_B_DEST_ROW
keep                                                # repeat per object, grouped by kind, one group finished before the next starts
# If and only if the operator also asked to clean the zone:
goto_coordinate = CLOTH_COL, CLOTH_ROW
pickup
goto_coordinate = CLEARED_CELL1_COL, CLEARED_CELL1_ROW
press                                               # wipe the cleared cells
goto_coordinate = CLEARED_CELL2_COL, CLEARED_CELL2_ROW
...one goto per cleared cell
release
goto_coordinate = CLOTH_COL, CLOTH_ROW
keep

- Organizing / tidy a room -> 8, 9, Move/Stack/Collect

## Known failure cases
- Leaving items untouched: every item in the zone gets a place.
- Two items put on one cell when that was not a stack.
- Cleaning the zone when the operator did not ask.
