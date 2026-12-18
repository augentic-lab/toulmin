"""OE1 interactive project conversation selection; configuration is intent, not live state."""

from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

import typer

from toulmin.adapters.aoe import NATIVE_AGENTS, AoEClient
from toulmin.application import agent_config, native_models
from toulmin.application.agent_config import AgentPlan, AgentSpec
from toulmin.application.aoe import AoEWorkspace, Binding, SessionObservation
from toulmin.application.assistants import helper, helper_role, project_assistants
from toulmin.core.atomic import digest
from toulmin.core.codec import decode
from toulmin.core.documents import FormatError
from toulmin.core.handoffs import validate_applied
from toulmin.core.project import validate_project


@dataclass(frozen=True)
class Existing:
    name: str
    service: AoEWorkspace
    view: SessionObservation
    role: str

    @property
    def binding(self) -> Binding:
        assert self.view.binding is not None
        return self.view.binding


HELPERS = ("assistant", "coworker")


def _service(root: Path, project: str, assistant: str | None, profile: str | None) -> AoEWorkspace:
    from toulmin.cli.aoe import _workspace
    from toulmin.cli.settings import default_profile

    if assistant is None:
        return _workspace(root, project, profile)
    return helper(
        root,
        project,
        assistant,
        AoEClient(profile) if profile else None,
        coworker=helper_role(root, project, assistant) == "coworker",
        default_profile=default_profile(),
    )


class _Target(TypedDict, total=False):
    assistant: str | None
    coworker: str


def _target(name: str, role: str) -> _Target:
    """open_scope keywords selecting the primary, an assistant or a co-worker."""
    if role == "coworker":
        return {"coworker": name}
    return {"assistant": name if role == "assistant" else None}


def _refresh(root: Path, project: str, profile: str | None, name: str, role: str) -> None:
    from toulmin.cli.aoe import _execute

    _execute(
        root,
        project,
        profile,
        lambda service: service.refresh(),
        assistant=name if role in HELPERS else None,
        coworker=role == "coworker",
    )


def _existing(root: Path, project: str, profile: str | None) -> list[Existing]:
    main = _service(root, project, None, profile)
    rows = []
    view = main.session_status()
    if view.binding:
        rows.append(Existing(agent_config.selection(main) or "main", main, view, "primary"))
    for name in project_assistants(root, project):
        service = _service(root, project, name, profile)
        view = service.session_status()
        if view.binding:
            role = "coworker" if helper_role(root, project, name) == "coworker" else "assistant"
            rows.append(Existing(name, service, view, role))
    return rows


def _bootstrap(rows: list[Existing]) -> AgentPlan:
    entries: list[AgentSpec] = []
    names = {row.name for row in rows if row.role in HELPERS}
    for row in rows:
        assert row.view.binding
        name = row.name
        if row.role == "primary" and name in names:
            name = "primary"
            index = 2
            while name in names:
                name = f"primary-{index}"
                index += 1
        entries.append(
            AgentSpec(
                name,
                row.view.binding.agent,
                row.role,
                native_models.selected(row.service, row.view.binding),
            )
        )
    return AgentPlan(tuple(entries))


def _describe(spec: AgentSpec) -> str:
    return (
        f"{spec.name}: {spec.agent} | requested model: {spec.model or 'native default'} | "
        f"{spec.role} | {'enabled' if spec.enabled else 'disabled'}"
    )


def _actual(row: Existing | None) -> str:
    if row is None:
        return "no local conversation"
    binding, model, session = row.view.binding, row.view.model, row.view.session
    assert binding
    observed = model.model if model else "not yet reported"
    state = f"{session.state}/{session.status}" if session else "unavailable (inspect AoE)"
    diagnostic = f" | inspect: {row.view.diagnostics[0]}" if row.view.diagnostics else ""
    return (
        f"actual {row.role}: {binding.agent} | observed model: {observed} | "
        f"{state} | {binding.session_id}{diagnostic}"
    )


def _current(rows: list[Existing], spec: AgentSpec) -> Existing | None:
    return next(
        (
            row
            for row in rows
            if row.role == spec.role and (spec.role == "primary" or row.name == spec.name)
        ),
        None,
    )


def _matches(row: Existing | None, spec: AgentSpec) -> bool:
    if row is None or not row.view.binding:
        return False
    if row.view.binding.agent != spec.agent:
        return False
    if native_models.selected(row.service, row.view.binding) != spec.model:
        return False
    if spec.role == "primary" and agent_config.selection(row.service) not in (None, spec.name):
        return False
    return True


def _edit(plan: AgentPlan, existing: AgentSpec | None = None) -> AgentSpec:
    typer.echo("Native agent: " + ", ".join(NATIVE_AGENTS) + " (agy = antigravity)")
    agent = str(typer.prompt("Agent", default=existing.agent if existing else "codex")).strip()
    if agent == "agy":
        agent = "antigravity"
    model = (
        str(
            typer.prompt(
                "Model ID (empty = native default; availability is checked by the CLI)",
                default=existing.model or "" if existing else "",
                show_default=False,
            )
        ).strip()
        or None
    )
    role_default = (
        existing.role
        if existing
        else ("assistant" if any(entry.role == "primary" for entry in plan.entries) else "primary")
    )
    role = str(typer.prompt("Role (primary/assistant/coworker)", default=role_default)).strip()
    if role == "co-worker":
        role = "coworker"
    default_name = (
        "main"
        if role == "primary"
        else "impl"
        if role == "coworker"
        else ("gemini" if agent == "antigravity" else agent + "-helper")
    )
    name = (
        existing.name
        if existing
        else str(typer.prompt("Project agent name", default=default_name)).strip()
    )
    if existing is None and any(entry.name == name for entry in plan.entries):
        raise FormatError("That project agent name already exists; choose/edit its row instead")
    enabled = typer.confirm(
        "Enabled for this project?", default=existing.enabled if existing else True
    )
    spec = AgentSpec(name, agent, role, model, enabled)
    spec.validate()
    return spec


def _handoff(root: Path, project: str) -> tuple[str, str]:
    service = AoEWorkspace(root, project)
    charter = service.repository.read(f"projects/{project}/PROJECT.md")
    validate_project(charter, project)
    name = charter.header["last_handoff"]
    if not name:
        raise FormatError(
            "Primary replacement needs an applied handoff. Ask the primary to draft one, "
            "confirm it in toulmin decide, then return to open. Nothing was archived"
        )
    path = service.repository.path(f"projects/{project}/sessions/{name}", "file")
    document = decode(path.read_bytes(), str(path))
    validate_applied(service.repository, document, project)
    return path.relative_to(service.root).as_posix(), digest(
        path.read_bytes()
        + service.repository.path(f"projects/{project}/PROJECT.md", "file").read_bytes()
    )


def _archive(row: Existing) -> None:
    binding = row.service._read()  # caller holds the shared binding writer lock
    if not binding or not binding.session_id or binding.session_id != row.binding.session_id:
        raise FormatError("Conversation changed while choosing; reopen the menu")
    client = row.service._client(binding)
    session = client.show(binding.session_id)
    if session.state == "live":
        row.service._check_session(session, binding)
        ready, reason = row.service._ready(client, session.id)
        if not ready:
            raise FormatError("Cannot archive a busy/occupied conversation: " + reason)
        client.archive(session.id)
    elif session.state not in {"archived", "trashed"}:
        raise FormatError("Inspect the stopped conversation in AoE before replacement")


def _check_config(root: Path, project: str, plan: AgentPlan) -> None:
    if agent_config.read(root, project).sha256 != plan.sha256:
        raise FormatError("agents.toml changed while choosing; reopen before applying")


def _apply(
    root: Path,
    project: str,
    plan: AgentPlan,
    spec: AgentSpec,
    rows: list[Existing],
    profile: str | None,
    mode: str,
) -> None:
    from toulmin.cli.aoe import open_scope

    current = _current(rows, spec)
    helper = next((row for row in rows if row.role in HELPERS and row.name == spec.name), None)
    promote = spec.role == "primary" and helper is not None
    changes = current is not None and not _matches(current, spec) or promote
    archives: list[Existing] = []
    if promote and helper is not None:
        archives.append(helper)
    if current and (
        changes
        or not spec.enabled
        or current.view.session is None
        or current.view.session.state != "live"
    ):
        archives.append(current)
    former = next((row for row in rows if row.role == "primary" and row.name == spec.name), None)
    if spec.role in HELPERS and former is not None:
        archives.append(former)
        changes = True
    handoff = _handoff(root, project) if any(row.role == "primary" for row in archives) else None
    typer.echo("Requested: " + _describe(spec))
    typer.echo("Current: " + _actual(current))
    if handoff:
        typer.echo("File-based primary continuity: " + handoff[0])
        typer.echo("Confirm this applied handoff is sufficient. Native chat is not migrated.")
    for row in archives:
        typer.echo(
            f"Will archive {row.role} {row.name}: {row.binding.session_id}; history is retained."
        )
    if changes:
        typer.echo(
            "A new conversation will read project files; native identity/cwd will not "
            "change in place."
        )
    if not typer.confirm("Apply this project agent choice?", default=False):
        typer.echo("Nothing applied.")
        return
    _check_config(root, project, plan)
    if handoff and _handoff(root, project) != handoff:
        raise FormatError(
            "Primary handoff or charter changed while confirming; reopen before applying"
        )
    # All project bindings and configuration share the root writer lock. Never hold it
    # while prompting, and preflight every affected process before the first archive.
    if archives:
        guard = next((row for row in archives if row.role == "primary"), archives[0])
        with guard.service._lock():
            _check_config(root, project, plan)
            for row in archives:
                binding = row.service._read()
                if not binding or binding.session_id != row.binding.session_id:
                    raise FormatError("Conversation changed while choosing; no replacement started")
                assert binding.session_id
                client = row.service._client(binding)
                session = client.show(binding.session_id)
                if session.state == "live":
                    row.service._check_session(session, binding)
                    ready, reason = row.service._ready(client, session.id)
                    if not ready:
                        raise FormatError(
                            "Resolve the native conversation before applying: " + reason
                        )
                elif session.state not in {"archived", "trashed"}:
                    raise FormatError("Inspect the stopped conversation before replacement")
            for row in archives:
                _check_config(root, project, plan)
                if handoff and _handoff(root, project) != handoff:
                    raise FormatError(
                        "Primary continuity changed before archive; reopen before applying"
                    )
                row.service._state()
                _archive(row)
    if not spec.enabled:
        typer.echo("Agent disabled; no conversation started. Other agents are unchanged.")
        return
    if (
        mode == "refresh"
        and current
        and not changes
        and current.view.session
        and current.view.session.state == "live"
    ):
        _refresh(root, project, profile, spec.name, spec.role)
        return
    new_session = current is not None and (
        changes or current.view.session is None or current.view.session.state != "live"
    )

    def check_choice(binding: Binding | None) -> None:
        _check_config(root, project, plan)
        if binding != (current.binding if current else None):
            # Read receipts may legitimately change metadata; session identity may not.
            if (
                not binding
                or not current
                or (binding.session_id, binding.profile, binding.agent)
                != (current.binding.session_id, current.binding.profile, current.binding.agent)
            ):
                raise FormatError("Conversation changed before launch; reopen the menu")

    open_scope(
        root,
        project,
        profile,
        spec.agent,
        **_target(spec.name, spec.role),
        model=spec.model,
        new_session=new_session,
        attach=mode == "open",
        selection=spec.name,
        check_choice=check_choice,
    )


def run(root: Path, project: str, profile: str | None = None, *, mode: str = "open") -> None:
    """One menu selection continues; new/config changes get concrete review before mutation."""
    from toulmin.cli.aoe import open_scope

    plan = agent_config.read(root, project)
    rows = _existing(root, project, profile)
    if plan.sha256 is None:
        plan = _bootstrap(rows)
    typer.echo(f"Project conversations: {project}")
    for index, spec in enumerate(plan.entries, 1):
        typer.echo(f"{index}. {_describe(spec)}")
        typer.echo("   " + _actual(_current(rows, spec)))
    extras = [
        row
        for row in rows
        if not any(row.name == entry.name and row.role == entry.role for entry in plan.entries)
    ]
    for row in extras:
        typer.echo(f"History/unassigned {row.name}: {_actual(row)}")
    typer.echo("n = new agent, e = edit project configuration, q = quit")
    answer = (
        str(typer.prompt("Choose conversation", default="1" if plan.entries else "n"))
        .strip()
        .lower()
    )
    if answer == "q":
        typer.echo("Nothing opened.")
        return
    if answer in {"n", "e"}:
        previous = None
        if answer == "e":
            number = typer.prompt("Edit which agent number?", type=int)
            if not 1 <= number <= len(plan.entries):
                raise FormatError("Invalid project agent number")
            previous = plan.entries[number - 1]
        spec = _edit(plan, previous)
        saved_role = helper_role(root, project, spec.name)
        if spec.role in HELPERS and saved_role not in (None, spec.role):
            raise FormatError(
                f"{spec.name} already exists as {saved_role}; roles never change in place. "
                "Choose another name. Configuration unchanged"
            )
        proposed = plan.with_entry(spec)
        typer.echo("Will save " + str(agent_config.path(root, project)))
        for entry in proposed.entries:
            typer.echo("  " + _describe(entry))
        if not typer.confirm("Save these project preferences?", default=False):
            typer.echo("Configuration unchanged.")
            return
        plan = agent_config.save(root, project, proposed)
        _apply(root, project, plan, spec, rows, profile, mode)
        return
    if not answer.isascii() or not answer.isdecimal() or not 1 <= int(answer) <= len(plan.entries):
        raise FormatError("Choose a listed agent number, n, e or q")
    spec = plan.entries[int(answer) - 1]
    current = _current(rows, spec)
    if (
        current
        and spec.enabled
        and _matches(current, spec)
        and current.view.session
        and current.view.session.state == "live"
    ):
        _check_config(root, project, plan)
        if mode == "refresh":
            _refresh(root, project, profile, spec.name, spec.role)
        else:
            open_scope(root, project, profile, None, **_target(spec.name, spec.role), attach=True)
        return
    if current and spec.enabled and not _matches(current, spec):
        typer.echo("Project configuration differs from this running conversation.")
        if typer.confirm(
            "Continue the current conversation without applying configuration?", default=True
        ):
            if mode == "refresh":
                _refresh(root, project, profile, current.name, current.role)
            else:
                open_scope(
                    root, project, profile, None, **_target(current.name, current.role), attach=True
                )
            return
    _apply(root, project, plan, spec, rows, profile, mode)
