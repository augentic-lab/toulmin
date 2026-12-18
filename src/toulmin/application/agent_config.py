"""Portable project agent intent (L3); native status remains in bindings/AoE reports."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

from toulmin.adapters.aoe import NATIVE_AGENTS
from toulmin.application.native_models import validate_model
from toulmin.core.atomic import digest, handoff_mutex, write_atomic
from toulmin.core.documents import FormatError
from toulmin.core.repository import Repository

if TYPE_CHECKING:
    from toulmin.application.aoe import AoEWorkspace


ROLES = ("primary", "assistant", "coworker")  # CW3: co-workers share the primary's tree


@dataclass(frozen=True)
class AgentSpec:
    name: str
    agent: str
    role: str
    model: str | None = None
    enabled: bool = True

    def validate(self) -> None:
        if not isinstance(self.name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", self.name):
            raise FormatError("Agent entry name must match [a-z][a-z0-9_-]{0,31}")
        if self.agent not in NATIVE_AGENTS or self.role not in ROLES:
            raise FormatError("Agent entry has unsupported agent/role")
        if type(self.enabled) is not bool:
            raise FormatError("Agent enabled must be boolean")
        validate_model(self.model)


@dataclass(frozen=True)
class AgentPlan:
    entries: tuple[AgentSpec, ...] = ()
    sha256: str | None = None

    def validate(self) -> None:
        for entry in self.entries:
            entry.validate()
        if len({entry.name for entry in self.entries}) != len(self.entries):
            raise FormatError("Agent names must be unique")
        if sum(entry.role == "primary" for entry in self.entries) > 1:
            raise FormatError("A project may configure at most one primary")

    def with_entry(self, entry: AgentSpec) -> AgentPlan:
        # Requesting a new primary demotes the previous preference, not its live process.
        values = tuple(
            replace(old, role="assistant")
            if entry.role == "primary" and old.role == "primary"
            else old
            for old in self.entries
            if old.name != entry.name
        )
        result = replace(self, entries=(*values, entry))
        result.validate()
        return result


def path(root: Path, project: str) -> Path:
    repository = Repository(root)
    repository.project(project)
    return repository.path(f"projects/{project}/agents.toml")


def read(root: Path, project: str) -> AgentPlan:
    repository = Repository(root)
    target = repository.path(f"projects/{project}/agents.toml")
    if not target.exists():
        # An absent optional file must not preempt legacy research/journal diagnostics.
        return AgentPlan()
    repository.project(project)
    repository.path(f"projects/{project}/agents.toml", "file")
    if target.stat().st_size > 65536:
        raise FormatError("Project agents.toml exceeds 64 KiB")
    raw = target.read_bytes()
    try:
        value = tomllib.loads(raw.decode("utf-8"))
        if (
            set(value) != {"schema_version", "agents"}
            or type(value["schema_version"]) is not int
            or value["schema_version"] != 1
        ):
            raise ValueError("expected schema_version = 1 and agents table")
        if not isinstance(value["agents"], dict):
            raise ValueError("agents must be a table")
        entries = []
        for name, fields in value["agents"].items():
            if (
                not isinstance(fields, dict)
                or not {"agent", "role"} <= fields.keys()
                or fields.keys() - {"agent", "role", "model", "enabled"}
            ):
                raise ValueError(f"invalid fields for agent {name}")
            entries.append(AgentSpec(name, **fields))
        plan = AgentPlan(tuple(entries), digest(raw))
        plan.validate()
        return plan
    except (UnicodeError, ValueError, TypeError) as error:
        raise FormatError(f"{target}: invalid project agent configuration: {error}") from error


def save(root: Path, project: str, plan: AgentPlan) -> AgentPlan:
    plan.validate()
    target = path(root, project)
    lines = ["schema_version = 1\n", "[agents]\n"]
    for entry in plan.entries:
        lines += [
            f"[agents.{entry.name}]",
            f"agent = {json.dumps(entry.agent)}",
            f"role = {json.dumps(entry.role)}",
            f"enabled = {str(entry.enabled).lower()}",
        ]
        if entry.model is not None:
            lines.append(f"model = {json.dumps(entry.model)}")
        lines.append("")
    raw = ("\n".join(lines) + "\n").encode()
    with handoff_mutex(Repository(root).root / ".aoe-binding-writer"):
        if read(root, project).sha256 != plan.sha256:
            raise FormatError("agents.toml changed while choosing; reread before saving")
        if target.exists():
            history = Repository(root).path(f"projects/{project}/.aoe/agent-config-history")
            history.mkdir(parents=True, exist_ok=True)
            write_atomic(history / f"{uuid4().hex}.toml", target.read_bytes())
        write_atomic(target, raw, replace=target.exists())
    return replace(plan, sha256=digest(raw))


def selection(service: AoEWorkspace) -> str | None:
    """The logical name last explicitly assigned to this exact binding, never desired role."""
    target = service.repository.path(
        (service.binding_path.parent.relative_to(service.root) / "selection.json").as_posix()
    )
    if not target.exists():
        return None
    service.repository.path(target.relative_to(service.root).as_posix(), "file")
    try:
        if target.stat().st_size > 8192:
            raise ValueError("oversized")
        data = json.loads(target.read_bytes())
        if (
            not isinstance(data, dict)
            or set(data) != {"schema_version", "name", "session_id", "requested_model"}
            or type(data["schema_version"]) is not int
            or data["schema_version"] != 1
        ):
            raise ValueError("invalid fields/version")
        AgentSpec(data["name"], "codex", "assistant", data["requested_model"]).validate()
        if not isinstance(data["session_id"], str) or not re.fullmatch(
            r"[0-9a-f]{16}", data["session_id"]
        ):
            raise ValueError("invalid session ID")
        binding = service._read()
        return data["name"] if binding and binding.session_id == data["session_id"] else None
    except (ValueError, TypeError, KeyError) as error:
        raise FormatError(f"Invalid local agent selection: {error}") from error


def record_selection(
    service: AoEWorkspace, name: str, model: str | None, session_id: str | None
) -> None:
    AgentSpec(name, "codex", "assistant", model).validate()
    with service._lock():
        binding = service._read()
        if not binding or not binding.session_id:
            raise FormatError("Cannot record a logical agent before native creation is resolved")
        if binding.session_id != session_id:
            raise FormatError("Conversation changed after open; logical selection was not recorded")
        selection(service)  # malformed local state must not be silently repaired
        target = service.repository.path(
            (service.binding_path.parent.relative_to(service.root) / "selection.json").as_posix()
        )
        write_atomic(
            target,
            (
                json.dumps(
                    {
                        "schema_version": 1,
                        "name": name,
                        "session_id": binding.session_id,
                        "requested_model": model,
                    },
                    indent=2,
                )
                + "\n"
            ).encode(),
            replace=target.exists(),
        )
