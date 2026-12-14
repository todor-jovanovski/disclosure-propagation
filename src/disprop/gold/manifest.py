"""The Run manifest of a Gold set result: the code, the seed and the data it was drawn from."""

import subprocess
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from disprop.tables import Tables

REPOSITORY = Path(__file__).resolve().parents[3]


def code_commit() -> tuple[str | None, bool]:
    """The checked-out commit and whether tracked files differ from it, if this is a checkout."""

    def git(*arguments: str) -> str:
        return subprocess.run(
            ["git", *arguments], cwd=REPOSITORY, capture_output=True, text=True, check=True
        ).stdout.strip()

    try:
        return git("rev-parse", "HEAD"), bool(git("status", "--porcelain", "--untracked-files=no"))
    except (OSError, subprocess.CalledProcessError):
        return None, False


def run_manifest(
    tables: Tables,
    inputs: Mapping[str, Iterable[str] | None],
    **details: Any,
) -> dict[str, Any]:
    """The manifest of a run that read these partitions of each dataset (None: all of them)."""
    commit, dirty = code_commit()
    return {
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "code_commit": commit,
        "code_dirty": dirty,
        "inputs": {
            dataset: tables.digest(dataset, None if partitions is None else list(partitions))
            for dataset, partitions in sorted(inputs.items())
        },
        **details,
    }
