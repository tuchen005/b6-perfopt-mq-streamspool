"""Generate metadata.json with SHA-256 fingerprints of all core StreamSpool benchmark files."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FILES = [
    "instruction.md",
    "task.toml",
    "LICENSE",
    "PROVENANCE_AND_LICENSE.md",
    ".gitignore",
    "environment/Dockerfile",
    "environment/requirements-lock.txt",
    "environment/setup_venv.py",
    "environment/repo/streamspool/__init__.py",
    "environment/repo/streamspool/wal_log.py",
    "environment/repo/streamspool/offset_index.py",
    "environment/repo/streamspool/fanout.py",
    "environment/repo/bench/run_bench.py",
    "environment/repo/tests/test_streamspool.py",
    "solution/solve.sh",
    "solution/reference.patch",
    "rubric/rubric.json",
    "rubric/blocking_criteria.json",
    "tests/check_package.py",
    "tests/grade_rubric.py",
    "tests/verify_trial_artifact.py",
    "tests/check_license.py",
    "model_trials/prompt.md",
    "model_trials/model_patch.diff",
    "model_trials/trial_grading_report.json",
]


def main() -> int:
    manifest = {
        rel: hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
        for rel in FILES
        if (ROOT / rel).exists()
    }
    has_trials = (ROOT / "model_trials/trial_grading_report.json").exists()
    meta = {
        "problem_id": 22944,
        "series_item": "#13931",
        "category": "B6 Performance Optimization · 消息中间件 · 专家",
        "topic_slug": "b6-perfopt-mq-streamspool-13931",
        "format": "Harbor + Offline Python 3.12+ stdlib venv",
        "license": "MIT",
        "ai_training_and_modification_granted": True,
        "rubric_axes": ["code_quality", "test_quality", "modification_scope", "code_style"],
        "rubric_checks_count": 16,
        "blocking_criteria_count": 4,
        "blind_model_trials_count": 1 if has_trials else 0,
        "sha256_manifest": manifest,
    }
    (ROOT / "metadata.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"Generated metadata.json with {len(manifest)} SHA-256 entries.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
