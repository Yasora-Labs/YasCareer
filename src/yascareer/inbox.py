"""'Open with' inbox: files handed to the app by the OS (argv / open-file event / second launch).

A file is never executed or imported automatically. It is validated (type, size, regular file,
resolved path) and parked as an opaque id; the UI then loads it into the existing import form,
where the user confirms. Clients only ever see ids, never paths.
"""

from __future__ import annotations

import json
import os
import re
import stat
import uuid
from pathlib import Path

# extension -> (kind, max bytes). Mirrors the real importers: CV import (app.MAX_CV_BYTES) and
# JSON restore (app.MAX_BODY_BYTES).
ALLOWED = {
    ".pdf": ("cv", 10 * 1024 * 1024),
    ".docx": ("cv", 10 * 1024 * 1024),
    ".txt": ("cv", 10 * 1024 * 1024),
    ".md": ("cv", 10 * 1024 * 1024),
    ".json": ("backup", 50 * 1024 * 1024),
}
_ID = re.compile(r"^[0-9a-f]{32}$")
MAX_PENDING = 20


class InboxError(ValueError):
    """The file is not something the app will open."""


def validate_open_path(raw: str | os.PathLike) -> tuple[Path, str, int]:
    """Return (resolved path, kind, size) or raise InboxError. Reads no file content except
    the magic-byte check for PDF/DOCX."""
    text = os.fspath(raw)
    if "\x00" in text:
        raise InboxError("Invalid path.")
    path = Path(text).expanduser().resolve(strict=False)
    ext = path.suffix.lower()
    if ext not in ALLOWED:
        raise InboxError(
            f"Unsupported file type {ext or '(none)'}. Use PDF, DOCX, TXT, MD or JSON."
        )
    try:
        st = path.stat()  # follows symlinks: we validate the real target
    except OSError as exc:
        raise InboxError("File not found or unreadable.") from exc
    if not stat.S_ISREG(st.st_mode):
        raise InboxError("Not a regular file.")
    kind, limit = ALLOWED[ext]
    if st.st_size > limit:
        raise InboxError(f"File is larger than {limit // (1024 * 1024)} MB.")
    if ext == ".pdf":
        with path.open("rb") as fh:
            if fh.read(5) != b"%PDF-":
                raise InboxError("Not a valid PDF file.")
    elif ext == ".docx":
        with path.open("rb") as fh:
            if fh.read(4) != b"PK\x03\x04":
                raise InboxError("Not a valid DOCX file.")
    return path, kind, st.st_size


def _dir(db_path: Path) -> Path:
    d = Path(db_path).parent / "inbox"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    return d


def offer(db_path: Path, raw: str | os.PathLike) -> str:
    """Validate and park a file for the UI. Returns its opaque id."""
    path, _, _ = validate_open_path(raw)
    d = _dir(db_path)
    entries = sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime)
    for old in entries[: max(0, len(entries) - MAX_PENDING + 1)]:
        old.unlink(missing_ok=True)
    fid = uuid.uuid4().hex
    fd = os.open(d / f"{fid}.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump({"path": str(path)}, fh)
    return fid


def _entry_path(db_path: Path, fid: str) -> Path:
    if not _ID.fullmatch(fid):
        raise InboxError("Unknown file.")
    return _dir(db_path) / f"{fid}.json"


def resolve(db_path: Path, fid: str) -> tuple[Path, str, int]:
    """Re-validate at read time (the file may have changed since it was offered)."""
    entry = _entry_path(db_path, fid)
    try:
        raw = json.loads(entry.read_text())["path"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise InboxError("Unknown file.") from exc
    return validate_open_path(raw)


def list_pending(db_path: Path) -> list[dict]:
    out = []
    for p in sorted(_dir(db_path).glob("*.json"), key=lambda p: p.stat().st_mtime):
        try:
            path, kind, size = resolve(db_path, p.stem)
        except InboxError:
            p.unlink(missing_ok=True)  # stale or no longer valid
            continue
        out.append({"id": p.stem, "name": path.name, "kind": kind, "size": size})
    return out


def dismiss(db_path: Path, fid: str) -> None:
    _entry_path(db_path, fid).unlink(missing_ok=True)
