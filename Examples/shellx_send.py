#!/usr/bin/env python3
"""Send commands to the Shell-x robot over USB serial.

Examples:
  python3 Examples/shellx_send.py --dry-run R S HU S
  python3 Examples/shellx_send.py --port /dev/tty.usbmodem1101 READ
"""
import argparse, time
VALID = {"U", "D", "R", "L", "UQ", "DQ", "RQ", "LQ", "HU", "HD", "HX", "S", "READ", "JREAD", "STATUS", "V", "HELP", "G+", "G-", "GZ"} | {f"G{i}" for i in range(91)}
p = argparse.ArgumentParser()
p.add_argument("commands", nargs="+")
p.add_argument("--port")
p.add_argument("--dry-run", action="store_true")
p.add_argument("--wait", type=float, default=0.5, help="seconds between commands")
a = p.parse_args()
cmds = [c.upper() for c in a.commands]
bad = [c for c in cmds if c not in VALID]
if bad:
    raise SystemExit(f"Unknown command(s): {bad}")
if a.dry_run or not a.port:
    for c in cmds: print("would send:", c)
    raise SystemExit(0)
import serial  # pip install pyserial
with serial.Serial(a.port, 115200, timeout=1) as s:
    time.sleep(2)
    for c in cmds:
        s.write((c + "\n").encode()); time.sleep(a.wait)
        print(c, "->", s.read_all().decode(errors="replace").strip())
