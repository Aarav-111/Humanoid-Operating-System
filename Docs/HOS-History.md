# HOS History

The major and minor changes in HOS, from the first launch to today. Small fixes, typos and file moves are left out. For every change, see the [commits page](https://github.com/Aarav-111/Humanoid-Operating-System/commits/main).

**Major** = a new HOS version, a new benchmark result, or a new hardware platform.
**Minor** = a new feature, tool, document or date change inside a version.

## Versions at a glance

| Version | Released | Status | What it brought |
|---|---|---|---|
| HOS 0.9 | 21 Sep 2026 | Retired 30 Nov 2026 | First public launch |
| HOS 1.0 | 2026 | Retired 30 Nov 2026 | First full release |
| HOS 1.5 | 11 Oct 2026 | Current | Task compilation, S1.5-SRC. HOS-BT: 29.8% |
| HOS X | Dec 2026 | Launching | Real-world applications, S(x)-Src. HOS-BT: 59% |
| K9D-v1 | 30 Nov 2026 | Replaced | Planner and skill system: 88.3% on LIBERO-PRO |
| K9D-v2 | 5 Dec 2026 | Current | 93.8% on LIBERO-PRO, rank 1 |
| HOS 2.0 | Late Jan or early Feb 2027 | Planned | Robotic arm, 45 cm reach, NEMA 17 steppers |

## September 2026

- **Major: A3-Terra, the HOS flagship.** Cartesian gantry robot with a vision-guided LLM task planner.
- **Major: HOS 0.9 launch (21 Sep).** First public version of HOS.

## October 2026

- **Major: HOS 1.5 (11 Oct).** Task compilation and the S1.5-SRC app.
- **Minor: S1.5-SRC update (12 Oct).** New Re-execute button. The gantry lifts for one more second when the AprilTag comes back into view.
- **Minor: MIT License (17 Oct).** The non-commercial clause was removed.
- **Minor: HOS X announced (17 Oct).** Goal: bring the robot into real-world applications.
- **Minor: Funding links (18 Oct).** GitHub Sponsors and Patreon.
- **Minor: S(x) Preview 1 to 3 (17 to 19 Oct).** Trigonometry correction panel, support camera, time-of-flight monitor, grip reachability check, magnifier, light and dark theme.
- **Minor: HOS-BT run for HOS 1.5 (21 Oct).** L2 tabletop, real hardware.
- **Minor: Hardware docs v2.5 (25 Oct).** Written for OSHWA certification: full bill of materials, wiring, assembly and safety.

## November 2026

- **Minor: Older simulators removed (3 Nov).** K1, K1.5, K3D and K3.5D deleted.
- **Minor: HOS newsletter (3 Nov).** Weekly feature updates.
- **Minor: Shell x with TMC2209 (14 Nov).** Sensorless Z contact detection. Passed 26 of 26 host tests but was not reliable on real hardware, so it was dropped.
- **Major: Shell-x hardware (22 Nov).** New platform: Arduino Uno, CNC Shield V3, A4988 drivers on X, Y and Z. Firmware v0.20 and hardware docs v3.0.
- **Minor: Precision gripper and Makers Asylum (23 Nov).** Back EMF positioning with 15 times fewer errors in physical accuracy. HOS backed by Makers Asylum. HOS 1.0 and earlier get a 7-day sunset.
- **Major: HOS-BT benchmark (24 Nov).** Our own benchmark: 10 real household tasks, L2 tabletop. HOS 1.5 scores 29.8%. Robobench removed. HOS X moves to December 2026.
- **Minor: S(x) Preview 4 (25 Nov).** Limit switch, one-line serial commands, Vision AI once per task, simpler main UI.
- **Minor: Shell-x firmware v0.46 to v0.48 (25 to 30 Nov).** Stepper gripper on the A axis, limit switch, joystick, G+ and G- gripper jog, GZ zero.
- **Minor: External VLA baselines (30 Nov).** HOS-BT compared with pi0.6, GR00T and OpenVLA.
- **Major: HOS 1.0 and earlier retired (30 Nov).**
- **Major: K9D-v1 on LIBERO-PRO (30 Nov).** 88.3% under the official protocol, 10,000 episodes. Code in one file: K9D-v1.py.
- **Minor: S(x) Preview 5 (30 Nov).** HOS X source added.

## December 2026

- **Major: K9D-v2 on LIBERO-PRO (5 Dec).** 93.80% under the full official protocol, 10,000 episodes, rank 1. Videos of every episode, K9D-Sim, the paper "One Look Is All You Need", and the full dataset on Hugging Face.
- **Minor: Paper submitted (5 Dec).** arXiv (cs.RO, cross-listed in cs.AI) and SSRN.
- **Minor: HOS X final HOS-BT score (5 Dec).** 59%, about double HOS 1.5.
- **Minor: Docs and Community folders (5 Dec).**
- **Minor: Alpha-Flux (6 Dec).** Live per-pixel flatness map: flat, slightly not flat, not flat.
- **Minor: S(x) Preview 6 (6 Dec).** Initials menu, Alpha-Flux grades, Yes/No pop-up for a not-flat surface.
- **Minor: Individual models (6 Dec).** Vision AI, Task planner and Error Rebounds AI run on their own, without HOS X.

## Coming next

- **Major: HOS X launch** (December 2026).
- **Major: HOS 2.0** (late January or early February 2027): 4 stepper joints, a stepper gripper, 45 cm reach.
