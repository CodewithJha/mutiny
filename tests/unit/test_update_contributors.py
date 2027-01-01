"""Offline tests for the contributors-gallery updater script."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".github" / "scripts" / "update_contributors.py"


def _load(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    spec = importlib.util.spec_from_file_location("update_contributors", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "README_PATH", str(tmp_path / "README.md"))
    return module


def _commit(login: str | None) -> dict:
    return {"author": {"login": login} if login is not None else None}


def test_is_bot_matches_bot_suffix_and_known_bots(monkeypatch, tmp_path):
    script = _load(monkeypatch, tmp_path)
    for login in ("dependabot[bot]", "github-actions[bot]", "Renovate[bot]", "译[BOT]"):
        assert script.is_bot(login), login
    for login in ("alice", "bob", "bot-user", "octocat"):
        assert not script.is_bot(login), login


def test_fetch_commit_authors_paginates_and_filters_bots(monkeypatch, tmp_path):
    script = _load(monkeypatch, tmp_path)
    pages = []
    for login in ["alice"] * 60 + ["dependabot[bot]"] * 30 + ["bob"] * 10:
        pages.append(_commit(login))
    second = [_commit("alice"), _commit("charlie"), _commit(None), _commit("github-actions[bot]")]
    calls = []

    def fake_api_get(path: str):
        calls.append(path)
        return pages if path.endswith("page=1") else second

    monkeypatch.setattr(script, "api_get", fake_api_get)
    assert script.fetch_commit_authors() == ["alice", "bob", "charlie"]
    assert len(calls) == 2
    assert "page=1" in calls[0] and "page=2" in calls[1]


def test_render_table_splits_columns_and_handles_empty_list(monkeypatch, tmp_path):
    script = _load(monkeypatch, tmp_path)
    monkeypatch.setattr(script, "COLUMNS", 2)
    table = script.render_table(["alice", "bob", "charlie"])
    assert table.count("<tr>") == 2
    assert '<sub><b>alice</b></sub>' in table
    assert '<sub><b>bob</b></sub>' in table
    assert '<sub><b>charlie</b></sub>' in table
    assert "https://github.com/alice.png?size=100" in table
    assert table.startswith(script.START) and table.endswith(script.END)

    empty = script.render_table([])
    assert "<tr></tr>" in empty
    assert "<td" not in empty


def test_replace_gallery_handles_marked_legacy_and_missing(monkeypatch, tmp_path):
    script = _load(monkeypatch, tmp_path)
    block = script.START + "\nNEW\n" + script.END
    marked = "before\n" + script.START + "\nOLD\n" + script.END + "\nafter"
    assert script.replace_gallery(marked, block) == "before\n" + block + "\nafter"

    legacy = "before\n<!-- readme: contributors -start -->\nOLD\n<!-- readme: contributors -end -->\nafter"
    assert script.replace_gallery(legacy, block) == "before\n" + block + "\nafter"

    with pytest.raises(SystemExit, match="missing contributors-gallery markers"):
        script.replace_gallery("no markers here", block)


def test_main_leaves_readme_unchanged_when_gallery_matches(monkeypatch, tmp_path, capsys):
    script = _load(monkeypatch, tmp_path)
    logins = ["alice", "bob"]
    monkeypatch.setattr(script, "fetch_commit_authors", lambda: logins)
    readme = tmp_path / "README.md"
    readme.write_text(script.render_table(logins), encoding="utf-8")

    assert script.main() == 0
    assert readme.read_text(encoding="utf-8") == script.render_table(logins)
    assert "already up to date: alice, bob" in capsys.readouterr().out


def test_main_updates_readme_and_handles_no_authors(monkeypatch, tmp_path, capsys):
    script = _load(monkeypatch, tmp_path)
    readme = tmp_path / "README.md"
    readme.write_text("before\n" + script.START + "\nOLD\n" + script.END + "\nafter", encoding="utf-8")
    monkeypatch.setattr(script, "fetch_commit_authors", lambda: ["alice"])

    assert script.main() == 0
    assert '<sub><b>alice</b></sub>' in readme.read_text(encoding="utf-8")
    assert "Updated README contributors: alice" in capsys.readouterr().out

    before = readme.read_text(encoding="utf-8")
    monkeypatch.setattr(script, "fetch_commit_authors", lambda: [])
    assert script.main() == 0
    assert readme.read_text(encoding="utf-8") == before
    assert "No commit authors found" in capsys.readouterr().err
