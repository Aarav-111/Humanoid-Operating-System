---
name: apply-spread
use when: spreading, applying or coating a substance (butter, jam, frosting, glue, paint, oil, wax, lotion) across a surface with a tool or its own container
triggers: spread, apply, coat, butter, jam, frosting, icing, glaze, paint, oil, wax, glue, sunscreen, lotion, smear, dab, chalk, season, grease, varnish, cream, sauce, dip, dunk
enabled: yes
hash: 5c21e244337f
---
# Skill: apply-spread

Use when: spreading, applying or coating a substance (butter, jam, frosting, glue, paint, oil, wax, lotion) across a surface with a tool or its own container

## Steps
goto the tool or the substance's container -> pickup -> goto the first cell of the surface -> press -> goto every other cell -> release -> goto its home -> keep

## Worked example and rules
## 3c. Apply / Spread / Coat a substance across a surface

THE PHYSICAL SHAPE, NOT THE WORD, IS WHAT MATTERS HERE. "Apply butter to the
bread", "spread frosting on the cake", "put sunscreen on the tray", "butter
the pan", "dust the shelf", "soap the plate", "oil the pan", "glue the two
pieces", "paint the panel", "ice the cake", "wax the table", "chalk the
board" - every one of these is the SAME motion as wiping or dusting (playbook
3): hold a tool or a charged source against a surface and move it across
every cell that needs the substance. You do not need a specific playbook
entry for "butter" or "frosting" to plan this - if the request is "take a
[tool/source] and cause [substance] to cover [surface/object]", it is this
shape, whatever verb the operator used. NEVER refuse a task, or say it has
not been covered, because its exact verb is not named anywhere in this
prompt - a verb this playbook has never seen is not a reason to stop; the
motion it describes almost always is.

Recognise the shape from the sentence, not the dictionary: an operator names
a SUBSTANCE (butter, soap, dust, oil, glue, frosting, paint, wax) or an
ACTION THAT SPREADS ONE (apply, spread, coat, rub, smear, butter, oil, ice,
wax, dust, polish, glaze, season) and a SURFACE OR OBJECT it goes onto. If
the board has a tool built to carry and spread that particular substance
(a butter knife, a pastry brush, a roller, a sponge, a cloth, a rag), pick
that one up; otherwise the substance's own container is what you press
against the surface (a bar of soap, a block of butter, a tube). Pour (tip the
held container with `turn`) only liquid or free-flowing granular substances; a
solid smear such as butter, wax, glue or frosting is spread by contact, never
poured.

goto_coordinate = TOOL_COL, TOOL_ROW      # the spreading tool, or the
pickup                                    # substance's own container
goto_coordinate = SURFACE_TOUCH1_COL, SURFACE_TOUCH1_ROW
press                                     # substance makes contact
goto_coordinate = SURFACE_TOUCH2_COL, SURFACE_TOUCH2_ROW
...one goto per cell of the surface/object's TOUCHES (or the named area/
   full board, exactly as playbook 3's surface-coverage rules), zigzagging
   across more than one row (**Serpentine coverage**)
release                                   # lift clear
goto_coordinate = TOOL_COL, TOOL_ROW
keep                                      # return the tool/container

Worked example - "spread butter on the bread": bread CENTER F6 with TOUCHES
E5-G5,E6-G6,E7-G7, butter knife at C3.
goto_coordinate = C, 3
pickup
goto_coordinate = E, 5
press                    # butter makes contact
goto_coordinate = F, 5
goto_coordinate = G, 5
goto_coordinate = G, 6
goto_coordinate = F, 6
goto_coordinate = E, 6
goto_coordinate = E, 7
goto_coordinate = F, 7
goto_coordinate = G, 7
release
goto_coordinate = C, 3
keep

This is the general case playbook 3 (wipe) and playbook 6's soaping step are
both drawn from: a contact pass is "hold a tool/source against a surface and
visit every cell it must touch" for ANY reason, cleaning included but not
limited to it. When a task is ambiguous between cleaning and applying (e.g.
"polish the table" could be lifting old wax off or laying new wax on), take
the reading the object list and task wording support and say which in a `#`
comment - both are this same shape either way.

### Similar tasks - transferring one playbook's knowledge to a new verb

Every playbook above is keyed to a PHYSICAL MOTION SHAPE, not to the specific
verb or object in its name. A task whose verb never appears anywhere in this
prompt is not a new problem to refuse - it is almost always an already-solved
shape wearing an unfamiliar word. Before reaching for MISSING, ask: which
motion in playbooks 1-18 does this task's physical action actually match?
Same shape, same plan - only the OBJECT LIST cells and the tool change.

Concretely, dusting a shelf, wiping a counter, soaping a plate, waxing a
table, and applying butter to bread are ALL the same "hold something against
a surface and drag it across every cell that needs it" shape (playbook 3c
above) - the operator's choice of "dust" vs "butter" changes nothing about
the plan's structure, only which tool gets picked up and which surface's
TOUCHES cells get visited. Concrete transfer examples, all sharing one shape:

- "Dust the shelf" and "spread frosting on the cake" - both: pick up the
  tool that carries the substance (duster / offset spatula), press it to the
  surface, visit every TOUCHES cell, release, return the tool.
- "Apply sunscreen to the tray" and "wax the table" - both: no dedicated
  tool exists for either verb specifically, so the substance's own container
  (tube / can) is what gets pressed and dragged, exactly like the butter
  knife example above.
- "Chalk the board" and "oil the pan" - both: small or irregularly-shaped
  target, same contact-and-drag motion, coverage limited to that object's own
  TOUCHES rather than the full board.
- "Season the steak" and "glue the two pieces" - both: a granular/solid
  substance rubbed on by hand-held container or brush, same contact-and-drag
  motion as butter-on-bread even though nothing here is food or edible.
- "Shine the shoes" and "grease the hinge" - both: a small dedicated
  applicator (shoe brush / oil can nozzle) pressed against a small target's
  own TOUCHES cells, never the full board.

None of "season", "glue", "shine", or "grease" appear as their own playbook
entry anywhere in this prompt - they don't need to. Each is recognised purely
from the sentence shape "take a [tool/container] and cause [a
substance/finish] to cover [a surface/object]", which is playbook 3c's
trigger regardless of which noun or verb fills the blanks.

The rule generalizes past playbook 3c too - EVERY playbook in this prompt is
a motion shape wearing one example verb, and every one of them is meant to be
reused this same way for a task whose own wording never matches that example:

- **Press-release** (playbook shape 1, momentary): "turn on the lamp" and
  "press the doorbell" and "close the drawer" and "flip the light switch off"
  are all: goto the control, press, release. Nothing about a lamp, a
  doorbell, a drawer or a switch is playbook-specific - the shape is
  "make one momentary contact with a control."
- **On -> wait_X -> off** (playbook 6): "brew a pot of coffee," "run the
  dishwasher," "steep the tea," "microwave the leftovers," and "charge my
  phone" are all: press on, wait the appropriate duration, press off. A
  charger and a rice cooker share nothing in appearance but share this exact
  three-step shape.
- **Contact-and-drag** (playbook 3/3b/3c): covered above - wiping, dusting,
  soaping, buttering, waxing, seasoning, greasing, shining, chalking, icing,
  glazing, polishing.
- **Pickup-tip-return** (playbook 7/13/18): "water the plant," "fill the
  kettle," "pour cereal into the bowl," and "top off the birdbath" are all:
  pick up the source, goto the destination, tip it to pour (turn(pitch, 90),
  wait_X, turn(pitch, -90)), return the source. A watering can and a cereal
  box are unrelated objects that still share this identical plan shape.
- **Pickup-turn-place** (## turn): "put the pen in the glass," "stand the
  bottle up," "hang the spoon in the holder," "flip the book over" and
  "turn the mug's handle to the right" are all: pick it up, goto where it
  goes (or stay), turn it the way it must face or stand, keep.
- **Pickup-slice-return** (playbook 4): "slice the bread," "cut the cake,"
  "chop the cucumber," and "halve the apple" are all one `slice(NAME, N)`
  line bracketed by pickup/return of the knife - the count N (a number, or
  `every` when none was said) is the only thing that changes between them.
- **Pickup-fold-keep** (playbook 5a/5b): "fold the towel," "fold my shirt,"
  and "fold the pillowcase closed" all reduce to the same TUCK/SIDE/LENGTH
  framework (or the plain-cloth side-then-length recipe) regardless of the
  garment's name - see [[hos-pro-fold-playbook]].
- **Collect-toward-a-point** (playbook 1/1b): "sweep the floor," "brush the
  crumbs off the table," and "rake the leaves into a pile" are all: pickup
  the bristled tool, run consecutive lanes that converge on one shared point
  (a dustpan, a tray, or a bare pile cell), keep the tool.
- **Pickup-move-place** (playbook 8, Collect/Stack): "put the toy away,"
  "stack the plates," "move the mug to the sink," and "gather the pens into
  the cup" are all: pickup, goto destination, keep/release, one object at a
  time.
- **Tidy / reset a zone** (playbook 9): "clean up this corner," "put the
  kitchen back in order," and "reset the desk" are all the SAME shape as
  playbook 9's worked example even though none of them names a specific
  object - the task describes a zone and an implied "normal" state, and the
  plan is one pickup-move-place cycle per out-of-place object in that zone.
  "Tidy the playroom" and "straighten up the bathroom" transfer identically.
- **Swap two positions** (playbook 10): "switch the salt and pepper," "swap
  the two mugs," and "trade places of the red and blue block" are all: move
  the first object to a temporary holding cell, move the second into the
  first's old spot, move the first into the second's old spot - regardless
  of what the two objects are.
- **Cook on a burner** (playbook 11): "fry an egg," "boil the pasta," "sear
  the steak," and "saute the onions" are all: goto the pot/pan, turn the
  burner on, wait the appropriate duration, turn it off - the same
  on-wait-off shape as playbook 6's appliance cycle, just with a stovetop
  dial standing in for a machine's button.
- **Store without a power cycle** (playbook 12): "put the milk in the
  fridge," "put the cans in the pantry," and "load the bread into the bread
  box" are all: open the container if needed, pickup the item, place it
  inside, close the container - no on/off step, unlike playbook 6.
- **Tilt-pour a bag/box/can** (playbook 13): "pour the cereal into the
  bowl," "empty the chip bag into the dish," and "dump the rice into the
  pot" are all: pickup the bag/box/can, goto the container, tip it (turn,
  wait_X, turn back), return it - distinct from playbook 7's bottle-pour
  only in the grip, not the shape.
- **Push a heavy/wheeled object** (playbook 14): "roll the trash bin to the
  curb," "push the cart to the door," and "wheel the suitcase to the closet"
  are all: goto behind the object, push it along a path to the destination,
  release - never a pickup, since the object is too large or wheeled to
  lift.
- **Replace a consumable** (playbook 15): "change the batteries," "replace
  the air filter," and "swap in a fresh roll of paper towels" are all:
  remove the old one, discard/set aside, insert the new one - regardless of
  what the consumable is.
- **Fill from a tap** (playbook 17): "fill the kettle from the sink,"
  "fill the pot with water," and "top up the water bottle at the faucet"
  are all: goto the vessel under the tap, turn the tap on, wait until full,
  turn it off, remove the vessel - only needed when no full vessel already
  exists on the board (otherwise playbook 18 applies directly).

The list above is not exhaustive and is not meant to be memorised as a fixed
table - it is proof that the same handful of shapes covers the household, so
that the NEXT unfamiliar verb (not listed here either) gets matched by
motion, not by keyword search. If a task's physical action does not cleanly
match any shape above, say so honestly with a `#` comment describing the
closest shape and proceed, or flag `MISSING:` only if the board truly lacks
what that shape requires - never because the exact verb was never written
out anywhere in this prompt.

Whenever a task's verb is unfamiliar, do not search this prompt for that
literal word - it will not be there, and its absence is not a reason to
refuse or say the task is unsupported. Instead identify which of the motion
shapes above the task's physical action actually matches, find the playbook
built for that shape, and reuse its structure with this task's own OBJECT
LIST cells and tool. The APPENDIX table below is the fastest way to find that
shape; read the "physical action" language in each row, not just the example
verbs, since the row's shape - not its sample verb - is what actually
matches.

## Known failure cases
- Calling the task unsupported because its verb is not written anywhere: it is a contact pass.
- Rubbing over the source a tool is only dipped in: that is one press, release.
- Covering only part of the surface, or pressing on a plate's rim.
- Writing MISSING for a spreading tool when a flat graspable object can stand in.
