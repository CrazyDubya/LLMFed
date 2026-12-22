"""The shared route helpers map domain errors the way the old per-file helpers did."""

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from api_gateway.routes._common import rollback_value_error, run_route_action


def test_not_found_maps_to_404_and_rolls_back():
    db = MagicMock()
    exc = rollback_value_error(db, ValueError("Trainee not found"))
    assert isinstance(exc, HTTPException)
    assert exc.status_code == 404
    assert exc.detail == "Trainee not found"
    db.rollback.assert_called_once()


def test_other_errors_map_to_409():
    db = MagicMock()
    exc = rollback_value_error(db, ValueError("The school is already open"))
    assert exc.status_code == 409


def test_run_route_action_commits_then_renders_view():
    db = MagicMock()
    calls = []
    result = run_route_action(
        db, lambda: calls.append("action"), view=lambda: {"ok": True}, rollback_after_view=True,
    )
    assert result == {"ok": True}
    assert calls == ["action"]
    db.commit.assert_called_once()
    db.rollback.assert_called_once()  # the view's fresh reads are not saved


def test_run_route_action_failure_skips_commit_and_view():
    db = MagicMock()
    view = MagicMock()

    def boom():
        raise ValueError("Wrestler not found")

    with pytest.raises(HTTPException) as info:
        run_route_action(db, boom, view=view)
    assert info.value.status_code == 404
    db.commit.assert_not_called()
    view.assert_not_called()
