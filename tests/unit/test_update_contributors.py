"""Offline coverage for the weekly README contributors gallery update."""

import importlib.util
from pathlib import Path
from unittest.mock import Mock, call, mock_open

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / ".github/scripts/update_contributors.py"
START = "<!-- contributors-gallery:start -->"
END = "<!-- contributors-gallery:end -->"


@pytest.fixture
def gallery(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    spec = importlib.util.spec_from_file_location("update_contributors", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_bot_logins(gallery):
    for login in ("github-actions[bot]", "dependabot[bot]", "custom[BOT]"):
        assert gallery.is_bot(login)
    assert not gallery.is_bot("robotics-dev")


def test_authors_ranked_across_pages_without_bots(gallery, monkeypatch):
    alice = {"author": {"login": "alice"}}
    bob = {"author": {"login": "bob"}}
    first = [alice, bob, {"author": None}, {}] + [{"author": {"login": "ci[bot]"}}] * 96
    api = Mock(side_effect=[first, [bob]])
    monkeypatch.setattr(gallery, "api_get", api)

    assert gallery.fetch_commit_authors() == ["bob", "alice"]
    endpoint = f"/repos/{gallery.REPO}/commits?per_page=100"
    assert api.call_args_list == [
        call(f"{endpoint}&page=1"),
        call(f"{endpoint}&page=2"),
    ]


def test_table_wraps_rows_and_handles_no_authors(gallery, monkeypatch):
    monkeypatch.setattr(gallery, "COLUMNS", 2)
    block = gallery.render_table(["alice", "bob", "carol"])
    assert block.startswith(START) and block.endswith(END)
    _, first, second = block.split("<tr>")
    assert first.count("<td ") == 2
    assert second.count("<td ") == 1
    assert 'href="https://github.com/carol"' in second
    assert 'alt="carol"' in second
    assert "<tr></tr>" in gallery.render_table([])


@pytest.mark.parametrize(
    "start, end",
    [
        (START, END),
        ("<!-- readme: contributors -start -->", "<!-- readme: contributors -end -->"),
    ],
)
def test_replace_gallery_preserves_surrounding_text(gallery, start, end):
    source = f"Intro\n{start}\nold table\n{end}\nFooter\n"
    block = gallery.render_table(["alice"])
    assert gallery.replace_gallery(source, block) == f"Intro\n{block}\nFooter\n"


def test_missing_markers_stop_update(gallery):
    with pytest.raises(SystemExit, match="missing contributors-gallery markers"):
        gallery.replace_gallery("Intro\nFooter", "new table")


def test_main_does_not_rewrite_current_gallery(gallery, monkeypatch):
    api = Mock(return_value=[{"author": {"login": "alice"}}])
    monkeypatch.setattr(gallery, "api_get", api)
    readme = mock_open(read_data=gallery.render_table(["alice"]))
    monkeypatch.setattr(gallery, "open", readme, raising=False)

    assert gallery.main() == 0
    api.assert_called_once()
    readme.assert_called_once_with(gallery.README_PATH, encoding="utf-8")
    readme.return_value.write.assert_not_called()
