---
name: wrap-up
description: Wrap up a Project PS5 work session so the other builder can carry on. Use only when I type /wrap-up.
disable-model-invocation: true
---

# Wrap up this session

This shortcut does exactly what "wrap up" does under rule 6 of "Every phase" in AGENTS.md.

1. Finish the current step if it's nearly done. Otherwise stop at a safe point and write under Notes in `PROGRESS.md` exactly where it stopped: the step, the file and what's left.
2. Run `python manage.py test`. If anything fails, say so in that note; never hide a failure.
3. Make sure every finished step is ticked in `PROGRESS.md` with its one-line note.
4. Add an entry at the top of `LOG.md`, in a few lines: the date, who (from `git config user.name`), what got done, what's next and any problems.
5. Clear the "Working now" line in `PROGRESS.md`: it should say nobody.
6. Commit with a message like "Wrap-up: phase 3, step 2 half done", push, and show me that `git status` is clean and the push worked.
7. Tell me in two short lines what's next, for whoever continues.
