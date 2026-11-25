"""OE2 presentation groups follow the primary without moving native cwd/history."""

from dataclasses import replace

import pytest

from tests.cli.test_agent_entry import configured as configured
from tests.unit.test_assistants import environment as environment
from toulmin.adapters.aoe import AoEClient, AoEError, AoESession, _session
from toulmin.application.aoe import AoEWorkspace
from toulmin.application.assistants import AoEAssistant


@pytest.fixture
def grouped(configured, monkeypatch):
    root, client = configured
    original = client.create
    client.groups = []
    client.moves = []

    def create(*args, group=None, **kwargs):
        client.groups.append(group)
        row = original(*args, **kwargs)
        row = replace(row, group=group if group is not None else "research/demo")
        client.sessions[row.id] = row
        return row

    def move(sid, group):
        client.moves.append((sid, group))
        client.sessions[sid] = replace(client.sessions[sid], group=group)
        return client.sessions[sid]

    monkeypatch.setattr(client, "create", create)
    monkeypatch.setattr(client, "move_group", move)
    return root, client


@pytest.mark.parametrize("group", ["workspace/demo", "Research team / project", ""])
def test_new_helper_inherits_primary_group_and_retains_separate_cwd(grouped, group):
    root, client = grouped
    primary = AoEWorkspace(root, "demo", client)
    main = primary.open("codex")
    client.sessions[main.session.id] = replace(main.session, group=group)
    original = primary.binding_path.read_bytes()
    helper = AoEAssistant(root, "demo", "gemini", client).open("antigravity")
    assert helper.session.group == group and client.groups == [None, group]
    assert helper.session.path != main.session.path
    assert primary.binding_path.read_bytes() == original
    assert not client.moves and not client.archived


@pytest.mark.parametrize("target", ["workspace/new-section", ""])
def test_existing_helper_follows_primary_group_without_restart_or_context_replay(grouped, target):
    root, client = grouped
    primary = AoEWorkspace(root, "demo", client).open("codex")
    helper = AoEAssistant(root, "demo", "gemini", client)
    first = helper.open("antigravity")
    helper.acknowledge(first.binding.token)
    before = helper.binding_path.read_bytes()
    sent = len(client.sent)
    client.sessions[primary.session.id] = replace(primary.session, group=target)
    reopened = helper.open(defer_startup=True)
    assert client.moves == [(first.session.id, target)]
    assert reopened.session.group == target
    assert reopened.session.id == first.session.id and reopened.session.path == first.session.path
    assert reopened.session.command == first.session.command
    assert helper.binding_path.read_bytes() == before and len(client.sent) == sent
    assert not client.archived and len(client.created) == 2


def test_helper_without_a_primary_keeps_current_group(grouped):
    root, client = grouped
    helper = AoEAssistant(root, "demo", "gemini", client)
    first = helper.open("antigravity")
    client.sessions[first.session.id] = replace(first.session, group="own-discussion")
    assert helper.open(defer_startup=True).session.group == "own-discussion"
    assert not client.moves


def test_group_observation_is_read_only_and_does_not_move_a_helper(grouped):
    root, client = grouped
    primary = AoEWorkspace(root, "demo", client).open("codex")
    helper = AoEAssistant(root, "demo", "gemini", client)
    helper.open("antigravity")
    client.sessions[primary.session.id] = replace(primary.session, group="elsewhere")
    assert helper.session_status().session.group == "research/demo"
    assert helper.status().session.group == "research/demo"
    assert not client.moves


def test_group_from_another_profile_is_not_applied(grouped):
    root, client = grouped
    primary = AoEWorkspace(root, "demo", client)
    main = primary.open("codex")
    primary._save(replace(main.binding, profile="other-profile"))
    helper = AoEAssistant(root, "demo", "gemini", client).open("antigravity")
    assert helper.session.group == "research/demo"
    assert client.groups[-1] is None and not client.moves


@pytest.mark.parametrize("group", [None, "", "research/project", "Team / project"])
def test_public_session_group_is_optional_and_preserved(tmp_path, group):
    value = {"id": "a" * 16, "path": str(tmp_path), "tool": "codex", "state": "live"}
    if group is not None:
        value["group"] = group
    assert _session(value).group == group


@pytest.mark.parametrize("group", [3, "bad\npath", "bad\x00path"])
def test_invalid_public_group_metadata_is_rejected(tmp_path, group):
    with pytest.raises(AoEError, match="group"):
        _session(
            {
                "id": "a" * 16,
                "path": str(tmp_path),
                "tool": "codex",
                "state": "live",
                "group": group,
            }
        )


def test_move_group_uses_public_metadata_command_and_verifies_result(tmp_path, monkeypatch):
    client = object.__new__(AoEClient)
    client.profile = "fixture"
    calls = []
    sid = "a" * 16
    monkeypatch.setattr(client, "_run", lambda *args: calls.append(args))
    row = AoESession(sid, tmp_path, "codex", "live", group="workspace/project")
    monkeypatch.setattr(client, "show", lambda value: row)
    assert client.move_group(sid, "workspace/project") == row
    assert calls == [("group", "move", sid, "workspace/project")]
    with pytest.raises(AoEError, match="not confirmed"):
        client.move_group(sid, "other")


@pytest.mark.parametrize("group", ["workspace/topic", ""])
def test_creation_passes_the_primary_group_including_ungrouped(tmp_path, monkeypatch, group):
    client = object.__new__(AoEClient)
    client.profile = "fixture"
    sid = "a" * 16
    calls = []
    monkeypatch.setattr(client, "_run", lambda *args, **kwargs: calls.append(args) or sid)
    monkeypatch.setattr(
        client, "show", lambda value: AoESession(sid, tmp_path, "codex", "live", group=group)
    )
    client.create(tmp_path, "demo", "codex", group=group)
    assert calls[0][calls[0].index("-g") + 1] == group
