"""Tests for the user-managed prompts/ library (kudos/core/prompts.py)."""

from __future__ import annotations

import pytest

from kudos.core import prompts as prompts_module
from kudos.core.prompts import (
    SavedPrompt,
    delete_prompt,
    list_prompts,
    load_prompt,
    save_prompt,
)


@pytest.fixture()
def library(tmp_path, monkeypatch):
    """Point the library at a temporary directory for each test."""
    monkeypatch.setattr(prompts_module, "PROMPTS_DIR", tmp_path / "prompts")
    return tmp_path / "prompts"


def test_list_prompts_missing_directory_returns_empty(tmp_path):
    assert list_prompts(tmp_path / "nope") == []


def test_save_then_list(library):
    assert list_prompts() == []
    save_prompt("Tea Expert", "You are a tea expert.")
    save_prompt("Pirate", "Arr, ye be a pirate.")
    listed = list_prompts()
    assert [prompt.name for prompt in listed] == ["Pirate", "Tea Expert"]
    assert all(isinstance(prompt, SavedPrompt) for prompt in listed)


def test_save_is_atomic_and_readable(library):
    saved = save_prompt("  My Prompt  ", "  Be brief.  ")
    assert saved.name == "My Prompt"
    assert saved.content == "Be brief."
    path = library / "My Prompt.md"
    assert path.exists()
    assert path.read_text(encoding="utf-8").strip() == "Be brief."
    # No leftover temp files.
    assert list(library.glob("*.tmp")) == []


def test_save_rejects_empty_name_or_text(library):
    with pytest.raises(ValueError):
        save_prompt("   ", "content")
    with pytest.raises(ValueError):
        save_prompt("Name", "   ")


def test_save_name_cannot_escape_directory(library):
    saved = save_prompt("../../etc/passwd", "content")
    assert "/" not in saved.name
    assert (library / f"{saved.name}.md").exists()


def test_load_prompt(library):
    save_prompt("Tea Expert", "You are a tea expert.")
    loaded = load_prompt("Tea Expert")
    assert loaded == SavedPrompt("Tea Expert", "You are a tea expert.")


def test_load_missing_prompt_raises(library):
    with pytest.raises((FileNotFoundError, ValueError)):
        load_prompt("Does not exist")


def test_delete_prompt(library):
    save_prompt("Tea Expert", "content")
    assert delete_prompt("Tea Expert") is True
    assert list_prompts() == []
    assert delete_prompt("Tea Expert") is False


def test_empty_files_are_skipped(library):
    library.mkdir(parents=True)
    (library / "Empty.md").write_text("   \n", encoding="utf-8")
    save_prompt("Real", "content")
    assert [prompt.name for prompt in list_prompts()] == ["Real"]