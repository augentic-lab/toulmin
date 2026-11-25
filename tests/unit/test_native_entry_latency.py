"""OE2 fast presentation never substitutes for live mutation/delivery checks."""

import threading
from dataclasses import replace

import pytest
from typer.testing import CliRunner

from tests.cli.test_agent_entry import configured as configured
from tests.unit.test_aoe_workspace import FakeAoE
from tests.unit.test_assistants import environment as environment
from toulmin.application import aoe as native
from toulmin.application import attached_context
from toulmin.application.aoe import AoEWorkspace
from toulmin.application.assistants import AoEAssistant
from toulmin.cli import agent_entry
from toulmin.cli.app import app
from toulmin.core.documents import FormatError


def refuse(*args, **kwargs):
    pytest.fail("A slow/startup operation ran in the presentation path")


def test_menu_observes_native_facts_without_research_source_or_usage_scans(configured, monkeypatch):
    root, client = configured
    primary = AoEWorkspace(root, "demo", client)
    main = primary.open("codex")
    secondary = AoEAssistant(root, "demo", "gemini", client).open("antigravity")
    monkeypatch.setattr(native, "scope_state", refuse)
    monkeypatch.setattr(native, "reported_usage", refuse)
    monkeypatch.setattr("toulmin.application.source_context.fingerprint", refuse)
    rows = agent_entry._existing(root, "demo", None)
    assert [row.view.session.id for row in rows] == [main.session.id, secondary.session.id]
    assert rows[1].view.model.model == "Gemini test (Low)"


def test_fast_menu_still_refuses_invalid_research_before_attach_or_new_session(configured):
    root, client = configured
    primary = AoEWorkspace(root, "demo", client)
    primary.open("codex")
    original = primary.binding_path.read_bytes()
    invalid = root / "projects/demo/claims/C-001.md"
    invalid.write_text("Malformed formal data.\n")
    result = CliRunner().invoke(app, ["open", "demo", "--root", str(root)], input="1\n")
    assert result.exit_code == 1 and "Repair project data" in result.output
    assert primary.binding_path.read_bytes() == original
    assert len(client.created) == 1 and not client.attached
    assert invalid.read_text() == "Malformed formal data.\n"


def test_fast_menu_does_not_bypass_context_integrity_on_open(configured):
    root, client = configured
    service = AoEWorkspace(root, "demo", client)
    view = service.open("codex")
    view.context_path.write_text("Corrupt archived context.\n")
    result = CliRunner().invoke(app, ["open", "demo", "--root", str(root)], input="1\n")
    assert result.exit_code == 1 and "context" in result.output.lower()
    assert not client.attached and len(client.created) == 1


def test_interactive_open_prepares_context_without_waiting_or_dispatching(workbench, monkeypatch):
    client = FakeAoE(workbench)
    service = AoEWorkspace(workbench, "demo", client)
    monkeypatch.setattr(service, "_await_startup", refuse)
    monkeypatch.setattr(service, "_dispatch", refuse)
    monkeypatch.setattr(client, "ready", refuse)
    view = service.open(defer_startup=True)
    assert view.binding.delivery == "prepared" and view.context_path.is_file()
    assert len(client.sent) == 0 and client.created == 1


def test_deferred_context_is_delivered_once_after_native_becomes_ready(workbench, monkeypatch):
    client = FakeAoE(workbench)
    service = AoEWorkspace(workbench, "demo", client)
    view = service.open(defer_startup=True)
    client.is_ready = False
    delivered = threading.Event()
    client.on_send = delivered.set
    monkeypatch.setattr(attached_context, "POLL_SECONDS", 0.001)
    with attached_context.AttachedContext(service, client, view):
        assert not delivered.wait(0.02)
        client.is_ready = True
        assert delivered.wait(5)
    assert len(client.sent) == 1
    assert service.bound_session().delivery == "submitted"
    assert service.status().context_status != "acknowledged"


@pytest.mark.parametrize("state", ["sending", "submitted", "uncertain", "acknowledged"])
def test_deferred_reuse_preserves_uncertain_and_completed_delivery(workbench, state):
    client = FakeAoE(workbench)
    service = AoEWorkspace(workbench, "demo", client)
    first = service.open()
    if state == "acknowledged":
        service.acknowledge(first.binding.token)
    else:
        service._save(replace(first.binding, delivery=state))
    service.open(defer_startup=True)
    assert len(client.sent) == 1 and client.created == 1
    assert service.bound_session().delivery == state


def test_default_nonattached_open_keeps_startup_delivery(workbench):
    client = FakeAoE(workbench)
    view = AoEWorkspace(workbench, "demo", client).open()
    assert view.binding.delivery == "submitted" and len(client.sent) == 1


def test_antigravity_attach_does_not_wait_for_a_fresh_status_receipt(configured, monkeypatch):
    root, client = configured
    monkeypatch.setattr("toulmin.adapters.antigravity_native.fresh", refuse)
    monkeypatch.setattr(client, "ready", refuse)
    helper = AoEAssistant(root, "demo", "gemini", client)
    view = helper.open("antigravity", defer_startup=True)
    assert view.binding.delivery == "prepared" and not client.sent


def test_helper_preparation_and_initial_validation_share_one_lock(configured, monkeypatch):
    root, client = configured
    helper = AoEAssistant(root, "demo", "gemini", client)
    original = helper._state
    prepare = helper._prepare
    calls = []

    def state():
        calls.append("validate")
        return original()

    def prepare_after_validation():
        calls.append("prepare")
        prepare()

    monkeypatch.setattr(helper, "_state", state)
    monkeypatch.setattr(helper, "_prepare", prepare_after_validation)
    helper.open("antigravity", defer_startup=True)
    # The later snapshot freshness check remains; the old duplicate pre-lock scan is gone.
    assert calls == ["validate", "prepare", "validate"]


def test_bad_research_never_prepares_helper_files_even_when_startup_is_deferred(configured):
    root, client = configured
    (root / "projects/demo/runs/R-001.md").write_text("broken formal Run\n")
    with pytest.raises(FormatError, match="Repair project data"):
        AoEAssistant(root, "demo", "gemini", client).open("antigravity", defer_startup=True)
    assert not (root / "projects/demo/.aoe/assistants").exists()
    assert not client.created
