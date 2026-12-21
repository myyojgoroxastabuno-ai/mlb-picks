**PHASE 7: TELEGRAM BOT AND BET LOGGING**

**Goal:** Send picks, updates, results and alerts to my Telegram, and let me log my book’s prices and what I actually did from my phone. Finish with the launch check for the paper test.

**Inputs:** the Phase 6 picks, updates and results in the database; `src/bot/send.py` from Phase 0.

**Build** (in `src/bot/`; English, decimal odds, PHP and Manila time; show me a mock of each message and let me approve it before you build it)

1. `messages.py`, every template in one place. The daily message at 3:00 PM: first the strong picks, each with the game and first pitch, bet type and side, reference odds and book, the lowest odds worth taking, the model’s, market’s and blended chances, edge, confidence (Low, Medium or High, from edge size and data completeness), stake in PHP and 2 or 3 plain reasons; then the price checks, each with the lowest odds worth taking and the `/odds` reply to send. Then the parlay, if any, marked as tracked separately. On a day with neither: “No strong picks today. Skipping is part of the plan.”
2. The other five message types. Updates: “Pick 2 changed: the Red Sox starter was scratched. New edge 1.1%, so it’s no longer a strong pick. If you haven’t bet, skip it.” Postponements: “Game postponed. Pick 1 is cancelled. If you already bet, check your book’s rules; most void the bet.” Morning results: yesterday’s picks, bankroll and streak. Weekly summary (Monday, after the results job): record, profit with its likely range, CLV of picks and leans, results against the baselines, best and worst picks, skipped against placed picks, and how many book prices I’ve logged toward the gate. Alerts: a source broke, a job didn’t run, odds credits are low, or a stop rule fired, with the self-review questions.
3. `commands.py`, answering only my chat ID and silently ignoring everyone else: `/today` (today’s picks and price checks with their latest status); `/odds <number> <odds>` (my book’s price: recompute edge and stake, log the price for the gate, and turn a price check into a strong pick if the edge reaches 3%); `/placed <pick> <odds> <stake>` (warn me if the odds are below the minimum); `/skip <pick> <reason>`; `/note <pick> <text>`; `/stats` (bankroll, record and CLV); and `/pause`, `/resume` and `/help`.
4. `src/betting/behaviour.py`, the overbetting warnings: a stake above the suggestion, more than 3 bets in a day, total stakes above the daily cap, betting while paused, and raising stakes right after a loss (chasing).
5. `listener.py`: `python manage.py bot` listens while the laptop is on. Explain how commands will work in the cloud in version 2 (Phase 9): each scheduled run reads new messages, which Telegram keeps for 24 hours, so replies may wait until the next run.
6. Launch check: paper mode on, with the start date (Opening Day) and length (8 weeks); the go-live gate scheduled for the end of the paper test; and the README finished, including a “when something breaks” page with the 10 likeliest problems and how to fix each.

Example daily message (a starting point, not final):

```
MLB for Thu 15 Apr (US date): 1 strong pick, 2 price checks
Bankroll 10,000 PHP. Paper test, week 4 of 8.

Strong pick
1) Under 8.5 runs, Padres at Giants
   Reference 2.01 (Pinnacle). Bet only at 1.94 or better.
   Model 58%, market 49%, blend 53%. Edge 3.4% at 1.95.
   Confidence: Medium. Stake 100 PHP.
   First pitch 9:45 AM Fri, Manila.
   Why: both starters struck out 28% of batters in their last 5 starts.
        Wind blowing in from center field lowers scoring.

Price checks (worth it only at these odds or better)
2) Mets moneyline vs Braves: 1.90. Reply /odds 2 <your price>
3) Over 9 runs, Reds vs Cubs: 1.97. Reply /odds 3 <your price>

After you bet, reply: /placed 1 1.96 100
```

**Outputs:** six message types on my phone, the commands above, book prices, bet logs and notes in the database, overbetting warnings, and a finished launch check.

**Tests:** templates render for 0, 1 and 3 picks, with and without price checks and a parlay; /odds turns a price check into a pick only when the edge reaches 3%; commands parse, and bad input gets a friendly help reply; messages from other chat IDs are ignored; each overbetting warning fires in a fake scenario; long messages are split under Telegram’s 4,096-character limit.

**Done when**

- [ ] I approved the format of every message type.
- [ ] A replayed day sends picks, price checks, an update, a cancellation and results to my phone, and every command works from it.
- [ ] The weekly summary looks right for a replayed week.
- [ ] Paper mode is on, with the start date and the gate’s date set, and the README is finished.
- [ ] **Partner check:** a message from another Telegram account gets no reply, and `/placed` and `/odds` write the right rows to the database.
