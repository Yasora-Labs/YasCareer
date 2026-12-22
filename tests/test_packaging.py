"""Release-hygiene tests: licence ships, internal workflow files never do (YC-AUD-001/002)."""

from __future__ import annotations

import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
INTERNAL = ["AGENTS.md", "CLAUDE_PROMPT.md", "PROJECT_STATUS.md"]
pytestmark = pytest.mark.skipif(shutil.which("uv") is None, reason="uv not installed")


def test_license_is_real_mit() -> None:
    text = (ROOT / "LICENSE").read_text()
    assert text.startswith("MIT License") and "PROPOSED" not in text
    assert not (ROOT / "LICENSE.proposed").exists()


def test_excludes_file_matches_internal_list() -> None:
    listed = (ROOT / "scripts" / "public-excludes.txt").read_text().split()
    assert set(INTERNAL) <= set(listed)


def test_sdist_and_wheel_contents(tmp_path: Path) -> None:
    subprocess.run(["uv", "build", "-o", str(tmp_path)], cwd=ROOT, check=True, capture_output=True)
    sdist = next(tmp_path.glob("*.tar.gz"))
    wheel = next(tmp_path.glob("*.whl"))
    with tarfile.open(sdist) as t:
        names = [n.split("/", 1)[-1] for n in t.getnames()]
    assert "LICENSE" in names
    for f in INTERNAL:
        assert f not in names
    with zipfile.ZipFile(wheel) as z:
        assert any(n.endswith("licenses/LICENSE") for n in z.namelist())
        assert not any(Path(n).name in INTERNAL for n in z.namelist())


def test_sbom_has_no_local_user_paths() -> None:
    sbom = (ROOT / "docs" / "audit" / "sbom.cdx.json").read_text()
    assert "/Users/" not in sbom


def test_make_public_candidate_excludes_internal_files(tmp_path: Path) -> None:
    out = tmp_path / "candidate"
    subprocess.run(
        ["bash", "scripts/make_public_candidate.sh", str(out)],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    assert (out / "LICENSE").exists()
    for f in INTERNAL:
        assert not (out / f).exists()
