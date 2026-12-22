# The parity test's 20 real games (2026)

Every game the Yankees and Red Sox played from May 1 to May 11, 2026, saved from both sources so
`tests/test_data_parity.py` can check that they give identical features. It includes two
extra-inning games (BOS202605030, MIL202605090), a National League park (Milwaukee) and a series in
Baltimore.

- `2026csvs.zip`: Retrosheet's 2026 CSV files (`gameinfo`, `teamstats`, `batting`, `pitching`,
  `allplayers`), cut down to these 20 games and their players. Downloaded from
  https://www.retrosheet.org on December 21, 2026.
- `player_ids.csv`: the Chadwick Bureau register's Retrosheet ID to MLB ID for those players.
- `schedule_2026.json`: MLB's schedule listings for the 20 games.
- `mlb/boxscore_<gamePk>.json`, `mlb/linescore_<gamePk>.json`: MLB's box score and line score for
  each game, keeping only the parts `src/data/mlb_api.py` reads.
- `mlb/people.json`: names and throwing and batting hands for the players in those box scores.

`make_samples.py` made these files (see its first lines for how to run it). The information used
here was obtained free of charge from and is copyrighted by Retrosheet. Interested parties may
contact Retrosheet at www.retrosheet.org. MLB data: personal, non-commercial use under MLB's terms.
