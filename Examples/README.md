# Examples

Small things to try. None need the robot.

| Example | Command |
| --- | --- |
| List the simulator scenes | `python3 Simulation/Virtual/K9D-v1.py --scenes` |
| Type your own task | `python3 Simulation/Virtual/K9D-v1.py` then type at the `K9D task>` prompt |
| One task in one scene | `python3 Simulation/Virtual/K9D-v1.py --task "put the bowl on the plate" --scene libero_goal-0` |
| Re-score LIBERO-PRO | `python3 Tools/rescore_libero_pro.py` |
| Send commands to Shell-x (dry run) | `python3 Examples/shellx_send.py --dry-run R S HU S` |

Run every command from the repository root.
