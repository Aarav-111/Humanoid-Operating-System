# Getting started

You need Git and Python 3. Hardware steps need the Arduino IDE or `arduino-cli`.

## 1. Clone the repository

```bash
git clone https://github.com/Aarav-111/Humanoid-Operating-System.git
cd Humanoid-Operating-System
```

## 2. Try the simulator (no hardware)

```bash
python3 Simulation/Virtual/K9D-v1.py --scenes
python3 Simulation/Virtual/K9D-v1.py --task "put the bowl on the plate" --scene libero_goal-0
```

More in [Examples](../Examples).

## 3. Run the HOS software on the robot (S1.5-SRC)

Needs an Apple Mac with macOS (Apple Silicon recommended).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install openai opencv-python numpy pyserial
export OPENAI_API_KEY="your-key-here"
python3 Software/S1.5-SRC.py
```

Use your own OpenAI key and never commit it.

## 4. Flash the firmware

Open `Hardware/Firmware/Shell_x.ino`, upload it to the Arduino Uno, set the Serial Monitor to 115200 baud and Newline, then type `HELP`. The current firmware is v0.48. See [Firmware commands](Firmware-Commands.md).

## 5. Get the 3D parts

Download the STL files from [Hardware/3D Models](../Hardware/3D%20Models).

## 6. Check the LIBERO-PRO result yourself

```bash
python3 Tools/rescore_libero_pro.py      # prints 93.80%
python3 Tools/verify_video_hashes.py     # checks every episode video
```

No GPU is needed: a laptop and the robot assembly (under ₹3,000) are enough.
