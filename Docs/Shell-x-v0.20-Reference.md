# Shell-x reference (firmware v0.20)

Wiring, pin map, Z sensor, commands, speeds, first power-on test and limits. Moved here from the main README on 17 December 2026.

### Electronics: Shell-x

```mermaid
flowchart LR
    PSU["12 V 10 A supply"] --> SH["CNC Shield V3"]
    LAP["Laptop"] -- "USB 115200" --> UNO["Arduino Uno"]
    UNO --- SH
    SH --> XD["A4988 X"] --> XM["NEMA 17 X"]
    SH --> YD["A4988 Y"] --> YM["NEMA 17 Y"]
    SH --> ZD["A4988 Z"] --> ZM["NEMA 17 Z, lead screw"]
    POT["Sliding potentiometer"] -- "wiper" --> A0["A0 (Abort header)"]
    A0 --- UNO
```

#### Pin map

| Signal | Uno pin | CNC Shield header | Note |
| --- | --- | --- | --- |
| X step / dir | D2 / D5 | X socket | A4988, direction inverted in firmware |
| Y step / dir | D3 / D6 | Y socket | A4988 |
| Z step / dir | D4 / D7 | Z socket | A4988, dir HIGH = Z up |
| Enable (all drivers) | D8 | EN | active LOW, driven LOW at start-up |
| Potentiometer wiper | A0 | Abort | binary Z sensor |
| Free | D9 to D13, A1 to A5 | endstops, A axis, Hold, Resume, CoolEn, SDA, SCL | not used by v0.20 |

#### Potentiometer wiring

| Pot terminal | Connect to |
| --- | --- |
| One outer terminal | 5 V |
| Other outer terminal | GND |
| Middle (wiper) | A0, the Abort pin on the CNC Shield |

Fix the body of the sliding pot so it does not move with Z, and link its slider to the Z tool so the slider moves with the tool. When the tool is lifted, the reading must sit at the top of the range (1022 to 1023). When it reaches the down position, the reading must fall to 1018 or lower. If it works the wrong way round, swap the two outer wires.

#### Driver setup (A4988)

1. Put an A4988 in the X, Y and Z sockets. The Z socket no longer holds the TMC2209, so put back the microstep jumpers under Z to match X and Y. The shield's normal RST/SLP link is fine again.
2. Set each A4988 current with its Vref pot before connecting the motors.
3. Never plug or unplug a motor while 12 V is on. This kills drivers.
4. Plug the Uno USB in first, then turn on 12 V.

### How the binary Z sensor works

The sliding pot is still analog. The firmware turns its reading into two states.

| Reading (0 to 1023) | State |
| --- | --- |
| 1022 or higher | 1, LIFTED |
| 1019 to 1021 | deadband, keeps the last state |
| 1018 or lower | 0, DOWN |

- Each reading is the rounded average of 16 ADC samples, taken every 5 ms.
- A new state is only reported after it stays past its boundary for 100 ms.
- During `HD`, Z stops **at once** the first time the reading hits 1018 or lower. It does not wait the 100 ms, so noise can stop Z early but cannot make it travel further.
- `HD` is refused with `BLOCKED:ALREADY_AT_DOWN_POSITION` if the state is already DOWN.
- There is no automatic lift. Send `HU` to go back up.
- `THR n` moves the boundary (default 1020) and `HYST n` sets the deadband (default 2). Both are lost at power-off.

```mermaid
flowchart TD
    A["HD"] --> B{"State already DOWN?"}
    B -- yes --> C["BLOCKED:ALREADY_AT_DOWN_POSITION"]
    B -- no --> D["Z moves down"]
    D --> E{"Reading at or below 1018?"}
    E -- no --> D
    E -- yes --> F["Stop, STOP:DOWN_THRESHOLD_DETECTED"]
    F --> G["After 100 ms: POT_STATE:0 DOWN"]
```

### Serial commands (v0.20)

Set the Serial Monitor to 115200 baud and the line ending to Newline (or Both NL and CR). Commands are not case sensitive.

| Command | Action | Reply |
| --- | --- | --- |
| U / D | Y up / down, until S | `RUN:Y_UP` / `RUN:Y_DOWN` |
| R / L | X right / left, until S | `RUN:X_RIGHT` / `RUN:X_LEFT` |
| UQ / DQ / RQ / LQ | Same moves at one third speed | same as above |
| HU | Z up, until S | `RUN:Z_UP` |
| HD (or HX) | Z down, stops at DOWN | `RUN:Z_DOWN_SENSOR_STOP`, then `STOP:DOWN_THRESHOLD_DETECTED` |
| S (or STOP) | Stop all motion | `STOPPED` |
| READ | Pot reading and state | `POT_RAW: POT_STATE: POSITION: THR: HYST: LIFT_AT: DOWN_AT_OR_BELOW:` |
| STATUS (or V, J) | Motion and sensor status | `MOTION:X/Y/Z_UP/Z_DOWN/STOPPED` plus the READ line |
| THR 0 to 1023 | Set the boundary (RAM only) | `THR_SET:n` |
| HYST 0 to 100 | Set the deadband (RAM only) | `HYST_SET:n` |
| HELP (or ?) | List commands | command list |

Every state change also prints a line like `POT_CROSSED:BELOW | POT_STATE:0 | POSITION:DOWN | POT_RAW:1015`.

Removed since earlier Shell x builds: G0 to G90 (gripper), P1 and P3, the 1/2/3 calibration, ZG, ZP, ZR and all TMC2209 commands, E, I, and joystick jog.

### Speeds

Only one axis moves at a time. Step rates come from the firmware timing. Real mm/s depends on your microstep jumpers and pulleys.

| Move | Half period | Step rate |
| --- | --- | --- |
| X / Y normal | 2,672 us | about 187 steps/s |
| X / Y slow (Q) | 8,016 us | about 62 steps/s |
| Z (HU, HD) | 5,333 us | about 94 steps/s |

### First power-on test

1. Upload Shell-x. The Uno prints `SHELL-X READY` and a `POT_INITIAL` line.
2. Send `READ`. With the tool lifted, `POT_STATE` must be 1 and `POT_RAW` 1022 or more.
3. Turn on 12 V. Send `R`, then `S`. Repeat for L, U and D and check each direction.
4. Send `HU`, then `S`. Check that Z goes up.
5. Send `HD` with your hand near the 12 V switch. Z must stop by itself at the down position.
6. If it stops too early or too late, use `READ` at both positions and adjust with `THR` and `HYST`.

### Limits and safety

- The pot reports position, not force. Do not use it as the only safety device.
- The boundary sits at 1020 of 1023, very close to the top of the range. A 5 V dip can read as DOWN, which only stops Z early. But if the wiper wire comes loose, A0 floats and can stay high, and then HD never stops. Keep a hand on the power switch for the first tests.
- HU has no top limit. Stop it yourself with S.
- THR and HYST reset at every power-on.
- If Z misses steps on the lead screw, the pot still tells the truth about position, but X and Y have no sensor at all.

### Earlier: Shell x with TMC2209 sensorless Z (dropped)

The 14 November build used an MKS TMC2209 V2.0 on Z with StallGuard over UART. It passed 26 of 26 tests in simulation, but on the real machine the UART link never worked reliably, so it was dropped for the A4988 and pot design above. Its wiring, commands and test harness are still in the commit history at [69c1562](https://github.com/Aarav-111/Humanoid-Operating-System/commit/69c1562).

