# HOS news archive (12 October to 24 November 2026)

Older updates moved here from the main README on 17 December 2026.

### 24 November 2026: HOS-BT benchmark, HOS X and HOS 2.0 dates

- **HOS X moves to December 2026.** We found integration issues during final testing and want to keep our top quality standards.
- **HOS-BT benchmark released.** Our own benchmark compares HOS models on 10 real household tasks. See [HOS-BT](../README.md#hos-bt). Robobench has been removed.
- **Repository clean-up.** S1-SRC.py, A2.6-Sol.py and Shell_1.ino were removed, and Shell_x.ino now sits directly in Hardware/Firmware. All of them are still in the commit history.
- **HOS 2.0** is planned for late January or early February 2027.

### 23 November 2026: HOS 1.0 sunset, precision gripper, Makers Asylum

- **HOS X release date.** HOS X was set to ship before 26 November 2026. On 24 November it moved to December 2026.
- **HOS 2.0 date.** HOS 2.0 moved to January 2027, and later to late January or early February 2027.
- **New IEEE paper.** Another research paper on the methods behind HOS will be submitted to IEEE soon.
- **HOS 1.0 and earlier: 7-day sunset.** They were retired on 30 November 2026 and no longer get fixes or support. Please use HOS 1.5, or HOS X when it launches.
- **Precision gripper.** The camera-ready gripper now uses back EMF readings from the motors for positioning, giving 15 times fewer errors in physical accuracy.
- **Backed by Makers Asylum.** HOS received investor funding from Makers Asylum.
- **Hiring student interns.** We are looking for students who like robotics and maths. Email prolabsrobotics@gmail.com.

### 22 November 2026: Hardware and electronics guide for Shell-x

- The [Hardware](../README.md#hardware) section now describes Shell-x: X, Y and Z on A4988 drivers, and a potentiometer on A0 read as a binary LIFTED or DOWN sensor for Z.
- HD now stops Z at the DOWN position. P1, P3, the gripper, the joystick and the TMC2209 sensorless Z are not used.
- New pin map, pot wiring, command table, speeds, first power-on test and limits.
- New hardware documentation PDF, [HOS-Documentation-v3.0.pdf](../Hardware/HOS-Documentation-v3.0.pdf), for Shell-x. It replaces v2.5 and covers the A4988 wiring with a diagram, the sliding potentiometer, a new bill of materials, the v0.20 commands, speeds, the first power-on test, troubleshooting and limits.
- The Shell-x firmware is now in the repository as [Shell_x.ino](../Hardware/Firmware/Shell_x.ino). It compiles for the Arduino Uno with no extra libraries.

### 14 November 2026: The giga hardware upgrade (Shell x with TMC2209, later dropped)

- New firmware for the Arduino Uno and CNC Shield V3. The time-of-flight (VL53L0X) and IR sensors were removed, and the Z axis used an MKS TMC2209 V2.0 driver with StallGuard4 sensorless contact detection.
- New Z commands: ZG (pickup descent until contact), ZP (press until a load threshold, then lift 0.5 mm), ZR (return to the start height) and tuning commands.
- It passed 26 of 26 tests in a host simulation (commit [69c1562](https://github.com/Aarav-111/Humanoid-Operating-System/commit/69c1562)), but it never worked reliably on the real machine, so it was dropped for the current Shell-x.
- A browser preview of the gantry, HOS_3D_preview.html, was added. It was removed later and is still in the commit history.

### 3 November 2026: Older virtual simulators removed

- K1, K1.5, K3D and K3.5D were deleted from [Simulation/Virtual](../Simulation/Virtual) ([0e825e8](https://github.com/Aarav-111/Humanoid-Operating-System/commit/0e825e81a40217844285f642ec5bccf98ddf373c), [f96869a](https://github.com/Aarav-111/Humanoid-Operating-System/commit/f96869a9f59e49e5d86af3a564d95bdcfd7e0780), [fa6abf8](https://github.com/Aarav-111/Humanoid-Operating-System/commit/fa6abf85b023be13a58f0d302d099c21500e7ba3), [b84508a](https://github.com/Aarav-111/Humanoid-Operating-System/commit/b84508ad4c1f65311c3ca24bf77a9a1b6d810d8f)). They are still in the commit history.

### 3 November 2026: HOS newsletter

- A new HOS newsletter shares feature updates: what is new, what changed and what is coming next.
- The first issue listed the camera-ready gripper, back EMF positioning (aimed at 15 times fewer errors in physical accuracy) and the physical robots HO-S-1 and HOS1.1 as coming next.

### 25 October 2026: Hardware documentation v2.5

- New hardware guide v2.5, now replaced by [v3.0](../Hardware/HOS-Documentation-v3.0.pdf) ([cf793e0](https://github.com/Aarav-111/Humanoid-Operating-System/commit/cf793e0dee092022a57b317fc203857f439dfc31)). It replaced the "updated v2" PDF ([b89db36](https://github.com/Aarav-111/Humanoid-Operating-System/commit/b89db368e76bd83d162600d1aa5628314f03a0dc)) and the older trigonometry hardware PDF ([cfeff2c](https://github.com/Aarav-111/Humanoid-Operating-System/commit/cfeff2c8f5a3eaaa2eb5e74815dc2e996cb8c893)).
- It is written for OSHWA open source hardware certification (CC BY-SA 4.0 docs, CERN-OHL-S-2.0 hardware), with a full bill of materials (laptop included), wiring, step-by-step assembly, software setup, a first power-on test, troubleshooting and safety notes.
- A laptop is required for autonomous tasks. S1.5-SRC runs on an Apple Mac with macOS (Apple Silicon recommended). The joystick can still jog the arm without the laptop.

### 19 October 2026: S(x) preview (HOS X)

- The S(x) preview went through Preview-1 to Preview-3 ([9ca4149](https://github.com/Aarav-111/Humanoid-Operating-System/commit/9ca4149), [bf82d60](https://github.com/Aarav-111/Humanoid-Operating-System/commit/bf82d60), [384c4e0](https://github.com/Aarav-111/Humanoid-Operating-System/commit/384c4e0)). The last one published was Preview-15. No preview file is in this repository at the moment.
- New in the app: a micro trigonometry correction panel, a support camera view, a time-of-flight sensor monitor and pickup check, a grip reachability check, a magnifier, a light and dark theme, and chat prompts for missing task details.
- It is a preview build and the code changes often. Install the packages it imports before you run it.

### 18 October 2026: Funding links

- A [FUNDING.yml](../.github/FUNDING.yml) file adds a Sponsor button for GitHub Sponsors (Aarav-111) and Patreon (ProlabsRobotics) ([186e5bd](https://github.com/Aarav-111/Humanoid-Operating-System/commit/186e5bd1fa658e99c8ce71e88ca4ca94ae9d79b6)).

### 17 October 2026: License and HOS X

- The [LICENSE](../LICENSE) is now the standard MIT License. The non-commercial clause was removed ([3f5f257](https://github.com/Aarav-111/Humanoid-Operating-System/commit/3f5f257783e1aae8fdec38a778f892bcabffdb67)).
- HOS X is about bringing the robot into real-world applications. See [HOS on Product Hunt](https://www.producthunt.com/products/humanoid-operating-system).

### 12 October 2026: S1.5-SRC update

- A new **Re-execute** button runs the current plan again from the top. If a run is in progress, it stops and restarts. It replaced the Vision AI Sequence button; the Vision AI Sequence still runs after an operator NO on a pickup.
- When the AprilTag comes back into view on the way back, the gantry moves up (uq) for one more second before labelling ([3a3e359](https://github.com/Aarav-111/Humanoid-Operating-System/commit/3a3e359)).

