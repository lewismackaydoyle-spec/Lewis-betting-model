# Resuming this project in a new Claude session

Tell Claude: **"Read RESUME.md and restore everything."** Then follow these steps.

## 1. Install what the code needs

    pip install numpy scipy pandas

The environment already allows `football-data.co.uk`, `www.football-data.co.uk` and `api.the-odds-api.com`.

## 2. The Odds API key

Ask the user for the key (it's in their email from The Odds API) and save it outside the project:

    mkdir -p ~/.config/oddsapi && umask 077 && printf '%s' 'KEY' > ~/.config/oddsapi/key

Never commit it. Test with the free call: `GET https://api.the-odds-api.com/v4/sports?apiKey=KEY`.
Free plan: 500 credits a month.

## 3. Scheduled runs (New Zealand time)

First delete the old session's scheduled tasks so nothing runs twice. They're named
"betr copy: nightly pick + fair-odds sheet", "betr copy: pre-kickoff odds" and
"betr copy: settle results + report". Then recreate them for the new session, with the
project folder as wherever this repo is checked out:

| Name | Schedule | What it runs |
|---|---|---|
| betr copy: nightly pick + fair-odds sheet | `CRON_TZ=Pacific/Auckland 41 20 * * *` | `python3 tipster/generator.py && python3 tipster/value.py` (scans all active football competitions; odds bought only where games are in the slate); reply with the pick, the tips table, value bets and credits left; remind the user to send betr's post; push the sheet and tracked.csv |
| betr copy: pre-kickoff odds | `CRON_TZ=Pacific/Auckland 47 23,3,6 * * *` | `python3 tipster/track.py close`; one line if nothing is due |
| betr copy: settle results + report | `CRON_TZ=Pacific/Auckland 13 13 */2 * *` | `python3 tipster/track.py settle && python3 tipster/track.py report`; summarise; then commit and push changes under `tipster/` to `main` (the user asked for this automatic backup) |

## 4. Logging betr's picks

The user sends screenshots of betr's posts from Discord. Log each one before kickoff:

    python3 tipster/track.py add-betr --sport soccer_spain_la_liga --team Barcelona \
        --selection "Barcelona win & Under 5.5" --spec "A_win&under:5.5" --price 1.52 \
        --stake 1 --family Win+goals --posted "2026-12-11 22:30"

- `--team` finds the next game for that team; the spec is relative to the API's **home (H_) and away (A_)** teams, so check which side the team is on in the output.
- Spec tokens, joined with `&`: `H_win A_win draw`, `over:X under:X`, `btts:yes btts:no`, `H_by:2 A_by:2` (wins by 2+), `H_over:1.5 A_over:1.5` (team goals).
- Families: Win, Win+goals, Handicap, Team total, BTTS, BTTS+goals, Goals.
- Sport keys: soccer_uefa_champs_league, soccer_uefa_europa_league, soccer_uefa_nations_league, soccer_spain_la_liga, soccer_germany_bundesliga, soccer_italy_serie_a, soccer_france_ligue_one, soccer_italy_coppa_italia, soccer_portugal_primeira_liga, soccer_epl.
- Picks the specs can't express (two-match doubles, women's games, MLS) go in `tipster/picks.csv` only.
- Don't copy betr's bet-share links into any file: they contain their device ID. The picks are from a paid channel, so keep the repository private.

## Where things are

- `tipster/how-betr-picks.md`: how betr builds a pick (reverse-engineered from 23 posts)
- `tipster/generator.py`: the copy of that process, plus `fair_odds_latest.md` (only bet if Betcha beats the fair odds) with a betr-style tips table (honest chance, value, confidence, stake)
- The generator prefers "big club win & Under 5.5" when a famous club is a clear favourite (betr's most common bet since Dec 2026). `--cheap` limits it to 5 leagues.
- `tipster/value.py`: logs up to 3 bets a night whose best price beats Pinnacle's fair odds by 2%+ (source `value`), reusing the generator's cached odds in `data/odds_latest.json`
- `tipster/tracked.csv`, `tipster/report.md`: picks from both sources, prices before kickoff, results
- `tipster/picks.csv`: betr's first 23 picks, 15 Nov – 9 Dec 2026
- `model.py`, `backtest.py`, `evaluate.py`, `predict.py`: the earlier over/under model (it didn't beat the bookmakers)
