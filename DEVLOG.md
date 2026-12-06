# Dev log

Notable changes between commits. Supplement git history with a short note here when you make significant changes.

---

- **Richer dirt sheet and the social feed:** The weekly dirt sheet (The Ringside Ledger) now draws from what happened backstage that week: requests a booker turned down, who has the most creative pull in each federation (creative influence 60 and up, or a locker-room leader), contracts ending within 30 game days, and wrestlers who traded posts at each other online. It picks up to six items, and a world gets at most one dirt sheet per six game days. New `GET /game/worlds/{id}/social` lists the world's social posts newest first, paged (`page`, `page_size` up to 50), filtered by `federation_id`, `wrestler_id` or `post_type` (kayfabe, shoot, worked_shoot, personal). Each post names its wrestler and target; engagement numbers are shown only on the caller's own wrestler's posts (and to admins).

- **Fan reviews, fan mail and fictional outlets:** After each show with audience numbers, a "What the fans thought of {show}" article gives one reaction per fan type (casual, hardcore, family, smart, lapsed) from that show's satisfaction and population changes, from templates or one `fan_review` LLM call when the world allows it (category `fan_review`, show and federation ids in `related_entities`). NPC weekly shows stop at six reviews per world per seven game days; PPVs and player-run federations' shows are always reviewed. Player wrestlers get a few `fan_mail` lines from fans of their alignment after a PPV match, a title match or a 4-star match. Generated news now names fictional outlets only (`news_service.OUTLETS`). `GET /game/worlds/{id}/news` gains `category` and `entity_id` filters, leaves fan mail out unless asked, caps `limit` at 200, and returns `related_entities`.

- **Commentary in the show viewer:** Opening a match's Highlights or Full Play-by-Play now shows who's on the call, the booth's intro, each called spot's lines under it (play-by-play and color in different colors), and the recap. Highlights also include the finish when the booth called it, even if it wasn't a highlight spot. A Commentary checkbox turns the booth off and on for that match. Matches without commentary show as before.

- **Commentary in the play-by-play:** `GET /game/matches/{id}/play-by-play` now returns `commentary` (team, intro, lines, recap) and gives each spot an `index`, its position in the full log, so lines still line up with `highlights_only=true`. A match the booth hasn't called yet is called on that first view, from templates only, so opening a match never spends a world's LLM budget. If the booth fails, the play-by-play still loads with `commentary: null`.

- **Commentary booth (service):** Each federation gets a fictional two-person announce team (play-by-play and a color commentator who leans heel or face), made from its own seeded generator on first use and stored in the new `game_federations.commentary_team` column. A completed match's highlight spots (tier 2 and up, at most 12, finishers and the finish always kept; count-outs and DQs are called on the last spot) get booth lines stored once in the new `matches.commentary` column, with an intro that names the title, a live storyline between the two and how they last met, and a one-line recap. Lines come from templates unless the world allows the `commentary` LLM feature, which makes one call per match; reply lines for unknown spots or speakers are dropped and any spot the reply misses keeps its template line. PPV and title matches are called as the show runs; other matches are called when first viewed (next PR). `ensure_commentary` writes once even with simultaneous viewers. Migration `a4c7e2f19b83`.

- **Creative tab in the web UI:** Promoters get a Creative tab (loaded only when opened) showing the federation's identity and long-term goal (editable), drift warnings, the push-tier board with a tier picker on each wrestler and on anyone not yet placed, each title's line of up to three next challengers (add, move up, remove; the champion isn't offered), planned feuds grouped by upcoming PPV (plan, ink, drop), and the plan's change log. Redrafting the plan takes a second press. A promoter short of the minimum roster is told how many more to sign. The card builder shows "Plan says next challenger: X" when a title match's championship has someone lined up.

- **Creative plan for player promoters:** Player-run federations now get a booking vision (identity, long-term goal, push tiers, title pipelines, planned feuds) when they're created, or on their first plan read for older worlds; it is redrafted once the roster reaches four, new signings are penciled in at midcard and departures dropped, and each draft shows as a `[CREATIVE]` feed line. New routes: `GET /game/federations/{id}/vision` (owner only; tiers with expected popularity and a drift warning when a wrestler is far above or below theirs, title pipelines, planned feuds by upcoming PPV, adaptation log), `PUT .../vision` to edit identity, goal, tiers, trajectories, title challengers (up to three) and planned feuds (rejected edits return 422 with a plain reason), `POST .../vision/regenerate`, and `GET .../identity` for other players in the world. A granted title-shot request now puts the wrestler first in line for that title. NPC drift thresholds moved into `lifecycle_constants.py` unchanged.

- **LLM booker picks finishes:** When a world's LLM policy allows `match_finish` (key moments or full), NPC booking asks `booker_decide_finish` for the winner and finish of storyline matches and title matches (weekly main event, granted title shots, PPV singles title matches). The reply's names are mapped back to wrestler ids; an unknown name, a failed call or the LLM being off keeps the rule-based pick, and no extra randomness is used when it's off. Title matches never end by DQ or count-out, gimmick matches keep their fixed finish, and the booker's reasoning goes in the segment's notes. Matches with a player wrestler, more than two wrestlers, or names one contains the other are left to the rules.

- **Locker Room in the web UI:** Promoters get a Locker Room tab with a badge for waiting requests; each request reads as a plain sentence with Grant, Deny and Later buttons and an optional note, and recently answered requests show their outcome. Wrestler players get a My requests panel that shows what they asked for and the booker's answer, with buttons to ask for a match or issue an open challenge. The live feed puts booker answers and requests first in each day and highlights them; the daily tick now reports every denial and expiry as a `[BOOKER]` line.

- **Locker Room routes:** `GET /game/federations/{id}/intents?status=` lists a federation's wrestler requests with a pending count (its promoter only). `POST /game/intents/{id}/resolve` takes `grant`, `deny` or `defer` with an optional note (the federation's promoter only; defer keeps it pending and counts the deferral). `GET /game/wrestlers/{id}/intents` shows a wrestler's own requests to that wrestler's player and to their promoter.

- **Booker answers wrestler requests:** NPC-run federations now answer pending requests each day with a rule-based score (push tier, popularity, backstage politics, title pipeline, and the target's standing); player-run federations leave them for the promoter. Granted feuds and alliances start a storyline at once. Granted matches, challenges and title shots are booked on the next weekly show (at most two per show; title shots against the champion, late on the card). Denials cost morale (more for big egos and politicians), unanswered requests cost a little, and every answer goes into the wrestler's history. Player wrestlers' `request_match` and `open_challenge` now file requests too; NPC bookers still always find them a spot. The old `world_config["pending_match_requests"]` queue is read once and converted, then removed.

- **Wrestler requests (intents):** New `wrestler_intents` table (with migration) records what a wrestler asks the booker for: a match, a challenge, a title shot, a feud or an alliance. Character agency actions that ask for something (`demand_title_shot`, `issue_open_challenge`, `demand_stipulation_match`, `challenge_someone_above`, `call_out_specific_rival`, `form_alliance`) now create a pending request through `game_service/intent_service.py`; flavor actions keep their stat effects only. Caps: one open request per wrestler and five new requests per federation per week. Pending requests expire after 14 game days. Nothing answers requests yet; booker resolution comes next. Works with the LLM on or off.

- **World seed:** New worlds store `world_config["seed"]` (given or drawn at creation). World creation and each game day run with `random` reseeded from (seed, "create" / "tick:<n>") under a lock, then the global state is restored (`game_service/rng.py`). The same seed gives the same starting roster, and with the same entity ids the same days. Entity ids are still random UUIDs, so separate worlds from one seed, or a replay after an in-place restore, can still drift; deterministic ids are the follow-up. Worlds without a seed tick exactly as before.

- **Web UI LLM control:** Promoter and wrestler dashboards get an "AI Storytelling" panel to set the world's LLM mode (off, key moments, full) and daily budget, show today's spend and calls, and say plainly when the world is using templates and why (server switch off, no provider reachable, budget spent).

- **Per-world LLM switch and spend meter:** Each world now has `world_config["llm"]` (`mode`: off, key_moments or full, default off; `daily_budget_usd`, default $1.00 per day, `None` removes the cap; per-feature `overrides`). `LLMFED_USE_LLM` stays the server-wide ceiling. All nine LLM call sites go through `game_service/llm_policy.py`; inside a world tick (and the promo and storyline routes) the world's setting applies, spend is recorded per feature in `WorldStateDB["llm_usage"]` by UTC day, and a world that reaches its daily budget falls back to templates for the rest of the day. New routes: `GET/PUT /game/worlds/{id}/llm-settings` and `GET /game/worlds/{id}/llm-usage` (which also reports whether a provider is reachable, covering #98).

- **Fake LLM provider:** Added an offline, deterministic `fake` provider (`LLMAbstraction(provider="fake")` or `LLMFED_LLM_PROVIDER=fake`) with queued replies, recorded calls and an optional per-call cost, plus a `fake_llm` pytest fixture that routes `get_llm()` to it. `auto` never selects it.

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
