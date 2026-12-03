"""Workspace primaries receive current assistant guidance without rewriting their records."""

import pytest

from tests.acceptance.wo_support import v2_workspace
from tests.unit.test_assistants import environment as environment
from tests.unit.test_assistants import ready
from toulmin.application import aoe
from toulmin.application.aoe import AoEWorkspace


@pytest.mark.parametrize("source_backed", [False, True])
def test_workspace_primary_receives_assistant_discovery_and_boundaries(
    environment, tmp_path, source_backed
):
    root, fake = environment
    if source_backed:
        source = tmp_path / "code"
        source.mkdir()
        (source / "AGENTS.md").write_text("Source fixture.\n")
        root = tmp_path / "source-records"
        v2_workspace(root, source)
    # Existing workspaces keep their own instructions, including custom additions.
    agents = root / "AGENTS.md"
    agents.write_text("# Existing workspace instructions\nKeep this custom rule.\n")
    original = agents.read_bytes()
    primary = AoEWorkspace(root, None, fake)
    view = ready(primary)
    guide = (view.context_path.parent / "guide.md").read_text()
    assert "aoe assistants --workspace" in guide
    assert "open --workspace --agy" in guide
    assert "--offline" in guide and "--root ROOT" in guide
    assert "unconfirmed" in guide and "explicit" in guide
    assert agents.read_bytes() == original


@pytest.mark.parametrize("source_backed", [False, True])
@pytest.mark.parametrize("action", ["open", "refresh"])
def test_existing_workspace_receives_new_guidance_only_on_explicit_entry(
    environment, tmp_path, monkeypatch, source_backed, action
):
    root, fake = environment
    if source_backed:
        source = tmp_path / "code"
        source.mkdir()
        (source / "AGENTS.md").write_text("Source fixture.\n")
        root = tmp_path / "source-records"
        v2_workspace(root, source)
    primary = AoEWorkspace(root, None, fake)
    old_guide = tmp_path / "old-guide.md"
    old_guide.write_text("# Previous workspace guidance\n")
    with monkeypatch.context() as old:
        old.setattr(aoe, "WORKSPACE_GUIDE", old_guide)
        first = ready(primary)
    before = primary.binding_path.read_bytes()
    old_context = first.context_path.read_bytes()
    old_snapshot = (first.context_path.parent / "guide.md").read_bytes()
    sent = len(fake.sent)
    assert primary.status().context_status.startswith("stale")
    assert primary.binding_path.read_bytes() == before and len(fake.sent) == sent
    new = getattr(primary, action)()
    assert new.binding.token != first.binding.token
    assert "aoe assistants --workspace" in (new.context_path.parent / "guide.md").read_text()
    assert first.context_path.read_bytes() == old_context
    assert (first.context_path.parent / "guide.md").read_bytes() == old_snapshot
    assert len(fake.created) == 1 and len(fake.sent) == sent + 1
    primary.acknowledge(new.binding.token)
    primary.open()
    assert len(fake.sent) == sent + 1
