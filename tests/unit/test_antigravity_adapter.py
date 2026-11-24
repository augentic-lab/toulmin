"""Independent agy sessions against a fake executable; no real accounts or network."""

import json
import os
import sys
import threading
from dataclasses import replace
from pathlib import Path

import pytest
from typer.testing import CliRunner

from toulmin.adapters.antigravity import TOKEN, Antigravity
from toulmin.adapters.base import Finished, Session
from toulmin.cli.app import app
from toulmin.core.codec import decode
from toulmin.core.usage import decode_usage

FAKE = r"""
import json, os, pathlib, re, subprocess, sys, time, uuid
args = sys.argv[1:]
prompt = json.loads(sys.stdin.read())["message"]["content"]
home, cwd = pathlib.Path.home(), pathlib.Path.cwd()
mode = os.environ.get("FAKE_AGY_MODE", "ok")
record = {"args": args, "home": str(home), "cwd": str(cwd), "prompt": prompt,
          "files": sorted(p.name for p in cwd.iterdir()),
          "home_files": sorted(str(p.relative_to(home)) for p in home.rglob("*") if p.is_file()),
          "token_mode": (home / TOKEN).stat().st_mode & 0o777}
log = pathlib.Path(os.environ["FAKE_AGY_LOG"])
(log / f"{uuid.uuid4().hex}.json").write_text(json.dumps(record))
model = args[args.index("--model") + 1]
if mode == "wrongmodel":
    model = "unexpected-model"
print(json.dumps({"event": "init", "conversation_id": "agy-test-id",
                  "init": {"model": model}}), flush=True)
if "<<<FILE roles/synthesizer.md>>>" in prompt:
    items = re.findall(r"^  - (R-\d{3,}/[A-Za-z0-9_-]+)$", prompt, re.M)
    text = ("Synthesis.\n\n```yaml\n- group: g1\n  kind: agreement\n  drafts: ["
            + ", ".join(items) + "]\n  note: Shared concern.\n```\n")
elif "<<<FILE roles/crossval.md>>>" in prompt:
    text = ("Answer.\n\n```yaml\n- label: p1\n  position: Check the workload.\n"
            "  grounds: No trace.\n```\n")
else:
    text = ("Review.\n\n```yaml\n- label: draft-1\n  target: C-001\n  severity: major\n"
            "  content: Load is unspecified.\n  grounds: No trace.\n```\n")
print(json.dumps({"event": "step_update", "step_update": {"step_index": 2,
                 "step_type": "agent_response", "state": "ACTIVE",
                 "text_delta": text}}), flush=True)
if mode == "stall":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    (log / "child.pid").write_text(str(child.pid))
    time.sleep(60)
if mode == "tool":
    print(json.dumps({"event": "step_update", "step_update": {"step_index": 3,
                     "step_type": "tool", "tool_name": "read_file"}}))
if mode == "badjson":
    print("invalid JSON event")
if mode == "empty":
    text = ""
if mode != "missing":
    print(json.dumps({"event": "result", "result": {
                      "status": "ERROR" if mode == "error" else "SUCCESS",
                      "conversation_id": "agy-test-id", "response": text,
                      "error": "quota exhausted",
                      "usage": {"input_tokens": 1000, "cache_read_tokens": 300,
                                "output_tokens": 80, "thinking_tokens": 40}}}))
if mode == "exit":
    print("authentication expired", file=sys.stderr)
    sys.exit(3)
"""


@pytest.fixture
def agy(tmp_path, monkeypatch):
    source = tmp_path / "login-home"
    token = source / TOKEN
    token.parent.mkdir(parents=True)
    token.write_text("FAKE-LOGIN-ONLY")
    (source / ".gemini/GEMINI.md").write_text("GLOBAL-INSTRUCTION-MUST-NOT-LOAD")
    config = source / ".gemini/config"
    config.mkdir()
    (config / "hooks.json").write_text('{"secret": "never loaded"}')
    (config / "mcp_config.json").write_text('{"secret": "never loaded"}')
    log = tmp_path / "calls"
    log.mkdir()
    binary = tmp_path / "fake-agy"
    binary.write_text(f"#!{sys.executable}\nTOKEN={str(TOKEN)!r}\n{FAKE}")
    binary.chmod(0o755)
    monkeypatch.setenv("FAKE_AGY_LOG", str(log))
    monkeypatch.delenv("FAKE_AGY_MODE", raising=False)
    session = Session("Review this claim.\n" + "测量\n" * 25_000, "gemini-test", 5, str(binary),
                      env=(("HOME", str(source)),))  # fmt: skip
    return source, log, session


def test_fresh_home_with_only_private_login_and_no_workspace_access(agy):
    source, log, session = agy
    before = (source / TOKEN).read_bytes()
    adapter = Antigravity()
    assert adapter.preflight(session.command, session.env) is None
    outcome = adapter.run(session)
    assert outcome.failure is None, outcome.log
    assert outcome.model == outcome.reported_model == "gemini-test"
    assert outcome.session_id == "agy-test-id" and "draft-1" in outcome.text
    assert outcome.usage.input_tokens == 1000
    assert outcome.usage.cached_input_tokens == 300
    assert outcome.usage.reasoning_output_tokens == 40
    call = json.loads(next(log.glob("*.json")).read_text())
    assert call["prompt"] == session.prompt  # includes a prompt well over 64 KiB
    assert call["files"] == [] and call["home_files"] == [str(TOKEN)]
    assert call["token_mode"] == 0o600
    assert call["home"] != str(source) and not Path(call["home"]).exists()
    assert not Path(call["cwd"]).exists()
    assert (source / TOKEN).read_bytes() == before
    args = call["args"]
    assert "--disable-slash-commands" in args
    assert "--conversation" not in args and "--continue" not in args
    settings = json.loads(args[args.index("--settings") + 1])
    assert settings["toolPermission"] == "strict" and settings["agentMode"] == ""
    assert settings["allowNonWorkspaceAccess"] is False
    assert settings["useG1Credits"] is False
    assert {"read_file(*)", "write_file(*)", "command(*)", "mcp(*)", "read_url(*)"} <= set(
        settings["permissions"]["deny"]
    )


@pytest.mark.parametrize("kind", ["missing", "empty", "symlink", "directory", "oversized", "fifo"])
def test_login_preflight_rejects_unusable_tokens_without_launching(agy, kind, tmp_path):
    source, log, session = agy
    token = source / TOKEN
    token.unlink()
    if kind == "empty":
        token.write_text("")
    elif kind == "symlink":
        target = tmp_path / "other-token"
        target.write_text("not copied")
        token.symlink_to(target)
    elif kind == "directory":
        token.mkdir()
    elif kind == "oversized":
        token.write_bytes(b"x" * 1_048_577)
    elif kind == "fifo":
        os.mkfifo(token)
    assert "sign in" in Antigravity().preflight(session.command, session.env)
    assert not list(log.iterdir())


@pytest.mark.parametrize(
    "arguments",
    [
        ("--settings", "{}"),
        ("--mode=auto",),
        ("--model", "another"),
        ("--conversation", "old"),
        ("--continue",),
        ("--dangerously-skip-permissions",),
        ("--agent", "custom"),
        ("--add-dir", "/"),
        ("--output-format=text",),
        ("-c",),
        ("--effort", "invalid"),
        ("--effort",),
        ("positional prompt",),
    ],
)
def test_extra_arguments_cannot_replace_the_isolation_contract(agy, arguments):
    _, log, session = agy
    with pytest.raises(ValueError):
        Antigravity().run(replace(session, extra_args=arguments))
    assert not list(log.iterdir())


def test_requires_explicit_model_and_refuses_exploration(agy, tmp_path):
    _, _, session = agy
    for unsupported in (replace(session, model=""), replace(session, workspace=tmp_path)):
        with pytest.raises(ValueError):
            Antigravity().run(unsupported)
    args = Antigravity().arguments(replace(session, extra_args=("--effort", "high")), "agy")
    assert args[-2:] == ["--effort", "high"]


@pytest.mark.parametrize(
    ("mode", "reason"),
    [
        ("wrongmodel", "no substitution approved"),
        ("tool", "attempted tool"),
        ("badjson", "malformed JSON"),
        ("missing", "final result"),
        ("error", "quota exhausted"),
        ("exit", "exit status 3"),
        ("empty", "empty final response"),
    ],
)
def test_failed_sessions_keep_answer_and_diagnostics(agy, monkeypatch, mode, reason):
    _, _, session = agy
    monkeypatch.setenv("FAKE_AGY_MODE", mode)
    outcome = Antigravity().run(session)
    assert reason in outcome.failure
    assert "draft-1" in outcome.text and "partial answer kept" in outcome.log


def test_timeout_keeps_partial_answer_and_kills_children(agy, monkeypatch):
    _, log, session = agy
    monkeypatch.setenv("FAKE_AGY_MODE", "stall")
    outcome = Antigravity().run(replace(session, timeout_seconds=0.5))
    assert "timed out" in outcome.failure and "draft-1" in outcome.text
    pid = int((log / "child.pid").read_text())
    status = Path(f"/proc/{pid}/status")
    assert not status.exists() or "\nState:\tZ" in status.read_text()
    call = json.loads(next(log.glob("*.json")).read_text())
    assert not Path(call["home"]).exists()


def test_cancelled_session_is_cleaned_up(agy):
    _, log, session = agy
    cancel = threading.Event()
    cancel.set()
    outcome = Antigravity().run(replace(session, cancel=cancel))
    assert "cancelled" in outcome.failure and not list(log.iterdir())


def test_empty_response_and_absent_model_cannot_succeed(agy):
    _, _, session = agy
    stdout = json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": ""}})
    outcome = Antigravity().interpret(session, Finished(0, stdout, "", 1))
    assert outcome.failure is not None


def test_malformed_step_metadata_is_a_failed_outcome_instead_of_an_exception(agy):
    _, _, session = agy
    stdout = "\n".join(
        json.dumps(event)
        for event in (
            {"event": "init", "init": {"model": session.model}},
            {"event": "step_update", "step_update": {"step_type": [], "step_index": 0}},
            {"event": "result", "result": {"status": "SUCCESS", "response": "Preserve this."}},
        )
    )
    outcome = Antigravity().interpret(session, Finished(0, stdout, "", 1))
    assert "malformed" in outcome.failure and outcome.text == "Preserve this."


def test_review_crossval_and_synthesis_archive_gemini_runs(populated, agy):
    source, log, session = agy
    root = populated
    config = f'''[review]
max_runs = 4
timeout_seconds = 5
personas = ["reviewer-skeptic", "reviewer-theorist"]
models = ["gemini"]
[models.gemini]
adapter = "antigravity"
command = "{session.command}"
model = "gemini-test"
effort = "high"
env = {{ HOME = "{source}" }}
'''
    (root / "tools/models.toml").write_text(config)
    secret = root / "projects/demo/sessions/secret.md"
    secret.write_text("PRIVATE-DISCUSSION")
    objection_before = sorted((root / "projects/demo/objections").glob("*.md"))

    def invoke(*arguments):
        result = CliRunner().invoke(app, [*arguments, "--root", str(root), "--confirm",
                                         "--confirmed-by", "Test operator"])  # fmt: skip
        assert result.exit_code == 0, result.output
        assert "failed" not in result.output, result.output
        return result

    invoke("review", "demo")
    drafts = root / "projects/demo/runs/drafts"
    drafts.mkdir(exist_ok=True)
    question = drafts / "question.md"
    question.write_text("Is the supplied evidence enough?")
    invoke("crossval", "demo", "projects/demo/runs/drafts/question.md", "--models", "gemini")
    invoke("synthesize", "demo", "R-002", "R-003", "--model", "gemini")
    for identifier in ("R-002", "R-003", "R-004", "R-005"):
        run = decode((root / f"projects/demo/runs/{identifier}.md").read_bytes())
        assert run.header["status"] == "completed" and run.header["model"] == "gemini-test"
        assert run.header["session_id"] == "agy-test-id"
        archive = root / run.header["output"]
        assert (archive / "prompt.md").is_file() and (archive / "output.md").is_file()
        usage = decode_usage((archive / "usage.json").read_bytes())
        assert usage.tool == "antigravity" and usage.output_tokens == 80
        assert "PRIVATE-DISCUSSION" not in (archive / "prompt.md").read_text()
    assert sorted((root / "projects/demo/objections").glob("*.md")) == objection_before
    calls = [json.loads(path.read_text()) for path in log.glob("*.json")]
    assert len(calls) == 4 and len({call["home"] for call in calls}) == 4
