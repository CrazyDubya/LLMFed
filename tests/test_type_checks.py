"""The money and contract code stays under the type checker."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MONEY = ("contract_renewal_service", "contract_signing_service", "finance_service", "league_rules",
         "owner_target_service", "promoter_deal_service", "salary_calculator")


def test_money_code_is_not_excused_from_type_checks():
    excused = (ROOT / "pyproject.toml").read_text().split("Files not brought up to standard yet")[1]
    for name in MONEY:
        assert (ROOT / f"game_service/{name}.py").exists()
        assert f'"game_service.{name}"' not in excused, f"{name} must be type checked"


def test_ci_runs_the_type_checks():
    assert "run: mypy" in (ROOT / ".github/workflows/ci.yml").read_text()
