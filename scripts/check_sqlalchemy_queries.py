#!/usr/bin/env python3
"""AST guard that fails if legacy SQLAlchemy 1.x `.query()` calls or
`sqlalchemy.future` imports appear in production packages.

Production packages are read from `pyproject.toml` (`[tool.setuptools.packages.find].include`).
"""

from __future__ import annotations

import ast
import pathlib
import re
import sys
from dataclasses import dataclass

try:
    import tomllib  # type: ignore[import-not-found]
except ModuleNotFoundError:  # Python 3.10
    tomllib = None  # type: ignore[assignment]

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Violation:
    path: str
    lineno: int
    kind: str
    detail: str


def load_production_packages(pyproject_path: pathlib.Path | None = None) -> list[str]:
    """Read production package names from pyproject.toml."""
    path = pyproject_path or (REPO_ROOT / "pyproject.toml")
    if tomllib is not None:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
        packages = (
            data.get("tool", {})
            .get("setuptools", {})
            .get("packages", {})
            .get("find", {})
            .get("include", [])
        )
    else:
        text = path.read_text(encoding="utf-8")
        section_match = re.search(
            r"^\[tool\.setuptools\.packages\.find\]\s*$(.*?)(?=^\[|\Z)",
            text,
            re.MULTILINE | re.DOTALL,
        )
        section_text = section_match.group(1) if section_match else ""
        match = re.search(r"^\s*include\s*=\s*(\[[^\]]*\])", section_text, re.MULTILINE)
        packages = ast.literal_eval(match.group(1)) if match else []
    if not packages:
        raise RuntimeError(f"No production packages found in {path}")
    return list(packages)


def scan_source(source: str, filename: str = "<string>") -> list[Violation]:
    """Scan Python source code for legacy SQLAlchemy `.query()` calls and `sqlalchemy.future` imports."""
    tree = ast.parse(source, filename=filename)
    violations: list[Violation] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "query"
        ):
            violations.append(
                Violation(
                    path=filename,
                    lineno=node.lineno,
                    kind="legacy_query",
                    detail=f"Legacy `.query()` call: `{ast.unparse(node.func)}(...)`",
                )
            )
        elif isinstance(node, ast.ImportFrom) and node.module and (
            node.module == "sqlalchemy.future" or node.module.startswith("sqlalchemy.future.")
        ):
            violations.append(
                Violation(
                    path=filename,
                    lineno=node.lineno,
                    kind="sqlalchemy_future_import",
                    detail=f"Deprecated import from `{node.module}`; import from `sqlalchemy` instead",
                )
            )
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "sqlalchemy.future" or alias.name.startswith("sqlalchemy.future."):
                    violations.append(
                        Violation(
                            path=filename,
                            lineno=node.lineno,
                            kind="sqlalchemy_future_import",
                            detail=f"Deprecated import `{alias.name}`; import from `sqlalchemy` instead",
                        )
                    )
    violations.sort(key=lambda v: (v.path, v.lineno, v.kind))
    return violations


def scan_packages(root: pathlib.Path | None = None, packages: list[str] | None = None) -> list[Violation]:
    """Scan all Python files under the configured production packages."""
    base = root or REPO_ROOT
    pkgs = packages if packages is not None else load_production_packages(base / "pyproject.toml")
    violations: list[Violation] = []
    for pkg in pkgs:
        pkg_dir = base / pkg
        if not pkg_dir.exists():
            continue
        for py_file in sorted(pkg_dir.rglob("*.py")):
            rel_path = str(py_file.relative_to(base))
            source = py_file.read_text(encoding="utf-8")
            violations.extend(scan_source(source, filename=rel_path))
    return violations


def main(argv: list[str] | None = None) -> int:
    _ = argv
    violations = scan_packages()
    if violations:
        for v in violations:
            print(f"{v.path}:{v.lineno}: [{v.kind}] {v.detail}", file=sys.stderr)
        print(
            f"\nFound {len(violations)} legacy SQLAlchemy violation(s) in production packages.",
            file=sys.stderr,
        )
        return 1
    print("SQLAlchemy 2.0 AST check passed: 0 legacy .query() calls or sqlalchemy.future imports.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
