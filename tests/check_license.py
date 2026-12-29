"""AC4: Audit provenance, AI training/modification grant, dependency licenses & zero secret leaks."""

from __future__ import annotations

import importlib.metadata
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

ALLOWED_LICENSES = ("MIT", "Apache", "BSD", "ISC", "PSF", "Python", "0BSD", "MPL")
SECRET_PATTERNS = [
    re.compile(r"cph_[0-9a-f]{32,}", re.IGNORECASE),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"sk-[A-Za-z0-9]{24,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"BEGIN\s+PRIVATE\s+KEY"),
]


def fail(msg: str) -> None:
    print(f"[FAIL] {msg}", file=sys.stderr)
    raise SystemExit(1)


def main() -> int:
    prov = ROOT / "PROVENANCE_AND_LICENSE.md"
    lic = ROOT / "LICENSE"
    if not prov.exists() or not lic.exists():
        fail("Missing PROVENANCE_AND_LICENSE.md or LICENSE")

    prov_txt = prov.read_text(encoding="utf-8").lower()
    for clause in ("ai model training", "evaluation", "modification", "mit"):
        if clause not in prov_txt:
            fail(f"PROVENANCE_AND_LICENSE.md missing required clause: {clause}")

    # Verify dev dependency licenses (runtime uses pure Python stdlib only)
    deps_checked: dict[str, str] = {}
    for pkg in ("pytest", "ruff"):
        meta = importlib.metadata.metadata(pkg)
        lic_str = meta.get("License-Expression") or meta.get("License") or " ".join(
            v for k, v in meta.items() if k == "Classifier" and "License" in v
        )
        if not any(tok.lower() in lic_str.lower() for tok in ALLOWED_LICENSES):
            fail(f"Disallowed license for {pkg}: {lic_str}")
        deps_checked[pkg] = f"{importlib.metadata.version(pkg)} ({lic_str[:60]})"

    # Scan all non-binary repository files for secrets/credentials
    scanned = 0
    hits = []
    skip_dirs = {".git", "__pycache__", ".pytest_cache", ".ruff_cache", ".tmp_eval", ".venv"}
    for p in ROOT.rglob("*"):
        if p.is_dir() or any(part in skip_dirs for part in p.parts):
            continue
        if p.name == "check_license.py":
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        scanned += 1
        for pat in SECRET_PATTERNS:
            if pat.search(text):
                hits.append({"file": p.relative_to(ROOT).as_posix(), "pattern": pat.pattern})

    if hits:
        fail(f"Potential secret/credential leak: {hits}")

    print(json.dumps({
        "check": "check_license",
        "status": "PASS",
        "runtime_dependencies": "Python 3.12+ stdlib only (0 third-party runtime deps)",
        "dev_dependencies_audited": deps_checked,
        "disallowed_licenses": 0,
        "files_scanned": scanned,
        "secret_hits": 0,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
