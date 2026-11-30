"""Integrity checks for automation ZIPs; these checks do not authorize execution."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import stat
from pathlib import Path, PurePosixPath
from typing import Mapping
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile, ZipInfo

MANIFEST_NAME = "SHA256-MANIFEST.json"
_MAX_FILES = 1000
_MAX_FILE_BYTES = 16 * 1024 * 1024
_MAX_TOTAL_BYTES = 64 * 1024 * 1024
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_WINDOWS_RESERVED = re.compile(r"(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)")


def _validate_name(name: str) -> None:
    if not name or "\\" in name or name.startswith("/") or ":" in name:
        raise ValueError(f"Unsafe archive path: {name!r}")
    parts = name.split("/")
    if any(
        not part
        or part in {".", ".."}
        or part.endswith((" ", "."))
        or _WINDOWS_RESERVED.match(part)
        or any(ord(char) < 32 or ord(char) == 127 or char in '<>"|?*' for char in part)
        for part in parts
    ):
        raise ValueError(f"Unsafe archive path: {name!r}")
    if str(PurePosixPath(name)) != name:
        raise ValueError(f"Unsafe archive path: {name!r}")


def _check_names(names: list[str]) -> None:
    if not names or len(names) > _MAX_FILES:
        raise ValueError("Invalid archive file count.")
    for name in names:
        _validate_name(name)
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError("Duplicate or case-colliding archive paths.")
    paths = {name.casefold() for name in names}
    for name in names:
        parts = name.casefold().split("/")
        if any("/".join(parts[:index]) in paths for index in range(1, len(parts))):
            raise ValueError("Archive contains conflicting file and directory paths.")


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate manifest key.")
        result[key] = value
    return result


def create_verified_archive(destination: Path, files: Mapping[str, bytes]) -> str:
    """Create a new archive and verify its inventory; never overwrite existing files."""
    names = list(files)
    _check_names(names + [MANIFEST_NAME])
    if any(not isinstance(content, bytes) for content in files.values()):
        raise TypeError("Archive contents must be bytes.")
    if any(len(content) > _MAX_FILE_BYTES for content in files.values()):
        raise ValueError("Archive member exceeds the size limit.")
    if sum(map(len, files.values())) > _MAX_TOTAL_BYTES:
        raise ValueError("Archive exceeds the total size limit.")
    manifest = {
        "version": 1,
        "files": {name: _digest(files[name]) for name in sorted(names)},
    }
    manifest_bytes = json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8")
    destination = Path(destination)
    try:
        stream = destination.open("xb")
    except FileExistsError:
        raise FileExistsError(f"Archive already exists: {destination}") from None
    try:
        with stream, ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
            for name in sorted(names):
                archive.writestr(name, files[name])
            archive.writestr(MANIFEST_NAME, manifest_bytes)
        return verify_archive(destination)
    except (OSError, ValueError, BadZipFile, RuntimeError):
        destination.unlink(missing_ok=True)
        raise


def verify_archive(path: Path, *, expected_sha256: str | None = None) -> str:
    """Verify all bytes and paths without extracting; return the ZIP's SHA-256."""
    path = Path(path)
    if expected_sha256 is not None and not _HASH.fullmatch(expected_sha256):
        raise ValueError("Invalid expected ZIP checksum.")
    with path.open("rb") as stream:
        archive_hash = hashlib.file_digest(stream, "sha256").hexdigest()
        if expected_sha256 is not None and not hmac.compare_digest(archive_hash, expected_sha256):
            raise ValueError("ZIP checksum mismatch.")
        stream.seek(0)
        with ZipFile(stream, "r") as archive:
            infos: list[ZipInfo] = archive.infolist()
            names = [info.filename for info in infos]
            _check_names(names)
            if names.count(MANIFEST_NAME) != 1:
                raise ValueError("Missing or duplicate checksum manifest.")
            if any(
                info.is_dir()
                or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)
                or info.flag_bits & 1
                or info.file_size > _MAX_FILE_BYTES
                for info in infos
            ):
                raise ValueError("Unsupported or oversized archive member.")
            if sum(info.file_size for info in infos) > _MAX_TOTAL_BYTES:
                raise ValueError("Archive exceeds the total size limit.")
            try:
                manifest = json.loads(
                    archive.read(MANIFEST_NAME),
                    object_pairs_hook=_unique_json_object,
                )
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("Invalid checksum manifest.") from exc
            if (
                not isinstance(manifest, dict)
                or set(manifest) != {"version", "files"}
                or type(manifest["version"]) is not int
                or manifest["version"] != 1
                or not isinstance(manifest["files"], dict)
            ):
                raise ValueError("Invalid checksum manifest.")
            expected = manifest["files"]
            if set(expected) != set(names) - {MANIFEST_NAME}:
                raise ValueError("ZIP inventory does not match checksum manifest.")
            for name, digest in expected.items():
                if not isinstance(digest, str) or not _HASH.fullmatch(digest):
                    raise ValueError("Invalid member checksum.")
                if not hmac.compare_digest(_digest(archive.read(name)), digest):
                    raise ValueError(f"ZIP member checksum mismatch: {name}")
    return archive_hash
