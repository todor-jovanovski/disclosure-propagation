"""The Pre-registration freeze: outcomes join Events only once its tag exists (ADR-0015).

Code that joins an outcome (Source reaction, Transfer, Drift) to Events calls `require_frozen`
before it reads any return, so the analysis can be written and tested on synthetic data before the
freeze, as pre-registered analysis code should be, yet cannot run on the store until the tagged
commit records the hypotheses.
"""

import subprocess
from pathlib import Path

# The tag of the commit that freezes docs/preregistration.md.
TAG = "preregistration"


class NotFrozenError(RuntimeError):
    """An outcome was about to be joined to Events before the Pre-registration tag exists."""


def checkout() -> Path:
    """The checkout this code runs from, whose tags record the Pre-registration."""
    here = Path(__file__).resolve()
    return next((parent for parent in here.parents if (parent / ".git").exists()), Path.cwd())


def is_frozen(repository: Path) -> bool:
    """Whether the repository holds the Pre-registration tag."""
    found = subprocess.run(
        ["git", "-C", str(repository), "rev-parse", "--verify", "--quiet", f"refs/tags/{TAG}"],
        capture_output=True,
        check=False,
    )
    return found.returncode == 0


def require_frozen(repository: Path | None = None) -> None:
    """Refuse to go on unless the repository, by default this checkout, holds the tag."""
    if not is_frozen(repository or checkout()):
        raise NotFrozenError(
            f"outcomes join Events only after the Pre-registration is frozen: tag the commit of "
            f"docs/preregistration.md as {TAG!r} first (ADR-0015)"
        )
