#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="${1:-/workspace}"
git -C "$TARGET_DIR" apply "$SCRIPT_DIR/reference.patch" 2>/dev/null || patch -d "$TARGET_DIR" -p1 < "$SCRIPT_DIR/reference.patch"
echo "Applied StreamSpool reference optimization patch cleanly."
