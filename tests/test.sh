#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
python3 "$REPO_ROOT/tests/grade_rubric.py" --target=solution --output="$REPO_ROOT/verification_report.json"
