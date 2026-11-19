"""PF1: archive this invocation's failed, unsealed preparation under the writer lock.

Sealed proposals and earlier interrupted preparations are never moved or repaired.
Failure archives are working records, not proposals, receipts or a recovery journal.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from toulmin.core.atomic import sync_directory, write_atomic
from toulmin.core.documents import FormatError
from toulmin.core.repository import Repository
from toulmin.core.schema import utc_text
from toulmin.core.workspace_onboarding import canonical


def _identity(path: Path) -> tuple[int, int]:
    stat = path.stat(follow_symlinks=False)
    return stat.st_dev, stat.st_ino


def _archive(repository: Repository, directory: str, creation: str | None, error: Exception) -> str:
    """Check all ownership before moving either directory; never overwrite an archive."""
    folder = repository.path(directory, "directory")
    child = None
    if creation is not None and os.path.lexists(repository.path(creation)):
        child = repository.path(creation, "directory")
        marker = repository.path(f"{creation}/onboarding", "file")
        if marker.read_bytes() != directory.encode():
            raise FormatError(f"{creation}: ownership changed; preserve it for inspection")
    parent = repository.path("runs/preparation-failures")
    parent.mkdir(exist_ok=True)
    archive = repository.path(f"runs/preparation-failures/{folder.name}")
    archive.mkdir()  # an existing archive is evidence, never an overwrite target
    relative = archive.relative_to(repository.root).as_posix()
    record = {
        "kind": "preparation-failure",
        "recorded_at": utc_text(datetime.now(UTC)),
        "original": directory,
        "creation": creation,
        "error_type": type(error).__name__,
        "error": str(error),
        "local_images": [
            f"tools/wo-{folder.name.rsplit('-', 1)[1]}-{side}.local.toml"
            for side in ("before", "after")
            if repository.path(
                f"tools/wo-{folder.name.rsplit('-', 1)[1]}-{side}.local.toml"
            ).exists()
        ],
    }
    write_atomic(archive / "failure.json", canonical(record))
    if child is not None:
        os.rename(child, archive / child.name)
    os.rename(folder, archive / folder.name)
    sync_directory(archive)
    sync_directory(parent)
    sync_directory(repository.path("runs", "directory"))
    return relative


@contextmanager
def preparing(repository: Repository, directory: str, creation: str | None) -> Iterator[None]:
    """Caller holds the root writer lock; only ordinary exceptions trigger archival."""
    if creation is not None and os.path.lexists(repository.path(creation)):
        raise FormatError(f"{creation}: already exists; preserve it and prepare anew")
    folder = repository.path(directory)
    folder.mkdir()
    identity = _identity(folder)
    try:
        yield
    except Exception as error:
        # Even an fsync error can happen after a complete seal was published. Do not
        # withdraw a proposal that may have become visible for review at that boundary.
        if os.path.lexists(folder / "seal"):
            raise FormatError(
                f"{error}\nSealed preparation preserved at {directory}; inspect its preview "
                "before deciding or preparing another packet."
            ) from error
        try:
            repository.path(directory, "directory")
            if _identity(folder) != identity:
                raise FormatError(f"{directory}: directory identity changed; nothing archived")
            archive = _archive(repository, directory, creation, error)
        except (OSError, ValueError) as archive_error:
            raise FormatError(
                f"{error}\nFailure archival incomplete: {archive_error}. Preserve {directory}, "
                f"{creation or 'its artifacts'} and runs/preparation-failures/ for inspection; "
                "no automatic recovery or approval was performed."
            ) from error
        raise FormatError(
            f"{error}\nFailed preparation preserved at {archive}/failure.json. "
            "Fix the input or reported I/O problem and prepare a new packet; "
            "the failed archive cannot be applied."
        ) from error
