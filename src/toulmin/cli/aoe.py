"""Explicit AoE workspace operations; research approval remains a separate action."""

import json
import os
import shlex
import sys
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, TypedDict

import typer

from toulmin.adapters.aoe import AoEClient, AoEError
from toulmin.adapters.provider_logs import ModelReport, SessionUsage
from toulmin.application.aoe import AoEWorkspace, Binding, WorkspaceView, render_scope
from toulmin.application.attached_context import AttachedContext
from toulmin.application.native_policy import LOCAL, validate_mode
from toulmin.application.sources import ResolvedSource
from toulmin.cli.settings import (
    ACTOR_HINT,
    AGENTS,
    DEFAULT_PROFILE,
    default_agent,
    default_attach,
    default_profile,
    resolve_actor,
    root_option,
)
from toulmin.cli.terminal import colour, sayer
from toulmin.core.documents import FormatError
from toulmin.core.identifiers import validate_project_name
from toulmin.protocols import workspace_handoff as workspace_handoffs
from toulmin.protocols.handoff import apply_handoff, draft_handoff

app = typer.Typer(
    help="Bind research sessions and explicitly refresh their context.", no_args_is_help=True
)

Project = Annotated[
    str | None,
    typer.Argument(help="Research project name; omit (or pass --workspace) for the workspace."),
]
Workspace = Annotated[
    bool, typer.Option("--workspace", help="Select the workspace scope explicitly.")
]
Root = Annotated[Path, root_option("Research workbench root.")]
Profile = Annotated[
    str | None, typer.Option("--profile", help="AoE profile; defaults to saved binding.")
]
Assistant = Annotated[
    str | None,
    typer.Option(
        "--assistant", help="Named assistant of the selected scope; omitted selects the primary."
    ),
]
Coworker = Annotated[
    str | None,
    typer.Option(
        "--coworker",
        help="Named co-worker of a source-backed project: edits the primary's working tree "
        "with its own context and receipt.",
    ),
]
SharedOk = Annotated[
    bool,
    typer.Option(
        "--shared-worktree-ok",
        help="Confirm creating a co-worker that edits the primary's working tree without a "
        "terminal prompt.",
    ),
]
Agy = Annotated[
    bool,
    typer.Option(
        "--agy",
        help="Open the selected scope's agy assistant (default name: gemini) and attach. "
        "--assistant selects another name; --no-attach prints state only.",
    ),
]
Model = Annotated[
    str | None,
    typer.Option(
        "--model", help="Native model ID for a new conversation; reuse never silently changes it."
    ),
]


class _DeferredOpen(TypedDict, total=False):
    defer_startup: bool


def agy_options(
    agy: bool,
    agent: str | None,
    assistant: str | None,
    attach: bool | None,
    *,
    codex_sandbox: str | None = None,
) -> tuple[str | None, str | None, bool | None]:
    """Normalize the explicit shortcut before discovery, setup or session mutations."""
    if not agy:
        return agent, assistant, attach
    if agent not in (None, "antigravity"):
        raise typer.BadParameter("--agy requires --agent antigravity", param_hint="--agent")
    if codex_sandbox is not None:
        raise typer.BadParameter("--codex-sandbox cannot be used with --agy", param_hint="--agy")
    from toulmin.application.assistants import validate_name

    try:
        name = validate_name(assistant if assistant is not None else "gemini")
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--assistant") from error
    return "antigravity", name, True if attach is None else attach


def _select(project: str | None, workspace: bool) -> str | None:
    """Omitted PROJECT selects the workspace (contract 2.2); never inferred from history."""
    if project is not None and workspace:
        raise typer.BadParameter("give PROJECT or --workspace, not both", param_hint="project")
    if project is not None:
        try:
            validate_project_name(project)
        except ValueError as error:
            raise typer.BadParameter(str(error), param_hint="project") from error
    return project


def _selector(project: str | None) -> list[str]:
    return ["--workspace"] if project is None else [project]


def _workspace(
    root: Path, project: str | None, profile: str | None, *, offline: bool = False
) -> AoEWorkspace:
    if project is not None:
        validate_project_name(project)
    client = AoEClient(profile) if profile is not None and not offline else None
    if client is not None or offline:
        return AoEWorkspace(root, project, client=client)
    # Without --profile, a saved binding's profile wins; this default serves new bindings.
    return AoEWorkspace(root, project, client=None, default_profile=default_profile())


def helper_flag(root: Path, project: str | None, name: str) -> str:
    """``--coworker`` or ``--assistant`` for a named helper, from its saved role."""
    from toulmin.application.assistants import helper_role

    try:
        return "--coworker" if helper_role(root, project, name) == "coworker" else "--assistant"
    except (OSError, ValueError):
        return "--assistant"  # the helper's own commands report a damaged identity


def helper_selection(assistant: str | None, coworker: str | None) -> tuple[str | None, bool]:
    if assistant is not None and coworker is not None:
        raise typer.BadParameter(
            "give --assistant or --coworker, not both", param_hint="--coworker"
        )
    return (coworker, True) if coworker is not None else (assistant, False)


def _refresh_command(
    root: Path, project: str | None, profile: str | None, assistant: str | None = None
) -> str:
    args = ["toulmin", "aoe", "refresh", *_selector(project), "--root", str(root.absolute())]
    if profile is not None:
        args.extend(("--profile", profile))
    if assistant is not None:
        args.extend((helper_flag(root, project, assistant), assistant))
    return shlex.join(args)


def _recovery(
    root: Path, project: str | None, profile: str | None, assistant: str | None = None
) -> None:
    selected = profile or default_profile() or DEFAULT_PROFILE
    local = Path.home() / ".local/bin/aoe"
    command = os.environ.get("TOULMIN_AOE_COMMAND") or (
        str(local) if local.is_file() and os.access(local, os.X_OK) else "aoe"
    )
    typer.echo("Inspect the native session in its AoE profile and resolve startup prompts:")
    typer.echo(shlex.join([command, "-p", selected]))
    typer.echo("Then refresh after the native input is ready:")
    typer.echo(_refresh_command(root, project, profile, assistant))
    typer.echo(
        "For uncertain delivery, inspect first; add --resend only to explicitly retry delivery."
    )


def _undelivered(view: WorkspaceView, bound_only: bool) -> bool:
    binding = view.binding
    return (
        binding is not None
        and binding.session_id is not None
        and binding.delivery == "prepared"
        and not bound_only
    )


def _model_line(model: ModelReport | None, agent: str) -> str:
    """Observed model from the native CLI, independent of any requested launch model."""
    if model is None:
        return "Model: not yet reported by the native CLI"
    effort = f", effort {model.effort}" if model.effort else ""
    if agent == "antigravity":
        return f"Model: {model.model}{effort} (reported by the native status receipt)"
    return f"Model: {model.model}{effort} (reported by the {agent} session log)"


def _usage_line(usage: SessionUsage, agent: str | None = None) -> str:
    """The native conversation's tokens so far (R6); a long one is worth a handoff."""
    requests = f"{usage.requests} requests, " if usage.requests is not None else ""
    context = ""
    if usage.context_tokens is not None:
        context = f"; context now {_size(usage.context_tokens)}"
        if usage.context_window:
            context += f" of {_size(usage.context_window)}"
    source = "native status receipt" if agent == "antigravity" else "session log"
    return (
        f"Tokens: {requests}input {_size(usage.input_tokens)} (cached "
        f"{_size(usage.cached_input_tokens)}), output {_size(usage.output_tokens)}{context} "
        f"(from the {source})"
    )


def _size(value: int | None) -> str:
    if value is None:
        return "not reported"
    return f"{value / 1e6:.2f}M" if value >= 1e6 else f"{value / 1e3:.1f}k"


def _card(root: Path, project: str) -> str | None:
    """The project card (UX3) for ``open``; None falls back to the full state view."""
    from toulmin.application.build import project_map
    from toulmin.cli import decide
    from toulmin.cli import research_map as view
    from toulmin.protocols.project_card import project_card

    try:
        report = project_map(root, project)
        if report.errors:
            return None  # the state view lists the errors in full
        waiting = [item for item in decide.inventory(root).items if item.project == project]
        glyphs = view.Glyphs(view.ascii_default())
        return view.render_card(
            project_card(root, project, report), waiting, view.terminal_width(), glyphs
        )
    except (OSError, ValueError):
        return None


def _shared_line(view: WorkspaceView) -> str:
    path = view.session.path if view.session is not None else None
    where = f" {path}" if path is not None else ""
    return (
        f"Shared working tree{where}: its edits are not separated from the primary's; "
        "review git diff before committing."
    )


def _coworkers_here(root: Path, project: str) -> list[str]:
    """Names of the project's co-workers, for the primary's view (CW3)."""
    from toulmin.application.assistants import helper_role, scope_assistants

    try:
        return [
            name
            for name in scope_assistants(root, project)
            if helper_role(root, project, name) == "coworker"
        ]
    except (OSError, ValueError):
        return []


def _present(
    view: WorkspaceView,
    root: Path,
    project: str | None,
    *,
    bound_only: bool = False,
    offline: bool = False,
    card: bool = False,
) -> None:
    say = sayer()
    say(f"Root: {root.absolute()}")
    say("Scope: " + ("Workspace" if project is None else f"Project: {project}") + "\n")
    if view.coworker and view.assistant:
        say(f"Session role: co-worker {view.assistant} | primary is unchanged")
        say(_shared_line(view))
        say("")
    elif view.assistant:
        say(f"Session role: assistant {view.assistant} | primary is unchanged\n")
    elif project is not None:
        sharing = _coworkers_here(root, project)
        if sharing:
            say(f"Shared working tree: co-worker(s) {', '.join(sharing)} edit it too\n")
    shown = _card(root, project) if card and project is not None else None
    if shown is not None:
        typer.echo(colour(shown), nl=False)  # laid out to the terminal width already
    else:
        say(render_scope(view.research), nl=False)
    say("\nBINDING")
    binding = view.binding
    if binding is None:
        say("No saved binding.")
    else:
        say(
            f"Profile: {binding.profile} | agent: {binding.agent} | "
            f"session: {binding.session_id or 'unresolved'}"
        )
        if binding.title:
            say(f"Title: {binding.title} | binding version {binding.version}")
        say(_model_line(view.model, binding.agent))
        if view.usage is not None:
            say(_usage_line(view.usage, binding.agent))
        if view.session is not None:
            say(f"Session state: {view.session.state} | status: {view.session.status or 'unknown'}")
            if view.session.group is not None:
                say(f"AoE group: {view.session.group or '(ungrouped)'}")
                if view.assistant:
                    say(
                        "Sidebar: use Manual groups (terminal) or Groups (web) to keep "
                        "this scope's conversations together; repository views follow native cwd."
                    )
    say(f"\nCONTEXT\n{view.context_status}")
    if binding is not None:
        say(f"Delivery: {binding.delivery}")
    say("Submitted is not acknowledged. A context-read receipt is not research approval.")
    if view.context_path is not None:
        say(f"Read context: {view.context_path}")
        say("After reading it and the listed snapshots, run its context-read receipt command.")
    if bound_only:
        say("Binding prepares files only; no message was sent to the native session.")
    if view.diagnostics:
        say("\nDIAGNOSTICS")
        for message in view.diagnostics:
            say(message)
    if _undelivered(view, bound_only):
        say(
            "\nCONTEXT NOT DELIVERED: the native agent has not been sent its research context "
            "and works from AGENTS.md alone until it is."
        )
    if binding and (
        binding.delivery in {"sending", "uncertain"}
        or (binding.delivery == "prepared" and not bound_only)
        or binding.session_id is None
        or (view.session is None and not offline)
        or (view.session is not None and view.session.state != "live")
    ):
        _recovery(root, project, binding.profile, view.assistant)
    elif view.context_status.startswith("stale"):
        say("Refresh the saved context:")
        say(_refresh_command(root, project, binding.profile if binding else None, view.assistant))
    elif view.assistant and "updates available" in view.context_status:
        subject = "workspace" if project is None else "project"
        say(f"New {subject} data is available; refresh when this assistant's task needs it.")


def _execute(
    root: Path,
    project: str | None,
    profile: str | None,
    action: Callable[[AoEWorkspace], WorkspaceView],
    *,
    offline: bool = False,
    json_output: bool = False,
    attach: bool = False,
    bound_only: bool = False,
    recovery_on_error: bool = False,
    card: bool = True,  # UX5: every project screen shows the card, not the agent's state card
    assistant: str | None = None,
    coworker: bool = False,
    required_agent: str | None = None,
    selection: str | None = None,
    selected_model: str | None = None,
) -> None:
    workspace = None
    try:
        if assistant is None:
            workspace = _workspace(root, project, profile, offline=offline)
        else:
            from toulmin.application.assistants import helper

            client = AoEClient(profile) if profile is not None and not offline else None
            workspace = helper(
                root,
                project,
                assistant,
                client,
                coworker=coworker,
                default_profile=default_profile(),
                required_agent=required_agent,
            )
        view = action(workspace)
        if selection is not None:
            from toulmin.application.agent_config import record_selection

            record_selection(
                workspace,
                selection,
                selected_model,
                view.binding.session_id if view.binding else None,
            )
        if json_output:
            typer.echo(json.dumps(asdict(view), indent=2, sort_keys=True, default=str))
        else:
            _present(view, root, project, bound_only=bound_only, offline=offline, card=card)
        if view.research.errors or view.context_status.startswith("invalid"):
            raise typer.Exit(1)
        if attach:
            binding, session = view.binding, view.session
            if (
                binding is None
                or session is None
                or binding.session_id != session.id
                or session.state != "live"
                or binding.agent != session.tool
            ):
                raise AoEError("Cannot attach: no verified live bound session")
            client = workspace.client or AoEClient(binding.profile)
            if binding.delivery == "prepared" and binding.context:
                typer.echo(
                    "Startup context is waiting. Resolve native prompts; Toulmin will retry "
                    "once ready while attached (up to 3 minutes)."
                )
            with AttachedContext(workspace, client, view) as context:
                code = client.attach(session.id)
            if context.latest is not None:
                view = context.latest
            elif context.thread is not None:
                # Another refresh/read receipt may have completed while attached.
                # Re-read files before repeating an obsolete delivery warning.
                view = workspace.status(check_session=False)
            if _undelivered(view, bound_only):
                # Attaching replaced the screen that carried the warning (R7).
                typer.echo("Context still not delivered. When the native prompt is ready, run:")
                typer.echo(_refresh_command(root, project, binding.profile, assistant))
                current = view.binding
                if current and (current.session_id, current.profile) == (
                    binding.session_id,
                    binding.profile,
                ):
                    reason = context.last_reason
                    if reason is None:
                        # Observe once after detaching, never delay entering the terminal
                        # or send context merely to obtain a startup diagnostic.
                        ready, observed_reason = client.ready(session.id)
                        reason = None if ready else observed_reason
                    if reason:
                        typer.echo("Native startup: " + reason)
            if code:
                raise typer.Exit(code)
    except (AoEError, OSError, ValueError) as error:
        typer.echo(f"Error: {error}", err=True)
        if recovery_on_error:
            selected = profile
            if workspace is not None and selected is None:
                try:
                    saved = workspace.status(check_session=False)
                    if saved.binding is not None:
                        selected = saved.binding.profile
                except (AoEError, OSError, ValueError):
                    # Keep the original error visible if recovery metadata is also corrupt.
                    pass
            _recovery(root, project, selected, assistant)
        from toulmin.application.sources import SourceSelectionRequired

        raise typer.Exit(2 if isinstance(error, SourceSelectionRequired) else 1) from error


Agent = Annotated[
    str | None,
    typer.Option(
        "--agent",
        help="Native CLI: codex, claude or antigravity (agy). Default: the replaced binding's, "
        "then the config, then codex. An existing session keeps its own.",
    ),
]
NewSession = Annotated[
    bool,
    typer.Option(
        "--new-session", help="Replace an archived binding, or retry a launch that left no session."
    ),
]
Attach = Annotated[
    bool | None,
    typer.Option(
        "--attach/--no-attach",
        help="Attach after printing state (default: the config's aoe.attach, else stay here).",
        show_default=False,
    ),
]


def _validate_codex_sandbox(value: str | None) -> str | None:
    if value is not None:
        try:
            validate_mode(value)
        except ValueError as error:
            raise typer.BadParameter(str(error)) from error
    return value


CodexSandbox = Annotated[
    str | None,
    typer.Option(
        "--codex-sandbox",
        callback=_validate_codex_sandbox,
        help="Save this external-source scope's native Codex choice: workspace-write "
        "(code and records writable) or inherit (keep native settings). Changing an "
        "existing session requires archived replacement with --new-session.",
    ),
]


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _choose_codex_sandbox(root: Path, source: ResolvedSource, stale: bool) -> str:
    if stale:
        typer.echo("Saved native launch policy is stale: source checkout or records root changed.")
    typer.echo("Native Codex scoped launch permissions:")
    typer.echo(f"Code directory (native cwd): {source.path}")
    typer.echo(f"Research records directory (--add-dir): {root.absolute()}")
    typer.echo(
        "workspace-write requests write access to both directories for this scope. "
        "Native trust prompts, approvals and managed restrictions still apply. "
        "Choose inherit to keep native settings; restrictive settings may refuse --add-dir."
    )
    if not _interactive():
        raise FormatError(
            "No interactive terminal: explicitly choose --codex-sandbox workspace-write "
            f"or --codex-sandbox inherit. The scope-local choice is saved in {root / LOCAL}"
        )
    return (
        "workspace-write"
        if typer.confirm("Save workspace-write for this scope? (No saves inherit)", default=False)
        else "inherit"
    )


@app.command("open")
def open_workspace(
    project: Project = None,
    workspace: Workspace = False,
    root: Root = Path("."),
    profile: Profile = None,
    agent: Agent = None,
    new_session: NewSession = False,
    attach: Attach = None,
    codex_sandbox: CodexSandbox = None,
    assistant: Assistant = None,
    coworker: Coworker = None,
    shared_worktree_ok: SharedOk = False,
    agy: Agy = False,
    model: Model = None,
) -> None:
    """Open or recover one research session, with checked context delivery."""
    agent, assistant, attach = agy_options(
        agy, agent, assistant, attach, codex_sandbox=codex_sandbox
    )
    project = _select(project, workspace)
    open_scope(
        root,
        project,
        profile,
        agent,
        new_session=new_session,
        attach=attach,
        codex_sandbox=codex_sandbox,
        assistant=assistant,
        agy=agy,
        model=model,
        coworker=coworker,
        shared_worktree_ok=shared_worktree_ok,
    )


def open_scope(
    root: Path,
    project: str | None,
    profile: str | None,
    agent: str | None,
    *,
    new_session: bool = False,
    attach: bool | None = None,
    codex_sandbox: str | None = None,
    assistant: str | None = None,
    agy: bool = False,
    model: str | None = None,
    selection: str | None = None,
    check_choice: Callable[[Binding | None], None] | None = None,
    coworker: str | None = None,
    shared_worktree_ok: bool = False,
) -> None:
    """Shared by ``aoe open`` and ``toulmin open``: flags first, then preferences."""
    if coworker is not None:
        if agy or assistant is not None:
            raise typer.BadParameter(
                "--coworker cannot be combined with --assistant or --agy",
                param_hint="--coworker",
            )
        if project is None:
            raise typer.BadParameter(
                "co-workers belong to a source-backed project; give PROJECT",
                param_hint="--coworker",
            )
        if codex_sandbox is not None:
            try:
                validate_mode(codex_sandbox)
            except ValueError as error:
                raise typer.BadParameter(str(error), param_hint="--codex-sandbox") from error
        return _open_coworker(
            root,
            project,
            profile,
            agent,
            coworker,
            new_session=new_session,
            attach=attach,
            codex_sandbox=codex_sandbox,
            model=model,
            selection=selection,
            check_choice=check_choice,
            shared_worktree_ok=shared_worktree_ok,
        )
    agent, assistant, attach = agy_options(
        agy, agent, assistant, attach, codex_sandbox=codex_sandbox
    )
    if agent is not None and agent not in AGENTS:
        raise typer.BadParameter("expected codex, claude or antigravity", param_hint="--agent")
    if project is not None:
        from toulmin.application.agent_config import read

        try:
            configured = read(root, project)
        except (OSError, ValueError) as error:
            raise typer.BadParameter(str(error), param_hint="agents.toml") from error
        if configured.sha256 and selection is None:
            typer.echo(
                "Project agent preferences are available; explicit flags keep direct behavior. "
                "Use interactive open to review role/model changes."
            )
    if codex_sandbox is not None:
        try:
            validate_mode(codex_sandbox)
        except ValueError as error:
            raise typer.BadParameter(str(error), param_hint="--codex-sandbox") from error
    fallback = default_agent()
    entering = default_attach() if attach is None else attach
    deferred: _DeferredOpen = {"defer_startup": True} if entering else {}

    def launch(service: AoEWorkspace) -> WorkspaceView:
        if model is not None or check_choice is not None:
            from toulmin.application.native_models import validate_model

            validate_model(model)
            return service.open(
                agent,
                new_session=new_session,
                fallback_agent=fallback,
                model=model,
                check_choice=check_choice,
                codex_sandbox=codex_sandbox,
                choose_codex_sandbox=(
                    lambda source, stale: _choose_codex_sandbox(root, source, stale)
                )
                if assistant is None
                else None,
                **deferred,
            )
        # Legacy/non-source calls keep their original application interface and behavior.
        if assistant is not None:
            if codex_sandbox is not None:
                raise FormatError(
                    "--codex-sandbox is a primary source-write grant; omit it for assistants"
                )
            return service.open(agent, new_session=new_session, fallback_agent=fallback, **deferred)
        if codex_sandbox is not None or (root / "sources.toml").exists():
            return service.open(
                agent,
                new_session=new_session,
                fallback_agent=fallback,
                codex_sandbox=codex_sandbox,
                choose_codex_sandbox=lambda source, stale: _choose_codex_sandbox(
                    root, source, stale
                ),
                **deferred,
            )
        return service.open(agent, new_session=new_session, fallback_agent=fallback, **deferred)

    _execute(
        root,
        project,
        profile,
        launch,
        attach=entering,
        recovery_on_error=True,
        assistant=assistant,
        required_agent="antigravity" if agy else None,
        selection=selection,
        selected_model=model,
    )


def _open_coworker(
    root: Path,
    project: str,
    profile: str | None,
    agent: str | None,
    name: str,
    *,
    new_session: bool,
    attach: bool | None,
    codex_sandbox: str | None,
    model: str | None,
    selection: str | None,
    check_choice: Callable[[Binding | None], None] | None,
    shared_worktree_ok: bool,
) -> None:
    """Create (after typed confirmation) or reuse a co-worker in the primary's tree (CW2)."""
    from toulmin.application.assistants import AoECoworker
    from toulmin.application.native_models import validate_model

    if agent is not None and agent not in AGENTS:
        raise typer.BadParameter("expected codex, claude or antigravity", param_hint="--agent")
    fallback = default_agent()
    entering = default_attach() if attach is None else attach
    deferred: _DeferredOpen = {"defer_startup": True} if entering else {}

    def launch(service: AoEWorkspace) -> WorkspaceView:
        assert isinstance(service, AoECoworker)
        validate_model(model)
        creating = service.creation_agent(agent, new_session, fallback)
        sandbox = codex_sandbox
        if creating is not None:
            _confirm_coworker(service, creating, shared_worktree_ok)
            saved = service.directory / "launch.json"
            if creating == "codex" and sandbox is None and not saved.exists() and _interactive():
                typer.echo(
                    "Codex launch permissions for this co-worker: workspace-write requests "
                    "write access to the working tree and the records root; inherit keeps "
                    "native settings. Native prompts and approvals still apply."
                )
                sandbox = (
                    "workspace-write"
                    if typer.confirm("Use workspace-write for this co-worker?", default=False)
                    else "inherit"
                )
        elif codex_sandbox is not None:
            raise FormatError(
                "Existing co-worker permissions are preserved. Omit --codex-sandbox to reuse "
                "it; to change them, archive it in AoE, then open --new-session"
            )
        return service.open(
            agent,
            new_session=new_session,
            fallback_agent=fallback,
            codex_sandbox=sandbox,
            model=model,
            check_choice=check_choice,
            **deferred,
        )

    _execute(
        root,
        project,
        profile,
        launch,
        attach=entering,
        recovery_on_error=True,
        assistant=name,
        coworker=True,
        selection=selection,
        selected_model=model,
    )


def _confirm_coworker(service: AoEWorkspace, agent: str, confirmed: bool) -> None:
    from toulmin.application.assistants import AoECoworker

    assert isinstance(service, AoECoworker)
    where, who = service.shared_tree()
    typer.echo(f"Co-worker {service.name} ({agent}) will edit the primary's working tree directly:")
    typer.echo(f"  {where}")
    typer.echo(f"  {who}")
    typer.echo(
        "  Its edits are not separated from the primary's; review `git diff` before committing."
    )
    if confirmed:
        typer.echo("Confirmed by --shared-worktree-ok.")
        return
    if not _interactive():
        raise FormatError(
            "No interactive terminal: creating a co-worker needs --shared-worktree-ok. "
            "Nothing was created"
        )
    typed = str(typer.prompt("Type the co-worker name to confirm", default="")).strip()
    if typed != service.name:
        raise FormatError("Co-worker not confirmed; nothing was created")


@app.command("bind")
def bind_workspace(
    project: Project = None,
    workspace: Workspace = False,
    root: Root = Path("."),
    profile: Profile = None,
    assistant: Assistant = None,
    coworker: Coworker = None,
    session: Annotated[
        str | None,
        typer.Option("--session", help="Session ID; omitted means the current native session."),
    ] = None,
    replace_existing: Annotated[
        bool, typer.Option("--replace", help="Explicitly replace an existing or relocated binding.")
    ] = False,
) -> None:
    """Bind an existing session and prepare context files without sending a message."""
    project = _select(project, workspace)
    assistant, is_coworker = helper_selection(assistant, coworker)
    _execute(
        root,
        project,
        profile,
        lambda service: service.bind(session, replace_existing=replace_existing),
        bound_only=True,
        assistant=assistant,
        coworker=is_coworker,
    )


@app.command("status")
def workspace_status(
    project: Project = None,
    workspace: Workspace = False,
    root: Root = Path("."),
    profile: Profile = None,
    assistant: Assistant = None,
    coworker: Coworker = None,
    offline: Annotated[
        bool, typer.Option("--offline", help="Read saved files only; do not invoke or require AoE.")
    ] = False,
    json_output: Annotated[
        bool, typer.Option("--json", help="Print structured state as JSON.")
    ] = False,
) -> None:
    """Show current research, binding and context receipt state."""
    project = _select(project, workspace)
    assistant, is_coworker = helper_selection(assistant, coworker)
    _execute(
        root,
        project,
        profile,
        lambda service: service.status(check_session=not offline),
        offline=offline,
        json_output=json_output,
        assistant=assistant,
        coworker=is_coworker,
    )


@app.command("refresh")
def refresh_workspace(
    project: Project = None,
    workspace: Workspace = False,
    root: Root = Path("."),
    profile: Profile = None,
    assistant: Assistant = None,
    coworker: Coworker = None,
    resend: Annotated[
        bool,
        typer.Option(
            "--resend", help="Explicitly retry previously submitted or uncertain delivery."
        ),
    ] = False,
) -> None:
    """Prepare changed research context and submit it only when the native session is ready."""
    project = _select(project, workspace)
    assistant, is_coworker = helper_selection(assistant, coworker)
    if project is not None:
        from toulmin.application.agent_config import read

        try:
            plan = read(root, project)
            if plan.sha256 and _interactive() and assistant is None and not resend:
                from toulmin.cli.agent_entry import run

                run(root, project, profile, mode="refresh")
                return
            if plan.sha256:
                typer.echo(
                    "Project agent preferences are available; role/model changes need "
                    "interactive open confirmation."
                )
        except (AoEError, OSError, ValueError) as error:
            typer.echo(f"Error: {error}", err=True)
            raise typer.Exit(1) from error
    _execute(
        root,
        project,
        profile,
        lambda service: service.refresh(resend=resend),
        recovery_on_error=True,
        assistant=assistant,
        coworker=is_coworker,
    )


@app.command("ack")
def acknowledge_context(
    token: Annotated[str, typer.Option("--token", help="Receipt token from the context file.")],
    project: Project = None,
    workspace: Workspace = False,
    root: Root = Path("."),
    profile: Profile = None,
    assistant: Assistant = None,
    coworker: Coworker = None,
) -> None:
    """Record a context-read receipt; this does not approve research changes."""
    project = _select(project, workspace)
    assistant, is_coworker = helper_selection(assistant, coworker)
    _execute(
        root,
        project,
        profile,
        lambda service: service.acknowledge(token),
        offline=True,
        assistant=assistant,
        coworker=is_coworker,
    )


@app.command("assistants")
def list_assistants(
    project: Project = None,
    workspace: Workspace = False,
    root: Root = Path("."),
    offline: Annotated[bool, typer.Option("--offline", help="Read saved files only.")] = False,
    json_output: Annotated[
        bool, typer.Option("--json", help="Print primary and assistant state as JSON.")
    ] = False,
) -> None:
    """List the scope's primary, co-workers and named persistent assistant sessions."""
    from toulmin.application.assistants import helper, helper_role, scope_assistants

    project = _select(project, workspace)
    try:
        services = [AoEWorkspace(root, project)] + [
            helper(root, project, name, coworker=helper_role(root, project, name) == "coworker")
            for name in scope_assistants(root, project)
        ]
        views = [service.status(check_session=not offline) for service in services]
        if json_output:
            typer.echo(json.dumps([asdict(view) for view in views], indent=2, default=str))
        else:
            for view in views:
                kind = "co-worker" if view.coworker else "assistant"
                role = f"{kind} {view.assistant}" if view.assistant else "primary"
                binding = view.binding
                identity = (
                    f"{binding.agent} | {binding.profile}/{binding.session_id or 'unresolved'}"
                    if binding
                    else "no local binding"
                )
                typer.echo(f"{role}: {identity} | {view.context_status}")
                if view.coworker:
                    typer.echo(f"  {_shared_line(view)}")
                if view.assistant:
                    from toulmin.core.scope import Scope

                    runs = Scope(project).records("runs")
                    typer.echo(f"  Drafts: {runs}/assistants/{view.assistant}/drafts/")
                for problem in view.diagnostics:
                    typer.echo(f"  {problem}")
        if any(view.research.errors or "invalid" in view.context_status for view in views):
            raise typer.Exit(1)
    except (OSError, ValueError) as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(1) from error


@app.command("share")
def share_assistant_result(
    input_path: Annotated[
        str, typer.Option("--input", help="Own draft path relative to records root.")
    ],
    assistant: Annotated[
        str | None, typer.Option("--assistant", help="Assistant that owns the draft.")
    ] = None,
    coworker: Annotated[
        str | None, typer.Option("--coworker", help="Co-worker that owns the draft.")
    ] = None,
    project: Project = None,
    workspace: Workspace = False,
    root: Root = Path("."),
    profile: Profile = None,
) -> None:
    """Freeze an unconfirmed assistant or co-worker note for the primary's next refresh.

    A co-worker's note also records the shared working tree's git status at share time.
    """
    from toulmin.application.assistants import helper

    project = _select(project, workspace)
    name, is_coworker = helper_selection(assistant, coworker)
    if name is None:
        raise typer.BadParameter("give --assistant NAME or --coworker NAME")
    try:
        client = AoEClient(profile) if profile else None
        service = helper(root, project, name, client, coworker=is_coworker)
        path = service.share(input_path)
        typer.echo(f"Shared unconfirmed note: {path.relative_to(service.root)}")
        typer.echo(
            "No research approval implied. Primary reads it on its next explicit open/refresh:"
        )
        typer.echo(_refresh_command(root, project, None))
    except (AoEError, OSError, ValueError) as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(1) from error


@app.command("handoff")
def workspace_handoff(
    project: Annotated[
        str | None,
        typer.Argument(help="Project name; omit (or pass --workspace) for the workspace."),
    ] = None,
    root: Root = Path("."),
    workspace: Annotated[
        bool, typer.Option("--workspace", help="Select the workspace scope explicitly.")
    ] = False,
    input_path: Annotated[
        str | None,
        typer.Option(
            "--input", help="Structured session summary (YAML + Markdown), relative to --root."
        ),
    ] = None,
    apply_path: Annotated[
        str | None,
        typer.Option(
            "--apply",
            help="Generated handoff draft.md, not a proposal or summary; relative to --root.",
        ),
    ] = None,
    actor: Annotated[
        str | None,
        typer.Option("--confirmed-by", help="Researcher; defaults to $TOULMIN_ACTOR, then config."),
    ] = None,
    confirm: Annotated[
        bool, typer.Option("--confirm", help="Confirm this handoff application.")
    ] = False,
) -> None:
    """Draft or explicitly apply a handoff; window exit never confirms or closes a session."""
    if project is not None and workspace:
        raise typer.BadParameter("give PROJECT or --workspace, not both", param_hint="project")
    if apply_path is not None and input_path is not None:
        raise typer.BadParameter("--apply and --input are mutually exclusive")
    if apply_path is None and (confirm or actor is not None):
        raise typer.BadParameter("--confirm/--confirmed-by require --apply")
    if project is None:
        _workspace_handoff(root, input_path, apply_path, actor, confirm)
        return
    try:
        validate_project_name(project)
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="project") from error
    if apply_path is not None:
        actor = resolve_actor(actor)
        if actor is None:
            raise typer.BadParameter(f"--apply requires an actor: {ACTOR_HINT}")
    try:
        path = (
            draft_handoff(root, project, input_path)
            if apply_path is None
            else apply_handoff(root, project, apply_path, actor or "", confirm)
        )
    except (OSError, ValueError) as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(1) from error
    typer.echo(path.relative_to(root.absolute()).as_posix())


def _workspace_handoff(
    root: Path, input_path: str | None, apply_path: str | None, actor: str | None, confirm: bool
) -> None:
    """Workspace scope: a sealed draft, a preview, or a confirmed session record."""
    if input_path is None and apply_path is None:
        raise typer.BadParameter("the workspace handoff needs --input SUMMARY or --apply DRAFT")
    if apply_path is not None and actor is not None and not confirm:
        typer.echo(
            "Error: not applied; confirmation missing. Review the preview, then rerun with "
            "--confirm.",
            err=True,
        )
        raise typer.Exit(1)
    if confirm:
        actor = resolve_actor(actor)
        if actor is None:
            raise typer.BadParameter(f"--confirm requires an actor: {ACTOR_HINT}")
    root_text = str(root.absolute())
    try:
        if input_path is not None:
            outcome = workspace_handoffs.draft(root, input_path)
        else:
            assert apply_path is not None
            outcome = workspace_handoffs.apply(root, apply_path, actor, confirmed=confirm)
    except (OSError, ValueError) as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(1) from error
    typer.echo(f"Root: {root_text}")
    typer.echo("Scope: Workspace")
    if outcome.status in {"applied", "recovered", "replayed"}:
        handoff_result(outcome)
        return
    handoff_preview(outcome, root)


def handoff_result(outcome: workspace_handoffs.HandoffOutcome) -> None:
    loaded = outcome.loaded
    typer.echo(f"Draft: {loaded.path}")
    typer.echo(f"Record: {outcome.record}")
    if outcome.status == "replayed":
        typer.echo("Already applied; nothing written.")
    if outcome.status == "recovered":
        typer.echo("Interrupted application finished from the journal.")
    for note in outcome.problems:
        typer.echo(f"Note: {note}")
    typer.echo(f"Recorded next step: {loaded.draft.next_step}")
    typer.echo("Changed: WORKSPACE.md next_step and last_handoff only")


def handoff_preview(
    outcome: workspace_handoffs.HandoffOutcome, root: Path, *, commands: bool = True
) -> None:
    """The sealed draft as apply will check it; ``commands`` adds the apply line."""
    loaded = outcome.loaded
    root_text = str(root.absolute())
    if outcome.status == "incomplete":
        typer.echo("State: publication incomplete")
    typer.echo(f"Draft: {loaded.path}")
    typer.echo(f"Seal: {loaded.seal[:16]}")
    typer.echo(f"Base WORKSPACE.md: {loaded.draft.base_workspace_sha256[:16]}")
    changes = ", ".join(loaded.draft.confirmed_changes) or "none cited"
    typer.echo(f"Confirmed changes: {changes}")
    typer.echo(f"Next step: {loaded.draft.next_step}")
    typer.echo("")
    typer.echo(loaded.body.rstrip("\n"))
    typer.echo("")
    for problem in outcome.problems:
        typer.echo(f"Refused now: {problem}")
    uncited = workspace_handoffs.uncited_receipts(root, loaded.draft.confirmed_changes)
    if uncited:
        typer.echo(
            "Warning: workspace changes applied since the last handoff are not cited by this "
            "summary: " + ", ".join(uncited)
        )
        typer.echo(
            "The summary may still describe them as pending. Ask the agent to draft the "
            "handoff again citing them, or apply knowing the record will not list them."
        )
    typer.echo(
        "Confirming records this summary only: no direction, resource or project changes, "
        "and pending ideas stay pending."
    )
    if not commands:
        return
    typer.echo(
        "Apply: "
        + " ".join(
            shlex.quote(word)
            for word in (
                "toulmin", "aoe", "handoff", "--workspace", "--root", root_text,
                "--apply", loaded.path, "--confirmed-by", "ACTOR", "--confirm",
            )
        )
    )  # fmt: skip
    if outcome.status != "drafted":
        typer.echo("Preview only; nothing written.")
