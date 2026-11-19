"""PF1: preflight caller inputs and preserve failed preparation outside the ready queue."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests.acceptance.wo_support import child_input, tree, v2_workspace
from toulmin.cli.app import app
from toulmin.core.codec import decode, encode
from toulmin.core.documents import FormatError
from toulmin.protocols import workspace_onboarding as packets


def run(wo, *options):
    return CliRunner().invoke(
        app, ["onboard", str(wo.source), "--root", str(wo.root), *map(str, options)]
    )


@pytest.mark.parametrize("inspection", [False, True])
def test_plain_activity_source_is_rejected_before_inspection_or_packet_writes(
    wo, monkeypatch, inspection
):
    v2_workspace(wo.root, wo.source)
    activity = wo.root / "runs/20261118T200000Z-activity-example/activity.md"
    activity.parent.mkdir()
    activity.write_text("# Unconfirmed working observations\nNot a structured activity record.\n")
    input_file = child_input(wo.root, "trial")
    document = decode(input_file.read_bytes(), str(input_file))
    document.header["sources"] = [
        {"path": activity.relative_to(wo.root).as_posix(), "coverage": "summary"}
    ]
    input_file.write_bytes(encode(document))
    before = tree(wo.root)

    def refuse(*args, **kwargs):
        raise AssertionError("Invalid carried inputs must be rejected before source inspection")

    monkeypatch.setattr("toulmin.application.workspace_onboarding.inspect_source_v2", refuse)
    monkeypatch.setattr("toulmin.cli.onboarding.inspect_source", refuse)
    result = run(
        wo,
        "--project",
        "trial",
        "--project-input",
        input_file,
        *(["--include", "main.py"] if inspection else []),
    )
    assert result.exit_code == 1, result.output
    assert "structured workspace-activity" in result.output
    assert "unconfirmed" in result.output and "Brief" in result.output
    assert tree(wo.root) == before


def test_wrong_project_input_is_rejected_before_init(wo):
    input_file = wo.tmp / "summary.md"
    input_file.write_text("# A conversational summary\nNot a creation input.\n")
    source_before = tree(wo.source)
    result = run(wo, "--init", "--project", "trial", "--project-input", input_file)
    assert result.exit_code == 1
    assert "project-creation-input" in result.output and "section 9" in result.output
    assert not wo.root.exists() and tree(wo.source) == source_before


def test_overlap_error_names_both_prefixes_without_changing_selection(wo):
    result = run(wo, "--init", "--include", "docs", "--include", "docs/design")
    assert result.exit_code == 1
    assert "'docs'" in result.output and "'docs/design'" in result.output
    assert "non-overlapping" in result.output
    assert not wo.root.exists()


def state(wo):
    return {
        name: (wo.root / name).read_bytes()
        for name in ("WORKSPACE.md", "sources.toml", "tools/sources.local.toml")
    }


def fail_write(monkeypatch, point, *, crash=False):
    original = packets.write_atomic
    triggered = []

    def write(path, data, **kwargs):
        hit = (
            path.parent.name == "inventory"
            if point == "inventory"
            else path.name == "project-input.md"
            if point == "child-input"
            else path.name == "packet.md" and "-onboard-" in path.parent.name
        )
        if hit and not triggered:
            triggered.append(path)
            if crash:
                raise SystemExit(91)
            raise OSError(f"Injected preparation I/O failure at {point}")
        return original(path, data, **kwargs)

    monkeypatch.setattr(packets, "write_atomic", write)
    return triggered


@pytest.mark.parametrize("point", ["inventory", "child-input", "outer-packet"])
def test_failed_preparation_is_archived_and_retry_is_clean(wo, monkeypatch, point):
    v2_workspace(wo.root, wo.source)
    input_file = child_input(wo.root, "trial")
    confirmed, source_before = state(wo), tree(wo.source)
    with monkeypatch.context() as patch:
        triggered = fail_write(patch, point)
        failed = run(wo, "--project", "trial", "--project-input", input_file)
    assert triggered and failed.exit_code == 1, failed.output
    assert "Failed preparation preserved" in failed.output
    assert "prepare a new packet" in failed.output
    archives = list((wo.root / "runs/preparation-failures").iterdir())
    assert len(archives) == 1
    archive = archives[0]
    record = json.loads((archive / "failure.json").read_bytes())
    assert record["error_type"] == "OSError" and point in record["error"]
    assert (archive / Path(record["original"]).name).is_dir()
    assert not (wo.root / record["original"]).exists()
    if point == "outer-packet":
        child = archive / Path(record["creation"]).name
        assert (child / "seal").is_file()
        assert (child / "onboarding").read_text() == record["original"]
        assert not (wo.root / record["creation"]).exists()
    for local in record["local_images"]:
        assert (wo.root / local).is_file()
    assert state(wo) == confirmed and tree(wo.source) == source_before
    assert not (wo.root / "projects/trial").exists()
    assert CliRunner().invoke(app, ["status", "--root", str(wo.root)]).exit_code == 0
    empty = CliRunner().invoke(app, ["decide", "--root", str(wo.root)])
    assert empty.exit_code == 0 and "Injected" not in empty.output
    with pytest.raises(FormatError):
        packets.load(wo.root, archive.relative_to(wo.root).as_posix())
    archive_before = tree(archive)
    retry = run(wo, "--project", "trial", "--project-input", input_file)
    assert retry.exit_code == 0, retry.output
    assert tree(archive) == archive_before and state(wo) == confirmed
    from toulmin.cli.decide import inventory

    assert [item.kind for item in inventory(wo.root).items] == ["onboarding"]


def test_structured_activity_stays_unconfirmed_and_is_valid_carried_context(wo):
    v2_workspace(wo.root, wo.source)
    activity = wo.root / "runs/20261118T200000Z-activity-example/activity.md"
    activity.parent.mkdir()
    activity.write_text(
        "---\nschema_version: 1\nkind: workspace-activity\nscope: {kind: workspace}\n"
        'created: "2026-11-18T20:00:00Z"\npurpose: "Discussion notes"\n'
        "recorded_by: {kind: agent, role: explorer, agent: codex, model: null, session_id: null}\n"
        'capture: {coverage: summary, complete: false, limits: "Partial summary only."}\n'
        "sources: []\n---\n## Summary\nAn unconfirmed working idea.\n"
    )
    input_file = child_input(wo.root, "trial")
    document = decode(input_file.read_bytes(), str(input_file))
    document.header["sources"] = [
        {"path": activity.relative_to(wo.root).as_posix(), "coverage": "summary"}
    ]
    input_file.write_bytes(encode(document))
    original = activity.read_bytes()
    result = run(wo, "--project", "trial", "--project-input", input_file)
    assert result.exit_code == 0, result.output
    assert activity.read_bytes() == original and not (wo.root / "projects/trial").exists()


def test_process_interruption_keeps_existing_incomplete_diagnostics(wo, monkeypatch):
    v2_workspace(wo.root, wo.source)
    with monkeypatch.context() as patch:
        fail_write(patch, "outer-packet", crash=True)
        result = run(wo, "--project", "trial")
    assert result.exit_code == 91
    assert not (wo.root / "runs/preparation-failures").exists()
    assert len(list((wo.root / "runs").glob("*-onboard-*"))) == 1
    assert len(list((wo.root / "runs").glob("*-project-*"))) == 1
    status = CliRunner().invoke(app, ["status", "--root", str(wo.root)])
    assert status.exit_code == 1 and "incomplete preparation" in status.output
    assert not (wo.root / "projects/trial").exists()


def test_error_after_seal_preserves_reviewable_proposal(wo, monkeypatch):
    v2_workspace(wo.root, wo.source)
    original = packets.load

    def fail(*args, **kwargs):
        raise OSError("Injected read error after seal")

    with monkeypatch.context() as patch:
        patch.setattr(packets, "load", fail)
        result = run(wo, "--project", "trial")
    assert result.exit_code == 1 and "Sealed preparation preserved" in result.output
    assert not (wo.root / "runs/preparation-failures").exists()
    outer = next((wo.root / "runs").glob("*-onboard-*"))
    loaded = original(wo.root, outer.relative_to(wo.root).as_posix())
    assert loaded.data["project"] == "trial"
    assert CliRunner().invoke(app, ["status", "--root", str(wo.root)]).exit_code == 0


def test_failure_after_child_publication_uses_reserved_ownership_for_archival(wo, monkeypatch):
    v2_workspace(wo.root, wo.source)
    original = packets.project_creation.publish_sealed

    def failed_return(*args, **kwargs):
        original(*args, **kwargs)
        raise OSError("Injected error after child rename but before returning")

    with monkeypatch.context() as patch:
        patch.setattr(packets.project_creation, "publish_sealed", failed_return)
        result = run(wo, "--project", "trial")
    assert result.exit_code == 1 and "Failed preparation preserved" in result.output
    archive = next((wo.root / "runs/preparation-failures").iterdir())
    record = json.loads((archive / "failure.json").read_bytes())
    child = archive / Path(record["creation"]).name
    assert (child / "seal").is_file() and (child / "onboarding").read_text() == record["original"]
    assert not (wo.root / record["creation"]).exists()
    assert CliRunner().invoke(app, ["status", "--root", str(wo.root)]).exit_code == 0


@pytest.mark.parametrize("obstruction", ["rename", "symlink"])
def test_archive_failure_is_explicit_and_preserves_remaining_evidence(wo, monkeypatch, obstruction):
    v2_workspace(wo.root, wo.source)
    before = state(wo)
    external = wo.tmp / "external"
    external.mkdir()
    if obstruction == "symlink":
        (wo.root / "runs/preparation-failures").symlink_to(external, target_is_directory=True)
    with monkeypatch.context() as patch:
        fail_write(patch, "outer-packet")
        if obstruction == "rename":
            from toulmin.protocols import preparation

            original = preparation.os.rename

            def refuse(src, dst):
                if "preparation-failures" in Path(dst).parts:
                    raise OSError("Injected archive rename failure")
                return original(src, dst)

            patch.setattr(preparation.os, "rename", refuse)
        result = run(wo, "--project", "trial")
    assert result.exit_code == 1 and "Failure archival incomplete" in result.output
    assert len(list((wo.root / "runs").glob("*-onboard-*"))) == 1
    assert len(list((wo.root / "runs").glob("*-project-*"))) == 1
    assert not list(external.iterdir()) and state(wo) == before


def test_changed_child_ownership_blocks_auto_archival(wo, monkeypatch):
    v2_workspace(wo.root, wo.source)
    original = packets.project_creation.propose

    def substituted(*args, **kwargs):
        outcome = original(*args, **kwargs)
        marker = wo.root / outcome.loaded.directory / "onboarding"
        marker.write_bytes(b"another-owner")
        raise OSError("Injected failure after ownership substitution")

    monkeypatch.setattr(packets.project_creation, "propose", substituted)
    result = run(wo, "--project", "trial")
    assert result.exit_code == 1 and "ownership changed" in result.output
    assert len(list((wo.root / "runs").glob("*-onboard-*"))) == 1
    child = next((wo.root / "runs").glob("*-project-*"))
    assert (child / "onboarding").read_bytes() == b"another-owner"
    assert not (wo.root / "runs/preparation-failures").exists()


@pytest.mark.parametrize("child", [None, "trial"])
def test_init_failure_keeps_workspace_and_explains_valid_retry_modes(wo, monkeypatch, child):
    options = ["--init", *(["--project", child] if child else [])]
    with monkeypatch.context() as patch:
        fail_write(patch, "inventory")
        result = run(wo, *options)
    assert result.exit_code == 1 and "Workspace initialization retained" in result.output
    assert "another empty --root" in result.output and "Mode C" in result.output
    assert (wo.root / "WORKSPACE.md").is_file() and not (wo.root / "sources.toml").exists()
    assert CliRunner().invoke(app, ["status", "--root", str(wo.root)]).exit_code == 0
    retry_root = wo.tmp / "retry-records"
    retry = CliRunner().invoke(
        app, ["onboard", str(wo.source), "--root", str(retry_root), *options]
    )
    assert retry.exit_code == 0, retry.output


def test_preparation_identity_substitution_never_moves_someone_elses_files(wo):
    from toulmin.core.atomic import handoff_mutex
    from toulmin.core.repository import Repository
    from toulmin.protocols.preparation import preparing

    v2_workspace(wo.root, wo.source)
    directory = "runs/20261118T200000Z-onboard-" + "b" * 32
    original = wo.root / directory
    displaced = wo.root / "runs/displaced"
    with handoff_mutex(wo.root), pytest.raises(FormatError, match="directory identity changed"):
        with preparing(Repository(wo.root), directory, None):
            original.rename(displaced)
            original.mkdir()
            (original / "someone-else.md").write_text("Preserve this replacement.\n")
            raise OSError("Injected failure after substitution")
    assert (original / "someone-else.md").read_text() == "Preserve this replacement.\n"
    assert displaced.is_dir() and not (wo.root / "runs/preparation-failures").exists()


def test_existing_failure_archive_is_never_overwritten(wo):
    from toulmin.core.atomic import handoff_mutex
    from toulmin.core.repository import Repository
    from toulmin.protocols.preparation import preparing

    v2_workspace(wo.root, wo.source)
    directory = "runs/20261118T200000Z-onboard-" + "c" * 32
    archive = wo.root / "runs/preparation-failures" / Path(directory).name
    archive.mkdir(parents=True)
    (archive / "failure.json").write_text("Old evidence.\n")
    before = tree(archive)
    with handoff_mutex(wo.root), pytest.raises(FormatError, match="Failure archival incomplete"):
        with preparing(Repository(wo.root), directory, None):
            (wo.root / directory / "new.md").write_text("New evidence.\n")
            raise OSError("Injected failure")
    assert tree(archive) == before and (wo.root / directory / "new.md").is_file()


def test_interruption_during_archival_keeps_manifest_and_both_directories(wo, monkeypatch):
    from toulmin.protocols import preparation

    v2_workspace(wo.root, wo.source)
    original = preparation.os.rename

    def interrupt(src, dst):
        if "preparation-failures" in Path(dst).parts and "-onboard-" in Path(src).name:
            raise SystemExit(92)
        return original(src, dst)

    with monkeypatch.context() as patch:
        fail_write(patch, "outer-packet")
        patch.setattr(preparation.os, "rename", interrupt)
        result = run(wo, "--project", "trial")
    assert result.exit_code == 92
    archive = next((wo.root / "runs/preparation-failures").iterdir())
    record = json.loads((archive / "failure.json").read_bytes())
    assert (wo.root / record["original"]).is_dir()
    assert (archive / Path(record["creation"]).name / "seal").is_file()
    assert not (wo.root / record["creation"]).exists()
    assert CliRunner().invoke(app, ["status", "--root", str(wo.root)]).exit_code == 1
