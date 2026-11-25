"""L3 requested native models; deliberately separate from observed model reports."""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from toulmin.core.atomic import digest, write_atomic
from toulmin.core.documents import FormatError

if TYPE_CHECKING:
    from toulmin.application.aoe import AoEWorkspace, Binding


def validate_model(model: str | None) -> None:
    if model is not None and (
        not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:-]{0,199}", model)
    ):
        raise FormatError("Model must be a native model ID/alias, not a command or display label")


def _path(service: AoEWorkspace) -> Path:
    return service.repository.path(
        (service.binding_path.parent.relative_to(service.root) / "model.json").as_posix()
    )


def _key(binding: Binding) -> str:
    fields = asdict(binding)
    return digest(
        json.dumps(
            {
                key: fields[key]
                for key in ("root", "project", "profile", "agent", "title", "known_ids")
            },
            sort_keys=True,
        ).encode()
    )


def read(service: AoEWorkspace) -> dict[str, Any] | None:
    path = _path(service)
    if not path.exists():
        return None
    service.repository.path(path.relative_to(service.root).as_posix(), "file")
    if path.stat().st_size > 8192:
        raise FormatError("Native model record is oversized")
    try:
        value = json.loads(path.read_bytes())
        if (
            not isinstance(value, dict)
            or set(value) != {"schema_version", "creation_key", "model", "session_id"}
            or type(value["schema_version"]) is not int
            or value["schema_version"] != 1
        ):
            raise ValueError("invalid fields/version")
        if not isinstance(value["creation_key"], str) or not re.fullmatch(
            r"[0-9a-f]{64}", value["creation_key"]
        ):
            raise ValueError("invalid creation key")
        if value["session_id"] is not None and (
            not isinstance(value["session_id"], str)
            or not re.fullmatch(r"[0-9a-f]{16}", value["session_id"])
        ):
            raise ValueError("invalid session ID")
        validate_model(value["model"])
        return value
    except (ValueError, TypeError) as error:
        raise FormatError(f"Invalid native model record: {error}") from error


def prepare(service: AoEWorkspace, binding: Binding, model: str | None) -> None:
    previous = read(service)
    path = _path(service)
    path.parent.mkdir(exist_ok=True)
    if previous:
        history = service.repository.path(
            (path.parent.relative_to(service.root) / "model-history").as_posix()
        )
        history.mkdir(exist_ok=True)
        write_atomic(history / f"{uuid4().hex}.json", path.read_bytes())
    write_atomic(
        path,
        (
            json.dumps(
                {
                    "schema_version": 1,
                    "creation_key": _key(binding),
                    "model": model,
                    "session_id": None,
                },
                indent=2,
            )
            + "\n"
        ).encode(),
        replace=path.exists(),
    )


def finish(service: AoEWorkspace, binding: Binding) -> None:
    value = read(service)
    if value and value["creation_key"] == _key(binding) and value["session_id"] is None:
        value["session_id"] = binding.session_id
        write_atomic(_path(service), (json.dumps(value, indent=2) + "\n").encode(), replace=True)


def selected(service: AoEWorkspace, binding: Binding | None) -> str | None:
    value = read(service)
    return (
        value["model"]
        if value
        and binding
        and value["creation_key"] == _key(binding)
        and value["session_id"] in (None, binding.session_id)
        else None
    )


def check_reuse(service: AoEWorkspace, binding: Binding, model: str | None) -> None:
    if model is None:
        return
    value = read(service)
    if (
        not value
        or value["creation_key"] != _key(binding)
        or value["model"] != model
        or (value["session_id"] is not None and value["session_id"] != binding.session_id)
    ):
        raise FormatError(
            "Requested model differs or is unknown; explicitly replace the archived session"
        )
