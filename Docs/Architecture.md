# Architecture

HOS uses a language model to plan and engineered skills to act, with a check after every step.

1. **Scene intake:** an overhead camera sees the work area; AprilTags give positions.
2. **Planning:** the language model reads the task and the scene once and writes a plan of named objects and steps.
3. **Grounding:** before each step, the robot finds the named objects again from its own camera.
4. **Skills:** general skills (move, pick, place, press) carry out each step on the hardware over USB serial.
5. **Checks:** after each step the result is checked; on failure the step is retried or replanned.
6. **Operator review:** the operator can see and approve the plan before motion starts.

On LIBERO-PRO this design (K9D-v2) scored 93.8% without robot demonstrations or training on LIBERO data. See the [paper](../Research/One_Look_Is_All_You_Need_K9D-v2_LIBERO-PRO.pdf).

<p align="center"><img src="../assets/hos-architecture.svg" alt="HOS architecture" width="85%"></p>
