---
name: phase
description: Start a Project PS5 build phase from phases/phase-N.md. Use only when I type /phase N.
argument-hint: "[phase number, 0 to 10]"
disable-model-invocation: true
---

# Start phase $ARGUMENTS

This shortcut does exactly what "start phase N" does under the "Every phase" rules in AGENTS.md.

1. Run `git pull`. If it clashes with unfinished work on this laptop, explain in plain words and ask me what to keep.
2. Read `PROGRESS.md`. If "Working now" names someone else, tell me and wait for my OK to take over. Otherwise put my name (from `git config user.name`; help me set it if it's missing) and the time in Manila on that line.
3. Read `phases/phase-$ARGUMENTS.md`. If no number came with the shortcut, or that file doesn't exist, list the files in `phases/` and ask which phase I mean.
4. If `PROGRESS.md` shows an earlier phase with unticked steps or an unconfirmed Done list, tell me before starting a new one.
5. Copy the phase's numbered Build steps into `PROGRESS.md` as an unticked checklist under "Current phase", one short line each, pointing to the phase file for the full text.
6. Give me a short plan in plain words: what each step builds, what I must do myself (installs, keys, downloads or payments), and any step that looks too big for one Claude Pro usage window, with how you'd split it.
7. Wait for my go. Then commit and push `PROGRESS.md`, and build one step at a time: tests with each step, tick it with a one-line note, commit and push.

In plan mode you can't change files yet: put steps 2 and 5 into the plan and do them first, once I approve it.
