# HOS History

The major and minor changes in HOS, from the first commit (22 December 2025) to today. Small fixes, typos and file moves are left out. For every change, see the [commits page](https://github.com/Aarav-111/Humanoid-Operating-System/commits/main).

**Major** = a new HOS version, a new benchmark result, or a new hardware platform.
**Minor** = a new feature, tool, document or date change inside a version.

## Versions at a glance

| Version | Released | Status | What it brought |
|---|---|---|---|
| Navigation prototype | 22 Dec 2025 | Replaced | First HOS idea: top-view camera, LLM drives a mobile base |
| ER models and planners | Jan to Feb 2026 | Replaced | Robotic arm ER 0.5 to 2.0, High level planner configs |
| K-series simulators | Mar to Jun 2026 | K5D kept | K1 to K5D virtual simulators, first K9D |
| A-series physical sims | Jun to Aug 2026 | A3-Terra kept | A1, A2, A2.6-Sol, A3-Terra |
| HOS 0.9 | 21 Sep 2026 | Retired 30 Nov 2026 | First public launch |
| HOS 1.0 | 26 Sep 2026 | Retired 30 Nov 2026 | First full release |
| HOS 1.5 | 11 Oct 2026 | Current | Task compilation, S1.5-SRC. HOS-BT: 25.4% |
| HOS X | Dec 2026 | Launching | Real-world applications, S(x)-Src. HOS-BT: 59% |
| HOS Pro | 22 Dec 2026 | Released | HOS X with the G2 gripper and Long-Horizon tasks, S-Pro-SRC |
| K9D-v1 | 30 Nov 2026 | Replaced | Planner and skill system: 88.3% on LIBERO-PRO |
| K9D-v2 | 5 Dec 2026 | Current | 93.8% on LIBERO-PRO, rank 1 |
| HOS 2.0 | Late Jan or early Feb 2027 | Planned | Robotic arm, 45 cm reach, NEMA 17 steppers |

## December 2025

- **Major: HOS begins (22 Dec).** First commit. The idea: an LLM-powered "mind" for humanoid robots, no task-specific training.
- **Major: Navigation prototype (23 Dec).** A top-view camera feed with the robot as a red circle; the LLM drives with one-word commands such as "front".
- **Minor: First simulator game (23 to 25 Dec).** A Python game to test the navigation logic, with screenshots and fullscreen.
- **Minor: Non-Commercial MIT License (23 Dec).**

## January 2026

- **Minor: First 3D prints (6 Jan).** HOS track and robotic arm demo parts (STL).
- **Major: Robotic Arm ER 1.0 and High level planner 1.0 previews (7 Jan).** HOS moves from a mobile base to an arm.
- **Minor: ER model versions (13 to 16 Jan).** Robotic arm ER 0.5, 1.5 and 2.0 (delta and non-delta) configs, High level planner 0.5.

## February 2026

- **Minor: Robotic arm ER 2.0 with a coordinate system (1 Feb).**
- **Major: Cartesian gantry simulation with AI (21 Feb).** The gantry robot design that HOS still uses today (Pro4, Pro5).

## March 2026

- **Minor: K2 simulator (7 Mar).** Later renamed K1, the start of the K-series.

## April 2026

- **Major: K-series and hardware connectors (7 Apr).** K1, K1.5 and K3D simulators, Alpha_Sim UI, universal Arduino, ESP32 and Raspberry Pi connectors, HLP 2.0.

## May 2026

- **Minor: K5D testing and K3.6D (26 to 28 May).**

## June 2026

- **Minor: K3.5D and K5D versions (13 to 20 Jun).** Includes team builds by Siyona Chicker.
- **Major: First K9D (16 Jun).**
- **Major: MMRO benchmark (24 Jun).** HOS (K5D) later scores 99% on MMRO.
- **Major: A1 and A2 physical simulators (28 to 30 Jun).** The first physical-robot control apps.

## July 2026

- **Minor: Benchmarking tasks for K5D (5 Jul).**
- **Minor: A2.3 and A2.4 (14 to 19 Jul).**

## August 2026

- **Minor: A2.6-Sol (6 Aug).** With a usage guide.
- **Major: A3-Terra previews 1 to 6 (9 to 24 Aug).** Cartesian gantry with a vision-guided LLM planner.
- **Major: Error Rebounds AI (12 Aug).** Detects and recovers from errors during a task.
- **Major: Shell firmware begins (19 to 29 Aug).** Shell 0.1, 0.4 and 0.5 for the Arduino, plus S1 software and the first hardware documentation.

## September 2026

- **Minor: Shell 0.6 to 0.9 and S0.7 to S0.9 (8 to 21 Sep).**
- **Major: A3-Terra, the HOS flagship.** Launch video.
- **Major: HOS 0.9 launch (21 Sep).** First public version of HOS.
- **Major: HOS 1.0 (26 to 28 Sep).** S1-SRC software and Shell 1 firmware.

## October 2026

- **Minor: S1.5-SRC preview and Shell 1.5 (3 to 4 Oct).**
- **Minor: HOS-Trigonometry 1.5 hardware docs (8 to 9 Oct).**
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
- **Major: HOS-BT benchmark (24 Nov).** Our own benchmark: 10 real household tasks, L2 tabletop. HOS 1.5 scores 25.4%. Robobench removed. HOS X moves to December 2026.
- **Minor: S(x) Preview 4 (25 Nov).** Limit switch, one-line serial commands, Vision AI once per task, simpler main UI.
- **Minor: Shell-x firmware v0.46 to v0.48 (25 to 30 Nov).** Stepper gripper on the A axis, limit switch, joystick, G+ and G- gripper jog, GZ zero.
- **Minor: External VLA baselines (30 Nov).** HOS-BT compared with pi0.6, GR00T and OpenVLA.
- **Major: HOS 1.0 and earlier retired (30 Nov).**
- **Major: K9D-v1 on LIBERO-PRO (30 Nov).** 88.3% under the official protocol, 10,000 episodes. Code in one file: K9D-v1.py.
- **Minor: S(x) Preview 5 (30 Nov).** HOS X source added.

## December 2026

- **Major: K9D-v2 on LIBERO-PRO (5 Dec).** 93.80% under the full official protocol, 10,000 episodes, rank 1. Videos of every episode, K9D-Sim, the paper "One Look Is All You Need", and the full dataset on Hugging Face.
- **Minor: Paper submitted (5 Dec).** arXiv (cs.RO, cross-listed in cs.AI) and SSRN.
- **Minor: HOS X final HOS-BT score (5 Dec).** 59%, more than double HOS 1.5.
- **Minor: Docs and Community folders (5 Dec).**
- **Minor: Alpha-Flux (6 Dec).** Live per-pixel flatness map: flat, slightly not flat, not flat.
- **Minor: S(x) Preview 6 (6 Dec).** Initials menu, Alpha-Flux grades, Yes/No pop-up for a not-flat surface.
- **Minor: Individual models (6 Dec).** Vision AI, Task planner and Error Rebounds AI run on their own, without HOS X.
- **Minor: S(x) Preview 8 (7 Dec).** Yellow "cannot verify" for tasks that can't be judged, much stronger AprilTag tracking in low light, blurred rounded-corner board view, Interactive mode switch with a gpt-6-luna check before each sub-step and a 100-step guide, voice-style live chat (off by default, switch in Settings), turn system (yaw/roll/pitch, simulator only), and direct left-grip pickups (Y then X, no end adjusting).
- **Minor: S(x) Preview 9 (7 Dec).** Interactive recovery approaches every re-pickup from the left, and the gantry parks on C18 by driving fully down, stopping on the row, then fully left (one side at a time, no rounded corners). Main screen: Teach a Task and ERR Studio moved into "More actions", and a small Simulation switch turns the practice run off.
- **Minor: S(x) Preview 12 (12 Dec).** Includes Previews 10 and 11, which were not published here. The Digital Object Identifier tracks every object live by its colour, so an object is found again after it is covered, moved by hand or taken away. Interactive checks and the final ERR read the board as coordinates instead of photos, and the identifier settles the simple checks without an AI call. Pickups, put-downs and presses re-aim when their object moves. The robot stops if the AprilTag is lost for 2 s or the camera freezes. The AprilTag is still found when a wire, the gripper or a hand covers part of it (partial reader, covered-corner check, saved tag shape and place). Interactive mode accepts IF lines in any format, takes one verdict per condition, and its sub-planner says so when an object is missing or the goal is already met instead of guessing. Every model slot uses gpt-6-luna; Claude can be connected with your own key in Settings, and OpenAI stays the default.
- **Minor: S(x) Preview 14 (15 Dec).** Includes Preview 13 (13 Dec), which had no note here. The live video names each object once, as the task planner lists it, so a cloth's folds and the outline round a pile get no name of their own. A gantry that gets stuck goes round the blocked spot (up to 6 ways); with no way round, the sub-planner plans the rest of the task without the cells it cannot reach, and when there is no other way the robot stops. Brooms and brushes are picked up by their bristles. Interactive mode is off, and its switch moved from the main screen to Settings > ERR. Piles of same-named things are split into separate items, and the final check looks where the plan put each one. Rows count up from the bottom, so A1 is the bottom-left cell. The task planner sends a short core plus only the skills a task needs, so it uses fewer tokens. Presses start at the object's middle and end at the limit switch or the S/joystick button. Recording mode (Cmd+R), full-screen Settings with groups and search, and a gallery of main-view themes. The Alpha 2D Unstacker was removed.
- **Minor: S(x) Preview 15 (16 Dec).** Recordings are smooth: every picture is stored once at its own time (about 40 new pictures a second in a test with a simulated robot), and if the video encoder fails it is started again and the recording goes on. Shadows are cut away from an object's outline. Loading a tool is one press, not a wipe, and a wipe on a plate covers its whole inner base. When no object has the colour a task names, HOS X asks which ones are meant. Object names are checked again before they are reused, separate outlines are never merged, and cloths of one colour that touch are told apart better. New Diffusion model switch (beta): it splits a task into one-object prompts and runs them one after another. The gripper gets more time to lift after a pickup.
- **Minor: HOS X for Windows and Linux (17 Dec).** An installer for Windows and a package for Ubuntu, next to the Mac app. Sx-SRC.py now runs on all three.
- **Minor: S(x)-SRC and the Mac app (17 Dec).** The HOS X script is published as Sx-SRC.py, with a Mac app (DMG). Every object is gripped at the leftmost point of the line halfway between its top and bottom, on that line or just below it. When a task names something that is not on the board, HOS X takes the one look-alike (limes for lemons) and says so, or asks. Without an API key, a button leads to the place to paste it. The practice run shows each action in its own colour and in words.
- **Minor: S-Pro-SRC Preview 3 (21 Dec).** Includes Previews 1 and 2 (20 Dec), which had no note here. HOS Pro, published as S-Pro-SRC, is HOS X for the new G2 gripper: it grips an object's middle row at its rightmost point, moving 0.3 s to the right, coming down, and sliding 0.3 s back to the left with the head down before it grips. Long-Horizon tasks (the Diffusion switch, renamed) split a long task into steps and check each step's plan against the whole task before it runs; in tests with a simulated robot, chains of up to about 10 minutes of robot work were planned right. A model picker in the sidebar offers Auto, Fast and Thinking. The planner moves only the things a task asks for, and reads numbers, "the rest of", "everything but" and emptying a container from the task; look-alike colours, places and "sorry, I mean" corrections are settled without asking. With Fit gripper (a top-bar switch, on by default) the jaws close fully while the task is planned and open to the object's left-to-right width plus 12 mm before each pickup. A gantry that stops moving stops and asks what blocks it; the end of the rails becomes a red no-go area that is kept, and the reach is fixed to columns E to R, rows 4 to 15. After letting go, the gantry waits 10 s before it moves on. The Magnifier shows the picked-up object's width in mm, and Settings has 128 more options in four new tabs.
- **HOS Pro, S-Pro-SRC (22 Dec).** The final version; it replaces the previews. Pickups and presses no longer count the limit switch as touched before the head has gone down: HOS Pro tries again, then stops and shows "Check limit switch". Slicing picks up the knife first, then goes to each cut and presses; it has sliced real bananas on the robot. Each kind of garment has its own fold; underwear goes bottom to top, then full left to full right. A task can be changed while the robot runs, by typing or speaking: it stops, plans the rest again and carries on. Fit gripper was removed.
- **Minor: HOS Pro apps for Mac, Windows and Linux (22 Dec).** HOS Pro as an app, in Apps/HOS-Pro: a Mac app, an installer for Windows and a package for Ubuntu and Debian. Python is included; you only add your own OpenAI API key. The HOS X apps moved to Apps/HOS-x.

## Coming next

- **Major: HOS X launch** (December 2026).
- **Major: HOS 2.0** (late January or early February 2027): 4 stepper joints, a stepper gripper, 45 cm reach.
