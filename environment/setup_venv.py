"""Verify or initialize an isolated offline-capable Python 3.12+ environment."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import sys

REQUIRED = ("pytest", "ruff")


def main() -> int:
    if sys.version_info < (3, 12):
        print(f"Python 3.12+ required, found {sys.version.split()[0]}")
        return 1
    missing = [pkg for pkg in REQUIRED if importlib.util.find_spec(pkg) is None]
    if missing:
        print(
            f"Missing dev packages: {missing}. "
            "Install via: pip install -r environment/requirements-lock.txt"
        )
        return 1
    versions = " | ".join(f"{pkg} {importlib.metadata.version(pkg)}" for pkg in REQUIRED)
    print(f"ENV OK | Python {sys.version.split()[0]} | stdlib runtime | {versions}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
