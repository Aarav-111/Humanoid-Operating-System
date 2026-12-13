#!/usr/bin/env bash
# K9D-v2 rerun setup. Run from this folder: bash setup.sh WORKDIR
# Needs: Python 3.10, git, unzip, and the system EGL libraries (Ubuntu: apt install libegl1 libgl1).
# The LIBERO-PRO task files must be downloaded by hand first (step 2 of RERUN.md).
set -euo pipefail
W="$(realpath -m "${1:?usage: bash setup.sh WORKDIR}")"
HERE="$(cd "$(dirname "$0")" && pwd)"
K9D="$(dirname "$HERE")"
mkdir -p "$W"
cd "$W"

# 1. LIBERO-PRO at the run's commit
if [ ! -d LIBERO-PRO ]; then git clone https://github.com/Zxy-MLlab/LIBERO-PRO.git; fi
git -C LIBERO-PRO checkout eafdb809426b13153aa1e4c42d6601844217dfec

# 2. Python environment
PY="${PYTHON:-python3.10}"
if [ ! -d venv ]; then "$PY" -m venv venv; fi
. venv/bin/activate
python -m pip install -q --upgrade pip
python -m pip install -q -r "$HERE/requirements.txt"
python -m pip install -q torch==2.3.1 --index-url https://download.pytorch.org/whl/cpu \
  || python -m pip install -q torch==2.3.1
# compat mode: LIBERO's package layout is not found by the default editable install
python -m pip install -q --no-deps -e LIBERO-PRO --config-settings editable_mode=compat

# 3. LIBERO config (no interactive prompt)
mkdir -p cfg
python - "$W" <<'PY'
import sys, yaml
root = sys.argv[1] + "/LIBERO-PRO/libero/libero"
yaml.safe_dump(dict(benchmark_root=root, bddl_files=root + "/bddl_files", init_states=root + "/init_files",
                    datasets=root + "/../datasets", assets=root + "/assets"), open(sys.argv[1] + "/cfg/config.yaml", "w"))
PY

# 4. The frozen code of the official run
if [ ! -d K9D-v2_frozen_code ]; then unzip -q "$K9D/code/K9D-v2_frozen_code.zip" -d .; fi
python "$HERE/check_code.py" "$W/K9D-v2_frozen_code"

cat > env.sh <<ENV
. "$W/venv/bin/activate"
export LIBERO_CONFIG_PATH="$W/cfg"
export MUJOCO_GL=egl
export OMP_NUM_THREADS=1
export K9D_RGB_ONLY=0   # the official run used depth (manifest settings); the code's default is colour only
ENV
echo "setup done. Before each step: . $W/env.sh"
