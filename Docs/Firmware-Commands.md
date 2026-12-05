# Firmware commands (Shell-x v0.48)

Serial Monitor: 115200 baud, Newline. Commands are not case sensitive. Type `HELP` to see this list on the robot.

| Command | Action |
| --- | --- |
| `U` / `D` | Y up / down, continuous |
| `R` / `L` | X right / left, continuous |
| `UQ` `DQ` `RQ` `LQ` | Same moves at one third speed |
| `HU` | Z up (15 mm/s, with acceleration) |
| `HD` (or `HX`) | Z down, stops when the limit switch is pressed |
| `G0` | Gripper to 0 degrees (open) |
| `G1` to `G89` | Gripper to that angle |
| `G90` | Gripper to 90 degrees (closed) |
| `G+` / `G-` | Gripper keeps moving toward / away from G90; `S` then makes that point the new G0 |
| `GZ` | Make the current gripper position G0 (when stopped) |
| `S` | Stop all motion, including the gripper and joystick |
| `READ` | Limit switch state |
| `JREAD` | Joystick raw values and button |
| `STATUS` (or `V`) | Motion and sensor status |
| `HELP` (or `?`) | Show the command list |

You can switch commands at any time without `S`: the same axis and direction changes speed smoothly; a new direction slows, stops, then speeds up.

## Joystick

| Input | Action |
| --- | --- |
| URY | Gripper jog while held |
| URX | Z jog while held |
| SW (press) | Stop everything, like `S` |

## Example session

```
HELP
READ        -> limit switch state (ABOVE or BELOW)
R           -> X moves right
S           -> stopped
HD          -> Z goes down and stops at the limit switch
G90         -> gripper closes
G0          -> gripper opens
```

## First power-on test

1. Upload `Shell_x.ino`; open the Serial Monitor and type `HELP`.
2. `READ`: the limit switch should show ABOVE when released.
3. Turn on 12 V. Try `R`, `L`, `U`, `D`, each followed by `S`.
4. `HU` then `S`: Z goes up.
5. `HD` with a hand near the power switch: Z stops by itself at the switch.
6. `G90` then `G0`: the gripper closes and opens. It assumes it starts fully open at power-on.

`HU` has no top limit. Keep a hand on the power switch during first tests.
