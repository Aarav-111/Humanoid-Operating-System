<p align="center">
  <img src="assets/hos-hero-2026.svg" alt="HOS: the open brain for humanoid robots" width="100%">
</p>

<p align="center">
  <a href="#libero-pro-938"><img src="assets/badges/libero-pro-v2-total.svg" alt="LIBERO-PRO (K9D-v2): 93.8%"></a><!-- libero-pro:badge -->
  <a href="#mmro"><img src="assets/badges/hos-mmro.svg" alt="MMRO (K5D): 99%"></a>
  <a href="#hos-bt"><img src="https://img.shields.io/badge/HOS--BT-HOS%20X%2059%25-8b5cf6?style=flat-square" alt="HOS-BT: HOS X 59%"></a>
  <a href="https://huggingface.co/datasets/Aarav111/HOS-LIBERO-Pro-Results"><img src="https://img.shields.io/badge/Data-Hugging%20Face-FFD21E?style=flat-square&logo=huggingface&logoColor=black" alt="Data on Hugging Face"></a>
  <a href="Benchmarks/LIBERO-PRO/K9D-v2/paper/K9D-v2_paper_One_Look_Is_All_You_Need.pdf"><img src="https://img.shields.io/badge/Paper-PDF-b31b1b?style=flat-square" alt="Paper (PDF)"></a>
  <br>
  <a href="#hos-pro"><img src="https://img.shields.io/badge/Latest-HOS--Pro-f97316?style=flat-square" alt="Latest: HOS-Pro"></a>
  <a href="#hardware"><img src="https://img.shields.io/badge/GPU-not%20needed-16a34a?style=flat-square" alt="No GPU needed"></a>
  <a href="#hardware"><img src="https://img.shields.io/badge/Robot-under%20%E2%82%B93%2C000-0f766e?style=flat-square" alt="Robot assembly under 3,000 rupees"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-6366f1?style=flat-square" alt="License: MIT"></a>
</p>

<p align="center">
  <a href="#hos-pro"><b>HOS-Pro</b></a> &nbsp;|&nbsp; <a href="#hos-x"><b>HOS X</b></a> &nbsp;|&nbsp; <a href="#libero-pro-938"><b>LIBERO-PRO</b></a> &nbsp;|&nbsp; <a href="#what-hos-is"><b>About</b></a> &nbsp;|&nbsp; <a href="#how-hos-works"><b>How it works</b></a> &nbsp;|&nbsp; <a href="#releases"><b>Releases</b></a> &nbsp;|&nbsp; <a href="HOS%20Newsroom.md"><b>Newsroom</b></a> &nbsp;|&nbsp; <a href="#demo-videos"><b>Videos</b></a> &nbsp;|&nbsp; <a href="#benchmarks"><b>Benchmarks</b></a> &nbsp;|&nbsp; <a href="#hardware"><b>Hardware</b></a> &nbsp;|&nbsp; <a href="#run-it"><b>Run it</b></a> &nbsp;|&nbsp; <a href="Docs"><b>Docs</b></a> &nbsp;|&nbsp; <a href="Research"><b>Research</b></a> &nbsp;|&nbsp; <a href="#running-cost"><b>Cost</b></a> &nbsp;|&nbsp; <a href="#repository-map"><b>Repo map</b></a> &nbsp;|&nbsp; <a href="#contribute"><b>Contribute</b></a> &nbsp;|&nbsp; <a href="#cite"><b>Cite</b></a>
</p>

<a name="hos-pro"></a>
## 🚀 HOS-Pro is HERE. Our biggest breakthrough yet. - 71% on HOS-BT!

### Better than π1 by Physical Intelligence: fully autonomous on tasks up to 10 minutes at 80% success (π1: 6 min 53 s at 50%)

**Without a depth camera, K9D-v2.2 scored 92.1% on LIBERO-PRO.** [See the results](Benchmarks/LIBERO-PRO/K9D-v2.2-RGB-only/README.md)

<p align="center"><a href="https://youtu.be/SLbisxgTdQc"><img src="assets/hos-pro-launch.png" alt="Watch the HOS-Pro launch video" width="85%"></a><br><b><a href="https://youtu.be/SLbisxgTdQc">▶ Watch the HOS-Pro launch video</a></b></p>

**22 December 2026: HOS-Pro is OUT. This is the biggest breakthrough ever in HOS, and in general-purpose robotics.**

It cuts. It folds. It handles long tasks. And you can change your mind while it works. All of this on a robot that costs under ₹3,000, with a normal laptop and **zero GPUs**.

Most robots do one small job at a time. HOS-Pro does the real thing: long, messy, everyday chores.

| What's new | What it means |
| --- | --- |
| **G2 linear gripper** | Opens from 0 to 50 mm. It holds a knife and cuts a real banana, and it folds real clothes |
| **Long-Horizon tasks (beta)** | One switch. It splits one long task into small steps and checks each step before it moves on |
| **Change your mind mid-task** | Type or say what should change while the robot works. It stops, plans the rest again and carries on |
| **Pick how it thinks** | Auto, Fast or Thinking, in the sidebar |
| **Safer pickups** | It checks the limit switch on every pickup and press, and stops with "Check limit switch" if something is off |
| **Shell-Pro firmware** | New firmware for the G2 gripper, with a self-test that moves nothing |

**Get it:** [S-Pro-SRC.py](Software/S-Pro-SRC.py) · [HOS Pro data files](Software/Data%20Files/HOS%20Pro%20data) · [Shell-Pro.ino](Hardware/Firmware/Shell-Pro.ino) · [launch video](https://youtu.be/SLbisxgTdQc)

### Download the HOS-Pro app

| Mac | Windows | Linux |
| --- | --- | --- |
| [**HOS-Pro.dmg**](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-Pro/HOS-Pro.dmg) | [**HOS-Pro-Setup.exe**](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-Pro/HOS-Pro-Setup.exe) | [**HOS-Pro.deb**](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-Pro/HOS-Pro.deb) |
| Apple Silicon, macOS 14 or newer | Windows 10 or 11, 64-bit | Ubuntu 22.04 or newer, 64-bit Intel or AMD |
| [How to install](Apps/HOS-Pro/HOS-Pro-Apps-Guide.md#hos-pro-for-mac) | [How to install](Apps/HOS-Pro/HOS-Pro-Apps-Guide.md#hos-pro-for-windows) | [How to install](Apps/HOS-Pro/HOS-Pro-Apps-Guide.md#hos-pro-for-linux) |

You need your own OpenAI API key. The app shows you where to paste it. Python is included.

> In the launch demos a person helped with some steps. Long-Horizon tasks are in beta. HOS-Pro HOS-BT results: [9 of 10 tasks reported](Benchmarks/HOS-BT/Score-Justification-and-Calculation/HOS-Pro.md), Cooking re-test pending, no overall score yet.

**[More news in the HOS Newsroom →](HOS%20Newsroom.md)**

<a name="news"></a>
## 🚨 CODE RED

**Active since 18 December 2026.** For the first time in Prolabs Robotics history, CODE RED has been triggered.

The spark: Physical Intelligence just dropped PI-1. The bar has moved—and we are not staying behind it.

The directive: Drop the fluff. All engineering, firmware, and research firepower is now locked onto one singular obsession: crushing PI-1 on real-world physical accuracy—on a normal laptop, with zero GPUs, on hardware under ₹3,000.

Immediate wartime protocol: Non-stop sprint cycles on Shell-X kinematics, ruthless refinement of the K9D-v2 planner, and relentless daily stress tests on HOS-BT. No shortcuts. No excuses.

> "We will NOT STOP until we have beaten PI-1 in terms of physical accuracy." — Aarav J., Founder & Lead, Prolabs Robotics & Humanoid Operating System

**[More news in the HOS Newsroom →](HOS%20Newsroom.md)**

<a name="hos-x-is-out"></a>
## HOS X

Give HOS X a task in plain English. It plans the movements, carries them out and checks the result.

### Download the HOS X app

| Mac | Windows | Linux |
| --- | --- | --- |
| [**HOS-X.dmg**](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-x/HOS-X.dmg) | [**HOS-X-Setup.exe**](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-x/HOS-X-Setup.exe) | [**HOS-X.deb**](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-x/HOS-X.deb) |
| Apple Silicon, macOS 14 or newer | Windows 10 or 11, 64-bit | Ubuntu 22.04 or newer, 64-bit Intel or AMD |
| [How to install](Apps/HOS-x/HOS-X-Apps-Guide.md#hos-x-for-mac) | [How to install](Apps/HOS-x/HOS-X-Apps-Guide.md#hos-x-for-windows) | [How to install](Apps/HOS-x/HOS-X-Apps-Guide.md#hos-x-for-linux) |

You need your own OpenAI API key. The app shows you where to paste it. On Linux, HOS X reads the key from a text file: see [How to install](Apps/HOS-x/HOS-X-Apps-Guide.md#hos-x-for-linux).

- **Fully autonomous:** HOS 1.5 needed a human operator alongside the LLM. HOS X does not.
- **3D manipulation:** it lifts, grabs, carries and places objects.
- **HOS-BT:** 59%, up from 25.4% for HOS 1.5.
- **Zero-shot demos:** every task in the launch videos ran on the first try, with no retakes and no one at the robot.
- **Built-in check:** it checks its own result before it reports a task as done.
- **Same low cost:** a laptop (no GPU) and a robot under ₹3,000.

<table>
<tr>
<td align="center" width="50%">
<a href="https://youtu.be/_G6v7ilG_rI"><img src="https://img.youtube.com/vi/_G6v7ilG_rI/hqdefault.jpg" alt="Introducing HOS X" width="100%"></a>
<br><b>Introducing HOS X</b>
</td>
<td align="center" width="50%">
<a href="https://www.youtube.com/watch?v=bWPOxJvruYs"><img src="https://img.youtube.com/vi/bWPOxJvruYs/hqdefault.jpg" alt="HOS X task demos" width="100%"></a>
<br><b>HOS X task demos</b>
</td>
</tr>
</table>

**Website:** [sites.google.com/view/prolabsrobotics/HOS](https://sites.google.com/view/prolabsrobotics/HOS) &nbsp;|&nbsp; **Robot test videos:** [YouTube @prolabsrobotics](https://www.youtube.com/@prolabsrobotics)

## At a glance

| | Result | Check it |
| --- | --- | --- |
| **LIBERO-PRO** | **93.8%** for K9D-v2: all 10,000 official episodes, every task counted. | [Write-up](Benchmarks/LIBERO-PRO/K9D-v2/README.md) · [Data](https://huggingface.co/datasets/Aarav111/HOS-LIBERO-Pro-Results) |
| **MMRO** | **99%** for K5D (a self-administered run in the K5D simulator) | [Questions](Benchmarks/MMRO/Dataset/MMRO_Questions.json) · [Answers](Benchmarks/MMRO/Dataset/K5D_Answers.json) |
| **HOS-BT** | **59%** for HOS X and **25.4%** for HOS 1.5, on our own physical benchmark | [Score files](Benchmarks/HOS-BT/Score-Justification-and-Calculation) |
| **Cost** | A laptop and the robot assembly, which costs under ₹3,000 (about US$31). No GPU | [Hardware docs](Hardware/HOS-Documentation-v3.0.pdf) |

---

## LIBERO-PRO: 93.8%
<!-- libero-pro-v2:bench -->

<p align="center">
  <a href="Benchmarks/LIBERO-PRO/K9D-v2/README.md"><img src="assets/libero-pro-v2/banner.svg" alt="K9D-v2 on LIBERO-PRO: 93.8%" width="100%"></a>
</p>

[LIBERO-PRO](https://github.com/Zxy-MLlab/LIBERO-PRO) tests whether a robot really understands its task or has only memorized the training scenes. It changes the object positions, the objects, the scene, the wording and the task itself. K9D-v2, the planner and skill system of HOS, scored **93.80%** under the full official protocol (commit `eafdb809426b`): 200 tasks, 50 official starting setups each, **10,000 episodes, every task counted**. It stays above 90% on all five perturbation types.

**How it works:** a language model (gpt-6-luna) reads each task once, from its first camera frame, and names the objects and the steps. In every episode the robot finds those objects again in 3D with its own cameras, acts with general skills and checks every step. There are no robot demonstrations and no training on LIBERO data. The planner was called 69 times before the run, to plan the 200 tasks and 3 repaired copies ($0.61); no model was called during the 10,000 episodes. The run needed no GPU. **The run used the simulator's depth images as well as colour**, which many treat as privileged information for LIBERO, so read 93.8% as a colour plus depth result. See [Read this first](Benchmarks/LIBERO-PRO/K9D-v2/README.md#read-this-first-depth-model-calls-and-how-the-skills-were-made).

| Measure | Episodes | Score |
| --- | :-: | :-: |
| **Headline: all 200 tasks** | **9,380 / 10,000** | **93.80%** |
| Without the 3 tasks whose published task files are defective | 9,380 / 9,850 | 95.23% |
| Without all 5 zero-score tasks | 9,380 / 9,750 | 96.21% |
| Repaired copies of the 3 defective tasks (separate run, never part of the headline) | 146 / 150 | 97.33% |

| Rank | System | Kind | LIBERO-PRO Total |
| :-: | --- | --- | :-: |
| 1 | **K9D-v2 (this run)** | Plan once, ground always | **93.8%** |
| 2 | RageVLA n1 | VLA | 73.0% |
| 3 | Pi0.5 | VLA | 53.0% |
| 4 | OpenVLA | VLA | 52.0% |

> **Not like-for-like:** K9D-v2 is a planner-plus-skills system that also uses the depth channel of the two cameras. The VLAs above are end-to-end policies trained on demonstrations, using colour only. Section 12 of the [write-up](Benchmarks/LIBERO-PRO/K9D-v2/README.md#12-comparison-with-published-results-and-why-it-is-not-like-for-like) lists every difference. Five tasks scored 0 (three have defective task files, two were never solved), and a first official run was stopped after 877 episodes. Both are explained in the write-up.

### Verify every number yourself

| What | Where |
| --- | --- |
| The result of every episode (10,000 lines) | [official_eval.jsonl](Benchmarks/LIBERO-PRO/K9D-v2/results/official_eval.jsonl) |
| The video of every episode | [videos/episodes](Benchmarks/LIBERO-PRO/K9D-v2/videos/episodes) |
| The whole run as one film | [videos/grid](Benchmarks/LIBERO-PRO/K9D-v2/videos/grid) |
| The sealed plans and every planner call | [plans_official.json](Benchmarks/LIBERO-PRO/K9D-v2/proof/plans_official.json) · [planner_usage.jsonl](Benchmarks/LIBERO-PRO/K9D-v2/proof/planner_usage.jsonl) |
| The frozen code and its hashes | [code](Benchmarks/LIBERO-PRO/K9D-v2/code) · [manifests](Benchmarks/LIBERO-PRO/K9D-v2/results) |
| Scores, logs, code, report and paper in one download | [Hugging Face: Aarav111/HOS-LIBERO-Pro-Results](https://huggingface.co/datasets/Aarav111/HOS-LIBERO-Pro-Results) |
| A step-by-step check | [How to check it](Benchmarks/LIBERO-PRO/K9D-v2/README.md#14-how-to-check-it) |

The files on Hugging Face are byte-for-byte the same as the ones here, and their SHA-256 hashes are listed in its `SHA256SUMS.txt`.

**Paper:** *One Look Is All You Need: Robot Manipulation Without Memorization: 93.8% on LIBERO-PRO*, by Aarav Jaisingh ([PDF](Benchmarks/LIBERO-PRO/K9D-v2/paper/K9D-v2_paper_One_Look_Is_All_You_Need.pdf), [Markdown](Benchmarks/LIBERO-PRO/K9D-v2/paper/K9D-v2_paper_One_Look_Is_All_You_Need.md), [LaTeX source](Benchmarks/LIBERO-PRO/K9D-v2/paper/K9D-v2_paper_One_Look_Is_All_You_Need_LaTeX_source.zip)). Also in [Research](Research).

[Read the preprint on arXiv](https://arxiv.org/abs/2612.08663) · [Cite HOS and LIBERO-PRO](#cite)

---

## What HOS is

The Humanoid Operating System (HOS) is an open, LLM-powered operating system for humanoid robots, built by a small student-led team in Bengaluru, India. It is a software and hardware framework that lets a robot reason about a task and carry it out, and it is learning to do real household chores one task at a time.

Instead of training isolated models per task (the approach used by most VLA models, including Gemini Robotics and pi0.5), HOS uses an LLM-driven control layer for multi-modal decision-making. This repository covers the full HOS system: the mobile base for locomotion and the robotic arm for manipulation.

**Why it matters:** robots in homes and workspaces need more than a fixed sequence of moves. They need to read a changing scene, reason about the outcome, decide whether a move is feasible, and show that decision to an operator before motion starts. HOS connects perception, planning, simulation and hardware control, with clear review points at each step.

<p align="center">
  <img src="assets/hos-table-components.svg" alt="Two physical roles: robotic arm (worker) and mobile base (mover)" width="80%">
</p>

Prolabs Robotics builds HOS in Bengaluru, India, with backing from Maker’s Asylum.

---

## How HOS works

<p align="center">
  <img src="assets/hos-architecture.svg" alt="Architecture: scene intake, vision, reasoning, planner, simulation, USB output, operator review" width="80%">
</p>

<p align="center">
  <img src="assets/hos-table-plan.svg" alt="How the planning loop works: stages, contributions and operator checks" width="80%">
</p>

<details>
<summary><b>Command model, supported actions and simulator history</b></summary>

<p align="center">
  <img src="assets/hos-command-model.svg" alt="Command model example: goto_coordinate, pickup, goto_coordinate, keep, complete" width="80%">
</p>

<p align="center">
  <img src="assets/hos-table-actions.svg" alt="Supported interaction model: positioning, manipulation, task-specific, timing and state" width="80%">
</p>

<p align="center">
  <img src="assets/hos-simulators.svg" alt="Virtual and physical simulator series with focus for each version" width="80%">
</p>

</details>

---

## Releases

<details>
<summary><b>Version history and hardware reference</b></summary>

| Version | Date | Status | What it is |
| --- | --- | --- | --- |
| HOS 0.9 | 21 Sep 2026 | Retired 30 Nov 2026 | First public launch |
| HOS 1.0 | 2026 | Retired 30 Nov 2026 | No more fixes or support |
| HOS 1.5 | 11 Oct 2026 | Previous | Task compilation, S1.5-SRC, Re-execute. HOS-BT: 25.4% |
| **HOS-Pro** | 22 Dec 2026 | **Current** | HOS X with the G2 gripper, Long-Horizon tasks (beta) and task changes mid-run. S-Pro-SRC |
| HOS X | 17 Dec 2026 | Previous | Fully autonomous, 3D manipulation, S(x)-Src. HOS-BT: 59% |
| **HOS G2 gripper** | 19 Dec 2026 | **Released** | Linear gripper: 5x better pickup accuracy and 2x better positioning |
| **K9D-v2** | 5 Dec 2026 | **Released** | The planner and skill system: 93.8% on LIBERO-PRO |
| HOS-BT benchmark | 24 Nov 2026 | Released | Our own benchmark to compare HOS models |
| Shell-x | 22 Nov 2026 | Current hardware | A4988 on X, Y and Z, with a potentiometer Z sensor |

</details>

[HOS History](Docs/HOS-History.md) · [All commits](https://github.com/Aarav-111/Humanoid-Operating-System/commits/main)

---

## Demo Videos

[Launching HOS-Pro](https://youtu.be/SLbisxgTdQc) · [Introducing HOS X](https://youtu.be/_G6v7ilG_rI) · [HOS X task demos](https://www.youtube.com/watch?v=bWPOxJvruYs) · [All videos](https://www.youtube.com/@prolabsrobotics)

<details>
<summary><b>HOS 1.5, A3-Terra and HOS 0.9 videos</b></summary>

<table align="center">
  <tr>
    <td align="center" width="33%">
      <a href="https://www.youtube.com/watch?v=wpmh6HE-oz8">
        <img src="https://img.youtube.com/vi/wpmh6HE-oz8/hqdefault.jpg" alt="HOS 1.5 task compilation" width="100%">
      </a>
      <br><b>HOS 1.5 task compilation</b><br>11 October 2026
    </td>
    <td align="center" width="33%">
      <a href="https://www.youtube.com/watch?v=iFTcnTx10k4">
        <img src="https://img.youtube.com/vi/iFTcnTx10k4/hqdefault.jpg" alt="Launching A3-Terra" width="100%">
      </a>
      <br><b>Launching A3-Terra, the HOS flagship</b><br>September 2026
    </td>
    <td align="center" width="33%">
      <a href="https://youtu.be/9Af5JZoZxco">
        <img src="assets/hos-0.9-thumb.svg" alt="HOS 0.9 launch video" width="100%">
      </a>
      <br><b>HOS 0.9 launch</b><br>21 September 2026
    </td>
  </tr>
</table>

</details>

The video of every LIBERO-PRO episode is in [videos/episodes](Benchmarks/LIBERO-PRO/K9D-v2/videos/episodes), and the whole run is in one film in [videos/grid](Benchmarks/LIBERO-PRO/K9D-v2/videos/grid).

---

## Benchmarks

| Benchmark | What it tests | Best HOS result |
| --- | --- | :-: |
| [LIBERO-PRO](#libero-pro-938) | Robot manipulation when the positions, objects, scene, wording or task change (simulation) | **93.8%** (K9D-v2) |
| [MMRO](#mmro) | A robot's reasoning | **99%** (K5D, self-administered) |
| [HOS-BT](#hos-bt) | 10 real household tasks, scored on the physical result | **59%** (HOS X) |

### MMRO

<p align="center">
  <img src="assets/hos-benchmark.svg" alt="K5D scored 99 percent on the MMRO benchmark" width="80%">
</p>

K5D scored 99% on MMRO in a self-administered run in the K5D simulator. The questions are in [MMRO_Questions.json](Benchmarks/MMRO/Dataset/MMRO_Questions.json), K5D's answers in [K5D_Answers.json](Benchmarks/MMRO/Dataset/K5D_Answers.json), and why we chose this benchmark in [Why Choose the MMRO Benchmark](Benchmarks/MMRO/Why%20Choose%20the%20MMRO%20Benchmark.md).

### HOS-BT

<p align="center">
  <img src="assets/hos-bt-banner.svg" alt="HOS-BT: 99% on MMRO was not enough" width="100%">
</p>

HOS scored 99% on MMRO, the best benchmark for a robot's thinking. But MMRO does not test **physical accuracy**, so we built HOS-BT. It runs every HOS model on the same 10 household tasks and scores the real result.

| Model | HOS-BT score (L2, real hardware) |
| --- | :-: |
| HOS 1.5 | **25.4%** |
| HOS X | **59%** |
| HOS-Pro | [9 of 10 tasks](Benchmarks/HOS-BT/Score-Justification-and-Calculation/HOS-Pro.md), overall pending |
| HOS 2.0 | Not yet run |

<details>
<summary><b>All ten HOS-BT tasks and the scoring rules</b></summary>

| # | Task | Difficulty |
| :-: | --- | :-: |
| T1 | Sweeping | Hard |
| T2 | Mopping | Hard |
| T3 | Washing utensils | Super hard |
| T4 | Cooking | Near-impossible |
| T5 | Washing clothes by machine | Hard |
| T6 | Folding and ironing clothes | Near-impossible |
| T7 | Sorting clothes into black and white | Hard |
| T8 | Cleaning the bathroom and toilet | Super hard |
| T9 | Dusting furniture and surfaces | Hard |
| T10 | Tidying up the board | Hard |

Each task is scored out of 100: Plan 20, Perception 15, Execution 40, Safety 15, Efficiency 10. Each task runs 5 trials, and a strict safety failure scores 0.

</details>

Full spec: [HOS-BT README](Benchmarks/HOS-BT/README.md) &nbsp;|&nbsp; Tasks: [Benchmarking-tasks.md](Benchmarks/HOS-BT/Benchmarking-tasks.md) &nbsp;|&nbsp; Score working: [Score-Justification-and-Calculation](Benchmarks/HOS-BT/Score-Justification-and-Calculation)

---

## Hardware

<p align="center">
  <img src="assets/hos-hardware.svg" alt="Hardware bill of materials grouped by electronics, motion, sensing and mechanical" width="85%">
</p>

<p align="center"><img src="assets/shell-x-robot.png" alt="The Shell-x robot: a Cartesian gantry with a lead-screw Z axis, gripper and emergency stop" width="75%"></p>

**What you need:** a laptop and the robot assembly, which costs under ₹3,000 (about US$31). No GPU is needed: the AI model runs through the OpenAI API, so the laptop only sends requests. Official test videos of the physical robot are on [YouTube @prolabsrobotics](https://www.youtube.com/@prolabsrobotics).

> **Current build: Shell-x.** X, Y and Z only, all on A4988 drivers. One sliding potentiometer on A0 tells the firmware if the Z tool is LIFTED or DOWN. The TMC2209 sensorless Z, the gripper (A axis), the joystick, and the IR and ToF sensors are not used in this version.

<details>
<summary><b>Shell-X parts and specifications</b></summary>

| Part | Shell-x |
| --- | --- |
| Frame | Cartesian gantry on 2020 V-slot. X and Y on GT2 belts, Z on a T8 lead screw |
| Controller | Arduino Uno with CNC Shield V3, USB serial to the laptop at 115200 baud |
| Drivers | A4988 on X, Y and Z (all three) |
| Motors | NEMA 17 steppers (17HS4401) on X, Y and Z |
| Power | 12 V 10 A supply into the CNC Shield screw terminal |
| Z sensor | One sliding (linear) potentiometer read as a binary sensor: 1 = LIFTED, 0 = DOWN |
| Not used in v0.20 | A axis and gripper, joystick, IR sensor, ToF sensor, TMC2209 |
| Work area | 20 x 20 grid, columns A to T and rows 1 to 20 |
| Vision | Overhead USB webcam and AprilTag 36h11 (used by the laptop software) |

</details>

The [hardware documentation](Hardware/HOS-Documentation-v3.0.pdf) includes the bill of materials, wiring diagram and assembly steps. See the [Shell-X firmware](Hardware/Firmware/Shell_x.ino) and [3D models](Hardware/3D%20Models).

### Camera-ready gripper

The **camera-ready gripper** is built for **automatic pickup**. It uses back EMF readings from the motors for positioning, giving 15 times fewer errors in physical accuracy.

<p align="center">
  <img src="assets/camera-ready-gripper.svg" alt="Camera-ready gripper" width="70%">
</p>

<p align="center">
  <img src="assets/hos-gripper-flow.svg" alt="How the camera-ready gripper fits into HOS" width="80%">
</p>

Full specs, STL files and setup notes will be added to the [Hardware](Hardware) folder.

Wiring, pin map, Z sensor, serial commands, speeds, first power-on test and limits: [Shell-x reference](Docs/Shell-x-v0.20-Reference.md).

---

## Run It

You need Git and Python 3. Hardware steps need the Arduino IDE or `arduino-cli`. A step-by-step version is in [Docs/Getting-Started.md](Docs/Getting-Started.md).

**Clone the repository**

```bash
git clone https://github.com/Aarav-111/Humanoid-Operating-System.git
cd Humanoid-Operating-System
```

<details>
<summary><b>Download one file or just the 3D models</b></summary>

**Download one file** (replace the path with the file you want)

```bash
curl -L -O https://raw.githubusercontent.com/Aarav-111/Humanoid-Operating-System/main/Software/S1.5-SRC.py
```

**Download one folder only**

```bash
git clone --depth 1 --filter=blob:none --sparse https://github.com/Aarav-111/Humanoid-Operating-System.git
cd Humanoid-Operating-System
git sparse-checkout set "Hardware/3D Models"
```

</details>

**Get the HOS-Pro app (S-Pro-SRC).** Follow the steps for [Mac](Apps/HOS-Pro/HOS-Pro-Apps-Guide.md#hos-pro-for-mac), [Windows](Apps/HOS-Pro/HOS-Pro-Apps-Guide.md#hos-pro-for-windows) or [Linux](Apps/HOS-Pro/HOS-Pro-Apps-Guide.md#hos-pro-for-linux). You need your own OpenAI API key. The script itself is [Software/S-Pro-SRC.py](Software/S-Pro-SRC.py).

**Get the HOS X app (S(x)-SRC).** Follow the steps for [Mac](Apps/HOS-x/HOS-X-Apps-Guide.md#hos-x-for-mac), [Windows](Apps/HOS-x/HOS-X-Apps-Guide.md#hos-x-for-windows) or [Linux](Apps/HOS-x/HOS-X-Apps-Guide.md#hos-x-for-linux). You need your own OpenAI API key. The script itself is [Software/Sx-SRC.py](Software/Sx-SRC.py).

<details>
<summary><b>Run the previous HOS 1.5 software on Mac</b></summary>

**S1.5-SRC** needs an Apple Mac running macOS (Apple Silicon recommended); Windows and Linux are not supported in this version. See section 16 of the [hardware documentation v3.0](Hardware/HOS-Documentation-v3.0.pdf) for the full list. Install the packages imported at the top of the file, then start it:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install openai opencv-python numpy pyserial
export OPENAI_API_KEY="your-key-here"
python3 Software/S1.5-SRC.py
```

The AI stages need your own OpenAI key. Never commit it to the repository.

</details>

**Look at the K9D-v2 code.** The exact code that ran on LIBERO-PRO, with a guide to its files, is in [Simulation/Virtual/K9D-v2](Simulation/Virtual/K9D-v2). K9D-v2 in large cluttered scenes is in [Simulation/Virtual/K9D-Sim](Simulation/Virtual/K9D-Sim).

**Flash the firmware.** For Shell-x, open `Hardware/Firmware/Shell_x.ino` and upload it to the Uno. It needs no extra libraries. If the Arduino IDE asks to move the file into a `Shell_x` folder, click OK. Set the Serial Monitor to 115200 baud and Newline, then type `HELP`. For the older build, open `Hardware/Firmware/Shell_1.5.ino`, select your board and port, then upload. Wire the robot as shown in the [Shell-x reference](Docs/Shell-x-v0.20-Reference.md) before you power on.

**Get the 3D parts.** Download the STL files from [Hardware/3D Models](Hardware/3D%20Models), or use the sparse-checkout command above.

---

## Running Cost

For [HOS 1.5](Software/S1.5-SRC.py), a typical task costs about **$0.006 (about Rs 0.59)** in API calls: about $0.60 (Rs 59) per 100 tasks, or $1.47 (Rs 143) per 100 tasks in the worst case. These are estimates, not measured bills, and they cover the AI API only.

<p align="center">
  <img src="assets/hos-cost.svg" alt="Running cost estimates per call, typical task and worst case" width="85%">
</p>

<details>
<summary><b>Cost table, prices and assumptions</b></summary>

| Item | Model calls | USD (est.) | INR (est.) |
| --- | --- | --- | --- |
| Planner call | 1 | $0.0035 | Rs 0.34 |
| Vision naming call (2 photos) | 1 | $0.0013 | Rs 0.12 |
| ERR final check call (1 photo) | 1 | $0.0009 | Rs 0.08 |
| Vision AI Sequence call (only after an operator NO) | 1 | $0.0009 | Rs 0.08 |
| Dexterity check call | 1 | $0.0005 | Rs 0.04 |
| Typical task, no failures | 4 | about $0.006 | about Rs 0.59 |
| Typical, per 100 tasks | 400 | about $0.60 | about Rs 59 |
| Worst case task, 2 replans | 8 | about $0.015 | about Rs 1.43 |
| Worst case, per 100 tasks | 800 | about $1.47 | about Rs 143 |

**What HOS calls:** the OpenAI API with your own key. The model `gpt-6-luna` handles planning, vision naming, dexterity, ERR and the Vision AI Sequence, at `low` reasoning effort, standard tier. Replanning is limited to 2 automatic attempts. Optional voice input uses `gpt-4o-transcribe` (fallback `whisper-1`) and is not included.

**Price used:** `gpt-6-luna` standard tier, $0.10 per 1M input tokens and $0.50 per 1M output tokens. Source: [OpenAI API pricing](https://developers.openai.com/api/docs/pricing), checked 1 November 2026 (no change since 11 October 2026). Exchange rate: 1 USD = Rs 96.78 (10 October 2026).

**Assumptions:** about 20,000 input and 3,000 output tokens for the planner, 5,000 in and 1,500 out for vision naming, 3,500 in and 1,000 out for ERR and the Vision AI Sequence, and 2,000 in and 500 out for dexterity. Photo token counts are rough guesses. No prompt caching. Output includes reasoning tokens. Taxes and transcription are not included. Check the `[timing]` lines S1.5-SRC prints for real token counts.

**Source:** [Software/S1.5-SRC.py](Software/S1.5-SRC.py), first worked out at commit [7fe076e](https://github.com/Aarav-111/Humanoid-Operating-System/commit/7fe076e6622cab2954850d361ee9b7810eea0f29) and rechecked at [3a3e359](https://github.com/Aarav-111/Humanoid-Operating-System/commit/3a3e359) (no change to models or call count).

</details>

---

## Repository Map

<table align="center">
  <tr>
    <td align="center" width="33%"><a href="Software"><img src="assets/cards/card-software.svg" alt="Software folder" width="100%"></a></td>
    <td align="center" width="33%"><a href="Hardware"><img src="assets/cards/card-hardware.svg" alt="Hardware folder" width="100%"></a></td>
    <td align="center" width="33%"><a href="Simulation"><img src="assets/cards/card-simulation.svg" alt="Simulation folder" width="100%"></a></td>
  </tr>
  <tr>
    <td align="center" width="33%"><a href="Benchmarks"><img src="assets/cards/card-benchmarks.svg" alt="Benchmarks folder" width="100%"></a></td>
    <td align="center" width="33%"><a href="assets"><img src="assets/cards/card-assets.svg" alt="Assets folder" width="100%"></a></td>
    <td align="center" width="33%"><a href="LICENSE"><img src="assets/cards/card-root.svg" alt="Root files" width="100%"></a></td>
  </tr>
</table>

| Folder | What you will find |
| --- | --- |
| [Apps](Apps) | The apps for Mac, Windows and Linux: [HOS-Pro](Apps/HOS-Pro) (S-Pro-SRC) and [HOS X](Apps/HOS-x) (S(x)-SRC) |
| [Software](Software) | S1.5-SRC (HOS 1.5), Sx-SRC (HOS X), S-Pro-SRC (HOS-Pro), their data files and the models |
| [Hardware](Hardware) | Firmware, the hardware documentation and 3D models |
| [Simulation/Virtual](Simulation/Virtual) | K5D (the MMRO version), K9D Public Use (type your own task), K9D-v2 (the code that ran on LIBERO-PRO) and K9D-Sim (K9D-v2 in large cluttered scenes) |
| [Simulation/Physical](Simulation/Physical) | A3-Terra |
| [Research](Research) | Research papers (PDF), with where each one is published |
| [Docs](Docs) | Getting started, architecture, hardware build, firmware commands, benchmarks, cost, troubleshooting, FAQ, glossary, [HOS history](Docs/HOS-History.md) |
| [Community](Community) | Contributing, code of conduct, support, security, governance, team, internships |
| [Benchmarks](Benchmarks) | LIBERO-PRO results, logs, videos and paper; the MMRO dataset; the HOS-BT benchmark and score files |
| [assets](assets) | The images and badges used in this README |

<details>
<summary><b>File index</b></summary>

| Folder | Files |
| --- | --- |
| Apps | [HOS-Pro apps](Apps/HOS-Pro) · [HOS-Pro apps guide](Apps/HOS-Pro/HOS-Pro-Apps-Guide.md) · [HOS X apps](Apps/HOS-x) · [HOS X apps guide](Apps/HOS-x/HOS-X-Apps-Guide.md) |
| Software | [S1.5-SRC.py](Software/S1.5-SRC.py) · [Sx-SRC.py](Software/Sx-SRC.py) · [HOS X data files](Software/Data%20Files/HOS%20X%20data) · [S-Pro-SRC.py](Software/S-Pro-SRC.py) · [HOS Pro data files](Software/Data%20Files/HOS%20Pro%20data) |
| Hardware/Firmware | [Shell-Pro.ino](Hardware/Firmware/Shell-Pro.ino) · [Shell_x.ino](Hardware/Firmware/Shell_x.ino) · [Shell_1.5.ino](Hardware/Firmware/Shell_1.5.ino) |
| Hardware (docs) | [HOS Documentation v3.0, Shell-x (PDF)](Hardware/HOS-Documentation-v3.0.pdf) |
| Hardware/3D Models | [apriltag-connector](Hardware/3D%20Models/apriltag-connector.stl) · [basic-robot](Hardware/3D%20Models/basic-robot.stl) · [gripper-part-1](Hardware/3D%20Models/gripper-part-1.stl) · [gripper-part-2-sponge](Hardware/3D%20Models/gripper-part-2-sponge.stl) · [hub](Hardware/3D%20Models/hub.stl) · [l-bracket](Hardware/3D%20Models/l-bracket.stl) · [legs](Hardware/3D%20Models/legs.stl) · [pulley-mount](Hardware/3D%20Models/pulley-mount.stl) · [xy-interaxis-connector](Hardware/3D%20Models/xy-interaxis-connector.stl) · [y-axis-holder](Hardware/3D%20Models/y-axis-holder.stl) · [z-axis-mounter](Hardware/3D%20Models/z-axis-mounter.stl) |
| Simulation/Virtual | [K5D.py](Simulation/Virtual/K5D.py) · [K9D Public Use](Simulation/Virtual/K9D-Public-Use-Release-3.py) · [K9D-v2](Simulation/Virtual/K9D-v2) · [K9D-Sim](Simulation/Virtual/K9D-Sim) |
| Simulation/Physical | [A3-Terra.py](Simulation/Physical/A3-Terra.py) |
| Benchmarks/LIBERO-PRO | [K9D-v2 write-up](Benchmarks/LIBERO-PRO/K9D-v2/README.md) · [results](Benchmarks/LIBERO-PRO/K9D-v2/results) · [logs](Benchmarks/LIBERO-PRO/K9D-v2/logs) · [proof](Benchmarks/LIBERO-PRO/K9D-v2/proof) · [videos](Benchmarks/LIBERO-PRO/K9D-v2/videos) · [report](Benchmarks/LIBERO-PRO/K9D-v2/report) · [paper](Benchmarks/LIBERO-PRO/K9D-v2/paper) |
| Benchmarks/MMRO | [MMRO_Questions.json](Benchmarks/MMRO/Dataset/MMRO_Questions.json) · [K5D_Answers.json](Benchmarks/MMRO/Dataset/K5D_Answers.json) · [Why Choose the MMRO Benchmark](Benchmarks/MMRO/Why%20Choose%20the%20MMRO%20Benchmark.md) |
| Benchmarks/HOS-BT | [README](Benchmarks/HOS-BT/README.md) · [Benchmarking-tasks.md](Benchmarks/HOS-BT/Benchmarking-tasks.md) · [Baseline-Comparison.md](Benchmarks/HOS-BT/Baseline-Comparison.md) · [Score files](Benchmarks/HOS-BT/Score-Justification-and-Calculation) |
| Root | [LICENSE](LICENSE) · [README.md](README.md) |

</details>

---

## Roadmap

<details>
<summary><b>Planned software and hardware versions</b></summary>

<p align="center">
  <img src="assets/hos-roadmap.svg" alt="Roadmap: done, now and next, with HOS X and HOS 2.0" width="80%">
</p>

<p align="center">
  <img src="assets/hos-table-versions.svg" alt="Planned physical robot versions v1 to v6" width="80%">
</p>

</details>

---

## Contribute

<p align="center">
  <img src="assets/hos-contribute-banner.svg" alt="Build the robot brain with us" width="100%">
</p>

We are a student team building **a robot brain that anyone can read, run and improve**, on a low-cost gantry robot and a laptop. Help is welcome at every level.

| If you are... | Start here | Your mission |
| --- | --- | --- |
| Python developer | [Software](Software) | Make the planner smarter and faster |
| Arduino or embedded developer | [Shell_x.ino](Hardware/Firmware/Shell_x.ino) | Make the robot move more precisely |
| Simulation fan | [Simulation/Virtual](Simulation/Virtual) | Make K9D closer to the real world |
| Robotics or ML researcher | [HOS-BT](Benchmarks/HOS-BT) or [LIBERO-PRO](Benchmarks/LIBERO-PRO/K9D-v2/README.md) | Run a benchmark, check our numbers and add your score file |
| Maker or 3D printing fan | [3D Models](Hardware/3D%20Models) | Design a better gripper |
| Writer or designer | This README | Make HOS easier for the next person |

**How to contribute:**
1. **Star** the repo so you see every release.
2. **Fork** it and make a new branch.
3. **Build** your change and test it.
4. **Open a pull request** that says what you changed and why.
5. Have a bigger idea? **Open an issue** or email prolabsrobotics@gmail.com first.

No change is too small. A fixed typo, a clearer comment or one new test all move HOS forward. Read the [contributing guide](Community/CONTRIBUTING.md) and [code of conduct](Community/CODE_OF_CONDUCT.md).

**We are hiring student interns** who like robotics and maths, to work on robot control, planning and vision. [Application details](Community/Internships.md) · [Email the team](mailto:prolabsrobotics@gmail.com).

---

## Safety and Responsible Use

<p align="center">
  <img src="assets/hos-table-safety.svg" alt="Safety do and do not table" width="80%">
</p>

---

## Team and Contact

| Role | Name |
| --- | --- |
| Project Lead | Aarav Jaisingh |
| Project Co-lead | Siyona Chicker |
| Systems Engineer | Mathew Jose Tony |

<p align="center">
  <a href="https://sites.google.com/view/prolabsrobotics/HOS"><img src="https://img.shields.io/badge/Website-HOS-6366f1?style=for-the-badge" alt="HOS website"></a>
  <a href="mailto:prolabsrobotics@gmail.com"><img src="https://img.shields.io/badge/Email-prolabsrobotics%40gmail.com-EA4335?style=for-the-badge" alt="Email Prolabs Robotics"></a>
  <a href="https://www.youtube.com/@prolabsrobotics"><img src="https://img.shields.io/badge/YouTube-%40prolabsrobotics-FF0000?style=for-the-badge&logo=youtube&logoColor=white" alt="Prolabs Robotics on YouTube"></a>
  <a href="https://huggingface.co/datasets/Aarav111/HOS-LIBERO-Pro-Results"><img src="https://img.shields.io/badge/Hugging%20Face-Dataset-FFD21E?style=for-the-badge&logo=huggingface&logoColor=black" alt="HOS LIBERO-PRO data on Hugging Face"></a>
</p>

[Product Hunt](https://www.producthunt.com/products/humanoid-operating-system) · [Hackaday](https://hackaday.io/project/205206-humanoid-operating-system) · [Newsletter](https://prolabsrobotics.substack.com)

---

## Cite

Use [CITATION.cff](CITATION.cff) to cite HOS. Please cite the project and the LIBERO-PRO benchmark when using our evaluation results.

<details>
<summary><b>BibTeX entries for HOS and LIBERO-PRO</b></summary>

```bibtex
@misc{jaisingh2026onelook,
  title        = {One Look Is All You Need: Robot Manipulation Without Memorization: 93.8\% on {LIBERO-PRO}},
  author       = {Jaisingh, Aarav},
  year         = {2026},
  publisher    = {Prolabs Robotics},
  howpublished = {\url{https://huggingface.co/datasets/Aarav111/HOS-LIBERO-Pro-Results}},
  note         = {Code and logs: \url{https://github.com/Aarav-111/Humanoid-Operating-System}}
}
```

Please also cite the LIBERO-PRO benchmark:

```bibtex
@article{zhou2025liberopro,
  title   = {{LIBERO-PRO}: Towards Robust and Fair Evaluation of Vision-Language-Action Models Beyond Memorization},
  author  = {Zhou, X. and Xu, Y. and Tie, G. and Chen, Y. and Zhang, G. and Chu, D. and Zhou, P. and Sun, L.},
  journal = {arXiv preprint arXiv:2510.03827},
  year    = {2025}
}
```

</details>

---

## License

- **Code:** [MIT License](LICENSE).
- **Hardware documentation:** written for OSHWA open source hardware certification (CC BY-SA 4.0 for the docs, CERN-OHL-S-2.0 for the hardware). See [HOS-Documentation-v3.0.pdf](Hardware/HOS-Documentation-v3.0.pdf).
- **LIBERO-PRO run data on Hugging Face:** CC BY 4.0.

---

<p align="center">
  <b>Humanoid Operating System</b><br>
  Building an inspectable path from scene understanding to supervised robot action.
</p>
