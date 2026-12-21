# A made-up Retrosheet season, for tests

These five CSV files follow the layout of Retrosheet's season downloads
([column list](https://www.retrosheet.org/downloads/csvcontents.html)), but the games, players
and numbers are invented, so tests never need the internet. Team codes and ballpark codes are
real; player IDs like `bosat001` and names like `Bos-A` are not.

The six games, all in 2021:

| Game | What it tests |
|---|---|
| `NYA202104010`, BOS at NYA | A normal game the home team won without batting in the 9th. One Yankees batter has two versions of his line (Retrosheet's count and the official one). Boston's starting pitcher is in `batting.csv` with no lineup spot, as Retrosheet lists pitchers who never bat. |
| `SLN202105051` and `SLN202105052`, CHN at SLN | A 7-inning doubleheader without a DH. Game 2 went to extra innings and ended on a walk-off. |
| `ANA202106010`, SEA at ANA | A game suspended on June 1 and finished June 2. The Angels' starting pitcher is also their DH, one Seattle batter isn't in the ID map, and one Seattle reliever pitched twice. |
| `NLS202107130`, the All-Star game | Left out of our tables. |
| `HOU202110260`, ATL at HOU | A World Series game. |
