"""OE1 intent, native launch and confirmed lifecycle on disposable fake sessions."""

import json
import shlex
from dataclasses import replace

import pytest
from typer.testing import CliRunner

from tests.unit.test_assistants import environment as environment
from toulmin.adapters.aoe import AoEClient, AoEError, AoESession
from toulmin.application import agent_config, native_models
from toulmin.application.agent_config import AgentPlan, AgentSpec
from toulmin.application.aoe import AoEWorkspace
from toulmin.application.assistants import AoEAssistant
from toulmin.cli import agent_entry, aoe, entry
from toulmin.cli.app import app
from toulmin.core.documents import FormatError
from toulmin.protocols.handoff import apply_handoff, draft_handoff


@pytest.fixture
def configured(environment, monkeypatch):
    root, fake = environment
    original = fake.create
    fake.models, fake.archived, fake.attached = [], [], []

    def create(*args, model=None, **kwargs):
        fake.models.append(model)
        return original(*args, **kwargs)

    def archive(sid):
        fake.archived.append(sid)
        fake.sessions[sid] = replace(fake.sessions[sid], state="archived")

    def attach(sid):
        fake.attached.append(sid)
        return 0

    monkeypatch.setattr(fake, "create", create)
    monkeypatch.setattr(fake, "archive", archive)
    monkeypatch.setattr(fake, "attach", attach)
    monkeypatch.setattr(agent_entry, "AoEClient", lambda *args: fake)
    monkeypatch.setattr(entry, "_interactive", lambda: True)
    monkeypatch.setattr(aoe, "_interactive", lambda: True)
    return root, fake


def run(root, answers, *flags, refresh=False):
    args = ["aoe", "refresh", "demo"] if refresh else ["open", "demo"]
    return CliRunner().invoke(app, [*args, "--root", str(root), *flags], input=answers)


def save(root, *entries):
    return agent_config.save(
        root, "demo", AgentPlan(tuple(entries), agent_config.read(root, "demo").sha256)
    )


def handoff(root):
    draft = draft_handoff(root, "demo")
    return apply_handoff(root, "demo", draft.relative_to(root).as_posix(), "Fixture operator", True)


def main(root, fake):
    service = AoEWorkspace(root, "demo", fake)
    view = service.open("codex")
    service.acknowledge(view.binding.token)
    return service, view


def test_first_open_selects_native_model_and_retains_observed_model(configured):
    root, fake = configured
    result = run(root, "n\nagy\ngemini-fixture\nprimary\nmain\ny\ny\ny\n")
    assert result.exit_code == 0, result.output
    spec = agent_config.read(root, "demo").entries[0]
    assert (spec.agent, spec.model, spec.role) == ("antigravity", "gemini-fixture", "primary")
    service = AoEWorkspace(root, "demo", fake)
    view = service.status()
    assert native_models.selected(service, view.binding) == "gemini-fixture"
    assert view.model.model == "Gemini test (Low)"
    assert fake.models == ["gemini-fixture"] and fake.attached == [view.session.id]
    assert agent_config.selection(service) == "main"


def test_existing_primary_continues_without_adopting_config(configured):
    root, fake = configured
    service, view = main(root, fake)
    before = service.binding_path.read_bytes()
    result = run(root, "1\n")
    assert result.exit_code == 0, result.output
    assert fake.attached == [view.session.id] and len(fake.created) == 1
    assert service.binding_path.read_bytes() == before
    assert not agent_config.path(root, "demo").exists()


def test_new_agent_defaults_to_assistant_and_preserves_primary(configured):
    root, fake = configured
    service, view = main(root, fake)
    before = service.binding_path.read_bytes()
    result = run(root, "n\nagy\n\n\n\ny\ny\ny\n")
    assert result.exit_code == 0, result.output
    assert service.binding_path.read_bytes() == before
    spec = agent_config.read(root, "demo").entries[-1]
    assert (spec.name, spec.role, spec.model) == ("gemini", "assistant", None)
    helper = AoEAssistant(root, "demo", "gemini", fake).status()
    assert helper.session.path != view.session.path and fake.archived == []


@pytest.mark.parametrize("saved", [False, True])
def test_raw_run_pointers_do_not_block_new_or_saved_gemini_assistant(configured, saved):
    root, fake = configured
    primary, first = main(root, fake)
    binding = primary.binding_path.read_bytes()
    pointers = {}
    for name in ("dma-diagnosis", "scalar-evaluation", "private-cell-plan"):
        path = root / f"projects/demo/runs/current-{name}.txt"
        pointers[path] = f"projects/demo/runs/20261125T100000Z-{name}/\n".encode()
    for path, content in pointers.items():
        path.write_bytes(content)
    if saved:
        save(
            root,
            AgentSpec("main", "codex", "primary"),
            AgentSpec("gemini", "antigravity", "assistant"),
        )
    result = run(root, "2\ny\n" if saved else "n\nagy\n\n\n\ny\ny\ny\n")
    assert result.exit_code == 0, result.output
    helper = AoEAssistant(root, "demo", "gemini", fake).status()
    assert helper.session.state == "live" and helper.session.tool == "antigravity"
    assert helper.session.id != first.session.id
    assert primary.binding_path.read_bytes() == binding and not fake.archived
    assert all(path.read_bytes() == content for path, content in pointers.items())
    assert len(fake.created) == 2


@pytest.mark.parametrize("refresh", [False, True])
def test_changed_config_can_continue_actual_session_without_application(configured, refresh):
    root, fake = configured
    service, view = main(root, fake)
    save(root, AgentSpec("main", "antigravity", "primary", "another-model"))
    before = service.binding_path.read_bytes()
    result = run(root, "1\ny\n", refresh=refresh)
    assert result.exit_code == 0, result.output
    assert "configuration differs" in result.output
    assert service.binding_path.read_bytes() == before
    assert len(fake.created) == 1 and not fake.archived
    assert agent_config.read(root, "demo").entries[0].agent == "antigravity"
    assert fake.sessions[view.session.id].state == "live"


def test_assistant_model_change_archives_only_that_assistant(configured):
    root, fake = configured
    primary, _ = main(root, fake)
    before = primary.binding_path.read_bytes()
    helper = AoEAssistant(root, "demo", "critic", fake)
    old = helper.open("antigravity", model="model-one")
    save(root, AgentSpec("critic", "antigravity", "assistant", "model-two"))
    result = run(root, "1\nn\ny\n")
    assert result.exit_code == 0, result.output
    assert fake.archived == [old.session.id] and len(fake.created) == 3
    new = helper.status()
    assert new.session.id != old.session.id
    assert native_models.selected(helper, new.binding) == "model-two"
    assert primary.binding_path.read_bytes() == before
    assert list((helper.binding_path.parent / "model-history").glob("*.json"))


def test_primary_replacement_without_applied_handoff_is_refused(configured):
    root, fake = configured
    service, _ = main(root, fake)
    before = service.binding_path.read_bytes()
    save(root, AgentSpec("gemini", "antigravity", "primary"))
    result = run(root, "1\nn\ny\n")
    assert result.exit_code == 1 and "needs an applied handoff" in result.output
    assert not fake.archived and len(fake.created) == 1
    assert service.binding_path.read_bytes() == before


def test_primary_replacement_preserves_history_and_reads_applied_handoff(configured):
    root, fake = configured
    service, old = main(root, fake)
    applied = handoff(root)
    save(root, AgentSpec("gemini", "antigravity", "primary", "gemini-fixture"))
    result = run(root, "1\nn\ny\n")
    assert result.exit_code == 0, result.output
    new = service.status()
    assert fake.archived == [old.session.id] and new.session.id != old.session.id
    assert applied.relative_to(root).as_posix() in new.research.context_files
    assert agent_config.selection(service) == "gemini"
    assert fake.sessions[old.session.id].state == "archived"
    assert (old.context_path).is_file()


def test_promotion_archives_helper_and_primary_then_builds_fresh_primary(configured):
    root, fake = configured
    service, old = main(root, fake)
    helper = AoEAssistant(root, "demo", "gemini", fake)
    secondary = helper.open("antigravity")
    handoff(root)
    save(root, AgentSpec("gemini", "antigravity", "primary"))
    result = run(root, "1\nn\ny\n")
    assert result.exit_code == 0, result.output
    assert fake.archived == [secondary.session.id, old.session.id]
    fresh = service.status()
    assert fresh.session.id not in {secondary.session.id, old.session.id}
    assert fresh.session.path != secondary.session.path
    assert helper.status().session.state == "archived"


def test_demotion_rebuilds_in_helper_directory(configured):
    root, fake = configured
    service, old = main(root, fake)
    handoff(root)
    save(root, AgentSpec("main", "codex", "assistant"))
    result = run(root, "1\ny\n")
    assert result.exit_code == 0, result.output
    helper = AoEAssistant(root, "demo", "main", fake).status()
    assert fake.archived == [old.session.id]
    assert helper.session.path != old.session.path
    assert service.status().session.state == "archived"


@pytest.mark.parametrize("confirm", [False, True])
def test_disable_is_confirmed_and_never_starts_another_agent(configured, confirm):
    root, fake = configured
    helper = AoEAssistant(root, "demo", "gemini", fake)
    old = helper.open("antigravity")
    save(root, AgentSpec("gemini", "antigravity", "assistant", enabled=False))
    result = run(root, "1\n" + ("y\n" if confirm else "n\n"))
    assert result.exit_code == 0, result.output
    assert fake.archived == ([old.session.id] if confirm else [])
    assert len(fake.created) == 1 and not fake.attached


def test_all_sessions_are_preflighted_before_any_promotion_archive(configured, monkeypatch):
    root, fake = configured
    _, old = main(root, fake)
    AoEAssistant(root, "demo", "gemini", fake).open("antigravity")
    handoff(root)
    save(root, AgentSpec("gemini", "antigravity", "primary"))
    monkeypatch.setattr(fake, "ready", lambda sid: (sid != old.session.id, "typed input"))
    result = run(root, "1\nn\ny\n")
    assert result.exit_code == 1 and "typed input" in result.output
    assert not fake.archived and len(fake.created) == 2


def test_config_change_during_confirmation_refuses_any_archive(configured, monkeypatch):
    root, fake = configured
    main(root, fake)
    handoff(root)
    save(root, AgentSpec("gemini", "antigravity", "primary"))
    original = agent_entry.typer.confirm

    def confirm(prompt, **kwargs):
        answer = original(prompt, **kwargs)
        if prompt.startswith("Apply"):
            with agent_config.path(root, "demo").open("a") as stream:
                stream.write("\n# concurrently edited\n")
        return answer

    monkeypatch.setattr(agent_entry.typer, "confirm", confirm)
    result = run(root, "1\nn\ny\n")
    assert result.exit_code == 1 and "changed while choosing" in result.output
    assert not fake.archived and len(fake.created) == 1


@pytest.mark.parametrize("direct", ["flags", "non-tty"])
def test_explicit_and_non_tty_entries_preserve_direct_behavior(configured, monkeypatch, direct):
    root, fake = configured
    save(root, AgentSpec("gemini", "antigravity", "primary"))
    if direct == "non-tty":
        monkeypatch.setattr(entry, "_interactive", lambda: False)
    result = run(root, "", *(["--agent", "codex", "--no-attach"] if direct == "flags" else []))
    assert result.exit_code == 0, result.output
    assert "Choose conversation" not in result.output
    assert fake.created[0][2] == "codex" and not fake.archived


def test_refresh_reviews_enabled_choice_without_attaching(configured):
    root, fake = configured
    main(root, fake)
    save(root, AgentSpec("main", "codex", "primary"))
    result = run(root, "1\n", refresh=True)
    assert result.exit_code == 0, result.output
    assert "Choose conversation" in result.output
    assert len(fake.created) == 1 and not fake.attached


def test_declining_config_save_mutates_no_bindings_or_preferences(configured):
    root, fake = configured
    result = run(root, "n\nagy\n\nprimary\nmain\ny\nn\n")
    assert result.exit_code == 0, result.output
    assert not agent_config.path(root, "demo").exists() and not fake.created


def test_model_reuse_and_uncertain_creation_never_silently_change_requested_model(configured):
    root, fake = configured
    helper = AoEAssistant(root, "demo", "gemini", fake)
    fake.creation_error = True
    with pytest.raises(AoEError, match="lost add response"):
        helper.open("antigravity", model="model-one")
    before = helper.binding_path.read_bytes()
    with pytest.raises(FormatError, match="Requested model differs"):
        helper.open("antigravity", model="model-two")
    assert helper.binding_path.read_bytes() == before and len(fake.created) == 1
    fake.creation_error = False
    view = helper.open("antigravity", model="model-one")
    assert native_models.selected(helper, view.binding) == "model-one"
    helper.open("antigravity", model="model-one")
    assert len(fake.created) == 1 and len(fake.sent) == 1


@pytest.mark.parametrize("agent", ["codex", "claude", "antigravity"])
def test_model_is_sent_as_native_arguments_not_aoe_acp_option(tmp_path, monkeypatch, agent):
    root = tmp_path / "working directory"
    root.mkdir()
    records = tmp_path / "records directory"
    records.mkdir()
    launcher = tmp_path / "launcher"
    launcher.write_text("#!/bin/sh\nexit 0\n")
    calls = []
    client = object.__new__(AoEClient)
    client.profile = "fixture"
    monkeypatch.setattr(client, "_run", lambda *args, **kwargs: calls.append(args) or "f" * 16)
    session = AoESession("f" * 16, root, agent, "live")
    monkeypatch.setattr(client, "show", lambda sid: session)
    client.create(
        root,
        "demo",
        agent,
        model="fixture-v1",
        add_directory=records,
        native_launcher=launcher if agent == "antigravity" else None,
        codex_sandbox="workspace-write" if agent == "codex" else None,
    )
    args = calls[0]
    assert "--model" not in args
    native = shlex.split(args[args.index("--extra-args") + 1])
    assert native[native.index("--model") + 1] == "fixture-v1"
    assert native[native.index("--add-dir") + 1] == str(records)
    assert ("--sandbox" in native) == (agent == "codex")


@pytest.mark.parametrize("model", ["--bad", "a b", "a;false", "$(id)", "", 3])
def test_invalid_model_refuses_before_preparing_any_assistant(configured, model):
    root, fake = configured
    with pytest.raises(FormatError, match="Model"):
        AoEAssistant(root, "demo", "gemini", fake).open("antigravity", model=model)
    assert not fake.created and not (root / "projects/demo/.aoe/assistants").exists()


def test_config_roundtrip_primary_changes_and_history_preserve_comments(configured):
    root, _ = configured
    plan = save(root, AgentSpec("main", "codex", "primary"))
    target = agent_config.path(root, "demo")
    target.write_text("# Keep this rationale\n" + target.read_text())
    original = target.read_bytes()
    plan = agent_config.read(root, "demo").with_entry(
        AgentSpec("gemini", "antigravity", "primary", "fixture")
    )
    saved = agent_config.save(root, "demo", plan)
    assert agent_config.read(root, "demo") == saved
    assert [entry.role for entry in saved.entries] == ["assistant", "primary"]
    history = list((target.parent / ".aoe/agent-config-history").glob("*.toml"))
    assert any(path.read_bytes() == original for path in history)
    with pytest.raises(FormatError, match="changed while choosing"):
        agent_config.save(root, "demo", plan)
    assert len(list((target.parent / ".aoe/agent-config-history").glob("*.toml"))) == len(history)


@pytest.mark.parametrize(
    "bad",
    [
        "schema_version = 2\n[agents]\n",
        "schema_version = 1\n[agents]\nextra = 1\n",
        'schema_version = 1\n[agents.main]\nagent="codex"\nrole="primary"\nenabled="yes"\n',
        'schema_version = 1\n[agents.main]\nagent="codex"\nrole="primary"\nmodel="--bad"\n',
        'schema_version = 1\n[agents.main]\nagent="codex"\nrole="primary"\n'
        '[agents.other]\nagent="claude"\nrole="primary"\n',
    ],
)
def test_invalid_configuration_fails_without_repair_or_sessions(configured, bad):
    root, fake = configured
    target = agent_config.path(root, "demo")
    target.write_text(bad)
    result = run(root, "1\n")
    assert result.exit_code == 1, result.output
    assert target.read_text() == bad and not fake.created


def test_config_symlink_cannot_read_or_overwrite_external_file(configured, tmp_path):
    root, _ = configured
    outside = tmp_path / "outside.toml"
    outside.write_text("schema_version=1\n[agents]\n")
    agent_config.path(root, "demo").symlink_to(outside)
    with pytest.raises(FormatError):
        agent_config.read(root, "demo")
    assert outside.read_text() == "schema_version=1\n[agents]\n"


def test_bad_local_model_record_refuses_before_replacing_binding(configured):
    root, fake = configured
    helper = AoEAssistant(root, "demo", "gemini", fake)
    first = helper.open("antigravity", model="model-one")
    before = helper.binding_path.read_bytes()
    (helper.binding_path.parent / "model.json").write_text(json.dumps({"corrupt": True}))
    fake.sessions[first.session.id] = replace(first.session, state="archived")
    with pytest.raises(FormatError, match="native model record"):
        helper.open("antigravity", new_session=True, model="model-two")
    assert helper.binding_path.read_bytes() == before and len(fake.created) == 1


def test_archived_primary_replacement_still_needs_handoff(configured):
    root, fake = configured
    service, old = main(root, fake)
    fake.sessions[old.session.id] = replace(old.session, state="archived")
    save(root, AgentSpec("main", "codex", "primary"))
    result = run(root, "1\ny\n")
    assert result.exit_code == 1 and "needs an applied handoff" in result.output
    assert len(fake.created) == 1
    handoff(root)
    result = run(root, "1\ny\n")
    assert result.exit_code == 0, result.output
    assert service.status().session.id != old.session.id


def test_archived_assistant_replacement_does_not_require_a_primary_handoff(configured):
    root, fake = configured
    helper = AoEAssistant(root, "demo", "gemini", fake)
    old = helper.open("antigravity")
    fake.sessions[old.session.id] = replace(old.session, state="archived")
    save(root, AgentSpec("gemini", "antigravity", "assistant"))
    result = run(root, "1\ny\n")
    assert result.exit_code == 0, result.output
    assert helper.status().session.id != old.session.id and not fake.archived


def test_archive_failure_is_visible_and_no_new_primary_is_created(configured, monkeypatch):
    root, fake = configured
    service, _ = main(root, fake)
    original = service.binding_path.read_bytes()
    handoff(root)
    save(root, AgentSpec("gemini", "antigravity", "primary"))

    def fail(sid):
        raise AoEError("archive outcome uncertain; inspect AoE")

    monkeypatch.setattr(fake, "archive", fail)
    result = run(root, "1\nn\ny\n")
    assert result.exit_code == 1 and "Error: archive outcome uncertain" in result.output
    assert len(fake.created) == 1 and service.binding_path.read_bytes() == original


def test_charter_change_during_confirmation_refuses_archive(configured, monkeypatch):
    root, fake = configured
    main(root, fake)
    handoff(root)
    save(root, AgentSpec("gemini", "antigravity", "primary"))
    original = agent_entry.typer.confirm

    def confirm(prompt, **kwargs):
        answer = original(prompt, **kwargs)
        if prompt.startswith("Apply"):
            with (root / "projects/demo/PROJECT.md").open("a") as stream:
                stream.write("\nA concurrent observation.\n")
        return answer

    monkeypatch.setattr(agent_entry.typer, "confirm", confirm)
    result = run(root, "1\nn\ny\n")
    assert result.exit_code == 1 and "charter changed" in result.output
    assert not fake.archived and len(fake.created) == 1


def test_launch_revalidates_config_after_archive(configured, monkeypatch):
    root, fake = configured
    main(root, fake)
    handoff(root)
    save(root, AgentSpec("gemini", "antigravity", "primary"))
    original = fake.archive

    def archive(sid):
        original(sid)
        with agent_config.path(root, "demo").open("a") as stream:
            stream.write("\n# changed after archive\n")

    monkeypatch.setattr(fake, "archive", archive)
    result = run(root, "1\nn\ny\n")
    assert result.exit_code == 1 and "changed while choosing" in result.output
    assert len(fake.created) == 1 and len(fake.archived) == 1
    assert all(session.state == "archived" for session in fake.sessions.values())
    assert "inspect first" in result.output  # recoverable archive; no duplicate creation


@pytest.mark.parametrize("route", ["open", "aoe-open"])
def test_explicit_model_reaches_native_launch_on_both_routes(configured, route):
    root, fake = configured
    prefix = ["open"] if route == "open" else ["aoe", "open"]
    result = CliRunner().invoke(
        app,
        [
            *prefix,
            "demo",
            "--root",
            str(root),
            "--agent",
            "antigravity",
            "--model",
            "fixture-id",
            "--no-attach",
        ],
    )
    assert result.exit_code == 0, result.output
    assert fake.models == ["fixture-id"] and "Choose conversation" not in result.output


def test_native_archive_uses_public_command_and_waits_for_archived_state(tmp_path, monkeypatch):
    client = object.__new__(AoEClient)
    client.profile = "fixture"
    sid = "f" * 16
    calls = []
    states = iter(["live", "archived"])
    monkeypatch.setattr(client, "_run", lambda *args: calls.append(args))
    monkeypatch.setattr(
        client, "show", lambda value: AoESession(sid, tmp_path, "codex", next(states))
    )
    monkeypatch.setattr("toulmin.adapters.aoe.time.sleep", lambda _: None)
    client.archive(sid)
    assert calls == [("session", "archive", sid)]


def test_legacy_primary_name_does_not_hide_same_name_assistant(configured):
    root, fake = configured
    main(root, fake)
    helper = AoEAssistant(root, "demo", "main", fake).open("antigravity")
    result = run(root, "2\n")
    assert result.exit_code == 0, result.output
    assert fake.attached == [helper.session.id] and len(fake.created) == 2
    assert not agent_config.path(root, "demo").exists()


def test_edit_menu_adopts_preferences_and_applies_reviewed_primary_model_change(configured):
    root, fake = configured
    service, old = main(root, fake)
    handoff(root)
    result = run(root, "e\n1\nagy\nfixture-id\nprimary\ny\ny\ny\n")
    assert result.exit_code == 0, result.output
    spec = agent_config.read(root, "demo").entries[0]
    assert (spec.name, spec.agent, spec.model, spec.role) == (
        "main",
        "antigravity",
        "fixture-id",
        "primary",
    )
    assert fake.archived == [old.session.id] and fake.models[-1] == "fixture-id"
    assert service.status().binding.agent == "antigravity"


def test_menu_configures_a_coworker_in_the_shared_tree(configured, tmp_path):
    from tests.unit.test_aoe_sources import associate
    from toulmin.application.assistants import AoECoworker

    root, fake = configured
    source = tmp_path / "shared-source"
    source.mkdir()
    associate(root, source)
    service, view = main(root, fake)
    before = service.binding_path.read_bytes()
    result = run(root, "n\nclaude\n\ncoworker\nimpl\ny\ny\ny\nimpl\n")
    assert result.exit_code == 0, result.output
    assert "Role (primary/assistant/coworker)" in result.output
    assert "Type the co-worker name to confirm" in result.output
    spec = agent_config.read(root, "demo").entries[-1]
    assert (spec.name, spec.role, spec.agent) == ("impl", "coworker", "claude")
    worker = AoECoworker(root, "demo", "impl", fake).status()
    assert worker.session.path == source == view.session.path
    assert service.binding_path.read_bytes() == before and fake.archived == []
    # The listing shows it with its role; choosing it again reuses it without confirmation.
    again = run(root, "2\n")
    assert again.exit_code == 0, again.output
    assert "coworker | enabled" in again.output and "Type the co-worker" not in again.output
    # A role never changes in place, even through configuration.
    refused = run(root, "n\nclaude\n\nassistant\nimpl\n")
    assert refused.exit_code != 0 and "already exists" in refused.output
    saved = agent_config.read(root, "demo")
    lost = AgentPlan(tuple(e for e in saved.entries if e.name != "impl"), saved.sha256)
    agent_config.save(root, "demo", lost)  # configuration forgot it; the identity remains
    again = run(root, "n\nclaude\n\nassistant\nimpl\ny\n")
    assert again.exit_code != 0 and "roles never change in place" in again.output
    assert all(e.name != "impl" for e in agent_config.read(root, "demo").entries)
