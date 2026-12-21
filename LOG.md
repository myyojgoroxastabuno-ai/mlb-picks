# Work log

Our work diary, newest entry first. Every `/wrap-up` adds an entry at the top, in a few lines: the date, who, what got done, what's next and any problems.

## 2026-12-21, Claude (cloud session for Myyo)

- Done: Phase 0 build steps 1 to 11, one commit each, on the branch `claude/project-thread-copzuw`, with a pull request into `main`. 124 tests pass, and with fake secrets `doctor` is green here except Telegram.
- Next: merge the pull request, `git pull` on the laptop, then the README's beginner guide: Python 3.12 and `.venv`, the secrets file, `python manage.py doctor` until all green, `python manage.py hello`, and a try of `/phase 1` (stop at the plan) and `/wrap-up`. Then the partner checks, and Phase 1.
- Problems: this cloud session can't reach Telegram, so the Telegram line and `hello` are only tested with fakes. The `data/` rule in `.gitignore` also hid `src/data/`; it's fixed, and a test guards it.
