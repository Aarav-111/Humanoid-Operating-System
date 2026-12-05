# Architecture

HOS uses a language model to plan and engineered skills to act, with a check after every step. Nothing is learned from robot demonstrations.

<p align="center"><img src="../assets/hos-architecture.svg" alt="HOS architecture" width="85%"></p>

## The loop

1. **Scene intake:** a camera sees the work area. On the real robot an overhead webcam and AprilTags give positions; in simulation the robot's own cameras give colour and depth.
2. **Planning (once per task):** the language model reads the task and the first camera frame and writes a plan: the objects to use and the steps.
3. **Grounding (every step):** the robot finds the named objects again from its own cameras, so a moved object is still found.
4. **Skills:** general skills (move, pick, place, open, press) carry out each step.
5. **Checks:** after each step the result is checked. On failure the step is retried or the plan is changed.
6. **Operator review:** on the real robot, the operator can see and approve the plan before motion starts.

## Why this works

A VLA model maps pixels straight to motions it learned from demonstrations, so it fails when objects move. HOS plans once from what it sees and finds the objects again every time, so moving them does not matter. On LIBERO-PRO this design (K9D-v2) scored 93.8%, where VLA models drop to 11% under position changes.

## Parts of the code

| Part | Where |
| --- | --- |
| HOS software for the robot | [Software](../Software) |
| Firmware | [Hardware/Firmware](../Hardware/Firmware) |
| K9D-v2 (LIBERO-PRO) | [Simulation/Virtual/K9D-v2](../Simulation/Virtual/K9D-v2) |
| Paper | [Research](../Research/One_Look_Is_All_You_Need_K9D-v2_LIBERO-PRO.pdf) |
