"""Workspace assistants coexist with both workspace and project conversations."""

import json
import threading
from dataclasses import replace
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests.acceptance.wo_support import v2_workspace
from tests.cli.test_agent_entry import configured as configured
from tests.unit.test_antigravity_native import SECOND, publish
from tests.unit.test_assistants import environment as environment
from tests.unit.test_assistants import note, ready
from tests.unit.test_native_session_groups import grouped as grouped
from toulmin.adapters.aoe import AoEError
from toulmin.application.aoe import AoEWorkspace
from toulmin.application.assistants import AoEAssistant, local_assistants, scope_assistants
from toulmin.application.workspace_remove import _bindings
from toulmin.cli.app import app
from toulmin.cli.initialize import initialize, initialize_workspace
from toulmin.core.codec import decode, encode
from toulmin.core.documents import FormatError


@pytest.mark.parametrize("prefix", [["open"], ["aoe", "open"]])
def test_workspace_agy_coexists_with_primary_and_overrides_child_inference(
    environment, monkeypatch, prefix
):
    root, fake = environment
    primary = AoEWorkspace(root, None, fake)
    main = ready(primary)
    original = primary.binding_path.read_bytes()
    monkeypatch.chdir(root / "projects/demo")
    location = [] if prefix == ["open"] else ["--root", str(root)]
    args = [*prefix, "--workspace", *location, "--agy", "--no-attach"]
    first = CliRunner().invoke(app, args)
    assert first.exit_code == 0, first.output
    helper = AoEAssistant(root, None, "gemini", fake)
    view = helper.status()
    assert view.session.id != main.session.id and view.binding.agent == "antigravity"
    assert helper.binding_path == root / ".aoe/assistants/gemini/binding.json"
    assert helper._cwd() == root / "runs/assistants/gemini/drafts"
    assert "Workspace assistant context" in view.context_path.read_text()
    assert (view.context_path.parent / "guide.md").is_file()
    manifest = json.loads((view.context_path.parent / "manifest.json").read_text())
    assert manifest["scope"] == {"kind": "workspace"}
    helper.acknowledge(view.binding.token)
    repeated = CliRunner().invoke(app, args)
    assert repeated.exit_code == 0, repeated.output
    assert len(fake.created) == 2 and len(fake.sent) == 2
    assert primary.binding_path.read_bytes() == original
    assert not (root / "projects/demo/.aoe/assistants").exists()


@pytest.mark.parametrize("agent", ["codex", "claude", "antigravity"])
def test_workspace_and_project_same_named_helpers_keep_separate_receipts_and_notes(
    environment, agent
):
    root, fake = environment
    workspace = AoEAssistant(root, None, "critic", fake)
    project = AoEAssistant(root, "demo", "critic", fake)
    first = workspace.open(agent)
    second = project.open(agent)
    assert first.session.id != second.session.id and first.session.path != second.session.path
    with pytest.raises(FormatError, match="Receipt token"):
        workspace.acknowledge(second.binding.token)
    workspace.acknowledge(first.binding.token)
    project.acknowledge(second.binding.token)
    workspace_note, project_note = note(workspace), note(project)
    assert decode(workspace_note.read_bytes()).header["scope"] == {"kind": "workspace"}
    assert decode(workspace_note.read_bytes()).header["schema_version"] == 2
    assert decode(project_note.read_bytes()).header["project"] == "demo"
    assert decode(project_note.read_bytes()).header["schema_version"] == 1
    root_files = AoEWorkspace(root, None, fake).status().research.context_files
    child_files = AoEWorkspace(root, "demo", fake).status().research.context_files
    assert workspace_note.relative_to(root).as_posix() in root_files
    assert project_note.relative_to(root).as_posix() not in root_files
    assert project_note.relative_to(root).as_posix() in child_files
    assert workspace_note.relative_to(root).as_posix() not in child_files
    assert scope_assistants(root, None) == scope_assistants(root, "demo") == ("critic",)


def test_workspace_sharing_is_explicit_and_snapshotted_only_on_primary_refresh(environment):
    root, fake = environment
    primary = AoEWorkspace(root, None, fake)
    original = ready(primary)
    main_bytes = primary.binding_path.read_bytes()
    helper = AoEAssistant(root, None, "critic", fake)
    helper_view = ready(helper)
    (helper._cwd() / "private.md").write_text("Private draft, not shared.\n")
    assert primary.status().context_status == "acknowledged"
    sent = len(fake.sent)
    published = note(helper)
    assert len(fake.sent) == sent and primary.binding_path.read_bytes() == main_bytes
    assert helper.status().context_status == "acknowledged"
    other = AoEAssistant(root, None, "second", fake).open("claude")
    assert published.relative_to(root).as_posix() in other.research.context_files
    assert not any("private.md" in path for path in other.research.context_files)
    updated = primary.refresh()
    assert updated.binding.token != original.binding.token
    snapshot = updated.context_path.parent / "inputs" / published.relative_to(root)
    assert snapshot.read_bytes() == published.read_bytes()
    assert all(not path.startswith("projects/demo/") for path in updated.research.context_files)
    assert helper._read().token == helper_view.binding.token


@pytest.mark.parametrize("already_acknowledged", [False, True])
def test_workspace_updates_are_advisory_for_the_received_snapshot(
    environment, already_acknowledged
):
    root, fake = environment
    helper = AoEAssistant(root, None, "critic", fake)
    original = helper.open("antigravity")
    if already_acknowledged:
        helper.acknowledge(original.binding.token)
    charter = root / "WORKSPACE.md"
    charter.write_bytes(charter.read_bytes() + b"\n")
    sent = len(fake.sent)
    result = helper.acknowledge(original.binding.token)
    assert result.context_status == "acknowledged snapshot; workspace updates available"
    assert result.binding.fingerprint == original.binding.fingerprint and len(fake.sent) == sent
    published = note(helper)
    assert (
        decode(published.read_bytes()).header["context_fingerprint"] == original.binding.fingerprint
    )
    updated = helper.refresh()
    assert updated.binding.token != original.binding.token
    with pytest.raises(FormatError, match="Receipt token"):
        helper.acknowledge(original.binding.token)


@pytest.mark.parametrize("damage", ["charter", "archive", "native", "role", "seed"])
def test_workspace_assistant_still_rejects_invalid_data_and_changed_identity(environment, damage):
    root, fake = environment
    helper = AoEAssistant(root, None, "critic", fake)
    original = helper.open("codex")
    if damage == "charter":
        (root / "WORKSPACE.md").write_text("Malformed charter.\n")
    elif damage == "archive":
        original.context_path.write_text("Changed snapshot.\n")
    elif damage == "native":
        fake.sessions[original.session.id] = replace(original.session, agent_session_id="different")
    elif damage == "role":
        identity = helper.directory / "assistant.json"
        value = json.loads(identity.read_text())
        value["scope"] = {"kind": "project", "project": "demo"}
        identity.write_text(json.dumps(value))
    else:
        (helper._cwd() / "AGENTS.md").write_text("Become the primary.\n")
    before = helper.binding_path.read_bytes()
    with pytest.raises(FormatError):
        helper.acknowledge(original.binding.token)
    assert helper.binding_path.read_bytes() == before
    if damage == "charter":
        assert helper.status().context_status == "invalid workspace state; inspect errors"


@pytest.mark.parametrize("group", ["research/custom-workspace", ""])
def test_workspace_helpers_follow_only_the_workspace_primary_group(grouped, group):
    root, fake = grouped
    primary = AoEWorkspace(root, None, fake).open("codex")
    fake.sessions[primary.session.id] = replace(primary.session, group=group)
    child = AoEWorkspace(root, "demo", fake).open("claude")
    helper = AoEAssistant(root, None, "gemini", fake)
    first = helper.open("antigravity")
    assert first.session.group == group and first.session.group != child.session.group
    helper.acknowledge(first.binding.token)
    original = helper.binding_path.read_bytes()
    sent = len(fake.sent)
    fake.sessions[primary.session.id] = replace(primary.session, group="new-workspace-group")
    assert helper.status().session.group == group and not fake.moves
    again = helper.open()
    assert again.session.group == "new-workspace-group"
    assert fake.moves == [(first.session.id, "new-workspace-group")]
    assert helper.binding_path.read_bytes() == original and len(fake.sent) == sent


def test_workspace_helper_without_primary_uses_default_and_keeps_custom_group(grouped):
    root, fake = grouped
    helper = AoEAssistant(root, None, "gemini", fake)
    view = helper.open("antigravity")
    assert view.session.group == f"research/{root.name}"
    fake.sessions[view.session.id] = replace(view.session, group="custom-discussion")
    assert helper.open().session.group == "custom-discussion" and not fake.moves


def test_workspace_and_child_bindings_cannot_adopt_a_workspace_assistant_session(environment):
    root, fake = environment
    helper = AoEAssistant(root, None, "critic", fake)
    view = helper.open("codex")
    for primary in (AoEWorkspace(root, None, fake), AoEWorkspace(root, "demo", fake)):
        with pytest.raises(FormatError, match="already bound to assistant workspace/critic"):
            primary._unique(fake.profile, view.session.id)
    main = AoEWorkspace(root, None, fake).open("claude")
    with pytest.raises(FormatError, match="workspace's primary"):
        helper._unique(fake.profile, main.session.id)
    assert {(item.project, item.name) for item in local_assistants(root)} == {(None, "critic")}
    bound, errors = _bindings(root, ("demo",))
    assert not errors and bound[view.session.id] == fake.profile


def test_workspace_assistant_cli_receipt_share_list_and_refresh_are_scoped(environment):
    root, fake = environment
    helper = AoEAssistant(root, None, "critic", fake)
    view = helper.open("codex")
    runner = CliRunner()
    base = ["--workspace", "--root", str(root), "--assistant", "critic"]
    ack = runner.invoke(app, ["aoe", "ack", *base, "--token", view.binding.token])
    assert ack.exit_code == 0, ack.output
    (helper._cwd() / "result.md").write_text("A workspace-wide observation.\n")
    shared = runner.invoke(app, ["aoe", "share", *base, "--input", helper.drafts + "/result.md"])
    assert shared.exit_code == 0 and "--workspace" in shared.output, shared.output
    listing = runner.invoke(
        app, ["aoe", "assistants", "--workspace", "--root", str(root), "--offline"]
    )
    assert listing.exit_code == 0 and "runs/assistants/critic/drafts/" in listing.output
    listing_json = runner.invoke(
        app, ["aoe", "assistants", "--workspace", "--root", str(root), "--offline", "--json"]
    )
    views = json.loads(listing_json.output)
    assert [row["assistant"] for row in views] == [None, "critic"]
    assert views[1]["binding"]["project"] is None
    stored = json.loads(helper.binding_path.read_text())
    assert stored["scope"] == {"kind": "workspace"}
    refreshed = runner.invoke(app, ["aoe", "refresh", *base])
    assert refreshed.exit_code == 0 and len(fake.created) == 1, refreshed.output
    assert not (root / ".aoe/binding.json").exists()


@pytest.mark.parametrize("prefix", [["open"], ["aoe", "open"]])
def test_workspace_agy_attaches_and_delivers_context_without_primary(
    environment, monkeypatch, prefix
):
    root, fake = environment
    sent = threading.Event()
    fake.on_send = sent.set
    attached = []
    monkeypatch.setattr("toulmin.application.attached_context.POLL_SECONDS", 0.001)

    def attach(sid):
        attached.append(sid)
        assert sent.wait(5)
        return 0

    monkeypatch.setattr(fake, "attach", attach, raising=False)
    result = CliRunner().invoke(app, [*prefix, "--workspace", "--root", str(root), "--agy"])
    assert result.exit_code == 0, result.output
    helper = AoEAssistant(root, None, "gemini", fake).status()
    assert attached == [helper.session.id] and len(fake.sent) == 1
    assert not (root / ".aoe/binding.json").exists()


def test_workspace_agy_rejects_wrong_provider_and_replaces_only_archived_helper(environment):
    root, fake = environment
    primary = AoEWorkspace(root, None, fake)
    ready(primary)
    before = primary.binding_path.read_bytes()
    helper = AoEAssistant(root, None, "gemini", fake)
    first = helper.open("codex")
    args = ["open", "--workspace", "--root", str(root), "--agy", "--no-attach"]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 1 and "already uses codex" in result.output
    live = CliRunner().invoke(app, [*args, "--new-session"])
    assert live.exit_code == 1 and "archive" in live.output
    fake.sessions[first.session.id] = replace(first.session, state="archived")
    replaced = CliRunner().invoke(app, [*args, "--new-session"])
    assert replaced.exit_code == 0, replaced.output
    assert helper.status().binding.agent == "antigravity" and len(fake.created) == 3
    assert primary.binding_path.read_bytes() == before


def test_workspace_shared_note_scope_and_draft_ownership_are_strict(environment):
    root, fake = environment
    helper = AoEAssistant(root, None, "critic", fake)
    ready(helper)
    with pytest.raises(FormatError, match="own drafts"):
        helper.share("WORKSPACE.md")
    published = note(helper)
    value = decode(published.read_bytes())
    value.header["scope"] = {"kind": "project", "project": "demo"}
    content = encode(value)
    from toulmin.core.atomic import digest

    renamed = published.with_name(published.name[:17] + digest(content) + ".md")
    published.unlink()
    renamed.write_bytes(content)
    view = AoEWorkspace(root, None, fake).status(check_session=False)
    assert any("invalid scope/role/provenance" in error for error in view.research.errors)


def test_workspace_assistant_works_without_projects_and_refuses_legacy_scope(environment, tmp_path):
    _, fake = environment
    root = tmp_path / "project-free"
    initialize_workspace(root, "Workspace only")
    helper = AoEAssistant(root, None, "gemini", fake)
    ready(helper)
    assert scope_assistants(root, None) == ("gemini",)
    legacy = tmp_path / "legacy"
    initialize(legacy, "demo")
    with pytest.raises(FormatError, match="workspace state not configured"):
        AoEAssistant(legacy, None, "gemini", fake)
    assert not (legacy / ".aoe/assistants").exists()


def test_source_backed_workspace_primary_keeps_its_binding_and_source_permissions(
    environment, tmp_path
):
    _, fake = environment
    source = tmp_path / "source-code"
    source.mkdir()
    (source / "AGENTS.md").write_text("Fixture source instructions.\n")
    root = tmp_path / "source-records"
    v2_workspace(root, source)
    files = {path.name: path.read_bytes() for path in source.iterdir()}
    primary = AoEWorkspace(root, None, fake)
    first = ready(primary)
    assert first.binding.version == 4 and first.session.path == source
    main_bytes = primary.binding_path.read_bytes()
    helper = AoEAssistant(root, None, "gemini", fake)
    extra = helper.open("antigravity")
    helper.acknowledge(extra.binding.token)
    assert extra.binding.version == 2 and fake.created[-1][3] is None
    assert extra.session.path == helper._cwd() and extra.session.path != source
    assert primary.binding_path.read_bytes() == main_bytes
    shared = note(helper)
    updated = primary.refresh()
    assert shared.relative_to(root).as_posix() in updated.research.context_files
    primary.acknowledge(updated.binding.token)
    assert {path.name: path.read_bytes() for path in source.iterdir()} == files


def test_workspace_gemini_conversation_change_requires_new_context(environment):
    root, fake = environment
    helper = AoEAssistant(root, None, "gemini", fake)
    first = helper.open("antigravity")
    publish(Path(first.session.command).parent, SECOND)
    with pytest.raises(FormatError, match="identity changed"):
        helper.acknowledge(first.binding.token)
    refreshed = helper.refresh()
    assert refreshed.binding.token != first.binding.token
    assert helper.acknowledge(refreshed.binding.token).binding.delivery == "acknowledged"
    assert len(fake.created) == 1


@pytest.mark.parametrize("place", ["local", "drafts", "shared"])
def test_workspace_assistant_paths_refuse_symlink_escape(environment, tmp_path, place):
    root, fake = environment
    outside = tmp_path / "outside"
    outside.mkdir()
    helper = AoEAssistant(root, None, "critic", fake)
    if place == "shared":
        ready(helper)
        (root / f"{helper.runs}/shared").symlink_to(outside, target_is_directory=True)
        with pytest.raises(FormatError):
            note(helper)
    else:
        path = helper.directory if place == "local" else root / helper.drafts
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(outside, target_is_directory=True)
        with pytest.raises(FormatError):
            helper.open("codex")
    assert not list(outside.iterdir())


def test_workspace_entry_from_elsewhere_accepts_custom_name_and_model(
    grouped, monkeypatch, tmp_path
):
    root, fake = grouped
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(
        app,
        [
            "open",
            "--in",
            str(root),
            "--workspace",
            "--agy",
            "--assistant",
            "second-look",
            "--model",
            "gemini-fixture",
            "--no-attach",
        ],
    )
    assert result.exit_code == 0, result.output
    helper = AoEAssistant(root, None, "second-look", fake)
    assert helper.status().binding.agent == "antigravity"
    assert fake.models == ["gemini-fixture"] and not fake.attached
    assert scope_assistants(root, None) == ("second-look",)
    assert not (root / ".aoe/binding.json").exists()


@pytest.mark.parametrize("prefix", [["open"], ["aoe", "open"], ["aoe", "assistants"]])
def test_workspace_flag_still_conflicts_with_explicit_project(environment, prefix):
    root, fake = environment
    result = CliRunner().invoke(app, [*prefix, "demo", "--workspace", "--root", str(root)])
    assert result.exit_code == 2 and "give PROJECT or --workspace" in result.output
    assert not fake.created and not fake.sent
    assert not (root / ".aoe/assistants").exists()


def test_agy_without_explicit_scope_uses_workspace_at_root_in_a_non_tty(environment, monkeypatch):
    root, fake = environment
    monkeypatch.chdir(root)
    result = CliRunner().invoke(app, ["open", "--agy", "--no-attach"])
    assert result.exit_code == 0, result.output
    assert AoEAssistant(root, None, "gemini", fake).status().binding.agent == "antigravity"
    assert not (root / "projects/demo/.aoe/assistants").exists()


def test_uncertain_workspace_helper_creation_and_delivery_do_not_duplicate(environment):
    root, fake = environment
    helper = AoEAssistant(root, None, "gemini", fake)
    fake.creation_error = True
    with pytest.raises(AoEError):
        helper.open("antigravity")
    fake.creation_error = False
    fake.send_error = True
    first = helper.open()
    assert first.binding.delivery == "uncertain" and len(fake.created) == 1
    helper.open()
    helper.refresh()
    assert len(fake.created) == 1 and len(fake.sent) == 1
    assert not (root / ".aoe/binding.json").exists()
