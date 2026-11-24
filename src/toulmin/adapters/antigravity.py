"""Fresh independent sessions through Antigravity CLI (agy), including Gemini models.

Personal Google subscriptions moved from Gemini CLI to agy in June 2026. Each call
gets an empty workspace and a disposable HOME containing only a copy of the login
token. Rules, hooks, MCP servers, plugins, history and account preferences are not
copied. Tool permissions are denied, and attempted tool use fails the review.
"""

import json
import os
import shutil
import stat
import tempfile
import threading
from pathlib import Path
from typing import Any

from toulmin.adapters.base import Finished, Session, diagnostics, failure_of, run_process
from toulmin.core.usage import Usage
from toulmin.protocols.review import ReviewOutcome

TOKEN = Path(".gemini/antigravity-cli/antigravity-oauth-token")
TOKEN_LIMIT = 1_048_576
DENIED_ACTIONS = ("command", "read_file", "write_file", "read_url", "execute_url", "mcp")


def _token(env: tuple[tuple[str, str], ...]) -> Path:
    configured = dict(env).get("HOME") or os.environ.get("HOME")
    home = Path(configured) if configured else Path.home()
    if not home.is_absolute():
        raise ValueError("Antigravity login HOME must be an absolute path")
    return home / TOKEN


def _read_token(env: tuple[tuple[str, str], ...]) -> bytes:
    path = _token(env)
    # Check before opening: opening a FIFO would otherwise hang the preflight.
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f"{path}: expected a regular login token, not a link or special file")
    with path.open("rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError(f"{path}: expected a regular login token")
        raw = stream.read(TOKEN_LIMIT + 1)
    if not raw.strip() or len(raw) > TOKEN_LIMIT:
        raise ValueError(f"{path}: login token is empty or exceeds 1 MiB")
    return raw


class Antigravity:
    name = "antigravity"
    default_command = "agy"

    def preflight(
        self,
        command: str,
        env: tuple[tuple[str, str], ...],
        cancel: threading.Event | None = None,
    ) -> str | None:
        try:
            _read_token(env)
        except (OSError, ValueError) as error:
            return f"Antigravity login unavailable: {error}; sign in with {command} first"
        return None

    def _validate_extra_args(self, session: Session) -> None:
        if session.workspace is not None or session.persistent or session.resume_id is not None:
            raise ValueError("Antigravity supports fresh independent sessions only")
        if not session.model.strip():
            raise ValueError("Antigravity requires an explicit model; choose one with agy models")
        # A narrow allowlist prevents new native flags from weakening isolation.
        extras = iter(session.extra_args)
        for argument in extras:
            option, separator, attached = argument.partition("=")
            if option != "--effort":
                raise ValueError(
                    f"extra_args cannot override controlled Antigravity option {argument}"
                )
            value = attached if separator else next(extras, "")
            if value not in {"low", "medium", "high", "xhigh", "max"}:
                raise ValueError("Antigravity effort must be low, medium, high, xhigh or max")

    def arguments(self, session: Session, command: str) -> list[str]:
        self._validate_extra_args(session)
        settings = {
            "agentMode": "",
            "toolPermission": "strict",
            "allowNonWorkspaceAccess": False,
            "modelProvider": "",
            "useG1Credits": False,
            "permissions": {"deny": [f"{action}(*)" for action in DENIED_ACTIONS]},
        }
        return [
            command,
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--disable-slash-commands",
            "--settings", json.dumps(settings),
            "--model", session.model,
            *session.extra_args,
        ]  # fmt: skip

    def run(self, session: Session) -> ReviewOutcome:
        self._validate_extra_args(session)
        command = shutil.which(session.command)
        if command is None:
            raise FileNotFoundError(f"Antigravity command {session.command!r} not found")
        token = _read_token(session.env)
        with tempfile.TemporaryDirectory(prefix="toulmin-antigravity-") as folder:
            base = Path(folder)
            home, workspace = base / "home", base / "workspace"
            target = home / TOKEN
            target.parent.mkdir(parents=True)
            target.touch(mode=0o600)
            target.write_bytes(token)
            workspace.mkdir()
            # HOME is the credential source in models.toml, never the session's home.
            environment = {
                **dict(session.env),
                "HOME": str(home),
                "USERPROFILE": str(home),
                "XDG_CONFIG_HOME": str(home / ".config"),
                "XDG_DATA_HOME": str(home / ".local/share"),
                "XDG_STATE_HOME": str(home / ".local/state"),
                "XDG_CACHE_HOME": str(home / ".cache"),
            }
            prompt = (
                json.dumps(
                    {"event": "user", "message": {"content": session.prompt}}, ensure_ascii=False
                )
                + "\n"
            )
            finished = run_process(
                self.arguments(session, command), prompt, session.timeout_seconds,
                workspace, tuple(environment.items()), session.cancel,
            )  # fmt: skip
        return self.interpret(session, finished)

    def interpret(self, session: Session, finished: Finished) -> ReviewOutcome:
        failure = failure_of(finished, session.timeout_seconds)
        text, session_id, reported = "", None, None
        usage: Usage | None = None
        steps: dict[int, str] = {}
        final: dict[str, Any] | None = None
        malformed = False
        attempted_tools = False
        for line in finished.stdout.splitlines():
            if not line.strip():
                continue
            try:
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise ValueError("event must be an object")
            except ValueError:
                malformed = True
                continue
            kind = event.get("event")
            identity = event.get("conversation_id")
            if isinstance(identity, str) and identity:
                session_id = identity
            if kind == "init" and isinstance(event.get("init"), dict):
                model = event["init"].get("model")
                if isinstance(model, str) and model:
                    reported = model
            elif kind == "step_update" and isinstance(event.get("step_update"), dict):
                step = event["step_update"]
                step_type = step.get("step_type")
                if not isinstance(step_type, str):
                    malformed = True
                if (
                    step_type in ("tool", "subagent")
                    or step.get("tool_info") is not None
                    or step.get("subagent_info") is not None
                ):
                    attempted_tools = True
                index, delta = step.get("step_index"), step.get("text_delta")
                if step_type == "agent_response" and type(index) is int:
                    if isinstance(delta, str):
                        steps[index] = steps.get(index, "") + delta
            elif kind == "result" and isinstance(event.get("result"), dict):
                final = event["result"]
        text = "".join(steps[index] for index in sorted(steps))
        if final is not None:
            identity = final.get("conversation_id")
            if isinstance(identity, str) and identity:
                session_id = identity
            response = final.get("response")
            if isinstance(response, str):
                if not response.strip():
                    failure = failure or "Antigravity returned an empty final response"
                text = response or text
            else:
                failure = failure or "invalid Antigravity result: response must be a string"
            usage = _usage(final)
            if final.get("status") != "SUCCESS":
                failure = failure or (
                    f"Antigravity reported an error: {str(final.get('error'))[:300]}"
                )
        else:
            failure = failure or "invalid Antigravity output: expected a final result event"
        if malformed:
            failure = failure or "invalid Antigravity output: malformed JSON event"
        if attempted_tools:
            failure = failure or (
                "independent session attempted tool or subagent use; output preserved"
            )
        if reported is None:
            failure = failure or "Antigravity did not report the selected model"
        elif reported != session.model:
            failure = failure or (
                f"Antigravity reported model {reported!r}, requested {session.model!r}; "
                "output preserved, no substitution approved"
            )
        if not text.strip():
            failure = failure or "the tool exited successfully but produced no output"
        log = diagnostics(finished)
        if failure:
            log = f"partial answer kept: {len(text)} chars\n" + log
        return ReviewOutcome(
            text, reported or session.model, session_id, finished.duration_seconds,
            failure, log, usage, reported,
        )  # fmt: skip


def _usage(result: dict[str, Any]) -> Usage | None:
    raw = result.get("usage")
    if not isinstance(raw, dict):
        return None

    def count(name: str) -> int | None:
        value = raw.get(name)
        return value if type(value) is int and value >= 0 else None

    return Usage(
        "antigravity", count("input_tokens"), count("cache_read_tokens"),
        count("output_tokens"), count("thinking_tokens"), reported={"usage": raw},
    )  # fmt: skip
