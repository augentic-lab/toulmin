"""CW2/CW3 co-workers: temporary source-backed fixtures and fake AoE clients only."""

import json
import subprocess

import pytest
from typer.testing import CliRunner

from tests.unit.test_aoe_sources import SourceAoE, add_child, associate
from toulmin.adapters.aoe import AoESession
from toulmin.application import aoe as native_application
from toulmin.application.aoe import AoEWorkspace, scope_state
from toulmin.application.assistants import (
    AoEAssistant,
    AoECoworker,
    helper,
    helper_role,
    shared_state,
)
from toulmin.cli import aoe as cli
from toulmin.cli.app import app
from toulmin.cli.initialize import initialize_workspace
from toulmin.core.documents import FormatError


class Fake(SourceAoE):
    def create(self, root, project, agent, *, title=None, add_directory=None, **options):
        self.created.append((root, project, agent, add_directory))
        self.options = getattr(self, "options", []) + [options]
        sid = f"{len(self.created):016x}"
        session = AoESession(
            sid, root, agent, "live", "idle", "native-" + sid, title or "",
            group=options.get("group"),
        )  # fmt: skip
        self.sessions[sid] = session
        return session


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root, source = tmp_path / "records", tmp_path / "source"
    initialize_workspace(root, "Research")
    add_child(root, "demo")
    source.mkdir()
    (source / "main.c").write_text("int main(void) { return 0; }\n")
    associate(root, source)
    fake = Fake(root)
    monkeypatch.setattr(native_application, "AoEClient", lambda *args: fake)
    monkeypatch.setattr(cli, "AoEClient", lambda *args: fake)
    return root, source, fake


def ready(service, *args, **kwargs):
    view = service.open(*args, **kwargs)
    service.acknowledge(view.binding.token)
    return service.status()


def files(directory):
    return {str(p): p.read_bytes() for p in directory.rglob("*") if p.is_file()}


def test_coworker_shares_the_primary_tree_with_its_own_context_and_receipt(setup):
    root, source, fake = setup
    primary = AoEWorkspace(root, "demo", fake)
    first = ready(primary)
    saved = primary.binding_path.read_bytes()
    worker = AoECoworker(root, "demo", "impl", fake)
    view = worker.open("claude")
    assert view.coworker and view.assistant == "impl"
    assert fake.created[-1] == (source, "demo", "claude", root)
    assert view.session.path == source and view.session.id != first.session.id
    identity = json.loads((worker.directory / "assistant.json").read_text())
    assert identity["role"] == "coworker" and identity["cwd"] == str(source)
    assert identity["source_id"] == "code"
    context = view.context_path.read_text()
    assert "--coworker impl" in context and "## Shared working tree" in context
    assert "never commit, push" in context and "OS sandbox" in context
    assert "aoe share demo" in context and "--input projects/demo/runs/assistants/impl" in context
    with pytest.raises(FormatError):
        worker.acknowledge(first.binding.token)
    assert worker.acknowledge(view.binding.token).context_status == "acknowledged"
    assert primary.binding_path.read_bytes() == saved
    assert primary.status().context_status == "acknowledged"
    assert (root / "projects/demo/runs/assistants/impl/drafts/AGENTS.md").exists()
    assert not list(source.glob("AGENTS.md")) and not (source / "runs").exists()
    # Reuse sends nothing new and launches nothing.
    created = len(fake.created)
    assert worker.open().session.id == view.session.id and len(fake.created) == created
    before = files(worker.directory)
    worker.status()
    assert files(worker.directory) == before


def test_primary_and_coworkers_may_share_the_checkout_but_strangers_may_not(setup):
    root, source, fake = setup
    AoECoworker(root, "demo", "one", fake).open()
    AoECoworker(root, "demo", "two", fake).open("claude")
    primary = AoEWorkspace(root, "demo", fake)
    assert primary.open().session.path == source  # co-workers are not conflicts
    fake.sessions["ffffffffffffffff"] = AoESession(
        "ffffffffffffffff", source, "codex", "live", "idle", "x", "manual"
    )
    with pytest.raises(FormatError, match="already has a live native session"):
        AoECoworker(root, "demo", "three", fake).open()
    assert not (root / "projects/demo/.aoe/assistants/three/binding.json").exists()


def test_no_working_source_refuses_before_creating_anything(tmp_path, monkeypatch):
    root = tmp_path / "records"
    initialize_workspace(root, "Research")
    add_child(root, "plain")
    fake = Fake(root)
    with pytest.raises(FormatError, match="no working source"):
        AoECoworker(root, "plain", "impl", fake).open()
    assert fake.created == []
    assert not (root / "projects/plain/.aoe/assistants").exists()
    assert not (root / "projects/plain/runs/assistants").exists()
    with pytest.raises(FormatError, match="project-scoped"):
        AoECoworker(root, None, "impl", fake)


def test_changed_working_source_refuses_reopen(setup, tmp_path):
    root, _, fake = setup
    worker = AoECoworker(root, "demo", "impl", fake)
    worker.open()
    other = tmp_path / "other-source"
    other.mkdir()
    associate(root, other)
    with pytest.raises(FormatError, match="archive it and create a new co-worker"):
        worker.open()
    assert len(fake.created) == 1


def test_roles_never_change_in_place(setup):
    root, _, fake = setup
    AoECoworker(root, "demo", "impl", fake).open()
    AoEAssistant(root, "demo", "critic", fake).open()
    assert helper_role(root, "demo", "impl") == "coworker"
    assert helper_role(root, "demo", "critic") == "assistant"
    assert helper_role(root, "demo", "new") is None
    with pytest.raises(FormatError, match="impl is a co-worker; use --coworker impl"):
        helper(root, "demo", "impl", fake)
    with pytest.raises(FormatError, match="critic is an assistant; use --assistant critic"):
        helper(root, "demo", "critic", fake, coworker=True)
    # The plain assistant class still refuses a co-worker's identity record.
    with pytest.raises(FormatError):
        AoEAssistant(root, "demo", "impl", fake).open()
    path = root / "projects/demo/.aoe/assistants/critic/assistant.json"
    data = json.loads(path.read_text())
    path.write_text(json.dumps({**data, "role": "reviewer"}))
    with pytest.raises(FormatError, match="unknown helper role"):
        helper_role(root, "demo", "critic")


def test_codex_choice_is_explicit_or_saved_per_coworker_and_never_inherited(setup):
    root, _, fake = setup
    from toulmin.application import native_policy
    from toulmin.core.repository import Repository

    primary = AoEWorkspace(root, "demo", fake)
    primary.open("codex", codex_sandbox="workspace-write")
    assert native_policy.load(Repository(root))["demo"].sandbox == "workspace-write"
    plain = AoECoworker(root, "demo", "plain", fake)
    plain.open("codex")
    assert "codex_sandbox" not in fake.options[-1]
    assert json.loads((plain.directory / "launch.json").read_text()) == {"codex_sandbox": "inherit"}
    granted = AoECoworker(root, "demo", "granted", fake)
    granted.open("codex", codex_sandbox="workspace-write")
    assert fake.options[-1]["codex_sandbox"] == "workspace-write"
    with pytest.raises(FormatError, match="permissions are preserved"):
        granted.open(codex_sandbox="inherit")
    with pytest.raises(FormatError, match="Codex co-workers only"):
        AoECoworker(root, "demo", "other", fake).open("claude", codex_sandbox="inherit")
    # Archived and replaced: the saved choice is reused without asking again.
    sid = granted.status().binding.session_id
    fake.sessions[sid] = AoESession(sid, fake.sessions[sid].path, "codex", "archived", "", "", "")
    granted.open(new_session=True)
    assert fake.options[-1]["codex_sandbox"] == "workspace-write"


def test_share_note_records_shared_tree_git_status(setup):
    root, source, fake = setup
    subprocess.run(["git", "init", "-q", str(source)], check=True)
    worker = AoECoworker(root, "demo", "impl", fake)
    ready(worker)
    (source / "main.c").write_text("int main(void) { return 1; }\n")
    draft = worker.repository.path(f"{worker.drafts}/result.md")
    draft.write_text("Changed main.c to return 1; ran the build.\n")
    path = worker.share(f"{worker.drafts}/result.md")
    text = path.read_text()
    assert "## Shared working tree at share time" in text
    assert "?? main.c" in text and "Not attributable per session" in text
    # The primary sees the co-worker's note on its next explicit refresh, as for assistants.
    state = shared_state(root, "demo", scope_state(root, "demo"))
    assert any("runs/assistants/impl/shared/" in item for item in state.context_files)


def test_cli_creation_needs_typed_or_flag_confirmation(setup, monkeypatch):
    root, source, fake = setup
    runner = CliRunner()
    base = ["aoe", "open", "demo", "--root", str(root), "--coworker", "impl", "--no-attach"]
    refused = runner.invoke(app, base)
    assert refused.exit_code == 1
    assert "edit the primary's working tree directly" in refused.output
    assert "needs --shared-worktree-ok" in refused.output and fake.created == []
    assert not (root / "projects/demo/.aoe/assistants/impl").exists()
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    wrong = runner.invoke(app, base + ["--agent", "claude"], input="nope\n")
    assert wrong.exit_code == 1 and "not confirmed" in wrong.output and fake.created == []
    typed = runner.invoke(app, base + ["--agent", "claude"], input="impl\n")
    assert typed.exit_code == 0, typed.output
    assert "Session role: co-worker impl" in typed.output and str(source) in typed.output
    again = runner.invoke(app, base)
    assert again.exit_code == 0 and "Type the co-worker name" not in again.output
    assert "review git diff before committing" in again.output
    other = runner.invoke(
        app, base[:-2] + ["other", "--no-attach", "--shared-worktree-ok", "--agent", "claude"]
    )
    assert other.exit_code == 0, other.output
    assert "Confirmed by --shared-worktree-ok" in other.output


def test_cli_visibility_receipts_and_role_flags(setup):
    root, source, fake = setup
    runner = CliRunner()
    primary = AoEWorkspace(root, "demo", fake)
    ready(primary)
    opened = runner.invoke(
        app,
        ["open", "demo", "--root", str(root), "--coworker", "impl", "--shared-worktree-ok",
         "--agent", "claude", "--no-attach"],
    )  # fmt: skip
    assert opened.exit_code == 0, opened.output
    token = AoECoworker(root, "demo", "impl", fake).status().binding.token
    wrong = runner.invoke(
        app, ["aoe", "ack", "demo", "--root", str(root), "--assistant", "impl", "--token", token]
    )
    assert wrong.exit_code == 1 and "use --coworker impl" in wrong.output
    ack = runner.invoke(
        app, ["aoe", "ack", "demo", "--root", str(root), "--coworker", "impl", "--token", token]
    )
    assert ack.exit_code == 0, ack.output
    listed = runner.invoke(app, ["aoe", "assistants", "demo", "--root", str(root), "--offline"])
    assert listed.exit_code == 0, listed.output
    assert "co-worker impl: claude" in listed.output and "Shared working tree" in listed.output
    shown = runner.invoke(app, ["aoe", "status", "demo", "--root", str(root), "--offline"])
    assert "Shared working tree: co-worker(s) impl edit it too" in shown.output
    stale = cli._refresh_command(root, "demo", None, "impl")
    assert "--coworker impl" in stale
    both = runner.invoke(
        app,
        ["aoe", "status", "demo", "--root", str(root), "--assistant", "a", "--coworker", "b"],
    )
    assert both.exit_code != 0
    workspace = runner.invoke(
        app, ["aoe", "open", "--root", str(root), "--coworker", "impl", "--no-attach"]
    )
    assert workspace.exit_code != 0 and "give PROJECT" in workspace.output


@pytest.mark.parametrize("agent", ["codex", "claude", "antigravity"])
def test_every_native_agent_launches_in_the_shared_tree(tmp_path, monkeypatch, agent):
    import os

    from tests.unit.test_assistants import Collaborators
    from toulmin.adapters import antigravity_native

    root, source = tmp_path / "records", tmp_path / "source"
    initialize_workspace(root, "Research")
    add_child(root, "demo")
    source.mkdir()
    associate(root, source)
    binary = tmp_path / "agy"
    binary.write_text("#!/bin/sh\nexit 0\n")
    binary.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setattr(antigravity_native, "fresh", lambda observation: observation)
    fake = Collaborators()
    primary = AoEWorkspace(root, "demo", fake)
    ready(primary)
    group = primary.status().session.group
    worker = AoECoworker(root, "demo", "impl", fake)
    view = worker.open(agent)
    assert view.session.path == source and view.session.tool == agent
    assert view.session.group == group  # created beside the primary (OE2)
    assert worker.acknowledge(view.binding.token).context_status == "acknowledged"
    assert worker.open().session.id == view.session.id


def test_primary_guide_names_coworkers_and_removal_discovers_them(setup):
    from toulmin.application.workspace_remove import _bindings

    root, _, fake = setup
    primary = AoEWorkspace(root, "demo", fake)
    view = primary.open()
    guide = (view.context_path.parent / "guide.md").read_text()
    assert "--coworker" in guide and "never\nrevert or commit their edits" in guide
    worker = AoECoworker(root, "demo", "impl", fake)
    sid = worker.open("claude").session.id
    bound, problems = _bindings(root, ("demo",))
    assert sid in bound and problems == []
