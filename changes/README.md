# Change notes

Each pull request adds its dev-log entry here as a file of its own, instead of
editing the top of `DEVLOG.md`. Separate files keep parallel and stacked PRs
from conflicting over the same lines.

- Name the file after the change, in lower case with hyphens, for example
  `changes/legacy-route-lockdown.md`.
- Write one Markdown bullet in the `DEVLOG.md` style: a bold title, then what
  changed for a player or a developer.

`python scripts/collect_changes.py` moves every note into `DEVLOG.md`, newest
first, and deletes the files. Run it when cutting a release or when the folder
gets long; `--check` only reports what it would do.
