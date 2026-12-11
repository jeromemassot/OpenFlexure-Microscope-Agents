"""Shared pytest fixtures ensuring test captures are isolated and automatically cleaned up."""

import shutil
from pathlib import Path

import pytest

import openflexure_agent.config as cfg_mod


def _prune_empty_dirs(root: Path) -> None:
    """Remove empty subdirectories bottom-up, and remove root itself if empty."""
    if not root.exists():
        return
    for subdir in sorted(root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if subdir.is_dir():
            try:
                if not any(subdir.iterdir()):
                    subdir.rmdir()
            except OSError:
                pass
    try:
        if not any(root.iterdir()):
            root.rmdir()
    except OSError:
        pass


@pytest.fixture(autouse=True)
def isolate_and_cleanup_test_captures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Redirect captures during every test to a temporary folder and erase them afterward."""
    test_captures_dir = tmp_path / "test_captures"
    monkeypatch.setenv("OPENFLEXURE_DEFAULT_CAPTURE_DIR", str(test_captures_dir))
    monkeypatch.setenv("OPENFLEXURE_SAVE_ON_MICROSCOPE", "false")
    cfg_mod.get_settings.cache_clear()

    try:
        yield test_captures_dir
    finally:
        if test_captures_dir.exists():
            shutil.rmtree(test_captures_dir, ignore_errors=True)
        _prune_empty_dirs(test_captures_dir)
        cfg_mod.get_settings.cache_clear()
