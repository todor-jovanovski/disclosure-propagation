"""The annotation guide as the labeling tool reads it: each field's rule, by component.

A component's section is a second-level heading ending in its name in backticks, as
"## Annual reports (`annual_reports`)", and each field's rule is a lower heading naming the field
in backticks, nested as the label's fields nest. The audits reuse the rules of the components
whose fields they label, and the `note` section holds the rule of every label's note.
"""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from disprop.gold.manifest import REPOSITORY

GUIDE_PATH = REPOSITORY / "docs" / "annotation-guide.md"
# Where a component's fields fall back to when its own section has no rule for them.
FALLBACK = {"link_audit": "annual_reports", "statement_audit": "shock_cards"}
NOTE = "note"
_HEADING = re.compile(r"^(#{2,4}) (.*?)\s*$")
_NAME = re.compile(r"`([a-z_]+)`\)?$")


@dataclass(frozen=True)
class Guide:
    digest: str
    general: str
    # Each component's introduction, and each field's rule by component and field path.
    introductions: dict[str, str]
    rules: dict[str, dict[tuple[str, ...], str]]

    def rule(self, component: str, path: tuple[str, ...]) -> str:
        """The rule of a field, from its component, else from the one it falls back to."""
        if path[-1:] == (NOTE,):
            return self.introductions.get(NOTE, "")
        own = self.rules.get(component, {})
        if path in own:
            return own[path]
        fallback = self.rules.get(FALLBACK.get(component, ""), {})
        if path in fallback:
            return fallback[path]
        endings = [text for key, text in sorted(fallback.items()) if key[-1:] == path[-1:]]
        return endings[0] if endings else ""


def read_guide(path: Path = GUIDE_PATH) -> Guide:
    return parse_guide(path.read_text())


def parse_guide(text: str) -> Guide:
    digest = hashlib.sha256(text.encode()).hexdigest()[:16]
    general: list[str] = []
    introductions: dict[str, list[str]] = {}
    rules: dict[str, dict[tuple[str, ...], list[str]]] = {}
    component: str | None = None
    in_general = False
    path: list[str] = []
    current: list[str] | None = None
    for line in text.splitlines():
        heading = _HEADING.match(line)
        if heading is None:
            if current is not None:
                current.append(line)
            continue
        level = len(heading.group(1))
        name = _NAME.search(heading.group(2))
        if level == 2:
            in_general = name is None and heading.group(2).lower().startswith("general")
            component = name.group(1) if name else None
            path = []
            current = general if in_general else None
            if component is not None:
                current = introductions.setdefault(component, [])
            continue
        if component is None or name is None:
            current = None
            continue
        path = [*path[: level - 3], name.group(1)]
        current = rules.setdefault(component, {}).setdefault(tuple(path), [])
    return Guide(
        digest=digest,
        general=_text(general),
        introductions={key: _text(lines) for key, lines in introductions.items()},
        rules={
            key: {field: _text(lines) for field, lines in fields.items()}
            for key, fields in rules.items()
        },
    )


def _text(lines: list[str]) -> str:
    return "\n".join(lines).strip()
