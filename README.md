<p align="center">
  <img src="assets/hos-hero-2026.svg" alt="HOS: the open brain for humanoid robots" width="100%">
</p>

**Humanoid Operating System (HOS)** is an open-source robotics project from [Prolabs Robotics](https://sites.google.com/view/prolabsrobotics/HOS) in Bengaluru, India. Give HOS X a task in plain English. It uses a camera to find objects, plans the movements, controls the robot and checks the result.

<a name="news"></a>
> 🚨 **CODE RED** · Active since 18 December 2026
>
> “We will NOT STOP until we have beaten PI-1 in terms of physical accuracy.” — Aarav J., Founder & Lead, Prolabs Robotics
>
> We’re refining Shell-X motion control and the K9D-v2 planner through daily HOS-BT tests. The goal is to improve real-world accuracy with a laptop, no dedicated GPU and a robot that costs under ₹3,000.
>
> **[More news in the HOS Newsroom →](HOS%20Newsroom.md)**

<a name="hos-x-is-out"></a>
## Download HOS X

| Platform | Requirements | Download | Setup |
| --- | --- | --- | --- |
| **Mac** | Apple Silicon, macOS 14 or later | [HOS-X.dmg](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-X.dmg) | [Mac guide](Apps/HOS-X-Apps-Guide.md#hos-x-for-mac) |
| **Windows** | Windows 10 or 11, 64-bit | [HOS-X-Setup.exe](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-X-Setup.exe) | [Windows guide](Apps/HOS-X-Apps-Guide.md#hos-x-for-windows) |
| **Linux** | Ubuntu 22.04 or later, 64-bit Intel or AMD | [HOS-X.deb](https://github.com/Aarav-111/Humanoid-Operating-System/raw/main/Apps/HOS-X.deb) | [Linux guide](Apps/HOS-X-Apps-Guide.md#hos-x-for-linux) |

Connect your camera and open the app. When prompted, enter your own OpenAI API key. Keep it out of the repository.

<a name="demo-videos"></a>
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

## Run it

Try a task in the [simulator](Simulation/Virtual) before connecting hardware. See the [getting started guide](Docs/Getting-Started.md) and [system architecture](Docs/Architecture.md).

To work with the source, clone the repository with Git.

```bash
git clone https://github.com/Aarav-111/Humanoid-Operating-System.git
cd Humanoid-Operating-System
```

- **HOS X** — [Source](Software/Sx-SRC.py) · [Data files](Software/Data%20Files/HOS%20X%20data)
- **HOS Pro preview** — [Source](Software/S-Pro-SRC-Preview-2.py) · [Data files](Software/Data%20Files/HOS%20Pro%20data)

### Hardware

Shell-X uses an overhead camera and an Arduino Uno to control a three-axis gantry. The [build guide](Hardware/HOS-Documentation-v3.0.pdf) covers parts, wiring and assembly.

[3D models](Hardware/3D%20Models) · [Shell-X firmware](Hardware/Firmware/Shell_x.ino) · [Wiring and first test](Docs/Shell-x-v0.20-Reference.md) · [Troubleshooting](Docs/Troubleshooting.md)

> **Before moving the robot**, calibrate the camera and workspace, check the planned movements in simulation and confirm the serial connection. Supervise every test, keep the work area clear and keep the emergency stop within reach. [Safety checklist](assets/hos-table-safety.svg)

## Benchmarks

| Test | What we measured | Result |
| --- | --- | --- |
| [HOS-BT](Benchmarks/HOS-BT/README.md) | Our physical test of 10 household tasks | **59%** for HOS X and **25.4%** for HOS 1.5 · [Scores](Benchmarks/HOS-BT/Score-Justification-and-Calculation) |
| [LIBERO-PRO](Benchmarks/LIBERO-PRO/K9D-v2/README.md) | K9D-v2 manipulation across 200 simulated tasks using colour and depth | **93.8%** · 9,380 of 10,000 episodes |
| [MMRO](Benchmarks/MMRO) | K5D reasoning in a self-administered simulator test | **99%** |

<a name="libero-pro-938"></a>
K9D-v2 used depth images from the simulator. That extra input limits direct comparisons with colour-only systems. To check the results, follow the [verification and rerun guide](Benchmarks/LIBERO-PRO/K9D-v2/rerun/RERUN.md).

[Research paper](Research/One_Look_Is_All_You_Need_K9D-v2_LIBERO-PRO.pdf) · [Logs and videos](Benchmarks/LIBERO-PRO/K9D-v2) · [Dataset on Hugging Face](https://huggingface.co/datasets/Aarav111/HOS-LIBERO-Pro-Results)

## Contribute

Pick a task from [Good first issues](Community/Good-First-Issues.md). In your pull request, explain what you changed and how you tested it. See the [contributing guide](.github/CONTRIBUTING.md) and [code of conduct](.github/CODE_OF_CONDUCT.md).

We’re hiring [student interns](Community/Internships.md) for robot control, planning and computer vision. For applications, collaborations or questions, email [prolabsrobotics@gmail.com](mailto:prolabsrobotics@gmail.com).

**Project team** · Aarav Jaisingh (lead), Siyona Chicker (co-lead) and Mathew Jose Tony (systems engineer).

[Documentation](Docs) · [YouTube](https://www.youtube.com/@prolabsrobotics) · [Newsletter](https://prolabsrobotics.substack.com) · [Project history](Docs/HOS-History.md)

## Citation and licences

Use [CITATION.cff](CITATION.cff) to cite HOS. For K9D-v2 results, please also cite [our paper](https://arxiv.org/abs/2612.08663) and [LIBERO-PRO](https://arxiv.org/abs/2510.03827).

[MIT](LICENSE) for code · CC BY-SA 4.0 for hardware documentation · CERN-OHL-S-2.0 for hardware · CC BY 4.0 for our LIBERO-PRO run data on Hugging Face.
