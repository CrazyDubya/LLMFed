# Dev log

Notable changes between commits. Supplement git history with a short note here when you make significant changes.

---

- **World seed:** New worlds store `world_config["seed"]` (given or drawn at creation). World creation and each game day run with `random` reseeded from (seed, "create" / "tick:<n>") under a lock, then the global state is restored (`game_service/rng.py`). The same seed gives the same starting roster, and with the same entity ids the same days. Entity ids are still random UUIDs, so separate worlds from one seed, or a replay after an in-place restore, can still drift; deterministic ids are the follow-up. Worlds without a seed tick exactly as before.

- **Tag match booking:** Keep both pairs in 2-on-2 matches, including pending bookings made with the old team numbering.

- **Manager bonds:** Return HTTP 404 instead of 400 when assigning a manager in a missing world, with HTTP regression coverage.

- **Live feed:** Send Web UI heartbeats every 25 seconds and clear their timers on disconnect and cleanup; add fake-timer hook regression tests.

- **Analytics:** Scope wrestler and federation analytics to the requested world and return 404 for missing or out-of-world IDs.

- **Shows Hub:** Authenticate show listing and auto-ticker controls, and display API failures instead of misleading empty or stopped states.

- **Federation momentum:** Batch daily show, contract and wrestler reads across federations while preserving first-show selection and de-duplicated roster morale.

- **Snapshot restore:** Preserve all world-owned tables, scope child rows through their parents, and restore in foreign-key dependency order without silently swallowing serialization errors.

- **Locker room dynamics:** Batch roster stats in one query per federation, preserving missing-row skips and first-returned stats for duplicate rows.

- **Engine debug endpoint:** Inspect database tables through an async connection so debug mode returns the schema and engine state instead of HTTP 500.

- **Weekly conditioning:** Batch active-wrestler stats and recent match counts per world; retain standalone conditioning lookups. Added constant-query regression coverage and a seeded 28-day parity benchmark (`scripts/benchmark_weekly_conditioning.py`).

- **Daily social posts:** Load gimmicks, backstories, active contracts and federations once per daily tick, on the first post, instead of per posting wrestler; post content and RNG order are unchanged.

- **Friday persona tick:** Batch persona reads for each world while preserving lazy backstory creation and the order of life-event effects and collision rolls.

- **Double elimination (#68):** Added explicit winner/loser destination slots, deterministic winners/losers topology, loss-free bye propagation, dependency-based readiness, and a conditional reset final. Existing single-elimination progression is unchanged. Policy and compatibility details are in `docs/TOURNAMENTS.md`.

- **Root reorg:** Moved long-form docs to `docs/` (ANALYSIS, USAGE_GUIDE, ENHANCEMENT_PROPOSAL, codebase, security, implementation summaries, etc.) and demo/helper scripts to `scripts/` (demo.py, demo_multi.py, activate_env.sh). Updated README, AGENTS.md, and in-repo links accordingly.

- **Project review cleanup:** Added AGENTS.md (layout and run commands), DEVLOG.md, Pydantic v2 fix, pyproject.toml for editable install, engine DB session per tick, README frontend clarification.

- **Documentation consolidation:** Added `docs/STATUS.md` as the current source of truth for known limitations and priorities, clarified the two frontend surfaces, and labeled older audits, implementation summaries, and proposals as historical or aspirational.
