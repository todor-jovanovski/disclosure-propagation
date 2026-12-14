"""Each component's label form, built from its label model and the annotation guide.

A field is a choice among its values, a yes or no, a number, a text, or a list of entries that
are forms themselves; each carries its rule from the guide, so the tool renders every component
the same way and a field without a rule is caught by the tests.
"""

import types
import typing
from typing import Any, Literal

from pydantic import BaseModel
from pydantic.fields import FieldInfo

from disprop.gold.guide import NOTE, Guide
from disprop.gold.labels import LABELS


def _values(annotation: Any) -> list[str] | None:
    """The values a choice allows, or None when the annotation is not a choice."""
    values: list[str] = []
    for part in _parts(annotation):
        if typing.get_origin(part) is Literal:
            values.extend(str(value) for value in typing.get_args(part))
        elif part is not type(None):
            return None
    return values or None


def _parts(annotation: Any) -> tuple[Any, ...]:
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        return tuple(nested for part in typing.get_args(annotation) for nested in _parts(part))
    return (annotation,)


def _optional(annotation: Any) -> bool:
    return type(None) in _parts(annotation)


def _entry_model(annotation: Any) -> type[BaseModel] | None:
    if typing.get_origin(annotation) is list:
        (item,) = typing.get_args(annotation)
        if isinstance(item, type) and issubclass(item, BaseModel):
            return item
    return None


def _field(
    name: str, info: FieldInfo, guide: Guide, component: str, path: tuple[str, ...]
) -> dict[str, Any]:
    annotation = info.annotation
    field: dict[str, Any] = {
        "name": name,
        "rule": guide.rule(component, path),
        "required": info.is_required(),
        "optional": _optional(annotation),
    }
    entry = _entry_model(annotation)
    values = _values(annotation)
    if entry is not None:
        field.update(kind="list", fields=_fields(entry, guide, component, path))
    elif values is not None:
        field.update(kind="choice", values=values)
    elif bool in _parts(annotation):
        field.update(kind="bool")
    elif float in _parts(annotation):
        field.update(kind="number")
    else:
        field.update(kind="quote" if name == "quote" else "text")
    if not info.is_required():
        field["default"] = info.get_default(call_default_factory=True)
    return field


def _fields(
    model: type[BaseModel], guide: Guide, component: str, path: tuple[str, ...] = ()
) -> list[dict[str, Any]]:
    return [
        _field(name, info, guide, component, (*path, name))
        for name, info in model.model_fields.items()
    ]


def form(component: str, guide: Guide) -> dict[str, Any]:
    """A component's form: its introduction and its fields with their rules, the note last."""
    fields = _fields(LABELS[component], guide, component)
    return {
        "component": component,
        "introduction": guide.introductions.get(component, ""),
        "fields": sorted(fields, key=lambda field: field["name"] == NOTE),
    }


def field_paths(model: type[BaseModel], path: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    """Every field's path, entries' fields included."""
    paths: list[tuple[str, ...]] = []
    for name, info in model.model_fields.items():
        paths.append((*path, name))
        entry = _entry_model(info.annotation)
        if entry is not None:
            paths.extend(field_paths(entry, (*path, name)))
    return paths
