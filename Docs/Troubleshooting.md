# Troubleshooting

| Problem | Likely cause | Fix |
| --- | --- | --- |
| A motor hums but does not turn | Vref too low or a coil wired wrong | Raise Vref slightly; check the coil pairs |
| A driver gets very hot | Vref too high | Lower Vref; add a heatsink |
| Nothing in the Serial Monitor | Wrong baud or port | Set 115200 baud and Newline; pick the right port |
| `HD` never stops | Limit switch not wired or broken | Cut power; check the switch on Y+ (D10) to GND with `READ` |
| `HD` refused | Limit switch already pressed | Move Z up with `HU`, then try again |
| Gripper angle is off | Gripper not fully open at power-on | Use `G+`/`G-` then `S`, or `GZ`, to set a new G0 |
| Robot moves the wrong way | Direction reversed | Swap one coil pair, or flip it in firmware |
| Camera does not find the AprilTag | Lighting or tag size | Even light; print the tag larger; check focus |
| `OPENAI_API_KEY` error | Key not set | `export OPENAI_API_KEY=...` in the same terminal |
| S1.5-SRC will not start on Windows | Not supported | Use an Apple Mac with macOS |

Still stuck? Open an issue or email prolabsrobotics@gmail.com.
