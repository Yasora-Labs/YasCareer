"""Baseline smoke test for M0."""

from yascareer import __version__


def test_version_defined() -> None:
    assert __version__ == "0.2.0"
