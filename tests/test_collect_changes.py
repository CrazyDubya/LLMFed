"""scripts/collect_changes.py moves change notes into DEVLOG.md."""
import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "collect_changes", Path(__file__).resolve().parent.parent / "scripts" / "collect_changes.py",
)
collect_changes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(collect_changes)

HEADER = "# Dev log\n\nIntro.\n\n---\n\n- **Older:** already here.\n"


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "changes").mkdir()
    (tmp_path / "changes" / "README.md").write_text("# Change notes\n")
    (tmp_path / "DEVLOG.md").write_text(HEADER)
    return tmp_path


def test_notes_go_under_the_marker_and_files_are_removed(repo):
    (repo / "changes" / "alpha.md").write_text("- **Alpha:** first.\n")
    (repo / "changes" / "beta.md").write_text("- **Beta:** second.\n")

    moved = collect_changes.collect(repo)

    assert sorted(p.name for p in moved) == ["alpha.md", "beta.md"]
    text = (repo / "DEVLOG.md").read_text()
    assert text.startswith("# Dev log\n\nIntro.\n\n---\n\n- **")
    assert text.index("**Older:**") > text.index("**Alpha:**")
    assert text.index("**Older:**") > text.index("**Beta:**")
    assert "\n\n\n" not in text
    assert sorted(p.name for p in (repo / "changes").iterdir()) == ["README.md"]


def test_check_changes_nothing(repo):
    (repo / "changes" / "alpha.md").write_text("- **Alpha:** first.\n")
    assert [p.name for p in collect_changes.collect(repo, check=True)] == ["alpha.md"]
    assert (repo / "DEVLOG.md").read_text() == HEADER
    assert (repo / "changes" / "alpha.md").exists()


def test_a_note_that_is_not_a_bullet_is_refused(repo):
    (repo / "changes" / "loose.md").write_text("Just a sentence.\n")
    with pytest.raises(SystemExit, match="loose.md"):
        collect_changes.collect(repo)
    assert (repo / "DEVLOG.md").read_text() == HEADER


def test_nothing_to_move(repo):
    assert collect_changes.collect(repo) == []
    assert (repo / "DEVLOG.md").read_text() == HEADER


def test_every_note_in_the_repo_is_a_bullet():
    root = Path(__file__).resolve().parent.parent
    collect_changes.collect(root, check=True)
