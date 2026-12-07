#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
"${PYTHON:-python3.13}" -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
bash build.sh
