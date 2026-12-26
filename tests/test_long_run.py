"""The long-run balance script samples a world and names what drifted."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "long_run.py"


@pytest.fixture(scope="module")
def long_run():
    spec = importlib.util.spec_from_file_location("long_run", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_short_run_is_seeded_and_sampled(long_run):
    first, second = long_run.play(5, 9), long_run.play(5, 9)

    assert [r["date"] for r in first["samples"]] == ["2026-01-01", "2026-01-10"]
    assert first["samples"] == second["samples"]
    assert first["samples"][-1]["wrestlers"] > 0


def test_a_number_outside_its_limits_is_named(long_run):
    row = {key: low for key, (low, _high) in long_run.LIMITS.items()}
    assert long_run.problems(row) == []

    row["popularity_mean"] = 99
    assert long_run.problems(row) == ["popularity_mean ended at 99, outside 25 to 85"]


def test_the_table_shows_the_start_each_year_and_the_end(long_run):
    keys = ["date", *long_run.LIMITS]
    rows = [dict.fromkeys(keys, i) for i in range(16)]  # 15 four-week steps
    lines = long_run.table([{"seed": 7, "samples": rows}]).splitlines()
    assert [line.split("|")[2].strip() for line in lines[2:]] == ["0", "13", "15"]
