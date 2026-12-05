# Getting started

You need Git and Python 3. Hardware steps need the Arduino IDE or `arduino-cli`.

## 1. Clone the repository

```bash
git clone https://github.com/Aarav-111/Humanoid-Operating-System.git
cd Humanoid-Operating-System
```

## 2. Run the HOS software (S1.5-SRC)

Needs an Apple Mac with macOS (Apple Silicon recommended).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install openai opencv-python numpy pyserial
export OPENAI_API_KEY="your-key-here"
python3 Software/S1.5-SRC.py
```

Use your own OpenAI key and never commit it.

## 3. Flash the firmware

Open `Hardware/Firmware/Shell_x.ino`, upload it to the Arduino Uno, set the Serial Monitor to 115200 baud and Newline, then type `HELP`.

## 4. Get the 3D parts

Download the STL files from [Hardware/3D Models](../Hardware/3D%20Models).

## 5. Look at the LIBERO-PRO code

The code that scored 93.8% is in [Simulation/Virtual/K9D-v2](../Simulation/Virtual/K9D-v2).

No GPU is needed: a laptop and the robot assembly (under ₹3,000) are enough.
