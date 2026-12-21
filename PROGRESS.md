# Progress

**Working now:** nobody

## Current phase: Phase 0, setup and foundations

The full steps are in [phases/phase-0.md](phases/phase-0.md). Each step is ticked with a one-line note once it's built, tested, committed and pushed.

- [x] 1. Split `master-prompt.md` into `AGENTS.md`, `phases/` and `docs/master-prompt.md`; add `CLAUDE.md`, `PROGRESS.md` and `LOG.md`. Note: Brief saved word for word as `AGENTS.md`; all 11 phase files checked against `docs/master-prompt.md`, the Dec 21 export.
- [x] 2. `.claude/settings.json` denies reading `config/secrets.toml`. Note: denies Claude Code's Read and Edit tools on `config/secrets.toml`; our own code still reads it.
- [x] 3. The `/phase` and `/wrap-up` shortcuts in `.claude/skills/`. Note: `/phase N` gets the number as `$ARGUMENTS` and reads `phases/phase-N.md`; both shortcuts run only when typed. Try them on the laptop.
- [x] 4. Python 3.12, the folders, `.venv`, a pinned `requirements.txt` and `.gitignore`. Note: Python 3.12.3 here (README step 1 covers installing it on Windows); `.venv` made, all 14 pinned packages installed, `pip check` clean; Windows wheels exist for every pin. `.gitignore` ignores only the top-level `data/` and `logs/`, so `src/data/` is committed (`tests/test_repo_files.py` checks it).
- [x] 5. `src/config.py` with `config/settings.toml`, `config/secrets.example.toml` and environment overrides. Note: 48 settings, each with a comment, checked when they load; `PS5_` environment variables override settings and secrets; a missing secret's message names it and where it goes; 35 tests.
- [x] 6. `src/timeutil.py`: UTC, US Eastern and Manila time, the US baseball date and the prediction moment. Note: the prediction moment is 07:00 UTC for every US date, checked across the March and November clock changes; a 7:10 PM New York game on 1 Apr is a 1 Apr game though it starts 2 Apr in Manila; 15 tests.
- [x] 7. `src/logs.py`: logs to the screen and to `logs/`, one file per day. Note: plain lines on screen and in `logs/<Manila date>.log` with Manila times; a new file at Manila midnight; secrets replaced with `***`; 7 tests.
- [x] 8. `src/db.py`: `data/mlb.db`, `data/live.db` and the `job_runs` table. Note: both files are created when missing (never wiped); `job_runs` has job, for_date, started_at, ended_at, status, message and host, since END is an SQL keyword; Ctrl+C is recorded as failed; 11 tests.
- [x] 9. `src/bot/send.py`: Telegram messages to my chat ID only, and how to find the chat ID. Note: sends only to the chat ID in secrets (there's no other target); retries when Telegram says slow down; splits long messages; `recent_chats()` finds the chat ID, and step 10 adds `python manage.py chat-id` for it; tests use a fake Telegram; 18 tests.
- [x] 10. `manage.py` with `doctor`, `hello` and `test`. Note: `doctor` prints a line each for Python, Packages, Settings, Secrets, both databases and Telegram (it sends nothing), with the fix under any red line; `hello` records its run in `job_runs`; `test` runs pytest; `chat-id` added; manage.py switches to `.venv` by itself; 26 tests. With fake secrets in environment variables, doctor here is green except Telegram, which this cloud session can't reach.
- [x] 11. `README.md`, and templates for `docs/decisions.md` and `docs/data_dictionary.md`. Note: the README has a beginner guide (setup, secrets, doctor, hello, tests, shortcuts, fixes) and a deeper guide with the partner checks; `docs/decisions.md` starts with 18 Phase 0 decisions; `docs/data_dictionary.md` explains `job_runs`.

**Done when** (copied from the phase file; these need Myyo's laptop and the partner)

- [ ] `phases/` holds all 11 phase prompts, `PROGRESS.md` shows every Phase 0 step ticked, `LOG.md` has its first entry, and /phase and /wrap-up work.
- [ ] `python manage.py doctor` is all green, and "Hello from Project PS5" arrived on my phone.
- [ ] `python manage.py test` passes.
- [ ] Partner check: `secrets.toml` is not on github.com, `.gitignore` covers `data/` and `logs/`, and an environment variable really overrides a setting.
- [ ] Partner check: on their own laptop, my partner cloned the repo and got `doctor` all green using only the README.

## Notes

- All 11 build steps are done and pushed, and 124 tests pass. Claude built them in a cloud session on the branch `claude/project-thread-copzuw`, which comes into `main` as a pull request. After it's merged, run `git pull` on the laptop and work through Done when above, starting with the README's beginner guide.
- Not checked yet, because the cloud session can't reach Telegram or run the shortcuts: the doctor's Telegram line, `hello` arriving on the phone, and `/phase` and `/wrap-up`.
- Phase 0 isn't marked finished until Myyo confirms every Done when line.
- The master prompt changed on Dec 21 (parlays are in version 1; no ArenaPlus email). `docs/master-prompt.md`, `AGENTS.md`, the phase files and `[money.parlay]` in the settings now match it.

## Finished phases

None yet.
