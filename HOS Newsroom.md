<h1 align="center">HOS Newsroom</h1>

<p align="center"><b>The big HOS news of 2026, newest first.</b><br>Built by Prolabs Robotics, Bengaluru, India.</p>

---

## December 2026

### 🚀 31 December: K9D is COMING. Public release in the first week of January 2027!

<p align="center"><img src="assets/k9d-launch-banner.svg" alt="K9D, a fully 3D robot simulator with an agentic loop" width="100%"></p>

- **K9D Public Use lands in the first week of January 2027.** It is our biggest jump since K5D: from flat to fully 3D, from short moves to whole chores.
- **Introducing the agentic loop:** K9D looks at the table, thinks through the steps on a copy of it, acts, then checks if the step worked. It goes round again and again until the job is done.
- **3D manipulation:** it stacks, sorts, mops and tidies in full 3D, with a real arm shape and real reach.
- **Work from anywhere:** use it wherever you are.
- **No shortcuts:** K5D was told where things are. K9D sees for itself, with two cameras. That is all it gets.
- **Change the scene mid-task:** put something new on the table. K9D is built to spot it and put it away.
- **It checks its own work:** by sight, when the job is done.
- **10 household tasks:** sweeping, mopping, washing utensils, cooking noodles, the washing machine, ironing and folding, sorting clothes, cleaning the bathroom, dusting and tidying up.
- **Almost 500 objects** to work with, in one big library.
- **Better homing:** in our crooked-camera demo, in simulation, K9D cut its hand error from 5.9 mm to 0.2 mm.
- **New G3 gripper:** open, come down, grip. Virtual for now.
- **The goal: go past π1.** We are building K9D for tasks up to **30 minutes long at 90% success**. That is our target, not a result yet. π1's published mark is 6 min 53 s at 50%.

### 🔥 31 December: A4 Astra, our new flagship physical simulator, is releasing soon
- **A4 Astra** is the new flagship of our physical simulator line.
- **It follows K9D**, the way A3-Terra followed K5D: first the virtual simulator, then the physical one.
- More details soon.

### 🚀 22 December: HOS-Pro is HERE. Our biggest breakthrough yet!
- **HOS-Pro is LIVE.** This is the biggest breakthrough ever in HOS and in general-purpose robotics: long, real chores on a robot under ₹3,000, with zero GPUs.
- **It cuts. It folds. It handles long tasks.** And you can change your mind while it works.
- **G2 linear gripper:** opens from 0 to 50 mm. With it, HOS-Pro cuts a real banana with a knife and folds real clothes.
- **Long-Horizon tasks (beta):** one switch splits a long task into small steps, checks each one, and tries a failed step once more at the end.
- **Change the task mid-run:** type or say what should change. The robot stops, plans the rest again and carries on.
- **Pick how it thinks:** Auto, Fast or Thinking, in the sidebar.
- **Safer pickups:** it checks the limit switch on every pickup and press, and stops with "Check limit switch" if something is off.
- **New firmware:** [Shell-Pro.ino](Hardware/Firmware/Shell-Pro.ino) for the G2 gripper, with a self-test that moves nothing.
- **Get it:** [S-Pro-SRC.py](Software/S-Pro-SRC.py), [HOS Pro data files](Software/Data%20Files/HOS%20Pro%20data) and the [HOS-Pro apps](Apps/HOS-Pro) for Mac, Windows and Linux. [Watch the launch video](https://youtu.be/SLbisxgTdQc).
- **Good to know:** in the launch demos a person helped with some steps. HOS-Pro HOS-BT results: 9 of 10 tasks [reported](Benchmarks/HOS-BT/Score-Justification-and-Calculation/HOS-Pro.md), Cooking re-test pending.
- **Next:** HOS 2.0, the robotic arm version.

### 22 December: Our robot gets a name, HOS Cotangent
- **HOS Cotangent** is the name of the robot hardware that HOS-Pro runs on. Older documents called this frame "HOS Shell-x".
- **New hardware documentation, v4.0:** [HOS-Cotangent-Documentation-v4.0.pdf](Hardware/HOS-Cotangent-Documentation-v4.0.pdf). 11 pages, with photos of the real robot.
- **Inside:** the G2 linear gripper, printed parts, bill of materials, wiring and pin map, Shell-Pro v0.52 commands, build steps, a first power-on test and safety notes.
- **New since v3.0:** the G2 gripper on a fourth motor, a limit switch for Z, a joystick, and smoother Z motion.

### 🚨 18 December: HOS Invokes "CODE RED"
- **STATUS: ACTIVE.** For the first time in Prolabs Robotics history, **CODE RED** has been triggered.
- **The spark:** Physical Intelligence just dropped **PI-1**. The bar has moved—and we are not staying behind it.
- **The directive:** Drop the fluff. All engineering, firmware, and research firepower is now locked onto one singular obsession: **crushing PI-1 on real-world physical accuracy**—on a normal laptop, with **zero GPUs**, on hardware under **₹3,000**.
- **Immediate wartime protocol:** Non-stop sprint cycles on Shell-X kinematics, ruthless refinement of the K9D-v2 planner, and relentless daily stress tests on HOS-BT. No shortcuts. No excuses.
- > **"We will NOT STOP until we have beaten PI-1 in terms of physical accuracy."** — **Aarav J.**, Founder & Lead, Prolabs Robotics & Humanoid Operating System

### 18 December: HOS G2 Gripper Releasing Soon
- **Next-gen manipulation:** The **HOS G2 gripper** is moving to a modern linear-actuated architecture, replacing our earlier design with tighter tolerances, smoother force modulation, and higher repeatability.
- **80%+ HOS-BT target:** Combined with HOS X's existing 3D manipulation stack and AprilTag positioning, G2's mechanical precision is projected to push HOS X past **80% on HOS-BT (L2, real hardware)**—up from our launch score of **59%**.
- **Why it matters:** Most failures in real-world L2 tasks come down to slip, backlash, and approach variance rather than planning. G2 closes that hardware gap while staying true to Shell-X's accessible, low-cost build.


### 17 December: HOS X launches
- **HOS X is live: our biggest launch yet.**
- **Fully autonomous:** HOS X is fully LLM-operated. HOS 1.5 needed a human operator alongside the LLM.
- **3D manipulation:** it lifts, grabs, carries and places objects, not just moves them across a table.
- **98x more accurate** at physical tasks.
- **59% on HOS-BT** (L2, real hardware), nearly double HOS 1.5, and higher on every hard task.
- **No GPU:** runs on a normal laptop.
- **Under ₹3,000** to build the robot.
- **New hardware, Shell-X:** our own firmware on Arduino Uno + CNC Shield V3, K9D planner, AprilTag camera positioning, custom precision linear gripper, about 30 cm reach.
- **Zero-shot demos:** every task in the launch videos ran on the first try, with no retakes and no one at the robot.
- **Built-in check:** it checks its own result before it reports a task as done.
- **HOS X Planner:** a live screen showing what the robot sees, plans and does next.
- **Built-in safety:** no hallucinated actions, so you can leave the room while it works.
- Launch post: [prolabsrobotics.substack.com](https://prolabsrobotics.substack.com).

<table>
<tr>
<td align="center" width="50%">
<a href="https://youtu.be/_G6v7ilG_rI"><img src="https://img.youtube.com/vi/_G6v7ilG_rI/hqdefault.jpg" alt="Introducing HOS X" width="100%"></a>
<br><b>Introducing HOS X: Our Biggest Launch Yet</b>
</td>
<td align="center" width="50%">
<a href="https://www.youtube.com/watch?v=bWPOxJvruYs"><img src="https://img.youtube.com/vi/bWPOxJvruYs/hqdefault.jpg" alt="HOS-x Task Demos" width="100%"></a>
<br><b>HOS-x Task Demos</b>
</td>
</tr>
</table>

### 14 December: HOS X launch is coming
- HOS X is getting ready for launch: our biggest launch yet.
- HOS X adds **3D manipulation**.
- HOS X scores **59%** on HOS-BT (L2, real hardware), more than double HOS 1.5 (25.4%).
- Team: Aarav J. (Lead), Siyona C. (Co-Lead), Mathew T. (Systems Engineer).

### 6 December: Independent re-run, newsletter moves to Substack
- We asked the LIBERO team (UT Austin) and the LIBERO-PRO team to re-run the frozen K9D-v2 code themselves, and offered to pay the API cost.
- All eval logs and data are on GitHub in [Benchmarks/LIBERO-PRO](Benchmarks/LIBERO-PRO).
- The HOS newsletter is now weekly on [prolabsrobotics.substack.com](https://prolabsrobotics.substack.com).

### 5 December: K9D-v2 hits 93.8% on LIBERO-PRO
- K9D-v2, the HOS planner and skill system, scored **93.8%** on a full official LIBERO-PRO run: frozen code, fixed seeds, camera-only, one planner.
- Paper "One Look Is All You Need" submitted to arXiv (cs.RO, cross-listed cs.AI).
- No GPU needed: a laptop plus the robot is all it takes.

### 2 December: arXiv endorsement
- The LIBERO-PRO paper got its arXiv endorsement from Xueyang Zhou, first author of LIBERO-PRO.

## November 2026

### 30 November: HOS 1.0 and earlier retired
- HOS 1.0 and older versions no longer get fixes or support. Use HOS 1.5, or HOS X.

### 24 November: HOS-BT benchmark released
- **HOS-BT**, our own physical benchmark, compares HOS models on 10 real household tasks (Hard, Super hard, Near-impossible).
- It replaces Robobench. Scores: [Score-Justification-and-Calculation](Benchmarks/HOS-BT/Score-Justification-and-Calculation).
- HOS X moved to December 2026 to keep quality high. HOS 2.0 set for late January or early February 2027.

### 23 November: Makers Asylum funding and precision gripper
- HOS is now **backed by investor funding from Makers Asylum**.
- The camera-ready gripper uses back EMF readings for positioning: **15x fewer errors** in physical accuracy.
- New IEEE paper on HOS methods coming soon.
- Hiring student interns (robotics and maths): prolabsrobotics@gmail.com.

### 22 November: Shell-X hardware guide
- Shell-X firmware ([Shell_x.ino](Hardware/Firmware/Shell_x.ino)) and the new [HOS-Documentation-v3.0.pdf](Hardware/HOS-Documentation-v3.0.pdf) are out.
- Robot assembly costs under ₹3,000.

### 3 November: HOS newsletter launched
- First issue of the HOS newsletter on feature updates.
- Older virtual simulators (K1, K1.5, K3D, K3.5D) removed.

## October 2026

### 25 October: Hardware docs for open source certification
- Hardware guide v2.5 written for OSHWA certification (CC BY-SA 4.0 docs, CERN-OHL-S-2.0 hardware).

### 21 October: HOS 1.5 benchmarked on HOS-BT
- HOS 1.5 scored **25.4%** on HOS-BT L2 (real hardware).

### 17 to 19 October: MIT License, HOS X preview
- HOS is now under the standard **MIT License**.
- HOS on [Product Hunt](https://www.producthunt.com/products/humanoid-operating-system).
- S(x) preview builds of HOS X (Preview-1 to Preview-3).
- Repo reorganised: Simulation/Virtual and Physical, Hardware/Firmware.

### 11 October: HOS 1.5 released
- Task compilation, S1.5-SRC and Re-execute.
- Demo: [HOS 1.5 task compilation](https://www.youtube.com/watch?v=wpmh6HE-oz8).

## September 2026

### 21 September: HOS 0.9, first public launch
- HOS 0.9 shipped with the S1-SRC app and Shell 0.9 firmware (Arduino Uno + CNC Shield).
- Built up fast through Shell 0.5 to 0.8 and S0.7 / S0.8 in early September.

## August 2026

### 6 August: A2.6-Sol physical simulator
- A2.6-Sol released for the physical robot, after A2.3 and A2.4 in July.
- 29 August: Teach Studio 11 and A3-Terra, a vision-augmented LLM task planner for the gantry.

## June to July 2026

### MMRO benchmark: 99%
- HOS scored **99% on MMRO**, the highest score recorded on the benchmark. Dataset and answers in [Benchmarks/MMRO](Benchmarks/MMRO).
- K5D autonomous agent (observe, reason, plan, execute, replan) launched, with benchmarking tasks added on 5 July.
- A1 and A2 physical simulators created (28 to 30 June).

## April to May 2026

### 7 April: Big HOS update
- New K1, K1.5 and K3D virtual simulators, hardware documentation, and connectors for Arduino, ESP32 and Raspberry Pi.
- 26 to 28 May: K5D testing build and K3.6D.

## January to March 2026

### Robotic arm and Cartesian gantry
- 7 January: HOS Robotic Arm ER 1.0 preview and High Level Planner 1.0 preview.
- 13 to 16 January: Robotic Arm ER 2.0 configs (delta and non-delta).
- 21 February: Cartesian gantry robot simulation with AI integration.
- 7 March: K2 simulator.

---

<p align="center"><b>Next up:</b> K9D (first week of January 2027), then A4 Astra, then HOS 2.0, a 45 cm reach robotic arm on NEMA 17 steppers.</p>
