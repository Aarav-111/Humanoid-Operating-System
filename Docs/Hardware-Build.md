# Hardware build: Shell-x

<p align="center"><img src="../assets/shell-x-robot.png" alt="The Shell-x robot" width="80%"></p>

The full guide with diagrams is [HOS-Documentation-v3.0.pdf](../Hardware/HOS-Documentation-v3.0.pdf). This page matches the current firmware, [Shell_x.ino](../Hardware/Firmware/Shell_x.ino) v0.48.

## Parts (robot assembly under ₹3,000)

| Part | Note |
| --- | --- |
| Arduino Uno + CNC Shield V3 | USB serial to the laptop at 115200 baud |
| 4 x stepper drivers | X, Y, Z and the A axis (gripper) |
| NEMA 17 steppers | X and Y on GT2 belts, Z on a lead screw, plus the gripper |
| 12 V power supply | Into the shield's screw terminal |
| 2020 V-slot frame, rods, pulleys | Cartesian gantry |
| Limit switch | Z down stop |
| Analog joystick | Jog Z and the gripper, button stops everything |
| Emergency stop button | Cuts power |
| USB webcam + AprilTag 36h11 | Used by the laptop software |
| 3D-printed parts | [3D Models](../Hardware/3D%20Models) |

A laptop is also needed (an Apple Mac to run S1.5-SRC). No GPU.

## Pin map (from the firmware)

| Signal | Uno pin | CNC Shield header |
| --- | --- | --- |
| X step / dir | D2 / D5 | X socket |
| Y step / dir | D3 / D6 | Y socket |
| Z step / dir | D4 / D7 | Z socket |
| A (gripper) step / dir | D12 / D13 | A socket (set the A jumpers to D12/D13) |
| Enable (all drivers) | D8 | EN (active LOW) |
| Limit switch | D10 | Y+ (switch to GND; LOW = pressed) |
| Joystick URX (Z jog) | A0 | Abort |
| Joystick URY (gripper jog) | A1 | Hold |
| Joystick button | D9 | X+ (active LOW, stop) |

## Build order

1. Build the frame and mount X, Y and Z.
2. Fit the drivers and set each Vref before connecting motors.
3. Wire the motors, limit switch, joystick and power. Never plug a motor in while 12 V is on.
4. Upload [Shell_x.ino](../Hardware/Firmware/Shell_x.ino).
5. Run the [first power-on test](Firmware-Commands.md#first-power-on-test).
