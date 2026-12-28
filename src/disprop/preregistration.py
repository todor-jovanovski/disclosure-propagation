"""The Pre-registration freeze and the Final holdout's opening, each a git tag (ADR-0015).

Code that joins an outcome (Source reaction, Transfer, Drift) to Events calls `require_frozen`
before it reads any return, so the analysis can be written and tested on synthetic data before the
freeze, as pre-registered analysis code should be, yet cannot run on the store until the tagged
commit records the hypotheses.

The Final holdout is evaluated exactly once with frozen models, so nothing scores it by accident
either: code that reads its outcomes calls `require_opened`, which waits for a second tag that the
author sets on the commit whose models open it.
"""

import subprocess
from datetime import date
from pathlib import Path

# The tag of the commit that freezes docs/preregistration.md.
TAG = "preregistration"
# The tag of the commit whose frozen models open the Final holdout.
HOLDOUT_TAG = "final-holdout"
# The Final holdout holds the Events with Day 0 from the first of these days through the last: it
# starts three months after the latest Research model cutoff (spec 8, 13), and its end is fixed so
# that its Events do not depend on when it is opened. Two years count every calendar month twice.
FINAL_HOLDOUT_START = date(2024, 11, 1)
FINAL_HOLDOUT_END = date(2026, 10, 31)


class NotFrozenError(RuntimeError):
    """An outcome was about to be joined to Events before the Pre-registration tag exists."""


class HoldoutClosedError(RuntimeError):
    """The Final holdout was about to be read before the tag that opens it exists."""


def checkout() -> Path:
    """The checkout this code runs from, whose tags record the Pre-registration."""
    here = Path(__file__).resolve()
    return next((parent for parent in here.parents if (parent / ".git").exists()), Path.cwd())


def _has_tag(repository: Path, tag: str) -> bool:
    found = subprocess.run(
        ["git", "-C", str(repository), "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}"],
        capture_output=True,
        check=False,
    )
    return found.returncode == 0


def is_frozen(repository: Path) -> bool:
    """Whether the repository holds the Pre-registration tag."""
    return _has_tag(repository, TAG)


def is_opened(repository: Path | None = None) -> bool:
    """Whether the repository, by default this checkout, has opened the Final holdout."""
    return _has_tag(repository or checkout(), HOLDOUT_TAG)


def require_frozen(repository: Path | None = None) -> None:
    """Refuse to go on unless the repository, by default this checkout, holds the tag."""
    if not is_frozen(repository or checkout()):
        raise NotFrozenError(
            f"outcomes join Events only after the Pre-registration is frozen: tag the commit of "
            f"docs/preregistration.md as {TAG!r} first (ADR-0015)"
        )


def require_opened(repository: Path | None = None) -> None:
    """Refuse to go on unless the Final holdout has been opened, which presumes the freeze."""
    require_frozen(repository)
    if not is_opened(repository):
        raise HoldoutClosedError(
            f"the Final holdout is evaluated once, with frozen models: tag the commit that opens "
            f"it as {HOLDOUT_TAG!r} first (ADR-0015)"
        )
