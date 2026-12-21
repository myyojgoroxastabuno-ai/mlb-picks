**PHASE 0: SETUP AND FOUNDATIONS**

**Goal:** A working, empty project in the mlb-picks repo that every later phase builds on: settings, secrets, the two databases, time helpers, the /phase and /wrap-up shortcuts, logs, tests and a first Telegram message.

**Inputs:** `master-prompt.md`, this whole plan exported from our doc; its Part A is the Project Brief. The repo is cloned on my Windows laptop and holds only a README. I have Git and Claude Code; Python 3.12 may be missing. My Telegram bot token and The Odds API key are ready, and I’ll type them into the secrets file myself.

**Build**

1. Split `master-prompt.md`: save Part A, the Project Brief, word for word as `AGENTS.md`, and each phase prompt, from its PHASE line to the end of its Done list, as `phases/phase-0.md` to `phases/phase-10.md`. Move the full file to `docs/master-prompt.md`. Create `CLAUDE.md` holding only the line `@AGENTS.md`, `PROGRESS.md` with the “Working now” line and this phase’s steps, and an empty `LOG.md`.
2. Add `.claude/settings.json` with a permissions deny rule for `Read(./config/secrets.toml)`, so you can never read my secrets.
3. Add two short project skills, so either of us can type the shortcuts: `.claude/skills/phase/SKILL.md`, where `/phase N` does what “start phase N” does (the number arrives as `$ARGUMENTS`), and `.claude/skills/wrap-up/SKILL.md`, where `/wrap-up` does what “wrap up” does. Commit them.
4. Check for Python 3.12 and walk me through installing it if it’s missing. Then create the folders, a `.venv` virtual environment, a pinned `requirements.txt` and a `.gitignore` that excludes `config/secrets.toml`, `data/`, `logs/` and `.venv/`.
5. `src/config.py`: load `config/settings.toml` (every number from the money rules and the success criteria, each with a one-line comment) and `config/secrets.toml` (with a committed `secrets.example.toml`). Environment variables override both, for the cloud later. A missing secret gives a clear message naming it and where it goes.
6. `src/timeutil.py`: convert between UTC, US Eastern and Manila time; give each game its “US baseball date”, because Manila is already on the next day for most games; and give each US date its prediction moment, 07:00 UTC (3 PM Manila).
7. `src/logs.py`: plain-English logs to the screen and to `logs/`, one file per day.
8. `src/db.py`: two SQLite databases through SQLAlchemy: `data/mlb.db` for history and a small `data/live.db` for this season’s games, picks, leans, bets and odds. Start `live.db` with a `job_runs` table (job, start, end, status, message).
9. `src/bot/send.py`: send a Telegram message to my chat ID only. Show me how to find my chat ID.
10. `manage.py` with `doctor` (a green or red line each for Python, settings, secrets present, both databases and Telegram), `hello` (sends “Hello from Project PS5”) and `test` (runs pytest).
11. `README.md` (beginner steps: setup, secrets, doctor, tests and the shortcuts) and templates for `docs/decisions.md` (date, decision, why) and `docs/data_dictionary.md`.

**Outputs:** the project skeleton, the /phase and /wrap-up shortcuts, and three working commands: `python manage.py doctor`, `hello` and `test`.

**Tests:** settings load, and a missing secret gives the friendly error; time conversions hold across US daylight-saving changes (a March and a November date), and every US date’s prediction moment is 07:00 UTC; both databases and `job_runs` get created; Telegram sending uses a fake, so tests never message me.

**Done when**

- [ ] `phases/` holds all 11 phase prompts, `PROGRESS.md` shows every Phase 0 step ticked, and `LOG.md` has its first entry, and /phase and /wrap-up work.
- [ ] `python manage.py doctor` is all green, and “Hello from Project PS5” arrived on my phone.
- [ ] `python manage.py test` passes.
- [ ] **Partner check:** `secrets.toml` is not on github.com, `.gitignore` covers `data/` and `logs/`, and an environment variable really overrides a setting.
- [ ] **Partner check:** on their own laptop, my partner cloned the repo and got `doctor` all green using only the README.
