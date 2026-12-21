# Work log

Our work diary, newest entry first. Every `/wrap-up` adds an entry at the top, in a few lines: the date, who, what got done, what's next and any problems.

## 2026-12-21 (evening), Claude (cloud session for Myyo)

- Done: Phase 1 steps 1 to 8, one commit each, then a real-data check in the cloud: the full backfill loaded all 28,102 games from 2015 to 2026 with every season OK, and MLB's box scores matched Retrosheet on 30 games apart from four known gaps. Fixed what it found (moved games' home team, Toronto's 2021 home parks, legit 7-inning games, pitchers who never batted, suspended games' dates and parks) and filled 14 parks in `data/static/parks.csv`. 281 tests pass. All on the same branch and pull request.
- Next: merge the pull request, then on the laptop Phase 0's checks, `python manage.py backfill` (5 to 30 minutes), the data report, and Phase 1's partner checks in the README.
- Problems: the Chadwick register wasn't downloaded in the cloud, so the real run used temporary player IDs; the laptop run fetches it. Double-check three rows in `parks.csv` (Fort Bragg Field, London Stadium, Bristol Motor Speedway).

## 2026-12-21, Claude (cloud session for Myyo)

- Done: Phase 0 build steps 1 to 11, one commit each, on the branch `claude/project-thread-copzuw`, with a pull request into `main`. 124 tests pass, and with fake secrets `doctor` is green here except Telegram.
- Next: merge the pull request, `git pull` on the laptop, then the README's beginner guide: Python 3.12 and `.venv`, the secrets file, `python manage.py doctor` until all green, `python manage.py hello`, and a try of `/phase 1` (stop at the plan) and `/wrap-up`. Then the partner checks, and Phase 1.
- Problems: this cloud session can't reach Telegram, so the Telegram line and `hello` are only tested with fakes. The `data/` rule in `.gitignore` also hid `src/data/`; it's fixed, and a test guards it.
