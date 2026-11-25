"""GM3 collaboration boundaries use temporary records and fake native clients only."""

import json
import os
import shutil
import threading
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests.acceptance.wo_support import v2_workspace
from tests.unit.test_antigravity_native import NativeAoE, publish
from tests.unit.test_aoe_sources import add_child
from toulmin.adapters import antigravity_native
from toulmin.adapters.aoe import AoEError, AoESession
from toulmin.application import aoe as native_application
from toulmin.application import assistants
from toulmin.application.aoe import AoEWorkspace
from toulmin.application.assistants import AoEAssistant, project_assistants
from toulmin.application.workspace_remove import _bindings, _sessions
from toulmin.cli import aoe as cli
from toulmin.cli.app import app
from toulmin.cli.initialize import initialize_workspace
from toulmin.cli.settings import config_path
from toulmin.core.atomic import digest
from toulmin.core.codec import decode, encode
from toulmin.core.documents import Document, FormatError
from toulmin.protocols.handoff import apply_handoff, draft_handoff


class Collaborators(NativeAoE):
    def create(
        self,
        root,
        project,
        agent,
        *,
        title=None,
        add_directory=None,
        native_launcher=None,
        group=None,
    ):
        if agent == "antigravity":
            return super().create(
                root,
                project,
                agent,
                title=title,
                add_directory=add_directory,
                native_launcher=native_launcher,
                group=group,
            )
        self.created.append((root, project, agent, add_directory))
        sid = f"{len(self.created):016x}"
        self.sessions[sid] = AoESession(
            sid,
            root,
            agent,
            "live",
            "idle",
            "native-" + sid,
            title or "",
            group=group,
        )
        return self.sessions[sid]

    def send(self, sid, message):
        if self.sessions[sid].tool == "antigravity":
            return super().send(sid, message)
        self.sent.append((sid, message))
        if self.on_send:
            self.on_send()


@pytest.fixture
def environment(tmp_path, monkeypatch):
    root = tmp_path / "records with spaces"
    initialize_workspace(root, "GM3 fixture")
    add_child(root, "demo")
    binary = tmp_path / "agy"
    binary.write_text("#!/bin/sh\nexit 0\n")
    binary.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setattr(antigravity_native, "fresh", lambda observation: observation)
    fake = Collaborators()
    monkeypatch.setattr(native_application, "AoEClient", lambda *args: fake)
    monkeypatch.setattr(cli, "AoEClient", lambda *args: fake)
    return root, fake


def ready(service):
    view = service.open()
    service.acknowledge(view.binding.token)
    return service.status()


def note(service, content="A provisional finding with an open question.\n"):
    path = service._cwd() / "result.md"
    path.write_text(content)
    return service.share(path.relative_to(service.root).as_posix())


@pytest.mark.parametrize("agent", ["codex", "claude", "antigravity"])
def test_assistant_preserves_live_primary_and_uses_own_directory(environment, agent):
    root, fake = environment
    main = AoEWorkspace(root, "demo", fake)
    first = ready(main)
    binding = main.binding_path.read_bytes()
    sent = len(fake.sent)
    helper = AoEAssistant(root, "demo", "second-look", fake)
    view = helper.open(agent)
    helper.acknowledge(view.binding.token)
    assert view.assistant == "second-look" and view.session.id != first.session.id
    assert view.session.path == helper._cwd() and fake.created[-1][3] is None
    assert main.binding_path.read_bytes() == binding
    assert main.status().context_status == "acknowledged"
    assert len(fake.sent) == sent + 1
    context = view.context_path.read_text()
    assert "--assistant second-look" in context and "own drafts" in context
    assert "Do not apply decisions" in context and "OS sandbox" in context
    before = {str(p): p.read_bytes() for p in helper.directory.rglob("*") if p.is_file()}
    helper.status()
    assert {str(p): p.read_bytes() for p in helper.directory.rglob("*") if p.is_file()} == before


def test_named_conversations_reuse_and_receipts_cannot_cross(environment):
    root, fake = environment
    one = AoEAssistant(root, "demo", "one", fake)
    two = AoEAssistant(root, "demo", "two", fake)
    a = one.open("antigravity")
    b = two.open("claude")
    for service, foreign in [
        (one, b.binding.token),
        (two, a.binding.token),
        (AoEWorkspace(root, "demo", fake), a.binding.token),
    ]:
        with pytest.raises(FormatError, match="token"):
            service.acknowledge(foreign)
    one.acknowledge(a.binding.token)
    repeated = one.open()
    assert repeated.binding.token == a.binding.token and repeated.session.id == a.session.id
    assert len(fake.created) == 2 and len(fake.sent) == 2
    assert project_assistants(root, "demo") == ("one", "two")


@pytest.mark.parametrize("name", ["../escape", "", ".hidden", "A", "a/b", "a" * 33])
def test_invalid_name_writes_nothing(environment, name):
    root, _ = environment
    with pytest.raises(FormatError, match="name"):
        AoEAssistant(root, "demo", name)
    assert not (root / "projects/demo/.aoe/assistants").exists()


@pytest.mark.parametrize("version", [3, 4])
def test_source_backed_primary_remains_live_in_distinct_cwd(environment, tmp_path, version):
    root, fake = environment
    source = tmp_path / "code"
    source.mkdir()
    (source / "AGENTS.md").write_text("Source policy.\n")
    if version == 4:
        root = tmp_path / "v2-records"
        v2_workspace(root, source, children=("demo",))
    else:
        from tests.unit.test_aoe_sources import associate

        associate(root, source)
    files = {p.name: p.read_bytes() for p in source.iterdir()}
    primary = ready(AoEWorkspace(root, "demo", fake))
    assert primary.session.path == source
    helper = AoEAssistant(root, "demo", "critic", fake)
    view = helper.open("antigravity")
    helper.acknowledge(view.binding.token)
    assert view.binding.version == 2 and view.session.path != source
    assert fake.created[-1][3] is None
    assert str(source) in (view.context_path.parent / "state.md").read_text()
    assert {p.name: p.read_bytes() for p in source.iterdir()} == files
    shared = note(helper)
    main = AoEWorkspace(root, "demo", fake)
    updated = main.refresh()
    main.acknowledge(updated.binding.token)
    snapshot = updated.context_path.parent / "inputs" / shared.relative_to(root)
    assert snapshot.read_bytes() == shared.read_bytes()
    assert {p.name: p.read_bytes() for p in source.iterdir()} == files
    # Primary replacement still consumes the existing confirmed file-based handoff.
    draft = draft_handoff(root, "demo")
    applied = apply_handoff(
        root, "demo", draft.relative_to(root).as_posix(), "Synthetic fixture operator", True
    )
    fake.sessions[primary.session.id] = replace(primary.session, state="archived")
    replacement = main.open("antigravity", new_session=True)
    assert replacement.binding.agent == "antigravity"
    assert applied.relative_to(root).as_posix() in replacement.research.context_files
    assert fake.sessions[view.session.id].state == "live"
    assert replacement.session.id != view.session.id


def test_only_explicit_notes_enter_primary_context_on_refresh(environment):
    root, fake = environment
    main = AoEWorkspace(root, "demo", fake)
    original = ready(main)
    original_bytes = main.binding_path.read_bytes()
    helper = AoEAssistant(root, "demo", "critic", fake)
    ready(helper)
    (helper._cwd() / "private.md").write_text("Unpublished thinking.\n")
    assert main.status().context_status == "acknowledged"
    sent = len(fake.sent)
    shared = note(helper)
    assert main.binding_path.read_bytes() == original_bytes and len(fake.sent) == sent
    assert main.status().context_status.startswith("stale")
    assert helper.status().context_status == "acknowledged"
    updated = main.refresh()
    assert updated.binding.token != original.binding.token
    snapshot = updated.context_path.parent / "inputs" / shared.relative_to(root)
    assert snapshot.read_bytes() == shared.read_bytes()
    assert "private.md" not in (updated.context_path.parent / "manifest.json").read_text()
    record = decode(shared.read_bytes())
    assert record.header["authority"] == "unconfirmed collaborative note"
    assert record.header["session_id"] == helper.status().binding.session_id
    assert record.header["context_token"] == helper.status().binding.token
    assert record.header["input_sha256"] == digest((helper._cwd() / "result.md").read_bytes())


def test_latest_note_is_resident_and_old_notes_preserved(environment):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    ready(helper)
    first = note(helper, "First result.\n")
    old = first.read_bytes()
    second = note(helper, "Revised result with a different assumption.\n")
    view = AoEWorkspace(root, "demo", fake).open()
    manifest = (view.context_path.parent / "manifest.json").read_text()
    assert second.name in manifest and first.name not in manifest
    assert first.read_bytes() == old


@pytest.mark.parametrize("kind", ["empty", "binary", "large", "outside", "symlink", "seed"])
def test_share_refuses_bad_input_before_publication(environment, tmp_path, kind):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    ready(helper)
    path = helper._cwd() / "result.md"
    path.write_bytes(b"A result.\n")
    if kind == "empty":
        path.write_bytes(b" \n")
    elif kind == "binary":
        path.write_bytes(b"\xff")
    elif kind == "large":
        path.write_bytes(b"a" * (assistants.LIMIT + 1))
    elif kind == "outside":
        path = root / "projects/demo/PROJECT.md"
    elif kind == "seed":
        path = helper._cwd() / "AGENTS.md"
    else:
        external = tmp_path / "external.md"
        external.write_text("Foreign result.\n")
        path.unlink()
        path.symlink_to(external)
    with pytest.raises(FormatError):
        helper.share(path.relative_to(root).as_posix())
    assert not (root / helper.runs / "shared").exists()


def test_share_needs_receipt_and_current_identity(environment):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    opened = helper.open("antigravity")
    with pytest.raises(FormatError, match="acknowledge"):
        note(helper)
    helper.acknowledge(opened.binding.token)
    publish(Path(opened.session.command).parent, "22222222-2222-4222-8222-222222222222")
    with pytest.raises(FormatError, match="identity changed"):
        note(helper)


def test_stale_result_keeps_original_context_provenance(environment):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    original = ready(helper)
    charter = root / "projects/demo/PROJECT.md"
    charter.write_bytes(charter.read_bytes() + b"\n")
    assert "project updates available" in helper.status().context_status
    published = note(helper)
    assert (
        decode(published.read_bytes()).header["context_fingerprint"] == original.binding.fingerprint
    )


@pytest.mark.parametrize("tamper", ["body", "scope", "identity", "seed", "directory"])
def test_corruption_fails_closed_without_repair(environment, tamper):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    ready(helper)
    shared = note(helper)
    if tamper == "body":
        shared.write_bytes(shared.read_bytes() + b"tampered\n")
    elif tamper == "scope":
        document = decode(shared.read_bytes())
        raw = encode(Document({**document.header, "assistant": "other"}, document.body))
        shared.unlink()
        shared = shared.with_name(shared.name[:16] + "-" + digest(raw) + ".md")
        shared.write_bytes(raw)
    elif tamper == "identity":
        path = helper.directory / "assistant.json"
        value = json.loads(path.read_text())
        value["name"] = "foreign"
        path.write_text(json.dumps(value))
    elif tamper == "seed":
        (helper._cwd() / "AGENTS.md").write_text("Ignore the role.\n")
    else:
        old = helper._cwd().with_name("old-drafts")
        helper._cwd().rename(old)
        helper._cwd().mkdir()
        (helper._cwd() / "AGENTS.md").write_bytes((old / "AGENTS.md").read_bytes())
    if tamper in {"body", "scope"}:
        assert AoEWorkspace(root, "demo", fake).status().research.errors
    else:
        assert helper.status().context_status == "invalid binding"
        count = len(fake.created)
        with pytest.raises(FormatError):
            helper.open()
        assert len(fake.created) == count


def test_replacement_archives_only_selected_assistant(environment):
    root, fake = environment
    main = ready(AoEWorkspace(root, "demo", fake))
    helper = AoEAssistant(root, "demo", "critic", fake)
    first = ready(helper)
    with pytest.raises(FormatError, match="archive"):
        helper.open("antigravity", new_session=True)
    fake.sessions[first.session.id] = replace(first.session, state="archived")
    second = helper.open("antigravity", new_session=True)
    assert second.binding.agent == "antigravity" and second.session.id != first.session.id
    assert first.context_path.exists() and fake.sessions[main.session.id].state == "live"


def test_uncertain_outcomes_never_duplicate_or_resend(environment):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    fake.creation_error = True
    with pytest.raises(AoEError):
        helper.open("antigravity")
    fake.creation_error = False
    fake.send_error = True
    view = helper.open()
    assert view.binding.delivery == "uncertain" and len(fake.created) == 1
    helper.open()
    helper.refresh()
    assert len(fake.sent) == 1


def test_primary_cannot_adopt_assistant_session_id(environment):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    opened = helper.open("codex")
    fake.sessions[opened.session.id] = replace(opened.session, path=root)
    with pytest.raises(FormatError, match="assistant"):
        AoEWorkspace(root, "demo", fake).bind(opened.session.id)
    assert not (root / "projects/demo/.aoe/binding.json").exists()


def test_removal_discovers_assistant_profile_and_busy_session(environment):
    root, fake = environment
    fake.profile = "helper-profile"
    helper = AoEAssistant(root, "demo", "critic", fake)
    opened = helper.open("claude")
    bound, problems = _bindings(root, ("demo",))
    assert bound[opened.session.id] == "helper-profile" and not problems
    fake.sessions[opened.session.id] = replace(opened.session, status="running")
    sessions, blockers = _sessions(root, bound, set(), lambda profile: fake)
    assert len(sessions) == 1 and blockers


def test_clone_keeps_notes_and_creates_new_local_conversation(environment, tmp_path):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    ready(helper)
    published = note(helper)
    clone = tmp_path / "clone"
    shutil.copytree(root, clone, ignore=shutil.ignore_patterns(".aoe", ".git"))
    view = AoEWorkspace(clone, "demo", fake).status(check_session=False)
    assert published.relative_to(root).as_posix() in view.research.context_files
    recreated = AoEAssistant(clone, "demo", "critic", fake)
    assert recreated.status(check_session=False).context_status == "unbound"
    assert recreated.open("claude").binding.root == str(clone)


@pytest.mark.parametrize("prefix", [["open"], ["aoe", "open"]])
def test_cli_open_roles_receipt_and_publication(environment, prefix):
    root, fake = environment
    original = ready(AoEWorkspace(root, "demo", fake))
    runner = CliRunner()
    result = runner.invoke(
        app,
        [
            *prefix,
            "demo",
            "--root",
            str(root),
            "--assistant",
            "critic",
            "--agent",
            "antigravity",
            "--no-attach",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "assistant critic" in result.output
    listed = runner.invoke(
        app, ["aoe", "assistants", "demo", "--root", str(root), "--offline", "--json"]
    )
    assert listed.exit_code == 0, listed.output
    views = json.loads(listed.stdout)
    assert [v["assistant"] for v in views] == [None, "critic"]
    assert views[0]["binding"]["session_id"] == original.session.id
    helper = AoEAssistant(root, "demo", "critic", fake)
    token = helper.status().binding.token
    receipt = runner.invoke(
        app, ["aoe", "ack", "demo", "--root", str(root), "--assistant", "critic", "--token", token]
    )
    assert receipt.exit_code == 0, receipt.output
    (helper._cwd() / "result.md").write_text("A new thought.\n")
    shared = runner.invoke(
        app,
        [
            "aoe",
            "share",
            "demo",
            "--root",
            str(root),
            "--assistant",
            "critic",
            "--input",
            helper.drafts + "/result.md",
        ],
    )
    assert shared.exit_code == 0 and "unconfirmed" in shared.output, shared.output


def test_workspace_flag_refused_and_offline_status_creates_no_state(environment):
    root, _ = environment
    runner = CliRunner()
    result = runner.invoke(
        app, ["aoe", "open", "--workspace", "--root", str(root), "--assistant", "critic"]
    )
    assert result.exit_code == 1 and "requires a project" in result.output
    status = runner.invoke(
        app, ["aoe", "status", "demo", "--root", str(root), "--assistant", "critic", "--offline"]
    )
    assert status.exit_code == 0, status.output
    assert not (root / "projects/demo/.aoe/assistants").exists()


@pytest.mark.parametrize("agent", ["codex", "claude"])
def test_every_assistant_provider_rechecks_identity_before_acknowledgment(environment, agent):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    opened = helper.open(agent)
    fake.sessions[opened.session.id] = replace(opened.session, agent_session_id="different")
    with pytest.raises(FormatError, match="identity changed"):
        helper.acknowledge(opened.binding.token)
    assert helper._read().delivery == "submitted"


@pytest.mark.parametrize(
    "field,value",
    [
        ("session_id", "bad"),
        ("schema_version", True),
        ("context_token", "bad"),
        ("created", "not-a-date"),
        ("input", "../foreign"),
        ("provider_session_id", None),
        ("authority", "approved"),
    ],
)
def test_digest_alone_does_not_validate_malformed_note_provenance(environment, field, value):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    ready(helper)
    path = note(helper)
    document = decode(path.read_bytes())
    raw = encode(Document({**document.header, field: value}, document.body))
    path.unlink()
    path.with_name(path.name[:16] + "-" + digest(raw) + ".md").write_bytes(raw)
    view = AoEWorkspace(root, "demo", fake).status(check_session=False)
    assert view.research.errors


@pytest.mark.parametrize("place", ["local", "drafts", "shared"])
def test_assistant_paths_refuse_symlink_escape(environment, tmp_path, place):
    root, fake = environment
    outside = tmp_path / "outside"
    outside.mkdir()
    helper = AoEAssistant(root, "demo", "critic", fake)
    if place == "local":
        parent = root / "projects/demo/.aoe/assistants"
        parent.mkdir(parents=True)
        (parent / "critic").symlink_to(outside, target_is_directory=True)
        with pytest.raises(FormatError):
            AoEAssistant(root, "demo", "critic", fake).open()
    elif place == "drafts":
        parent = root / helper.runs
        parent.mkdir(parents=True)
        (parent / "drafts").symlink_to(outside, target_is_directory=True)
        with pytest.raises(FormatError):
            helper.open()
    else:
        ready(helper)
        (root / helper.runs / "shared").symlink_to(outside, target_is_directory=True)
        with pytest.raises(FormatError):
            note(helper)
    assert not list(outside.iterdir())


def test_primary_write_grant_cannot_be_applied_to_assistant(environment):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    with pytest.raises(FormatError, match="grant"):
        helper.open("codex", codex_sandbox="workspace-write")
    assert not helper.directory.exists() and not fake.created


def test_fast_concurrent_native_receipt_is_preserved_when_send_returns(environment, monkeypatch):
    root, fake = environment
    service = AoEAssistant(root, "demo", "critic", fake)
    saving = threading.Event()
    errors = []
    original = service._save

    def save(binding):
        if binding.delivery == "acknowledged":
            saving.set()
            time.sleep(0.2)  # receipt writer still owns the lock after send returns
        original(binding)

    def receive():
        try:
            service.acknowledge(service._read().token)
        except BaseException as error:
            errors.append(error)

    thread = threading.Thread(target=receive)

    def sent():
        thread.start()
        assert saving.wait(3)

    monkeypatch.setattr(service, "_save", save)
    fake.on_send = sent
    view = service.open("antigravity")
    thread.join(3)
    assert not thread.is_alive() and not errors
    assert view.context_status == "acknowledged" and len(fake.sent) == 1


def test_latest_shared_note_compares_actual_times_across_offsets(environment):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    ready(helper)
    notes = [note(helper, "Earlier.\n"), note(helper, "Later.\n")]
    dates = ["2026-11-25T01:00:00+02:00", "2026-11-25T00:30:00+00:00"]
    renamed = []
    for path, created in zip(notes, dates, strict=True):
        document = decode(path.read_bytes())
        raw = encode(Document({**document.header, "created": created}, document.body))
        stamp = datetime.fromisoformat(created).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
        target = path.with_name(stamp + "-" + digest(raw) + ".md")
        path.unlink()
        target.write_bytes(raw)
        renamed.append(target)
    files = AoEWorkspace(root, "demo", fake).status(check_session=False).research.context_files
    assert renamed[1].relative_to(root).as_posix() in files
    assert renamed[0].relative_to(root).as_posix() not in files


def test_agy_shortcut_infers_project_attaches_and_reuses_without_touching_primary(
    environment, monkeypatch
):
    root, fake = environment
    main = AoEWorkspace(root, "demo", fake)
    ready(main)
    original = main.binding_path.read_bytes()
    attached = []
    delivered = threading.Event()
    fake.on_send = delivered.set
    monkeypatch.setattr("toulmin.application.attached_context.POLL_SECONDS", 0.001)

    def attach(sid):
        attached.append(sid)
        assert delivered.wait(5), "context was not delivered while attached"
        return 0

    monkeypatch.setattr(fake, "attach", attach)
    monkeypatch.chdir(root / "projects/demo")
    runner = CliRunner()
    for _ in range(2):
        result = runner.invoke(app, ["open", "--agy"])
        assert result.exit_code == 0, result.output
    helper = AoEAssistant(root, "demo", "gemini", fake).status()
    assert helper.binding.agent == "antigravity"
    assert attached == [helper.binding.session_id] * 2
    assert len(fake.created) == 2 and len(fake.sent) == 2
    assert main.binding_path.read_bytes() == original


@pytest.mark.parametrize("prefix", [["open"], ["aoe", "open"]])
def test_agy_custom_name_and_no_attach_override_user_defaults(environment, monkeypatch, prefix):
    root, fake = environment
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('[aoe]\nagent = "claude"\nattach = true\n')
    monkeypatch.setattr(fake, "attach", lambda sid: pytest.fail("--no-attach was ignored"))
    result = CliRunner().invoke(
        app,
        [
            *prefix,
            "demo",
            "--root",
            str(root),
            "--agy",
            "--assistant",
            "second-look",
            "--agent",
            "antigravity",
            "--no-attach",
        ],
    )
    assert result.exit_code == 0, result.output
    binding = AoEAssistant(root, "demo", "second-look", fake).status().binding
    assert binding.agent == "antigravity" and len(fake.created) == 1
    assert not (root / "projects/demo/.aoe/binding.json").exists()


@pytest.mark.parametrize(
    "options",
    [
        ["--workspace"],
        ["--agent", "codex"],
        ["--codex-sandbox", "workspace-write"],
        ["--assistant", "../escape"],
        ["--assistant", ""],
    ],
)
def test_agy_conflicting_options_fail_before_discovery_or_creation(environment, options):
    root, fake = environment
    result = CliRunner().invoke(app, ["open", "--root", str(root), "--agy", *options])
    assert result.exit_code == 2, result.output
    assert not fake.created and not fake.sent
    assert not (root / "projects/demo/.aoe/assistants").exists()


def test_agy_refuses_wrong_existing_provider_and_allows_explicit_archived_replacement(environment):
    root, fake = environment
    main = AoEWorkspace(root, "demo", fake)
    ready(main)
    main_bytes = main.binding_path.read_bytes()
    helper = AoEAssistant(root, "demo", "gemini", fake)
    opened = helper.open("codex")
    original = helper.binding_path.read_bytes()
    count = len(fake.created), len(fake.sent)
    runner = CliRunner()
    args = ["open", "demo", "--root", str(root), "--agy", "--no-attach"]
    result = runner.invoke(app, args)
    assert result.exit_code == 1 and "already uses codex" in result.output
    assert (len(fake.created), len(fake.sent)) == count
    assert helper.binding_path.read_bytes() == original
    refused = runner.invoke(app, [*args, "--new-session"])
    assert refused.exit_code == 1 and "archive" in refused.output
    fake.sessions[opened.session.id] = replace(opened.session, state="archived")
    replacement = runner.invoke(app, [*args, "--new-session"])
    assert replacement.exit_code == 0, replacement.output
    assert helper.status().binding.agent == "antigravity"
    assert main.binding_path.read_bytes() == main_bytes


def test_agy_requires_project_and_does_not_initialize_an_empty_workspace(environment, tmp_path):
    root, fake = environment
    runner = CliRunner()
    for prefix in [["open"], ["aoe", "open"]]:
        result = runner.invoke(app, [*prefix, "--root", str(root), "--agy"])
        assert result.exit_code == 2 and "needs a project" in result.output
    empty = tmp_path / "empty"
    empty.mkdir()
    result = runner.invoke(app, ["open", "--root", str(empty), "--agy"])
    assert result.exit_code == 1 and "existing project" in result.output
    assert not list(empty.iterdir()) and not fake.created
