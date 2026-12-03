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
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from toulmin.adapters.aoe import NATIVE_AGENTS, AoEClient, AoESession
from toulmin.application.aoe import AoEWorkspace, Binding, WorkspaceView, agent_command
from toulmin.application.sources import ResolvedSource, filesystem_identity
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
            yield AoEAssistant(root, project.name, name)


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
