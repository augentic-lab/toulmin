"""Concurrent project updates do not invalidate an assistant's read receipt."""

import json
from dataclasses import replace

import pytest
from typer.testing import CliRunner

from tests.unit.test_aoe_sources import setup as setup
from tests.unit.test_assistants import environment as environment
from toulmin.application.aoe import AoEWorkspace
from toulmin.application.assistants import AoEAssistant
from toulmin.cli.app import app
from toulmin.core.documents import FormatError


def update_notebook(root):
    path = root / "projects/demo/runs/notebook.md"
    path.write_text("# Working notebook\n\nThe primary completed another measurement.\n")


@pytest.mark.parametrize("agent", ["codex", "claude", "antigravity"])
@pytest.mark.parametrize("already_acknowledged", [False, True])
def test_assistant_acknowledges_received_snapshot_after_project_update(
    environment, agent, already_acknowledged
):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    original = helper.open(agent)
    if already_acknowledged:
        helper.acknowledge(original.binding.token)
    sent, created = len(fake.sent), len(fake.created)
    update_notebook(root)

    result = helper.acknowledge(original.binding.token)
    assert result.binding.delivery == "acknowledged"
    assert result.binding.token == original.binding.token
    assert result.binding.fingerprint == original.binding.fingerprint
    assert "project updates available" in result.context_status
    assert len(fake.sent) == sent and len(fake.created) == created
    receipt = json.loads((original.context_path.parent / "receipt.json").read_text())
    assert receipt["fingerprint"] == original.binding.fingerprint
    assert receipt["fingerprint"] != helper._state().fingerprint

    refreshed = helper.refresh()
    assert refreshed.binding.token != original.binding.token
    assert len(fake.sent) == sent + 1
    assert (
        "completed another measurement"
        in (refreshed.context_path.parent / "notebook.md").read_text()
    )
    with pytest.raises(FormatError, match="Receipt token"):
        helper.acknowledge(original.binding.token)


def test_prepared_assistant_snapshot_can_be_delivered_after_project_update(environment):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    original = helper.open("codex", defer_startup=True)
    assert original.binding.delivery == "prepared" and not fake.sent
    update_notebook(root)
    helper._dispatch(fake, expected_token=original.binding.token)
    assert helper._read().token == original.binding.token
    assert len(fake.sent) == 1


def test_project_updates_do_not_hide_a_damaged_assistant_snapshot(environment):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    original = helper.open("codex")
    original.context_path.write_text("A damaged delivered snapshot.\n")
    update_notebook(root)
    with pytest.raises(FormatError, match="Invalid context archive"):
        helper.acknowledge(original.binding.token)
    assert helper.status().context_status == "invalid context"
    assert helper._read().delivery == "submitted"


@pytest.mark.parametrize("operation", ["ack", "dispatch"])
def test_invalid_project_data_still_blocks_assistant_context_operations(environment, operation):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    original = helper.open("codex", defer_startup=operation == "dispatch")
    sent = len(fake.sent)
    (root / "projects/demo/claims/C-999.md").write_text("Malformed formal Claim.\n")
    update_notebook(root)
    with pytest.raises(FormatError, match="Repair project data"):
        if operation == "ack":
            helper.acknowledge(original.binding.token)
        else:
            helper._dispatch(fake, expected_token=original.binding.token)
    assert helper._read().delivery == original.binding.delivery
    assert len(fake.sent) == sent
    assert helper.status().context_status == "invalid project state; inspect errors"


def test_source_primary_still_requires_current_context_before_acknowledging(setup):
    root, source, fake = setup
    primary = AoEWorkspace(root, "demo", fake)
    original = primary.open("codex")
    update_notebook(root)
    with pytest.raises(FormatError, match="Context is stale"):
        primary.acknowledge(original.binding.token)
    assert primary._read().delivery == "submitted"


def test_native_identity_change_still_blocks_receipt_after_notebook_update(environment):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    original = helper.open("codex")
    update_notebook(root)
    fake.sessions[original.session.id] = replace(original.session, agent_session_id="different")
    with pytest.raises(FormatError, match="identity changed"):
        helper.acknowledge(original.binding.token)
    assert helper._read().delivery == "submitted"


def test_cli_ack_reports_optional_project_update_without_requiring_refresh(environment):
    root, fake = environment
    helper = AoEAssistant(root, "demo", "critic", fake)
    original = helper.open("codex")
    update_notebook(root)
    result = CliRunner().invoke(
        app,
        [
            "aoe",
            "ack",
            "demo",
            "--root",
            str(root),
            "--assistant",
            "critic",
            "--token",
            original.binding.token,
        ],
    )
    assert result.exit_code == 0, result.output
    assert "project updates available" in result.output
    assert "task needs it" in result.output
    assert "Refresh the saved context:" not in result.output
