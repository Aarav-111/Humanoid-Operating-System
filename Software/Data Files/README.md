# HOS X data files

HOS X, the S(x) script, reads these files from a folder named `S1-data`. Copy everything in here into a folder with that name next to the script. Include the hidden folder `.coreml_cache`.

| File or folder | What it is |
|---|---|
| `S1-logo.png` | The app icon |
| `settings.json` | Timings for the automatic gripper |
| `planner-skills/` | The skills the task planner loads, one folder per kind of task |
| `Vision AI/FastSAM-s.pt` | FastSAM-s, the model that outlines the objects on the board |
| `Vision AI/.coreml_cache/` | The same model, compiled for Apple computers |
| `Depth AI/` | The settings of Depth Anything V2 Base, the model that measures heights |

## Depth model

The depth model itself, `model.safetensors` (390 MB), is larger than GitHub allows. HOS X downloads it the first time it is needed.

To add it yourself, download [model.safetensors](https://huggingface.co/depth-anything/Depth-Anything-V2-Base-hf/resolve/main/model.safetensors) into `Depth AI/Depth-Anything-V2-Base-hf/`.

## OpenAI key

The key is not part of these files. Enter your own in the app, under **Settings > Providers**.

## Models made by others

These two models are not covered by this repository's MIT License:

- **FastSAM-s:** [FastSAM](https://github.com/CASIA-IVA-Lab/FastSAM), the file published by [Ultralytics](https://github.com/ultralytics/assets/releases)
- **Depth Anything V2 Base:** [Depth Anything](https://huggingface.co/depth-anything/Depth-Anything-V2-Base-hf), CC BY-NC 4.0, non-commercial use only
