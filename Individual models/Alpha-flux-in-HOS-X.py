"""HOS X individual model: Alpha-Flux inside HOS X: heights, each object FLAT / NOT FLAT, cells graded.

Opens HOS X's Initials bench on this one sub-system, the same window as the
Initials menu in HOS X. Needs HOS X next to it (Software/S(x)-Src-Preview-6.py)
and its models in Other/S1-data, as for HOS X itself.

Run:  python "Individual models/Alpha-flux-in-HOS-X.py" [picture]
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HOSX = os.path.join(HERE, "..", "Software", "S(x)-Src-Preview-6.py")

if __name__ == "__main__":
    sys.exit(subprocess.call([sys.executable, HOSX, "--initials", "alphaflux"] + sys.argv[1:]))
