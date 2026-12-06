"""HOS X individual model: Error Rebounds AI (ERR): judges the saved ERR checks again with today's rules (no calls sent).

Opens HOS X's Initials bench on this one sub-system, the same window as the
Initials menu in HOS X. Needs HOS X next to it (Software/S(x)-Src-Preview-6.py)
and its models in Other/S1-data, as for HOS X itself.

Run:  python "Individual models/Error-Rebounds-AI.py" [picture]
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HOSX = os.path.join(HERE, "..", "Software", "S(x)-Src-Preview-6.py")

if __name__ == "__main__":
    sys.exit(subprocess.call([sys.executable, HOSX, "--initials", "err"] + sys.argv[1:]))
