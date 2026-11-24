"""GM2: scoped native agy launchers and documented status-line identity receipts.

AoE cannot discover/resume agy's terminal identity. A launcher per AoE session
records the CLI's own status-line callback and resumes only that exact ID. No
shared last-conversation cache is consulted. These are ignored local L3 artifacts,
not research objects or complete native transcripts.
"""

import argparse
import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from toulmin.adapters.provider_logs import ModelReport, SessionUsage
from toulmin.core.atomic import write_atomic
from toulmin.core.documents import FormatError
from toulmin.core.repository import Repository

UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
NONCE = re.compile(r"[0-9a-f]{32}")
GENERATION = "TOULMIN_ANTIGRAVITY_GENERATION"
LIMIT = 1 << 20
MODULE = "toulmin.adapters.antigravity_native"


def _identity(path: Path) -> str:
    info = path.stat()
    return f"{info.st_dev}:{info.st_ino}"


def _read(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT:
        raise FormatError(f"{path}: expected a bounded regular native metadata file")
    try:
        value = json.loads(path.read_bytes())
    except (OSError, ValueError) as error:
        raise FormatError(f"{path}: invalid native metadata: {error}") from error
    if not isinstance(value, dict):
        raise FormatError(f"{path}: expected native metadata object")
    return value


def _write(path: Path, value: dict[str, Any], *, replace: bool = False) -> None:
    if path.is_symlink():
        raise FormatError(f"{path}: native metadata cannot be a symlink")
    write_atomic(path, (json.dumps(value, indent=2) + "\n").encode(), replace=replace)


@contextmanager
def _lock(folder: Path) -> Iterator[None]:
    descriptor = os.open(folder / "state.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def _config(folder: Path) -> dict[str, Any]:
    if not NONCE.fullmatch(folder.name) or folder.is_symlink():
        raise FormatError("Invalid native launcher directory")
    value = _read(folder / "config.json")
    if value.get("schema_version") != 1 or value.get("nonce") != folder.name:
        raise FormatError("Native launcher identity differs from its directory")
    for key in ("root", "cwd", "binary"):
        item = value.get(key)
        if not isinstance(item, str) or not Path(item).is_absolute():
            raise FormatError(f"Native launcher {key} must be an absolute path")
    repository = Repository(Path(value["root"]))
    relative = folder.relative_to(repository.root).as_posix()
    repository.path(relative, "directory")
    if _identity(repository.root) != value.get("root_identity") or _identity(
        Path(value["cwd"])
    ) != value.get("cwd_identity"):
        raise FormatError("Native launch directories changed; rebuild the session explicitly")
    return value


def prepare(root: Path, directory: Path, project: str | None, cwd: Path, profile: str) -> Path:
    """Create one private launcher before AoE add; existing artifacts are never reused."""
    binary = shutil.which("agy")
    if binary is None:
        raise FormatError("Antigravity CLI (agy) is not installed on PATH")
    repository = Repository(root)
    relative = directory.relative_to(repository.root) / ".aoe/antigravity" / uuid4().hex
    folder = repository.path(relative.as_posix())
    folder.parent.mkdir(parents=True, exist_ok=True)
    repository.path(relative.as_posix())
    folder.mkdir(mode=0o700)
    config = {
        "schema_version": 1, "nonce": folder.name, "root": str(repository.root),
        "project": project, "profile": profile, "cwd": str(cwd), "binary": binary,
        "root_identity": _identity(repository.root), "cwd_identity": _identity(cwd),
    }  # fmt: skip
    _write(folder / "config.json", config)
    script = (
        "#!/bin/sh\nexec "
        + shlex.join([sys.executable, "-m", MODULE, "launch", str(folder)])
        + ' "$@"\n'
    )
    launcher = folder / "launch"
    launcher.write_text(script, encoding="utf-8")
    launcher.chmod(0o700)
    return launcher


def _folder(directory: Path, command: str | None) -> Path:
    if command is None:
        raise FormatError("Antigravity needs a managed launcher; start it with toulmin open")
    launcher = Path(command)
    base = directory / ".aoe/antigravity"
    if launcher.parent.parent != base:
        try:
            parts = shlex.split(command)
        except ValueError as error:
            raise FormatError("Invalid Antigravity launcher command") from error
        if len(parts) != 1:
            raise FormatError("Antigravity launcher command must name exactly one file")
        launcher = Path(parts[0])
    if launcher.name != "launch" or launcher.parent.parent != base:
        raise FormatError("Antigravity launcher belongs to a different research scope")
    if launcher.is_symlink() or not launcher.is_file():
        raise FormatError("Antigravity launcher must remain a regular file")
    _config(launcher.parent)
    return launcher.parent


def claim(directory: Path, command: str | None, session_id: str, profile: str) -> None:
    """Bind an exact AoE add result to its unique command, including interrupted add."""
    folder = _folder(directory, command)
    config = _config(folder)
    if config.get("profile") != profile or not re.fullmatch(r"[0-9a-f]{16}", session_id):
        raise FormatError("Native launcher profile/session differs from the AoE binding")
    expected = {"schema_version": 1, "session_id": session_id, "profile": profile}
    with _lock(folder):
        owner = folder / "owner.json"
        if owner.exists() and _read(owner) != expected:
            raise FormatError("Native launcher already belongs to another AoE session")
        if not owner.exists():
            _write(owner, expected)


def _stamp(pid: int) -> str | None:
    try:
        # The comm field can contain spaces or parentheses; starttime is field 22.
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return None if fields[0] in ("Z", "X") else fields[19]
    except (OSError, IndexError):
        return None


def _runtime(folder: Path) -> dict[str, Any]:
    value = _read(folder / "runtime.json")
    generation, pid, stamp = value.get("generation"), value.get("pid"), value.get("process_stamp")
    sequence = value.get("report_sequence", 0)
    if (
        value.get("schema_version") != 1
        or not isinstance(generation, str)
        or not NONCE.fullmatch(generation)
        or type(pid) is not int
        or pid <= 0
        or not isinstance(stamp, str)
        or not stamp.isdigit()
        or type(sequence) is not int
        or sequence < 0
        or value.get("snapshot") is not None
        and not isinstance(value["snapshot"], dict)
    ):
        raise FormatError("Invalid Antigravity launch metadata")
    for field in ("resume_target", "first_conversation_id"):
        identity = value.get(field)
        if identity is not None and (not isinstance(identity, str) or not UUID.fullmatch(identity)):
            raise FormatError(f"Invalid Antigravity {field}")
    snapshot = value.get("snapshot")
    if isinstance(snapshot, dict):
        if snapshot.get("cwd") != _config(folder)["cwd"]:
            raise FormatError("Antigravity snapshot cwd differs from its launch")
        identity = snapshot.get("conversation_id")
        if not isinstance(identity, str) or identity and not UUID.fullmatch(identity):
            raise FormatError("Invalid Antigravity snapshot identity")
    return value


@dataclass(frozen=True)
class Observation:
    folder: Path
    runtime: dict[str, Any]

    @property
    def snapshot(self) -> dict[str, Any]:
        value = self.runtime.get("snapshot")
        return value if isinstance(value, dict) else {}

    @property
    def conversation(self) -> str | None:
        value = self.snapshot.get("conversation_id")
        return value if isinstance(value, str) and UUID.fullmatch(value) else None

    def ready(self) -> tuple[bool, str]:
        state = self.snapshot.get("agent_state")
        if state != "idle" or self.snapshot.get("tool_confirmation_pending"):
            return False, f"Antigravity reports {state or 'starting'}; wait or resolve its prompt"
        if self.snapshot.get("pending_input_count", 0) or self.snapshot.get("task_count", 0):
            return False, "Antigravity has queued input or background tasks"
        return True, "Antigravity reports idle"

    def model(self) -> ModelReport | None:
        value = self.snapshot.get("model")
        if not isinstance(value, dict):
            return None
        model, effort = value.get("id"), value.get("effort")
        if not isinstance(model, str) or not model.strip() or any(ord(c) < 32 for c in model):
            return None
        valid_effort = isinstance(effort, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", effort)
        return ModelReport(model[:200], effort if valid_effort else None,
                           str(self.folder / "runtime.json"))  # fmt: skip

    def usage(self) -> SessionUsage | None:
        value = self.snapshot.get("context_window")
        if not isinstance(value, dict) or not isinstance(value.get("current_usage"), dict):
            return None
        total_in, total_out = value.get("total_input_tokens"), value.get("total_output_tokens")
        if type(total_in) is not int or type(total_out) is not int or min(total_in, total_out) < 0:
            return None
        window = value.get("context_window_size")
        current = value["current_usage"].get("input_tokens")
        return SessionUsage(
            None,
            total_in,
            None,
            total_out,
            current if type(current) is int and current >= 0 else None,
            window if type(window) is int and window > 0 else None,
            str(self.folder / "runtime.json"),
        )


def fresh(observed: Observation, *, timeout: float = 2.0) -> Observation:
    """Request a fresh CLI report without typing into or clearing the composer."""
    if not observed.runtime:
        return observed
    before = observed.runtime.get("report_sequence", 0)
    pid = observed.runtime["pid"]
    if _stamp(pid) != observed.runtime["process_stamp"]:
        raise FormatError("Antigravity observer process changed before readiness check")
    os.kill(pid, signal.SIGWINCH)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = _runtime(observed.folder)
        if value["generation"] != observed.runtime["generation"]:
            raise FormatError("Antigravity restarted during readiness check; refresh again")
        if value.get("report_sequence", 0) > before:
            return Observation(observed.folder, value)
        time.sleep(0.025)
    raise FormatError(
        "Antigravity status receipt unavailable; enable its Toulmin status line or restart in AoE"
    )


def observe(
    directory: Path, command: str | None, session_id: str, profile: str, *, cwd: Path
) -> Observation:
    folder = _folder(directory, command)
    if _config(folder)["cwd"] != str(cwd.resolve()):
        raise FormatError("Antigravity launcher cwd differs from the AoE session")
    expected = {"schema_version": 1, "session_id": session_id, "profile": profile}
    if _read(folder / "owner.json") != expected:
        raise FormatError("Antigravity identity receipt belongs to another AoE session")
    path = folder / "runtime.json"
    if not path.exists():
        return Observation(folder, {})
    runtime = _runtime(folder)
    generation, pid = runtime.get("generation"), runtime.get("pid")
    stamp = _stamp(pid) if type(pid) is int and pid > 0 else None
    if (
        runtime.get("schema_version") != 1
        or not isinstance(generation, str)
        or not NONCE.fullmatch(generation)
        or type(pid) is not int
        or pid <= 0
        or stamp is None
        or stamp != runtime.get("process_stamp")
    ):
        raise FormatError("Antigravity observer is not live; restart in AoE or open --new-session")
    return Observation(folder, runtime)


def pin(observed: Observation, token: str, *, prepared: bool) -> None:
    if not NONCE.fullmatch(token) or not observed.runtime.get("generation"):
        raise FormatError("Antigravity has not reported its launch generation; wait and refresh")
    directory = _child(observed.folder, "contexts")
    directory.mkdir(exist_ok=True)
    path = _child(observed.folder, f"contexts/{token}.json")
    if path.exists():
        return
    if not prepared:
        raise FormatError("Antigravity context identity pin missing; rebuild explicitly")
    _write(path, {"schema_version": 1, "generation": observed.runtime["generation"],
                  "conversation_id": observed.conversation})  # fmt: skip


def matches(observed: Observation, token: str | None, provider_id: str | None) -> bool:
    if token is None:
        return observed.conversation == provider_id
    if not NONCE.fullmatch(token):
        raise FormatError("Invalid Antigravity context token")
    path = _child(observed.folder, f"contexts/{token}.json")
    if not path.exists():
        return False
    pinned = _read(path)
    generation = pinned.get("generation")
    selected = pinned.get("conversation_id")
    if (
        set(pinned) != {"schema_version", "generation", "conversation_id"}
        or pinned.get("schema_version") != 1
        or not isinstance(generation, str)
        or not NONCE.fullmatch(generation)
        or selected is not None
        and (not isinstance(selected, str) or not UUID.fullmatch(selected))
    ):
        raise FormatError("Invalid Antigravity context identity pin")
    if selected is not None:
        return selected == observed.conversation and provider_id in (None, selected)
    # Before the first turn, agy reports no UUID. The unique, live launch generation
    # binds that first turn without guessing an ID or replaying the prompt.
    return (
        pinned.get("generation") == observed.runtime.get("generation")
        and observed.conversation == observed.runtime.get("first_conversation_id")
        and provider_id is None
    )


def _child(folder: Path, name: str) -> Path:
    repository = Repository(Path(_config(folder)["root"]))
    return repository.path((folder.relative_to(repository.root) / name).as_posix())


def report(folder: Path, raw: bytes, generation: str) -> None:
    config = _config(folder)
    try:
        value = json.loads(raw)
    except ValueError as error:
        raise FormatError("Invalid Antigravity status-line JSON") from error
    if not isinstance(value, dict) or value.get("cwd") != config["cwd"]:
        raise FormatError("Antigravity status cwd differs from the pinned launch")
    identity = value.get("conversation_id")
    if not isinstance(identity, str) or identity and not UUID.fullmatch(identity):
        raise FormatError("Invalid Antigravity native conversation ID")
    # Deliberately exclude email, quota/account data and conversation content.
    keys = ("conversation_id", "transcript_path", "cwd", "model", "context_window",
            "agent_state", "version", "tool_confirmation_pending", "pending_input_count",
            "task_count")  # fmt: skip
    snapshot = {key: value[key] for key in keys if key in value}
    with _lock(folder):
        runtime = _runtime(folder)
        if runtime.get("generation") != generation or not NONCE.fullmatch(generation):
            raise FormatError("Antigravity status callback belongs to an old launch")
        if runtime.get("resume_target") and identity and identity != runtime["resume_target"]:
            # /new is valid only after the requested conversation was actually observed.
            if runtime.get("first_conversation_id") is None:
                raise FormatError("Antigravity did not resume the requested conversation")
        runtime["first_conversation_id"] = runtime.get("first_conversation_id") or identity or None
        runtime["snapshot"] = snapshot
        runtime["report_sequence"] = runtime.get("report_sequence", 0) + 1
        runtime["reported_at"] = datetime.now(UTC).isoformat()
        _write(folder / "runtime.json", runtime, replace=True)


def launch(folder: Path, arguments: list[str]) -> None:
    config = _config(folder)
    if Path.cwd().resolve() != Path(config["cwd"]):
        raise FormatError("Antigravity launch cwd differs from its research binding")
    controlled = {
        "--conversation",
        "--resume",
        "--continue",
        "-r",
        "-c",
        "--settings",
        "--project",
        "--new-project",
        "--remote-agent",
        "--remote-control",
        "--print",
        "--prompt",
        "--prompt-interactive",
        "-i",
        "-p",
        "--input-format",
        "--output-format",
    }
    if any(arg.split("=", 1)[0] in controlled for arg in arguments):
        raise FormatError(
            "Native arguments cannot replace the managed Antigravity conversation/settings"
        )
    lease = os.open(folder / "launch.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as error:
        os.close(lease)
        raise FormatError("Another process is using this Antigravity launcher") from error
    os.set_inheritable(lease, True)
    generation = uuid4().hex
    with _lock(folder):
        prior_path = folder / "runtime.json"
        prior = _runtime(folder) if prior_path.exists() else {}
        snapshot = prior.get("snapshot")
        identity = snapshot.get("conversation_id") if isinstance(snapshot, dict) else None
        if identity and (not isinstance(identity, str) or not UUID.fullmatch(identity)):
            raise FormatError("Invalid stored native conversation; rebuild explicitly")
        if prior:
            history = _child(folder, "history")
            history.mkdir(exist_ok=True)
            old = prior.get("generation")
            if not isinstance(old, str) or not NONCE.fullmatch(old):
                raise FormatError("Invalid stored native launch generation")
            _write(history / f"{old}.json", prior)
        _write(prior_path, {"schema_version": 1, "generation": generation, "pid": os.getpid(),
                           "process_stamp": _stamp(os.getpid()), "resume_target": identity,
                           "first_conversation_id": None, "snapshot": None, "report_sequence": 0},
               replace=prior_path.exists())  # fmt: skip
    os.environ[GENERATION] = generation
    command = shlex.join([sys.executable, "-m", MODULE, "status", str(folder)])
    settings = {"statusLine": {"command": command, "enabled": True, "stack_with_default": True}}
    native = [config["binary"], "--settings", json.dumps(settings)]
    if identity:
        native += ["--conversation", identity]
    os.execv(config["binary"], [*native, *arguments])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("launch", "status"))
    parser.add_argument("folder", type=Path)
    options, extra = parser.parse_known_args()
    try:
        if options.operation == "launch":
            launch(options.folder, extra)
        else:
            if extra:
                raise FormatError("Unexpected status callback arguments")
            raw = sys.stdin.buffer.read(LIMIT + 1)
            if len(raw) > LIMIT:
                raise FormatError("Antigravity status receipt exceeds 1 MiB")
            report(options.folder, raw, os.environ.get(GENERATION, ""))
            print("Toulmin research")
    except (OSError, ValueError) as error:
        print(f"Toulmin native launch: {error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
