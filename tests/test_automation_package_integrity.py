import hashlib
import json
import stat
from zipfile import ZipFile, ZipInfo

import pytest

from agent_platform.services.automation_package_integrity import (
    MANIFEST_NAME,
    create_verified_archive,
    verify_archive,
)


def test_archive_reopens_and_verifies_every_member(tmp_path):
    target = tmp_path / "plan.zip"
    checksum = create_verified_archive(target, {"automation-plan.md": b"plan", "src/a.py": b"pass\n"})
    assert checksum == hashlib.sha256(target.read_bytes()).hexdigest()
    assert verify_archive(target, expected_sha256=checksum) == checksum
    with ZipFile(target) as archive:
        manifest = json.loads(archive.read(MANIFEST_NAME))
        assert set(manifest["files"]) == {"automation-plan.md", "src/a.py"}
    with pytest.raises(FileExistsError):
        create_verified_archive(target, {"other": b"data"})
    assert verify_archive(target) == checksum


@pytest.mark.parametrize("name", ["../a", "/a", "C:/a", "a\\b", "a//b", "a/../b", "CON.txt", "a./b", "a?.py"])
def test_unsafe_paths_are_rejected(tmp_path, name):
    with pytest.raises(ValueError, match="Unsafe"):
        create_verified_archive(tmp_path / "plan.zip", {name: b"x"})
    assert not (tmp_path / "plan.zip").exists()


@pytest.mark.parametrize("names", [
    ["A.py", "a.py"],
    ["src", "src/a.py"],
    ["sha256-manifest.json"],
])
def test_ambiguous_paths_are_rejected(tmp_path, names):
    with pytest.raises(ValueError):
        create_verified_archive(tmp_path / "plan.zip", {name: b"x" for name in names})


def test_rejects_modified_member_and_extra_file(tmp_path):
    target = tmp_path / "tampered.zip"
    manifest = {"version": 1, "files": {"a": hashlib.sha256(b"original").hexdigest()}}
    with ZipFile(target, "w") as archive:
        archive.writestr("a", b"modified")
        archive.writestr(MANIFEST_NAME, json.dumps(manifest))
    with pytest.raises(ValueError, match="member checksum mismatch"):
        verify_archive(target)
    with ZipFile(target, "a") as archive:
        archive.writestr("unexpected", b"x")
    with pytest.raises(ValueError, match="inventory"):
        verify_archive(target)


def test_rejects_zip_checksum_mismatch_and_duplicate_manifest_keys(tmp_path):
    target = tmp_path / "bad.zip"
    with ZipFile(target, "w") as archive:
        archive.writestr("a", b"x")
        archive.writestr(MANIFEST_NAME, '{"version":1,"version":1,"files":{}}')
    with pytest.raises(ValueError, match="ZIP checksum mismatch"):
        verify_archive(target, expected_sha256="0" * 64)
    with pytest.raises(ValueError, match="Duplicate manifest key"):
        verify_archive(target)


def test_rejects_symlink_member(tmp_path):
    target = tmp_path / "symlink.zip"
    info = ZipInfo("link")
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    manifest = {"version": 1, "files": {"link": hashlib.sha256(b"target").hexdigest()}}
    with ZipFile(target, "w") as archive:
        archive.writestr(info, b"target")
        archive.writestr(MANIFEST_NAME, json.dumps(manifest))
    with pytest.raises(ValueError, match="Unsupported"):
        verify_archive(target)
