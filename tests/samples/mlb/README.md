# Made-up MLB Stats API replies, for tests

These JSON files follow the layout of the MLB Stats API's replies (checked against a real
box score and line score in December 2026), but the games, players and numbers are invented,
so tests never need the internet.

- `schedule_2021.json`: one listing per game and day, like `/api/v1/schedule`. It has a
  spring training game and the All-Star game (both left out), a game postponed on May 4 and
  made up as game 1 of a May 5 doubleheader, a game suspended on June 1 and finished June 2,
  a cancelled game, a game not played yet and a World Series game.
- `boxscore_634001.json` and `linescore_634001.json`: the same made-up BOS at NYA game as
  `tests/samples/retrosheet_2021/`, so the tests can check that both sources give the same rows.
- `boxscore_634004.json` and `linescore_634004.json`: the made-up SEA at ANA game, with a
  two-way player and a reliever who pitched twice.
- `people.json`: names and hands for three players, like `/api/v1/people`.
- `venues.json`: three ballparks with location, field and time zone details, like
  `/api/v1/venues?hydrate=location,fieldInfo,timezone`. The first has Fenway Park's real facts
  as MLB listed them in December 2026, the second is a dome with made-up facts, and the third is a
  made-up one-off site missing some facts.

Player IDs are the made-up ones from `tests/helpers.py` (900001 and up; 999001 for the
player the made-up ID map doesn't know).
