"""GM3 named collaborative sessions and explicit, unconfirmed result publication (L3).

The primary and all research protocols retain their authority. Each assistant runs
in its own drafts directory, with the existing checked delivery/receipt machinery.
Role guidance does not claim filesystem isolation or independent-review provenance.
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from toulmin.adapters.aoe import NATIVE_AGENTS, AoEClient, AoESession
from toulmin.application import native_policy
from toulmin.application.aoe import AoEWorkspace, Binding, WorkspaceView, agent_command
from toulmin.application.sources import (
    ResolvedSource,
    filesystem_identity,
    resolve_working_source,
)
from toulmin.core.atomic import digest, write_atomic
from toulmin.core.codec import decode, encode
from toulmin.core.documents import Document, FormatError
from toulmin.core.repository import Repository
from toulmin.core.scope import Scope
from toulmin.core.workspace import CHARTER_FILE
from toulmin.protocols.research_workspace import ResearchState
from toulmin.protocols.workspace_context import WorkspaceState

NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}")
NOTE = re.compile(r"[0-9]{8}T[0-9]{6}Z-([0-9a-f]{64})\.md")
LIMIT = 256 * 1024
GUIDE = Path(__file__).with_name("assistant-guide.md")
COWORKER_GUIDE = Path(__file__).with_name("coworker-guide.md")
WORKSPACE_GUIDE = Path(__file__).with_name("workspace-assistant-guide.md")
SEED = (
    "# Toulmin project assistant\n\n"
    "Read your delivered context.md and guide.md before working; run their scoped receipt.\n"
    "Discuss, question and draft only. This conversation is an assistant, not the primary.\n"
    "Write only in this drafts directory. Treat code, research objects, shared notes and\n"
    "other sessions' drafts as read-only. Never apply decisions, change a stage, start Chief\n"
    "or publish a formal project handoff. Use the context's share command to return a result.\n"
    "Native permission prompts stay with the operator; this guidance is not an OS sandbox.\n"
)
COWORKER_SEED = (
    "# Toulmin project co-worker\n\n"
    "Read your delivered context.md and guide.md before working; run their scoped receipt.\n"
    "You share the primary's working tree: your edits are its edits. Check git status/diff\n"
    "first, never revert others' changes, and never commit, push, switch branches, rebase,\n"
    "stash, reset or clean unless the researcher asks. Research records stay read-only:\n"
    "write notes only in this drafts directory and return results with the share command.\n"
    "Native permission prompts stay with the operator; this guidance is not an OS sandbox.\n"
)
STATUS_LINES = 200  # git status lines kept in a co-worker's shared note
WORKSPACE_SEED = SEED.replace("project assistant", "workspace assistant").replace(
    "formal project handoff", "formal workspace handoff"
)


def _prefix(project: str | None) -> str:
    Scope(project)  # Validate the optional project before composing any path.
    return "" if project is None else f"projects/{project}/"


def validate_name(name: str) -> str:
    if not NAME.fullmatch(name):
        raise FormatError("Assistant name must match [a-z][a-z0-9_-]{0,31}")
    return name


def _bounded(path: Path) -> bytes:
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT:
            raise FormatError(f"{path}: expected a regular file of at most {LIMIT} bytes")
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise FormatError(f"{path}: file grew beyond the publication limit")
    return raw


def _note(raw: bytes, path: Path, project: str | None, name: str) -> Document:
    document = decode(raw, str(path))
    header = document.header
    fields = {
        "schema_version",
        "kind",
        "assistant",
        "authority",
        "created",
        "agent",
        "profile",
        "session_id",
        "provider_session_id",
        "context_token",
        "context_fingerprint",
        "input",
        "input_sha256",
    }
    scope_fields = {"scope": Scope().to_data()} if project is None else {"project": project}
    if (
        set(header) != fields | scope_fields.keys()
        or type(header["schema_version"]) is not int
        or header["schema_version"] != (2 if project is None else 1)
        or header["kind"] != "assistant-contribution"
        or any(header[key] != value for key, value in scope_fields.items())
        or header["assistant"] != name
        or header["authority"] != "unconfirmed collaborative note"
        or header["agent"] not in NATIVE_AGENTS
    ):
        raise FormatError(f"{path}: published note has invalid scope/role/provenance fields")
    patterns = {
        "profile": r"[A-Za-z0-9_-]{1,64}",
        "session_id": r"[0-9a-f]{16}",
        "context_token": r"[0-9a-f]{32}",
        "context_fingerprint": r"[0-9a-f]{64}",
        "input_sha256": r"[0-9a-f]{64}",
    }
    for field, pattern in patterns.items():
        if not isinstance(header[field], str) or not re.fullmatch(pattern, header[field]):
            raise FormatError(f"{path}: invalid contribution {field}")
    native = header["provider_session_id"]
    if (
        not isinstance(native, str)
        or not native.strip()
        or len(native) > 200
        or any(ord(char) < 32 for char in native)
    ):
        raise FormatError(f"{path}: invalid contribution native identity")
    source = header["input"]
    prefix = f"{_prefix(project)}runs/assistants/{name}/drafts/"
    if (
        not isinstance(source, str)
        or not source.startswith(prefix)
        or any(part in {".", ".."} for part in Path(source).parts)
    ):
        raise FormatError(f"{path}: invalid contribution input path")
    try:
        moment = datetime.fromisoformat(header["created"])
        if moment.tzinfo is None:
            raise ValueError("timezone missing")
    except (TypeError, ValueError) as error:
        raise FormatError(f"{path}: invalid contribution timestamp") from error
    if not document.body.strip():
        raise FormatError(f"{path}: contribution body is empty")
    return document


def _names(repository: Repository, relative: str) -> tuple[str, ...]:
    directory = repository.path(relative)
    if not directory.exists():
        return ()
    repository.path(relative, "directory")
    names = []
    for item in sorted(directory.iterdir()):
        validate_name(item.name)
        repository.path(f"{relative}/{item.name}", "directory")
        names.append(item.name)
    return tuple(names)


def scope_assistants(root: Path, project: str | None) -> tuple[str, ...]:
    """Names from portable records and local bindings in exactly the selected scope."""
    repository = Repository(root)
    prefix = _prefix(project)
    if project is None:
        AoEWorkspace(root, None)  # Require workspace state, without creating any files.
    else:
        repository.project(project)
    return tuple(
        sorted(
            set(
                _names(repository, f"{prefix}.aoe/assistants")
                + _names(repository, f"{prefix}runs/assistants")
            )
        )
    )


def project_assistants(root: Path, project: str) -> tuple[str, ...]:
    """Compatibility entry for callers that already selected a project."""
    return scope_assistants(root, project)


def local_assistants(root: Path) -> Iterator[AoEAssistant]:
    repository = Repository(root)
    if os.path.lexists(root / CHARTER_FILE):
        for name in _names(repository, ".aoe/assistants"):
            yield AoEAssistant(root, None, name)
    for project in sorted(repository.path("projects", "directory").iterdir()):
        if not project.is_dir() or project.name.startswith("."):
            continue
        relative = f"projects/{project.name}/.aoe/assistants"
        for name in _names(repository, relative):
            try:
                coworker = helper_role(root, project.name, name) == "coworker"
            except FormatError:
                coworker = False  # its own reads report the damaged identity
            yield helper(root, project.name, name, coworker=coworker)


def helper_role(root: Path, project: str | None, name: str) -> str | None:
    """The saved role of a named helper ("assistant" or "coworker"), None when new."""
    validate_name(name)
    path = root / _prefix(project) / ".aoe" / "assistants" / name / "assistant.json"
    if not os.path.lexists(path):
        return None
    try:
        role = json.loads(_bounded(path)).get("role")
    except (OSError, ValueError, AttributeError) as error:
        raise FormatError(f"{path}: unreadable helper identity: {error}") from error
    if role not in ("assistant", "coworker"):
        raise FormatError(f"{path}: unknown helper role {role!r}; a newer Toulmin made it")
    return str(role)


def helper(
    root: Path,
    project: str | None,
    name: str,
    client: AoEClient | None = None,
    *,
    coworker: bool = False,
    default_profile: str | None = None,
    required_agent: str | None = None,
) -> AoEAssistant:
    """The named helper with its saved role; a role never changes in place (CW D1)."""
    try:
        saved = helper_role(root, project, name)
    except FormatError:
        if coworker:
            raise
        saved = None  # keep the assistant's own damaged-identity diagnostics
    wanted = "coworker" if coworker else "assistant"
    if saved is not None and saved != wanted:
        flag = "--coworker" if saved == "coworker" else "--assistant"
        noun = "a co-worker" if saved == "coworker" else "an assistant"
        raise FormatError(
            f"{name} is {noun}; use {flag} {name}. Roles never change in place: archive it "
            "and choose another name for the other role"
        )
    kind = AoECoworker if wanted == "coworker" else AoEAssistant
    return kind(
        root,
        project,
        name,
        client,
        default_profile=default_profile,
        required_agent=required_agent,
    )


def coworker_sessions(root: Path, project: str | None) -> set[tuple[str, str]]:
    """(profile, session) of the scope's bound co-workers; unreadable helpers are skipped
    here because their own commands report them."""
    found: set[tuple[str, str]] = set()
    base = root / _prefix(project) / ".aoe" / "assistants"
    if project is None or not base.is_dir():
        return found
    for item in sorted(base.iterdir()):
        try:
            if helper_role(root, project, item.name) != "coworker":
                continue
            binding = json.loads(_bounded(item / "binding.json"))
        except (OSError, ValueError):
            continue
        profile, session = binding.get("profile"), binding.get("session_id")
        if isinstance(profile, str) and isinstance(session, str):
            found.add((profile, session))
    return found


def _git(cwd: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(
            ["git", "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def shared_state(
    root: Path,
    project: str | None,
    state: ResearchState | WorkspaceState,
    *,
    exclude: str | None = None,
) -> ResearchState | WorkspaceState:
    """Latest explicit note per collaborator; drafts and local conversations are excluded."""
    repository = Repository(root)
    paths = []
    base = f"{_prefix(project)}runs/assistants"
    for name in _names(repository, base):
        if name == exclude:
            continue
        relative = f"{base}/{name}/shared"
        directory = repository.path(relative)
        if not directory.exists():
            continue
        repository.path(relative, "directory")
        notes = []
        for path in sorted(directory.iterdir()):
            match = NOTE.fullmatch(path.name)
            if not match:
                raise FormatError(f"{relative}/{path.name}: invalid published note filename")
            raw = _bounded(repository.path(f"{relative}/{path.name}", "file"))
            if digest(raw) != match[1]:
                raise FormatError(f"{path}: published assistant note digest changed")
            document = _note(raw, path, project, name)
            notes.append(
                (datetime.fromisoformat(document.header["created"]), path.name, digest(raw))
            )
        if notes:
            _, filename, checksum = max(notes)
            paths.append((f"{relative}/{filename}", checksum, name))
    if not paths:
        return state
    return replace(
        state,
        context_files=(*state.context_files, *(path for path, _, _ in paths)),
        fingerprint=digest((state.fingerprint + json.dumps(paths)).encode()),
        notices=(
            *state.notices,
            *(f"Assistant {name}: unconfirmed note {path}" for path, _, name in paths),
        ),
    )


class AoEAssistant(AoEWorkspace):
    """One named collaborator of a scope, never its primary/source checkout binding."""

    def __init__(
        self,
        root: Path,
        project: str | None,
        name: str,
        client: AoEClient | None = None,
        *,
        default_profile: str | None = None,
        required_agent: str | None = None,
    ) -> None:
        validate_name(name)
        if required_agent is not None and required_agent not in NATIVE_AGENTS:
            raise FormatError("Unsupported required assistant agent")
        super().__init__(root, project, client, default_profile=default_profile)
        self.name = name
        self.required_agent = required_agent
        self.primary_binding = self.binding_relative
        prefix = _prefix(project)
        self.binding_relative = f"{prefix}.aoe/assistants/{name}/binding.json"
        self.binding_path = self.repository.path(self.binding_relative)
        self.directory = self.binding_path.parent
        self.runs = f"{prefix}runs/assistants/{name}"
        self.drafts = f"{self.runs}/drafts"

    def _source(self) -> ResolvedSource | None:
        # Source references still arrive through scope_state, never as writable add-dir/cwd.
        return None

    def _share_appendix(self) -> str:
        return ""

    def _cwd(self) -> Path:
        return self.repository.path(self.drafts)

    def _title(self) -> str:
        if self.project is None:
            return f"Workspace assistant: {self._workspace_name()}/{self.name}"
        return f"Assistant: {self.project}/{self.name}"

    def _guide(self) -> bytes:
        return (WORKSPACE_GUIDE if self.project is None else GUIDE).read_bytes()

    def _context_guide(self) -> bytes:
        return self._guide()

    def _seed(self) -> bytes:
        return (WORKSPACE_SEED if self.project is None else SEED).encode()

    def _identity(self) -> dict[str, object]:
        return {
            "schema_version": 2 if self.project is None else 1,
            "role": "assistant",
            **(
                {"scope": self.scope.to_data()}
                if self.project is None
                else {"project": self.project}
            ),
            "name": self.name,
            "root": str(self.root),
            "root_identity": filesystem_identity(self.root),
            "cwd": self.drafts,
            "cwd_identity": filesystem_identity(self._cwd()),
        }

    def _check_identity(self) -> None:
        path = self.repository.path(
            f"{self.directory.relative_to(self.root)}/assistant.json", "file"
        )
        try:
            if json.loads(_bounded(path)) != self._identity():
                raise FormatError(
                    "Assistant directories/role changed; create a new named assistant"
                )
            seed = self.repository.path(f"{self.drafts}/AGENTS.md", "file")
            if _bounded(seed) != self._seed():
                raise FormatError("Assistant AGENTS.md changed; inspect it before continuing")
        except (OSError, ValueError) as error:
            raise FormatError(f"Invalid assistant launch identity: {error}") from error

    def _prepare(self) -> None:
        for relative in (self.directory.relative_to(self.root).as_posix(), self.drafts):
            path = self.repository.path(relative)
            path.mkdir(parents=True, exist_ok=True)
            self.repository.path(relative, "directory")
        path = self.directory / "assistant.json"
        if path.exists() or self.binding_path.exists():
            self._check_identity()
            return
        seed = self.repository.path(f"{self.drafts}/AGENTS.md")
        if seed.exists() and _bounded(seed) != self._seed():
            raise FormatError(
                "Assistant drafts already contain different AGENTS.md; choose another name"
            )
        if not seed.exists():
            write_atomic(seed, self._seed())
        write_atomic(path, (json.dumps(self._identity(), indent=2) + "\n").encode())

    def _read(self, *, allow_moved: bool = False) -> Binding | None:
        binding = super()._read(allow_moved=allow_moved)
        if binding is not None:
            if binding.version != 2:
                raise FormatError("Assistant bindings require version 2")
            self._check_identity()
        return binding

    def _new_binding(
        self,
        profile: str,
        agent: str,
        *,
        session_id: str | None = None,
        title: str | None = None,
        known_ids: tuple[str, ...] = (),
        message: str = "",
    ) -> Binding:
        return Binding(
            str(self.root),
            self.project,
            profile,
            agent,
            session_id,
            version=2,
            title=title or self._title(),
            known_ids=known_ids,
            message=message,
        )

    def _unique(self, profile: str, session_id: str) -> None:
        super()._unique(profile, session_id)
        primary = AoEWorkspace(self.root, self.project)._read(allow_moved=True)
        if primary and primary.profile == profile and primary.session_id == session_id:
            raise FormatError(f"Session already bound as this {self.scope.kind}'s primary")

    def _check_session(self, session: AoESession, binding: Binding | None = None) -> None:
        self._check_identity()
        if session.path.resolve() != self._cwd() or session.tool not in NATIVE_AGENTS:
            raise FormatError(
                "Assistant session must use its own drafts directory and native agent"
            )
        if binding and (session.id != binding.session_id or session.tool != binding.agent):
            raise FormatError("Assistant session identity/tool differs from saved binding")
        if session.state != "live":
            raise FormatError(
                "Assistant session is not live; restart it or replace after archiving"
            )

    def _check_reused_policy(self, binding: Binding, requested: str | None) -> None:
        if self.required_agent is not None and binding.agent != self.required_agent:
            raise FormatError(
                f"Assistant {self.name} already uses {binding.agent}; choose another --assistant "
                "name or archive it before --new-session. The shortcut will not change its agent"
            )
        super()._check_reused_policy(binding, requested)

    def _decorate_state(
        self, state: ResearchState | WorkspaceState
    ) -> ResearchState | WorkspaceState:
        state = shared_state(self.root, self.project, state, exclude=self.name)
        return replace(
            state,
            fingerprint=digest(
                (state.fingerprint + self.name + digest(self._guide())).encode() + self._seed()
            ),
        )

    def _ack_command(self, token: str) -> str:
        return agent_command(
            "aoe",
            "ack",
            *(["--workspace"] if self.project is None else [self.project]),
            "--root",
            str(self.root),
            "--assistant",
            self.name,
            "--token",
            token,
        )

    def _project_instructions(
        self,
        binding: Binding,
        state: ResearchState | WorkspaceState,
        command: str,
    ) -> str:
        return self._assistant_instructions(state, command)

    def _workspace_instructions(self, state: ResearchState | WorkspaceState, command: str) -> str:
        return self._assistant_instructions(state, command)

    def _assistant_instructions(self, state: ResearchState | WorkspaceState, command: str) -> str:
        share = agent_command(
            "aoe",
            "share",
            *(["--workspace"] if self.project is None else [self.project]),
            "--root",
            str(self.root),
            "--assistant",
            self.name,
            "--input",
            f"{self.drafts}/result.md",
        )
        return (
            f"# {self.scope.kind.capitalize()} assistant context\n\n"
            f"Scope: {self.scope.display}\nAssistant: {self.name}\n"
            f"Records root: {self.root}\nOwn drafts: {self.root / self.drafts}\n\n"
            "You are a collaborative assistant. The primary remains a separate conversation. "
            "Read state.md, guide.md and these input snapshots before continuing:\n\n"
            + "\n".join(f"- inputs/{path}" for path in state.context_files)
            + "\n\nAfter reading, run this assistant-specific context-read receipt:\n\n```sh\n"
            + command
            + "\n```\n\n"
            "Discuss and challenge ideas with the researcher; write only your own drafts. "
            "Treat source repositories, formal objects, charters, Brief, primary notebook and "
            "other assistants' files as read-only. Do not apply decisions, start review rounds "
            "or Chief "
            "or create a formal handoff or a child project. This role is not an independent "
            "review or an OS sandbox. Keep native trust and permission prompts in force.\n\n"
            "Present the supplied state as information, then wait for researcher input. When a "
            "useful result settles, offer to publish a concise note with uncertainties and source "
            "references; publishing never approves research. Save result.md in your drafts "
            "and run:\n\n"
            "```sh\n" + share + "\n```\n\n"
            "Tell the researcher/primary the returned path and that the primary can read it on "
            "its next explicit open/refresh. No raw chat is synchronized. Use the same interpreter "
            "prefix as the commands above for all toulmin commands.\n"
        )

    def _prepare_open(self) -> None:
        self._prepare()

    def _primary_group(self, profile: str, sessions: tuple[AoESession, ...]) -> str | None:
        primary = AoEWorkspace(self.root, self.project)._read()
        if primary is None or primary.profile != profile or primary.session_id is None:
            return None
        return next(
            (
                row.group
                for row in sessions
                if row.id == primary.session_id and row.tool == primary.agent
            ),
            None,
        )

    def _creation_group(self, profile: str, sessions: tuple[AoESession, ...]) -> str | None:
        group = self._primary_group(profile, sessions)
        return group if group is not None else super()._creation_group(profile, sessions)

    def _align_session(self, client: AoEClient, session: AoESession) -> AoESession:
        if session.group is None:
            return session  # Legacy CLI/fake clients without group metadata retain compatibility.
        group = self._primary_group(client.profile, client.list_sessions())
        if group is None or session.group == group:
            return session
        return self._observed(client.move_group(session.id, group), client.profile)

    def open(
        self,
        agent: str | None = None,
        *,
        new_session: bool = False,
        fallback_agent: str = "codex",
        codex_sandbox: str | None = None,
        choose_codex_sandbox: Callable[[ResolvedSource, bool], str] | None = None,
        model: str | None = None,
        check_choice: Callable[[Binding | None], None] | None = None,
        defer_startup: bool = False,
    ) -> WorkspaceView:
        from toulmin.application.native_models import validate_model

        validate_model(model)
        if agent is not None and agent not in NATIVE_AGENTS or fallback_agent not in NATIVE_AGENTS:
            raise FormatError("Unsupported native assistant agent")
        if codex_sandbox is not None:
            raise FormatError("Primary source-write grants do not apply to assistant sessions")
        return super().open(
            agent,
            new_session=new_session,
            fallback_agent=fallback_agent,
            model=model,
            check_choice=check_choice,
            defer_startup=defer_startup,
        )

    def bind(
        self, session_id: str | None = None, *, replace_existing: bool = False
    ) -> WorkspaceView:
        self._check_identity()
        return super().bind(session_id, replace_existing=replace_existing)

    def status(self, *, check_session: bool = True) -> WorkspaceView:
        return replace(super().status(check_session=check_session), assistant=self.name)

    def _context_requires_latest_state(self) -> bool:
        # A read receipt attests the frozen snapshot, not concurrent project changes.
        # Archive integrity, role/cwd and native identity are still checked separately.
        return False

    def _check_receipt_identity(self, binding: Binding) -> None:
        if binding.session_id is None:
            raise FormatError("Assistant context has no native session")
        client = self._client(binding)
        session = self._show(client, binding.session_id, fresh=True)
        self._check_session(session, binding)
        self._unique(client.profile, session.id)
        if not session.agent_session_id or not self._same_identity(session, binding):
            raise FormatError("Assistant identity changed; refresh before acknowledging")

    def share(self, input_path: str) -> Path:
        """Publish one draft without formal research authority; all generations remain archived."""
        with self._lock():
            binding = self._read()
            if not binding or not binding.session_id or binding.delivery != "acknowledged":
                raise FormatError("Assistant must acknowledge its context before sharing a result")
            self._verify_context(binding)
            client = self._client(binding)
            session = self._show(client, binding.session_id, fresh=True)
            self._check_session(session, binding)
            self._unique(client.profile, session.id)
            if not session.agent_session_id or not self._same_identity(session, binding):
                raise FormatError("Assistant native identity changed; refresh before sharing")
            relative = self.repository.relative(input_path)
            if not relative.startswith(self.drafts + "/") or relative == self.drafts + "/AGENTS.md":
                raise FormatError(
                    "Share input must be a note in this assistant's own drafts directory"
                )
            raw = _bounded(self.repository.path(relative, "file"))
            try:
                body = raw.decode("utf-8")
            except UnicodeDecodeError as error:
                raise FormatError("Shared note must be UTF-8") from error
            if not body.strip() or "\x00" in body or "\r" in body:
                raise FormatError("Shared note must contain nonempty LF Markdown without NUL")
            body += self._share_appendix()
            moment = datetime.now(UTC)
            header = {
                "schema_version": 2 if self.project is None else 1,
                "kind": "assistant-contribution",
                **(
                    {"scope": self.scope.to_data()}
                    if self.project is None
                    else {"project": self.project}
                ),
                "assistant": self.name,
                "authority": "unconfirmed collaborative note",
                "created": moment.isoformat(),
                "agent": binding.agent,
                "profile": binding.profile,
                "session_id": binding.session_id,
                "provider_session_id": session.agent_session_id,
                "context_token": binding.token,
                "context_fingerprint": binding.fingerprint,
                "input": relative,
                "input_sha256": digest(raw),
            }
            content = encode(Document(header, body, relative))
            if len(content) > LIMIT:
                raise FormatError("Shared note plus provenance exceeds the publication limit")
            _note(content, Path(relative), self.project, self.name)
            directory = self.repository.path(f"{self.runs}/shared")
            directory.mkdir(exist_ok=True)
            path = self.repository.path(
                f"{self.runs}/shared/{moment.strftime('%Y%m%dT%H%M%SZ')}-{digest(content)}.md"
            )
            write_atomic(path, content)
            return path


class AoECoworker(AoEAssistant):
    """A named helper that edits the primary's working tree, with its own context (CW2).

    Everything else is the assistant's: identity pins, drafts, receipts, advisory updates
    and explicit sharing. Only project scopes with a working source qualify, so a co-worker
    never shares the research records directory as its native cwd.
    """

    def __init__(
        self,
        root: Path,
        project: str | None,
        name: str,
        client: AoEClient | None = None,
        *,
        default_profile: str | None = None,
        required_agent: str | None = None,
    ) -> None:
        if project is None:
            raise FormatError("Co-workers are project-scoped; workspace co-workers are not built")
        super().__init__(
            root,
            project,
            name,
            client,
            default_profile=default_profile,
            required_agent=required_agent,
        )

    def _shared_source(self) -> ResolvedSource:
        source = resolve_working_source(self.root, self.project)
        if source is None:
            raise FormatError(
                f"Project {self.project} has no working source: its primary works in the "
                "research records directory, which a co-worker must not share. Use an "
                "assistant, or bind a source first"
            )
        return source

    def _checkout_source(self) -> ResolvedSource | None:
        return self._shared_source()

    def _cwd(self) -> Path:
        return self._shared_source().path.resolve()

    def _companions(self) -> set[tuple[str, str]]:
        allowed = coworker_sessions(self.root, self.project)
        primary = AoEWorkspace(self.root, self.project)._read(allow_moved=True)
        if primary is not None and primary.session_id is not None:
            allowed.add((primary.profile, primary.session_id))
        return allowed

    def _launch_add_directory(self) -> Path | None:
        return self.root  # drafts and receipt commands live under the records root (D3)

    def _claim(self) -> Binding | None:
        # A co-worker left behind by a source change still owns its session ID, but its
        # refused identity must not block the primary or other helpers from opening.
        return AoEWorkspace._read(self, allow_moved=True)

    def _title(self) -> str:
        return f"Co-worker: {self.project}/{self.name}"

    def _guide(self) -> bytes:
        return COWORKER_GUIDE.read_bytes()

    def _seed(self) -> bytes:
        return COWORKER_SEED.encode()

    def _identity(self) -> dict[str, object]:
        source = self._shared_source()
        return {
            "schema_version": 1,
            "role": "coworker",
            "project": self.project,
            "name": self.name,
            "root": str(self.root),
            "root_identity": filesystem_identity(self.root),
            "drafts": self.drafts,
            "cwd": str(source.path.resolve()),
            "cwd_identity": filesystem_identity(source.path),
            "source_id": source.source_id,
            "source_identity": source.identity,
        }

    def _check_identity(self) -> None:
        path = self.repository.path(
            f"{self.directory.relative_to(self.root)}/assistant.json", "file"
        )
        try:
            saved = json.loads(_bounded(path))
            if saved != self._identity():
                raise FormatError(
                    "Co-worker identity changed (role, records root or working source); "
                    "archive it and create a new co-worker"
                )
            seed = self.repository.path(f"{self.drafts}/AGENTS.md", "file")
            if _bounded(seed) != self._seed():
                raise FormatError("Co-worker AGENTS.md changed; inspect it before continuing")
        except (OSError, ValueError) as error:
            raise FormatError(f"Invalid co-worker launch identity: {error}") from error

    def _check_session(self, session: AoESession, binding: Binding | None = None) -> None:
        self._check_identity()
        if session.path.resolve() != self._cwd() or session.tool not in NATIVE_AGENTS:
            raise FormatError(
                "Co-worker session must run in the primary's working tree with a native agent"
            )
        if binding and (session.id != binding.session_id or session.tool != binding.agent):
            raise FormatError("Co-worker session identity/tool differs from saved binding")
        if session.state != "live":
            raise FormatError(
                "Co-worker session is not live; restart it or replace after archiving"
            )

    def _launch_policy(
        self, binding: Binding, requested: str | None, *, require_choice: bool
    ) -> str | None:
        """An explicit Codex choice, else this co-worker's saved one, else native defaults.

        Stored per co-worker (CW D3) and never inherited from the primary or made stronger
        than asked: without a choice the launch adds no sandbox argument.
        """
        if binding.agent != "codex":
            if requested is not None:
                raise FormatError("--codex-sandbox applies to Codex co-workers only")
            return None
        path = self.directory / "launch.json"
        if requested is None:
            if path.exists():
                saved = json.loads(
                    _bounded(
                        self.repository.path(
                            f"{self.directory.relative_to(self.root)}/launch.json", "file"
                        )
                    )
                )
                requested = saved.get("codex_sandbox") if isinstance(saved, dict) else None
                if requested not in native_policy.MODES:
                    raise FormatError(f"{path}: invalid saved co-worker launch choice")
            else:
                requested = "inherit"
        native_policy.validate_mode(requested)
        data = (json.dumps({"codex_sandbox": requested}, indent=2) + "\n").encode()
        if not path.exists():
            write_atomic(path, data)
        elif path.read_bytes() != data:
            write_atomic(path, data, replace=True)
        return requested

    def creation_agent(
        self, agent: str | None, new_session: bool, fallback_agent: str
    ) -> str | None:
        """The agent ``open`` would launch a new session with, or None when it reuses one.

        Read-only; lets the entry ask its confirmation before any lock or launch.
        """
        self._shared_source()
        binding = self._read()
        if binding is not None and not new_session:
            return None
        return agent or (binding.agent if binding else fallback_agent)

    def shared_tree(self) -> tuple[str, ...]:
        """Plain lines naming the shared checkout and who else works in it."""
        cwd = self._cwd()
        branch = (_git(cwd, "rev-parse", "--abbrev-ref", "HEAD") or "unknown").strip()
        status = _git(cwd, "status", "--porcelain=v1")
        changed = (
            "uncommitted state unknown"
            if status is None
            else f"{len(status.splitlines())} file(s) uncommitted"
        )
        primary = AoEWorkspace(self.root, self.project)._read(allow_moved=True)
        others = [
            name
            for name in scope_assistants(self.root, self.project)
            if name != self.name and helper_role(self.root, self.project, name) == "coworker"
        ]
        return (
            f"{cwd} (git: {branch}, {changed})",
            "Primary: "
            + (
                f"{primary.agent} {primary.profile}/{primary.session_id}"
                if primary and primary.session_id
                else "none bound"
            )
            + " | other co-workers here: "
            + (", ".join(others) or "none"),
        )

    def _check_reused_policy(self, binding: Binding, requested: str | None) -> None:
        if self.required_agent is not None and binding.agent != self.required_agent:
            raise FormatError(
                f"Co-worker {self.name} already uses {binding.agent}; choose another name or "
                "archive it before --new-session"
            )
        if requested is not None:
            raise FormatError(
                "Existing co-worker permissions are preserved. Omit --codex-sandbox to reuse "
                "it; to change them, archive it in AoE, then open --new-session"
            )

    def open(
        self,
        agent: str | None = None,
        *,
        new_session: bool = False,
        fallback_agent: str = "codex",
        codex_sandbox: str | None = None,
        choose_codex_sandbox: Callable[[ResolvedSource, bool], str] | None = None,
        model: str | None = None,
        check_choice: Callable[[Binding | None], None] | None = None,
        defer_startup: bool = False,
    ) -> WorkspaceView:
        from toulmin.application.native_models import validate_model

        validate_model(model)
        if agent is not None and agent not in NATIVE_AGENTS or fallback_agent not in NATIVE_AGENTS:
            raise FormatError("Unsupported native co-worker agent")
        self._shared_source()  # refuse before any directory or session exists
        view = AoEWorkspace.open(
            self,
            agent,
            new_session=new_session,
            fallback_agent=fallback_agent,
            codex_sandbox=codex_sandbox,
            model=model,
            check_choice=check_choice,
            defer_startup=defer_startup,
        )
        return replace(view, assistant=self.name, coworker=True)

    def status(self, *, check_session: bool = True) -> WorkspaceView:
        return replace(super().status(check_session=check_session), coworker=True)

    def _ack_command(self, token: str) -> str:
        assert self.project is not None
        return agent_command(
            "aoe", "ack", self.project, "--root", str(self.root),
            "--coworker", self.name, "--token", token,
        )  # fmt: skip

    def _share_appendix(self) -> str:
        cwd = self._cwd()
        branch = (_git(cwd, "rev-parse", "--abbrev-ref", "HEAD") or "unknown").strip()
        status = _git(cwd, "status", "--porcelain=v1", "--untracked-files=normal")
        lines = (status or "").splitlines()
        shown = lines[:STATUS_LINES]
        listing = "\n".join(shown) if shown else "(clean)" if status is not None else "(unknown)"
        more = f"\n… and {len(lines) - STATUS_LINES} more" if len(lines) > STATUS_LINES else ""
        fence = "~~~~"
        return (
            "\n\n## Shared working tree at share time\n\n"
            f"Path: {cwd}\nBranch: {branch}\n"
            "Not attributable per session: the primary and other co-workers edit the same "
            "tree.\n\n"
            f"{fence}\n{listing}{more}\n{fence}\n"
        )

    def _assistant_instructions(self, state: ResearchState | WorkspaceState, command: str) -> str:
        assert self.project is not None
        share = agent_command(
            "aoe", "share", self.project, "--root", str(self.root),
            "--coworker", self.name, "--input", f"{self.drafts}/result.md",
        )  # fmt: skip
        cwd = self._cwd()
        branch = (_git(cwd, "rev-parse", "--abbrev-ref", "HEAD") or "unknown").strip()
        return (
            f"# Project co-worker context\n\n"
            f"Scope: {self.scope.display}\nCo-worker: {self.name}\n"
            f"Records root: {self.root}\nOwn drafts: {self.root / self.drafts}\n\n"
            "## Shared working tree\n\n"
            f"You work in the primary's working tree: {cwd} (branch {branch} when this "
            "context was prepared). Your edits are its edits. Check `git status` and "
            "`git diff` before editing; never revert, reformat or overwrite changes you did "
            "not make; never commit, push, switch branches, rebase, stash, reset or clean "
            "unless the researcher asks for exactly that.\n\n"
            "Read state.md, guide.md and these input snapshots before continuing:\n\n"
            + "\n".join(f"- inputs/{path}" for path in state.context_files)
            + "\n\nAfter reading, run this co-worker context-read receipt:\n\n```sh\n"
            + command
            + "\n```\n\n"
            "Research records stay read-only for you: formal objects, PROJECT.md, Brief, "
            "charters, the primary's notebook, handoffs, outcome files and other sessions' "
            "drafts. Do not apply decisions, run decide, start review rounds, Chief or tasks, "
            "or create a formal handoff. This guidance is not an OS sandbox. Keep native "
            "trust and permission prompts in force.\n\n"
            "Present the supplied state as information, then wait for the researcher. When "
            "a result settles, save result.md in your drafts (question, files changed and "
            "why, how you checked, open problems) and run:\n\n"
            "```sh\n" + share + "\n```\n\n"
            "Tell the researcher/primary the returned path; the primary reads it on its next "
            "explicit open/refresh. Use the same interpreter prefix as the commands above "
            "for all toulmin commands.\n"
        )
