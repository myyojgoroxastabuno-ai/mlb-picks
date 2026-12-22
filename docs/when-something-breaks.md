# When something breaks

The 10 problems most likely to come up during the paper test, and how to fix each one. Times are Manila time.

Two things are always safe:

- Running a job again. Every job can run twice without doing anything twice: `python manage.py daily`, `update`, `closing` and `results`.
- Looking. `python manage.py doctor` checks the setup, `python manage.py health` checks the data sources, `python manage.py launch-check` checks the paper test's settings, and `logs\<Manila date>.log` (for example `logs\2027-04-01.log`) says what each job did.

If a fix below doesn't work, show Claude the Telegram message and today's log file.

## 1. No 3 PM message by 3:30 PM

**What you see:** no picks message, then a ⚠️ alert that the 3 PM run is missing (sent by the next job, at 9 PM at the latest), or a ⚠️ alert that the `daily` job failed.

**Why:** the laptop was off, asleep or signed out at 3 PM, or the job stopped with an error.

**What to do:**

1. Make sure the laptop is on, plugged in and signed in to Windows.
2. Run `python manage.py daily`. It makes the day's picks if they weren't made, or shows them again if they were.
3. If it fails, read the error's "What to do" line. If it fails again, show Claude the message and today's log file.
4. Check the Task Scheduler entry: `schtasks /Query /TN "Project PS5\daily" /V /FO LIST`. "Next Run Time" should be 3:00:00 PM. If the entry is missing, run `python manage.py tasks` and paste its lines into PowerShell again.

A day whose picks or "no picks" don't reach Telegram by 3:30 PM counts against go-live bar 4d (95% of game days must be on time), so this one matters most.

## 2. The bot doesn't answer my commands

**What you see:** you send `/today` and nothing comes back.

**Why:** the laptop is off, asleep or signed out, or the bot isn't running. The bot only answers while the laptop is on.

**What to do:**

1. Wake the laptop and sign in. Task Scheduler starts the bot again within 5 minutes, and it answers the messages you sent meanwhile (Telegram keeps them for 24 hours), each with a line saying when you sent it.
2. To see what's going on, run `python manage.py bot` in PowerShell. It either says the bot is already running or shows the error. Ctrl+C stops it.
3. If the log says "Another program is reading this bot's messages", the bot also runs on another laptop, such as your partner's. Stop it there: only one laptop runs the bot.
4. Make sure the `chat_id` in your secrets is your own chat: `python manage.py chat-id`. The bot never answers any other chat.

## 3. Messages come late, or "Couldn't reach Telegram"

**What you see:** a message that starts with "(Sent late …)", or an error saying Telegram couldn't be reached.

**Why:** the laptop's internet was down, or the Wi-Fi blocks Telegram (some school and office networks do).

**What to do:** nothing, usually. Every message is saved first, and the bot tries the waiting ones again every minute (the jobs try too) for 12 hours. After 12 hours a message is dropped, since a pick whose game has started is stale news; `/today` still shows the day's picks. If it keeps happening, try another network or a phone hotspot.

## 4. A ⚠️ alert says a source needs a look, and there are no picks

**What you see:** "⚠️ PS5 alert: …" naming MLB, The Odds API, Open-Meteo or the history database, then "no picks" or fewer markets.

**Why:** a source broke or sent strange data. The Brief says no picks from bad or stale data, so the picks that need that source are switched off.

**What to do:** do what the alert's "What to do" line says, then run `python manage.py health`. Picks come back on their own once it passes, and you get a "✅ … works again" message. A broken weather forecast only switches off totals picks.

## 5. The Odds API credits are running out

**What you see:** "⚠️ PS5 alert: The Odds API … credits left …".

**Why:** the free plan has 500 credits a month and our own budget is 400. A normal month needs about 310, so this means something used more than usual, such as many re-checks after starter changes.

**What to do:** nothing urgent: the 3 PM odds and the closing prices for picks and leans are kept first. Check the remaining credits on The Odds API's website. If the key changed, put the new one in `config/secrets.toml` (you edit that file yourself; never paste the key into Claude). Credits come back at the start of the plan's month.

## 6. "A Project PS5 job is running right now" or a job "gave up"

**What you see:** a command answers "A Project PS5 job is running right now, so /odds changed nothing", or a job's log says another job was still running after 20 minutes.

**Why:** two jobs never run at once, so one waits for the other. A command waits 2 minutes, a job 20.

**What to do:** send the command again a few minutes later. If a job keeps giving up, a job is probably stuck: open Task Manager, find a `python` or `pythonw` process that has run for a long time, end it, then run the job again.

## 7. Closing prices or night updates are missing

**What you see:** `/stats` shows closing prices for fewer games than were played, or no update came when a starter changed.

**Why:** the laptop slept through the night, so the closing job (every 15 minutes from 10:30 PM) and the update job (every hour from 9 PM) didn't run. Go-live bar 4d needs closing prices for 90% of games.

**What to do:** on game nights, keep the laptop plugged in and set Settings > System > Power > Screen and sleep > "When plugged in, put my device to sleep after: Never". Locking the screen is fine; signing out isn't. A game abroad (a Tokyo or London series) can start outside the scheduled runs: the 3 PM report names it, and you run `python manage.py closing` yourself before its first pitch.

## 8. I typed a wrong price or bet

**What you see:** `/odds` or `/placed` saved a number you didn't mean.

**What to do:**

- A wrong `/odds` price: send `/odds` again with the right price before first pitch. The last price before first pitch is the one that counts.
- A wrong `/placed` bet: send `/note` with the pick's number and the correction, then ask Claude to fix the row. Don't edit `data/live.db` by hand: the bankroll and the stop rules are worked out from those rows.

## 9. Picks are paused (⛔)

**What you see:** "⛔ PS5: picks are paused after 5 losses in a row", or "⛔ PS5: all picks are paused" with the bankroll 25% below its start.

**Why:** a stop rule from the Brief fired. This is the system working, not breaking. Shadow leans are still logged while paused, so the go-live gate keeps counting.

**What to do:** follow the alert. After 5 losses in a row, do the self-review it describes, then send `/resume reviewed`. After the 25% drop, read the checklist in Part C of `docs/master-prompt.md` first, then send `/resume restart`.

## 10. Opening Day moved (the lockout)

**What you see:** `python manage.py launch-check` says "MLB now lists the season's first day as …" or "MLB lists no games to play on …".

**Why:** MLB's owners locked the players out on Dec 2, 2026, when the old labor agreement ended. Until a new one is agreed, the 2027 season could start late or be shortened. The paper test must start with the real season, or its 8 weeks would pass with no games.

**What to do:** once MLB announces the new schedule, set `paper_test.start_date` in `config/settings.toml` to the new first day (or ask Claude to), then run `python manage.py launch-check` again. Do it before that day: once the paper test starts, the model and the blend are frozen.

## Anything else

Run `python manage.py doctor` first: it checks Python, the packages, the settings, the secrets (only whether each is there), the databases and Telegram, and it says how to fix each red line. Setup problems are also in the README's "If something goes wrong" table.
