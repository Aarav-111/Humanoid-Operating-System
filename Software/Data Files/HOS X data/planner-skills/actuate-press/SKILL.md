---
name: actuate-press
use when: pressing a button or switch, turning a knob or dial, opening or closing a door, lid or drawer, or waiting
triggers: turn * on, turn * off, switch * on, switch * off, switch, button, press, knob, dial, lever, toggle, open, close, shut, door, lid, drawer, wait, pause, lamp, light switch
enabled: yes
hash: 550df6c5a182
---
# Skill: actuate-press

Use when: pressing a button or switch, turning a knob or dial, opening or closing a door, lid or drawer, or waiting

## Steps
goto the control -> press -> release; open_door / close_door for a door, lid or drawer; wait_X(SECONDS) only when a later step needs the delay or the operator asked to wait

## Worked example and rules
**Actuate**
Opening / closing a door, lid or drawer -> `open_door` / `close_door`.
Switching a control on or off -> goto control -> press -> release.

**Wait for something to finish**
`wait_X(SECONDS)` when a later step depends on the delay OR the operator
explicitly asked the robot to wait (including when waiting is the entire task).

- **Momentary press -> release**: turning any appliance on/off, pressing any switch/button, turning any dial, squeezing any dispenser, actuating any lever. Opening/closing a door, lid or drawer uses `open_door` / `close_door`. -> playbook shape 1 (press/release section).

## Known failure cases
- A bare press/release on a door, lid or drawer: use open_door / close_door.
- turn for switching something on or off: that is press/release.
- Waiting when no later step depends on it and the operator did not ask.
