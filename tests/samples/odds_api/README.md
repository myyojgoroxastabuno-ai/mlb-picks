# Made-up The Odds API replies, for tests

These follow the layout The Odds API's v4 documentation gives for its historical
endpoints (a snapshot `timestamp`, the `previous_timestamp` and `next_timestamp`, and
`data`, a list of games), with invented games and prices for April 1, 2026:

- `historical_odds_2026-04-01.json`: `/v4/historical/sports/baseball_mlb/odds` with
  moneyline (`h2h`) and totals from Pinnacle and DraftKings. It has a game that day, an
  evening game listed under the next UTC day, a game on April 2, a game that had already
  started, a team name nobody knows and an impossible price (0.9).
- `historical_events_2026-04-01.json`: `/v4/historical/sports/baseball_mlb/events`, the
  same games without odds, as the 1-credit discovery call returns them.
