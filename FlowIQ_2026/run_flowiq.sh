#!/usr/bin/env bash
# =====================================================================
# FlowIQ one-command runner
#
#   Usage:  bash run_flowiq.sh
#
# Put this file next to FlowIQ_2026.zip (or inside the unzipped
# folder). It will:
#   1. Unzip the project if it isn't unzipped yet
#   2. Create an isolated Python virtual environment (./venv)
#   3. Install every requirement (with the lifelines build fix)
#   4. Run the full demo (training + predictions + ward board)
#   5. Rebuild the visual dashboard and open it in your browser
#
# Safe to re-run: it reuses the venv and skips finished steps.
# =====================================================================
set -euo pipefail
cd "$(dirname "$0")"

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

# ---------------------------------------------------------- 0. Locate project
if [ ! -f run_demo.py ]; then
    ZIP=""
    for c in FlowIQ_2026.zip ./*.zip "$HOME/Downloads/FlowIQ_2026.zip"; do
        [ -f "$c" ] && ZIP="$c" && break
    done
    if [ -n "$ZIP" ]; then
        say "Unzipping $ZIP"
        unzip -o -q "$ZIP"
    fi
fi
if [ ! -f run_demo.py ]; then
    # maybe the zip extracted into a subfolder
    SUB=$(find . -maxdepth 2 -name run_demo.py | head -1)
    if [ -n "$SUB" ]; then cd "$(dirname "$SUB")"; fi
fi
if [ ! -f run_demo.py ]; then
    echo "ERROR: cannot find run_demo.py. Put this script next to FlowIQ_2026.zip and re-run." >&2
    exit 1
fi

# ---------------------------------------------------------- 1. Python check
PY=python3
command -v "$PY" >/dev/null 2>&1 || PY=python
if ! command -v "$PY" >/dev/null 2>&1; then
    echo "ERROR: Python 3 is not installed. Install it from https://www.python.org/downloads/ and re-run." >&2
    exit 1
fi
say "Using $($PY --version) at $(command -v $PY)"

# ---------------------------------------------------------- 2. Virtual env
if [ ! -f venv/bin/activate ]; then
    say "Creating virtual environment (./venv)"
    "$PY" -m venv venv
fi
# shellcheck disable=SC1091
source venv/bin/activate

# ---------------------------------------------------------- 3. Requirements
say "Installing requirements (first run takes a few minutes)"
pip install --quiet --upgrade pip setuptools wheel
# autograd-gamma (a lifelines dependency) needs the PEP 517 build path
# on some systems, so install it explicitly first.
pip install --quiet --use-pep517 autograd-gamma
pip install --quiet xgboost lifelines scikit-learn pandas scipy joblib

# ---------------------------------------------------------- 4. Run the demo
say "Running FlowIQ demo (trains on 8,000 records, ~1 minute)"
python run_demo.py

# ---------------------------------------------------------- 5. Dashboard
say "Building the visual dashboard"
python build_demo_snapshot.py
python build_dashboard.py

DASH="artifacts/FlowIQ_Command_Center.html"
say "Done! Dashboard: $PWD/$DASH"
if command -v open >/dev/null 2>&1; then          # macOS
    open "$DASH"
elif command -v xdg-open >/dev/null 2>&1; then    # Linux desktop
    xdg-open "$DASH"
else
    echo "Open $PWD/$DASH in your browser to view the dashboard."
fi
