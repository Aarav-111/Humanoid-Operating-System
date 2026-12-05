#!/usr/bin/env python3
"""Check that Shell_x.ino handles every command listed in Docs/Firmware-Commands.md."""
src = open("Hardware/Firmware/Shell_x.ino", encoding="utf-8", errors="replace").read()
needed = ["HU", "HD", "READ", "JREAD", "STATUS", "HELP", "UQ", "DQ", "RQ", "LQ", "GZ", "G+", "G-"]
missing = [c for c in needed if f'"{c}' not in src]
print("PASS" if not missing else f"FAIL: missing {missing}")
raise SystemExit(1 if missing else 0)
