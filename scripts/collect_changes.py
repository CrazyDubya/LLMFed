"""Move the change notes in changes/ to the top of DEVLOG.md.

Each note is one Markdown bullet in a file of its own (see changes/README.md).
Notes are added newest first by git commit time, falling back to file name.

    python scripts/collect_changes.py           # move the notes and delete the files
    python scripts/collect_changes.py --check   # list the notes, change nothing
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARKER = "\n---\n"


def _added_at(path: Path) -> int:
    """Unix time of the commit that added ``path``, or 0 when it isn't committed."""
    try:
        out = subprocess.run(
            ["git", "log", "--diff-filter=A", "--format=%ct", "-1", "--", str(path)],
            cwd=path.parent, capture_output=True, text=True, check=False,
        ).stdout.strip()
    except OSError:
        return 0
    return int(out) if out.isdigit() else 0


def notes(changes_dir: Path) -> list[Path]:
    files = [p for p in changes_dir.glob("*.md") if p.name.lower() != "readme.md"]
    # Newest first; uncommitted notes count as newest.
    return sorted(files, key=lambda p: (_added_at(p) or sys.maxsize, p.name), reverse=True)


def collect(root: Path = ROOT, check: bool = False) -> list[Path]:
    changes_dir = root / "changes"
    devlog = root / "DEVLOG.md"
    found = notes(changes_dir) if changes_dir.is_dir() else []
    bad = [p for p in found if not p.read_text().strip().startswith("- ")]
    if bad:
        raise SystemExit("Not a Markdown bullet: " + ", ".join(p.name for p in bad))
    if check or not found:
        return found
    text = devlog.read_text()
    at = text.find(MARKER)
    if at < 0:
        raise SystemExit(f"{devlog} has no '---' line to add notes under")
    at += len(MARKER)
    block = "".join("\n" + p.read_text().strip() + "\n" for p in found)
    rest = text[at:].lstrip("\n")
    devlog.write_text(text[:at] + block + "\n" + rest)
    for p in found:
        p.unlink()
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="list the notes and change nothing")
    args = parser.parse_args()
    found = collect(check=args.check)
    verb = "Would move" if args.check else "Moved"
    print(f"{verb} {len(found)} note(s) into DEVLOG.md")
    for p in found:
        print(f"  {p.name}")


if __name__ == "__main__":
    main()
