# HOS X data files

HOS X, [Sx-SRC.py](../../Sx-SRC.py), finds this folder by itself when you download the whole `Software` folder. Include the hidden folder `.coreml_cache`.

Script versions from before 20 December 2026 look for this folder under its old name, `Sx-SRC_data`.

| File or folder | What it is |
|---|---|
| `Sx-logo.png` | The app icon. Script versions from before 17 December 2026 look for it under the name `S1-logo.png` |
| `settings.json` | Timings for the automatic gripper |
| `planner-skills/` | The skills the task planner loads, one folder per kind of task |
| `Vision AI/.coreml_cache/FastSAM-x_640.mlmodelc` | FastSAM-x, the model that outlines the objects on the board, compiled for Apple computers |
| `Vision AI/.coreml_cache/FastSAM-s_640.mlmodelc` | FastSAM-s, the small and faster choice for the same job, compiled for Apple computers |
| `Vision AI/FastSAM-s.pt` | The original file of FastSAM-s |
| `Vision AI/FastSAM-s_640.onnx` | FastSAM-s for the Windows and Linux apps |
| `Depth AI/` | The settings of Depth Anything V2 Base, the model that measures heights |

## Outline models

HOS X uses the large model, FastSAM-x, unless you choose the small one under **Settings > Vision AI > Outline model**.

The largest layers of FastSAM-x are stored in 8 bits here, because GitHub does not accept files above 100 MB. On 27 test boards it drew the same outlines as the full version, all 196 of them.

## Depth model

The depth model itself, `model.safetensors` (390 MB), is larger than GitHub allows. HOS X downloads it the first time it is needed.

To add it yourself, download [model.safetensors](https://huggingface.co/depth-anything/Depth-Anything-V2-Base-hf/resolve/main/model.safetensors) into `Depth AI/Depth-Anything-V2-Base-hf/`.

## OpenAI key

The key is not part of these files. Enter your own in the app, under **Settings > Providers**.

## Models made by others

These models are not covered by this repository's MIT License:

- **FastSAM-x and FastSAM-s:** [FastSAM](https://github.com/CASIA-IVA-Lab/FastSAM), converted from the files published by [Ultralytics](https://github.com/ultralytics/assets/releases)
- **Depth Anything V2 Base:** [Depth Anything](https://huggingface.co/depth-anything/Depth-Anything-V2-Base-hf), CC BY-NC 4.0, non-commercial use only
