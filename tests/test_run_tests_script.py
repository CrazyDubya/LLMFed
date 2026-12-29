"""The grouped test runner must put every test file in exactly one group."""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _group(n, of, tmp_path):
    """The files the script hands pytest for one group, caught by a stand-in ``python``."""
    fake = tmp_path / "python"
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    fake.chmod(0o755)
    out = subprocess.run([str(ROOT / "scripts/run_tests.sh"), f"{n}/{of}"], capture_output=True, text=True,
                         env={"PATH": f"{tmp_path}:/usr/bin:/bin"}, check=True).stdout
    return re.findall(r"^tests/test_\w+\.py$", out, re.M)


def test_every_file_is_in_exactly_one_group(tmp_path):
    dealt = [f for n in range(1, 5) for f in _group(n, 4, tmp_path)]
    assert sorted(dealt) == sorted(f"tests/{p.name}" for p in (ROOT / "tests").glob("test_*.py"))


def test_ci_runs_all_the_groups():
    ci = (ROOT / ".github/workflows/ci.yml").read_text()
    assert "group: [1, 2, 3, 4]" in ci and "scripts/run_tests.sh ${{ matrix.group }}/4" in ci


def test_a_group_that_does_not_exist_is_refused():
    out = subprocess.run([str(ROOT / "scripts/run_tests.sh"), "5/4"], capture_output=True, text=True)
    assert out.returncode == 2 and "usage" in out.stderr
