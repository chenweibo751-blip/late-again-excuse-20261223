#!/usr/bin/env python3
"""Write the one-line late excuse to ``entry.txt``.

The program is deliberately small and deterministic: it validates the
excuse before touching the filesystem, chooses an output directory in a
documented order, and publishes the result with an atomic rename so a
reader never observes a partially written file.
"""

from __future__ import annotations

import os
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

# ---------------------------------------------------------------------------
# Entry content and limits
# ---------------------------------------------------------------------------

ENTRY_TEXT: str = (
    "Sorry I'm late: I got in the elevator early, but a toddler was "
    "pressing every button like he was playing the piano, and we toured "
    "all nine floors."
)

MIN_ENTRY_LENGTH: int = 1
MAX_ENTRY_LENGTH: int = 160

# ---------------------------------------------------------------------------
# Output locations and permissions
# ---------------------------------------------------------------------------

OUTPUT_ENV_VAR: str = "MAKEFUN_OUTPUT_DIR"
ENTRY_FILENAME: str = "entry.txt"
ROOT_OUTPUT_DIR: Path = Path("/output")
LOCAL_OUTPUT_DIR: Path = Path("output")

DIRECTORY_MODE: int = 0o755
FILE_MODE: int = 0o644


class EntryValidationError(ValueError):
    """Raised when the excuse does not satisfy the one-line contract."""


def validate_entry(text: str) -> str:
    """Return ``text`` unchanged if it is a valid one-line excuse.

    Validation is explicit rather than assert-based so it still runs
    when Python is invoked with ``-O``.  The checks cover the failures
    that would silently corrupt the submission format: embedded line
    breaks, surrounding whitespace (which would make the measured
    length ambiguous), empty text, and text over the length limit.
    """
    if not isinstance(text, str):
        raise EntryValidationError(
            f"entry must be str, got {type(text).__name__}"
        )
    if "\n" in text or "\r" in text:
        raise EntryValidationError("entry must be a single line")
    if not text.isprintable():
        raise EntryValidationError(
            "entry must not contain control characters"
        )
    if text != text.strip():
        raise EntryValidationError(
            "entry must not have leading or trailing whitespace"
        )
    length = len(text)
    if length < MIN_ENTRY_LENGTH:
        raise EntryValidationError("entry must not be empty")
    if length > MAX_ENTRY_LENGTH:
        raise EntryValidationError(
            f"entry is {length} characters; "
            f"the limit is {MAX_ENTRY_LENGTH}"
        )
    return text


def resolve_output_dir(
    environ: Mapping[str, str] | None = None,
) -> Path:
    """Choose where ``entry.txt`` should be written.

    Precedence, highest first:

    1. ``$MAKEFUN_OUTPUT_DIR`` when set to a non-empty value;
    2. ``/output`` when it already exists and is writable (the
       convention used by the judging environment);
    3. ``./output`` relative to the current working directory.

    ``environ`` is injectable so the precedence can be unit-tested
    without mutating the real process environment.
    """
    env: Mapping[str, str] = os.environ if environ is None else environ
    configured = env.get(OUTPUT_ENV_VAR, "").strip()
    if configured:
        return Path(configured).expanduser()
    if ROOT_OUTPUT_DIR.is_dir() and os.access(ROOT_OUTPUT_DIR, os.W_OK):
        return ROOT_OUTPUT_DIR
    return LOCAL_OUTPUT_DIR


def ensure_output_dir(directory: Path) -> Path:
    """Create ``directory`` if needed and return it.

    Permissions are only normalised for directories we manage locally;
    a pre-existing ``/output`` mount keeps whatever mode its owner set.
    """
    directory.mkdir(parents=True, exist_ok=True)
    if directory != ROOT_OUTPUT_DIR:
        os.chmod(directory, DIRECTORY_MODE)
    return directory


def write_entry_atomically(directory: Path, text: str) -> Path:
    """Write ``text`` plus a trailing newline into ``directory``.

    The content is first written to a temporary file in the *same*
    directory, flushed and fsynced, then moved over the target with
    :func:`os.replace`.  Because the rename stays on one filesystem,
    it is atomic: concurrent readers see either the old file or the
    complete new one, never a truncated mix.  On any failure the
    temporary file is removed and the previous target is left intact.
    """
    target = directory / ENTRY_FILENAME
    payload = validate_entry(text) + "\n"

    handle, temp_name = tempfile.mkstemp(
        dir=directory, prefix=".entry-", suffix=".tmp"
    )
    temp_path = Path(temp_name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(temp_path, FILE_MODE)
        os.replace(temp_path, target)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise
    _fsync_directory(directory)
    return target


def _fsync_directory(directory: Path) -> None:
    """Best-effort fsync of ``directory`` so the rename is durable.

    Some filesystems do not support syncing a directory handle; the
    rename has already succeeded by this point, so a failure here is
    not a reason to report the whole write as failed.
    """
    try:
        dir_fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError:
        pass
    finally:
        os.close(dir_fd)


def main() -> int:
    """Validate the excuse, write it out, and report success."""
    try:
        text = validate_entry(ENTRY_TEXT)
        directory = ensure_output_dir(resolve_output_dir())
        write_entry_atomically(directory, text)
    except (EntryValidationError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
