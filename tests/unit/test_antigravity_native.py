"""GM2 identity, replay and scope boundaries with fake AoE/native state only."""

import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import pytest
from typer.testing import CliRunner

from tests.acceptance.wo_support import v2_workspace
from tests.unit.test_aoe_sources import add_child, associate
from toulmin.adapters import antigravity_native as native
from toulmin.adapters.aoe import AoEClient, AoEError, AoESession, _render
from toulmin.application.aoe import AoEWorkspace
from toulmin.cli import aoe as aoe_cli
from toulmin.cli.aoe import _usage_line
from toulmin.cli.app import app
from toulmin.cli.initialize import initialize_workspace
from toulmin.core.documents import FormatError

FRESH = native.fresh
FIRST = "11111111-1111-4111-8111-111111111111"
SECOND = "22222222-2222-4222-8222-222222222222"
SID = "0123456789abcdef"


def runtime(folder, *, generation=None, resume=None):
    native._write(
        folder / "runtime.json",
        {
            "schema_version": 1,
            "generation": generation or uuid4().hex,
            "pid": os.getpid(),
            "process_stamp": native._stamp(os.getpid()),
            "resume_target": resume,
            "first_conversation_id": None,
            "snapshot": None,
        },
        replace=(folder / "runtime.json").exists(),
    )


def publish(folder, identity="", state="idle", **extra):
    config = native._config(folder)
    generation = native._read(folder / "runtime.json")["generation"]
    payload = {
        "cwd": config["cwd"],
        "conversation_id": identity,
        "agent_state": state,
        "model": {"id": "Gemini test (Low)", "effort": "low"},
        "context_window": {
            "total_input_tokens": 100,
            "total_output_tokens": 20,
            "context_window_size": 1024,
            "current_usage": {"input_tokens": 80} if identity else None,
        },
        "email": "excluded@example.invalid",
        "quota": {"private": "excluded"},
        **extra,
    }
    native.report(folder, json.dumps(payload).encode(), generation)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path / "records with spaces"
    initialize_workspace(root, "GM2 fixture")
    add_child(root, "demo")
    binary = tmp_path / "agy"
    binary.write_text("#!/bin/sh\nexit 0\n")
    binary.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setattr(native, "fresh", lambda observed: observed)
    return root, binary


@pytest.fixture
def observed(setup):
    root, _ = setup
    command = native.prepare(root, root, None, root, "fixture")
    native.claim(root, str(command), SID, "fixture")
    runtime(command.parent)
    publish(command.parent)
    return root, command


def observe(root, command):
    return native.observe(root, str(command), SID, "fixture", cwd=root)


def test_status_receipts_are_exact_private_and_report_missing_usage_honestly(observed):
    root, command = observed
    first = observe(root, command)
    assert first.conversation is None and first.usage() is None
    assert first.ready()[0] and first.model().model == "Gemini test (Low)"
    publish(command.parent, FIRST)
    second = observe(root, command)
    assert second.conversation == FIRST and second.runtime["first_conversation_id"] == FIRST
    assert "email" not in second.snapshot and "quota" not in second.snapshot
    usage = second.usage()
    assert usage.input_tokens == 100 and usage.output_tokens == 20
    assert usage.cached_input_tokens is None and "cached not reported" in _usage_line(usage)


def test_first_uuid_is_linked_to_its_launch_without_context_replay(observed):
    root, command = observed
    token = uuid4().hex
    initial = observe(root, command)
    native.pin(initial, token, prepared=True)
    assert native.matches(initial, token, None)
    publish(command.parent, FIRST)
    first = observe(root, command)
    assert native.matches(first, token, None)
    publish(command.parent, SECOND)
    assert not native.matches(observe(root, command), token, None)


def test_shell_quoted_public_command_still_attests_one_scoped_launcher(observed):
    root, command = observed
    quoted = shlex.quote(str(command))
    assert native.observe(root, quoted, SID, "fixture", cwd=root).folder == command.parent
    with pytest.raises(FormatError, match="exactly one"):
        native.observe(root, quoted + " --continue", SID, "fixture", cwd=root)


def test_aoe_launch_shell_quotes_the_command_override(setup, monkeypatch):
    root, _ = setup
    launcher = native.prepare(root, root, None, root, "fixture")
    calls = []
    client = object.__new__(AoEClient)
    client.profile = "fixture"
    monkeypatch.setattr(client, "_run", lambda *args, **kwargs: calls.append(args) or SID)
    session = AoESession(SID, root, "antigravity", "live", command=shlex.quote(str(launcher)))
    monkeypatch.setattr(client, "show", lambda sid: session)
    created = client.create(root, None, "antigravity", title="Fixture", native_launcher=launcher)
    command = calls[0][calls[0].index("--cmd-override") + 1]
    assert shlex.split(command) == [str(launcher)] and created.command == command


@pytest.mark.parametrize("change", ["wrong-scope", "wrong-owner", "wrong-profile", "wrong-cwd"])
def test_identity_cannot_be_adopted_by_another_scope_or_session(observed, change):
    root, command = observed
    directory, sid, profile, cwd = root, SID, "fixture", root
    if change == "wrong-scope":
        directory = root / "projects/demo"
    elif change == "wrong-owner":
        sid = "f" * 16
    elif change == "wrong-profile":
        profile = "other"
    else:
        cwd = root / "projects/demo"
    with pytest.raises(FormatError):
        native.observe(directory, str(command), sid, profile, cwd=cwd)


def test_old_callbacks_and_wrong_resume_target_never_replace_current_identity(observed):
    root, command = observed
    before = (command.parent / "runtime.json").read_bytes()
    with pytest.raises(FormatError, match="old launch"):
        native.report(
            command.parent,
            json.dumps({"cwd": str(root), "conversation_id": ""}).encode(),
            uuid4().hex,
        )
    assert (command.parent / "runtime.json").read_bytes() == before
    runtime(command.parent, resume=FIRST)
    before = (command.parent / "runtime.json").read_bytes()
    with pytest.raises(FormatError, match="did not resume"):
        publish(command.parent, SECOND)
    assert (command.parent / "runtime.json").read_bytes() == before
    publish(command.parent, FIRST)
    publish(command.parent, SECOND)  # an explicit /new after successful resume is observable
    assert observe(root, command).conversation == SECOND


def test_process_generation_change_cannot_reuse_an_unidentified_context(observed):
    root, command = observed
    token = uuid4().hex
    native.pin(observe(root, command), token, prepared=True)
    publish(command.parent, FIRST)
    runtime(command.parent, resume=FIRST)
    publish(command.parent, FIRST)
    assert not native.matches(observe(root, command), token, None)
    known = uuid4().hex
    native.pin(observe(root, command), known, prepared=True)
    runtime(command.parent, resume=FIRST)
    publish(command.parent, FIRST)
    assert native.matches(observe(root, command), known, FIRST)


def test_dead_or_reused_pid_is_not_an_active_identity(observed):
    root, command = observed
    data = native._read(command.parent / "runtime.json")
    data["process_stamp"] = "999999999999999999"
    native._write(command.parent / "runtime.json", data, replace=True)
    with pytest.raises(FormatError, match="not live"):
        observe(root, command)


@pytest.mark.parametrize("kind", ["contexts", "launch"])
def test_local_metadata_symlinks_cannot_escape_the_scope(observed, tmp_path, kind):
    root, command = observed
    outside = tmp_path / "outside"
    outside.mkdir()
    if kind == "contexts":
        (command.parent / "contexts").symlink_to(outside, target_is_directory=True)
        with pytest.raises(FormatError):
            native.pin(observe(root, command), uuid4().hex, prepared=True)
        assert not list(outside.iterdir())
    else:
        command.unlink()
        command.symlink_to(outside / "launch")
        with pytest.raises(FormatError):
            observe(root, command)


def test_corrupt_context_identity_pin_is_not_silently_rebuilt(observed):
    root, command = observed
    selected = observe(root, command)
    token = uuid4().hex
    native.pin(selected, token, prepared=True)
    path = command.parent / "contexts" / f"{token}.json"
    path.write_text('{"schema_version": 1, "generation": "invalid", "conversation_id": null}')
    original = path.read_bytes()
    with pytest.raises(FormatError, match="identity pin"):
        native.matches(selected, token, None)
    assert path.read_bytes() == original


@pytest.mark.parametrize(
    "state,extra",
    [
        ("working", {}),
        ("reviewing", {}),
        ("initializing", {}),
        ("idle", {"tool_confirmation_pending": True}),
        ("idle", {"pending_input_count": 1}),
        ("idle", {"task_count": 1}),
    ],
)
def test_busy_and_confirmation_states_are_never_ready(observed, state, extra):
    root, command = observed
    publish(command.parent, FIRST, state, **extra)
    assert not observe(root, command).ready()[0]


@pytest.mark.parametrize(
    "screen,allowed",
    [
        (
            "Ready\n────────────────────\n> \n────────────────────\n"
            "? for shortcuts\nToulmin research",
            True,
        ),
        (
            "Ready\n────────────────────\n> unfinished\n────────────────────\nToulmin research",
            False,
        ),
        ("Ready\n────────────────────\n> \nsecond line\n────────────────────", False),
        ("Choose your color scheme:\n > terminal\n [Next]", False),
        ("Terms of Service & Data Use\n > [x] Yes\n [Previous] [Done]", False),
        ("Run this command?\n > 1. Yes\n   2. No", False),
    ],
)
def test_native_composer_and_setup_screens(screen, allowed):
    assert (AoEClient._not_prompt("antigravity", screen) is None) == allowed


def test_dim_hints_are_empty_but_plain_typed_text_is_not():
    screen = "────────────────────\n> \x1b[2mTry something\x1b[0m\n────────────────────"
    plain, typed = _render(screen)
    assert AoEClient._not_prompt("antigravity", plain, typed) is None
    assert AoEClient._not_prompt("antigravity", '────────────\n> Try "my task"\n────────────')


@pytest.mark.parametrize(
    "field,value",
    [
        ("process_stamp", None),
        ("pid", True),
        ("report_sequence", []),
        ("first_conversation_id", "../foreign"),
        ("snapshot", []),
    ],
)
def test_corrupt_runtime_metadata_is_refused_without_repair(observed, field, value):
    root, command = observed
    data = native._read(command.parent / "runtime.json")
    data[field] = value
    native._write(command.parent / "runtime.json", data, replace=True)
    before = (command.parent / "runtime.json").read_bytes()
    with pytest.raises(FormatError):
        observe(root, command)
    assert (command.parent / "runtime.json").read_bytes() == before


def test_fresh_readiness_refuses_a_callback_that_no_longer_reports(observed, monkeypatch):
    root, command = observed
    calls = []
    monkeypatch.setattr(native.os, "kill", lambda pid, signal: calls.append((pid, signal)))
    with pytest.raises(FormatError, match="status receipt unavailable"):
        FRESH(observe(root, command), timeout=0.03)
    assert len(calls) == 1


class NativeAoE(AoEClient):
    def __init__(self):
        self.profile = "fixture"
        self.sessions = {}
        self.sent = []
        self.created = []
        self.creation_error = False
        self.send_error = False
        self.on_send = None

    def list_sessions(self):
        return tuple(self.sessions.values())

    def list_all_sessions(self):
        return tuple((self.profile, row) for row in self.sessions.values())

    def show(self, sid):
        return self.sessions[sid]

    def current(self):
        return next(iter(self.sessions.values()))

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
        self.created.append((root, project, agent, add_directory))
        sid = f"{len(self.created):016x}"
        command = str(native_launcher)
        self.sessions[sid] = AoESession(
            sid, root, agent, "live", "idle", None, title or "", command, group=group
        )
        runtime(native_launcher.parent)
        publish(native_launcher.parent)
        if self.creation_error:
            raise AoEError("lost add response", creation_uncertain=True)
        return self.sessions[sid]

    def ready(self, sid):
        return True, "idle"

    def send(self, sid, message):
        self.sent.append((sid, message))
        folder = Path(self.sessions[sid].command).parent
        data = native._read(folder / "runtime.json")
        snapshot = data.get("snapshot", {})
        identity = snapshot.get("conversation_id") or FIRST
        publish(folder, identity)
        if self.on_send:
            self.on_send()
        if self.send_error:
            raise AoEError("delivery uncertain")


@pytest.mark.parametrize("scope", [None, "demo"])
def test_native_open_ack_and_reuse_are_scoped_and_do_not_resend_the_first_uuid(setup, scope):
    root, _ = setup
    client = NativeAoE()
    service = AoEWorkspace(root, scope, client)
    client.on_send = lambda: service.acknowledge(service._read().token)
    first = service.open("antigravity")
    assert first.context_status == "acknowledged", first.diagnostics
    assert first.binding.provider_session_id is None  # unknown when the immutable context was made
    assert first.session.agent_session_id == FIRST
    assert first.model.model == "Gemini test (Low)"
    assert len(client.sent) == 1 and len(client.created) == 1
    token = first.binding.token
    second = service.open()
    assert second.binding.token == token and second.context_status == "acknowledged"
    assert len(client.sent) == 1
    before = (service.directory / ".aoe" / "binding.json").read_bytes()
    service.status()
    assert (service.directory / ".aoe" / "binding.json").read_bytes() == before


def test_new_conversation_gets_new_context_and_rejects_old_receipt(setup):
    root, _ = setup
    client = NativeAoE()
    service = AoEWorkspace(root, None, client)
    first = service.open("antigravity")
    service.acknowledge(first.binding.token)
    publish(Path(first.session.command).parent, SECOND)
    assert "changed" in service.status().context_status
    with pytest.raises(FormatError, match="identity changed"):
        service.acknowledge(first.binding.token)
    current = service.refresh()
    assert current.binding.token != first.binding.token
    assert current.binding.provider_session_id == SECOND and len(client.sent) == 2
    with pytest.raises(FormatError, match="token does not match"):
        service.acknowledge(first.binding.token)


def test_uncertain_creation_and_send_never_duplicate_or_implicitly_resend(setup):
    root, _ = setup
    client = NativeAoE()
    service = AoEWorkspace(root, None, client)
    client.creation_error = True
    with pytest.raises(AoEError):
        service.open("antigravity")
    client.creation_error = False
    client.send_error = True
    first = service.open()
    assert len(client.created) == 1 and first.binding.delivery == "uncertain"
    service.open()
    service.refresh()
    assert len(client.sent) == 1
    service.refresh(resend=True)
    assert len(client.sent) == 2


@pytest.mark.parametrize("scope,version", [(None, 4), ("demo", 4), ("demo", 3)])
def test_linked_source_sessions_keep_code_unchanged(setup, tmp_path, scope, version):
    root, _ = setup
    source = tmp_path / "linked code"
    source.mkdir()
    (source / "AGENTS.md").write_text("Source policy.\n")
    if version == 4:
        root = tmp_path / "v2-records"
        v2_workspace(root, source, children=("demo",) if scope else ())
    else:
        associate(root, source, project=scope)
    before = {p.name: p.read_bytes() for p in source.iterdir()}
    client = NativeAoE()
    service = AoEWorkspace(root, scope, client)
    first = service.open("antigravity")
    assert first.binding.version == version and first.session.path == source
    assert client.created[0][3] == root
    assert Path(first.session.command).is_relative_to(service.directory / ".aoe")
    assert {p.name: p.read_bytes() for p in source.iterdir()} == before
    assert service.acknowledge(first.binding.token).context_status == "acknowledged"


def test_unmanaged_native_session_refused_before_binding_or_context_writes(setup):
    root, _ = setup
    client = NativeAoE()
    client.sessions[SID] = AoESession(
        SID, root, "antigravity", "live", "idle", None, "External", "agy"
    )
    with pytest.raises(FormatError, match="launcher"):
        AoEWorkspace(root, None, client).bind(SID)
    assert not (root / ".aoe/binding.json").exists() and not client.sent


@pytest.mark.parametrize("prefix", [["open"], ["aoe", "open"]])
def test_native_cli_routes_and_displays_model_and_usage(setup, monkeypatch, prefix):
    root, _ = setup
    client = NativeAoE()
    service = AoEWorkspace(root, None, client)
    client.on_send = lambda: service.acknowledge(service._read().token)
    monkeypatch.setattr(aoe_cli, "_workspace", lambda *args, **kwargs: service)
    result = CliRunner().invoke(app, [*prefix, "--workspace", "--root", str(root),
                                     "--agent", "antigravity", "--no-attach"])  # fmt: skip
    assert result.exit_code == 0, result.output
    assert "Gemini test (Low)" in result.output and "native status receipt" in result.output
    assert "cached not reported" in result.output and len(client.created) == 1


def test_native_preference_accepts_antigravity_without_changing_other_defaults(setup):
    from toulmin.cli.settings import load_settings

    folder = Path(os.environ["XDG_CONFIG_HOME"]) / "toulmin"
    folder.mkdir()
    (folder / "config.toml").write_text('[aoe]\nagent = "antigravity"\n')
    assert load_settings().agent == "antigravity"


def test_launcher_runs_and_resumes_only_its_own_recorded_id(setup, tmp_path):
    root, binary = setup
    # This executable only records the supplied flags and emits a native status callback.
    binary.write_text(
        f"#!{sys.executable}\n"
        + """import json,os,pathlib,signal,subprocess,sys,time
args=sys.argv[1:]
settings=json.loads(args[args.index('--settings')+1])
identity=args[args.index('--conversation')+1] if '--conversation' in args else 'FAKE_FIRST'
pathlib.Path(os.environ['GM2_ARGS']).write_text(json.dumps(args))
payload={'cwd':os.getcwd(),'conversation_id':identity,'agent_state':'idle','model':{'id':'Test'}}
def emit(*unused):
    subprocess.run(settings['statusLine']['command'],shell=True,
                   input=json.dumps(payload),text=True,check=True)
signal.signal(signal.SIGWINCH,emit)
emit()
time.sleep(30)
""".replace("FAKE_FIRST", FIRST)
    )
    command = native.prepare(root, root, None, root, "fixture")
    native.claim(root, str(command), SID, "fixture")
    args_file = tmp_path / "args.json"

    def start():
        return subprocess.Popen(
            [str(command)],
            cwd=root,
            env={**os.environ, "GM2_ARGS": str(args_file)},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    first = start()
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            path = command.parent / "runtime.json"
            if path.exists() and native._read(path).get("snapshot"):
                break
            time.sleep(0.02)
        assert observe(root, command).conversation == FIRST
        before = observe(root, command)
        assert FRESH(before).runtime["report_sequence"] > before.runtime["report_sequence"]
        assert "--conversation" not in json.loads(args_file.read_text())
    finally:
        first.terminate()
        first.communicate(timeout=5)
    second = start()
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            args = json.loads(args_file.read_text())
            if "--conversation" in args:
                break
            time.sleep(0.02)
        assert args[args.index("--conversation") + 1] == FIRST
        assert list((command.parent / "history").glob("*.json"))
    finally:
        second.terminate()
        second.communicate(timeout=5)
