"""Generate a "betr-style" pick of the night from live odds, log it, and write a fair-odds sheet.

Copies the process reverse-engineered in how-betr-picks.md:
  1. scan the next matchday in the big competitions
  2. pick the most high-profile match
  3. decide the story: favourite wins, open game (BTTS), or one side can't score
  4. choose the market whose price lands in 1.45-1.73
Also prints the fair chance (from Pinnacle's prices) and writes fair_odds_latest.md:
fair odds for every market in the top matches, to compare against Betcha.

Usage:  python3 tipster/generator.py            # ~20 credits
        python3 tipster/generator.py --cheap    # 5 competitions, ~10 credits
        add --no-log to skip writing the pick to tracked.csv
The API key is read from ~/.config/oddsapi/key (never commit it).
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo

import numpy as np
from scipy.optimize import minimize
from scipy.stats import poisson

API = "https://api.the-odds-api.com/v4"
HERE = os.path.dirname(os.path.abspath(__file__))
NZ = ZoneInfo("Pacific/Auckland")

# competition -> how often betr picks from it (higher = preferred). Every active football
# competition is scanned for free each night; odds are only bought for those with games in the slate.
COMPETITIONS = {
    "soccer_uefa_champs_league": 3.0, "soccer_spain_la_liga": 3.0, "soccer_uefa_nations_league": 2.5,
    "soccer_italy_serie_a": 2.0, "soccer_germany_bundesliga": 2.0, "soccer_portugal_primeira_liga": 2.0,
    "soccer_epl": 2.0, "soccer_uefa_champs_league_women": 2.0, "soccer_france_ligue_one": 1.5,
    "soccer_uefa_europa_league": 1.5, "soccer_italy_coppa_italia": 1.5, "soccer_germany_dfb_pokal": 1.5,
    "soccer_england_efl_cup": 1.5, "soccer_spain_copa_del_rey": 1.5, "soccer_fa_cup": 1.5,
    "soccer_france_coupe_de_france": 1.0, "soccer_uefa_europa_conference_league": 1.0,
    "soccer_netherlands_eredivisie": 1.0, "soccer_usa_mls": 1.0, "soccer_germany_bundesliga_women": 1.0,
    "soccer_efl_champ": 0.5, "soccer_turkey_super_league": 0.5, "soccer_belgium_first_div": 0.5,
    "soccer_spl": 0.5, "soccer_australia_aleague": 0.5,
}
CHEAP = ["soccer_uefa_champs_league", "soccer_spain_la_liga", "soccer_germany_bundesliga",
         "soccer_italy_serie_a", "soccer_france_ligue_one", "soccer_epl"]

# teams betr keeps coming back to (name fragments, accents ignored; matched on whole team name)
BIG_CLUBS = {"Barcelona": 3, "Real Madrid": 3, "Paris Saint Germain": 2, "Bayern": 2,
             "Atletico Madrid": 2, "Manchester City": 2, "Arsenal": 2, "Inter Milan": 2,
             "Benfica": 2, "Juventus": 1.5, "Dortmund": 1.5, "Liverpool": 1.5,
             "Napoli": 1, "AC Milan": 1, "Porto": 1, "Sporting": 1, "Leverkusen": 1,
             "Chelsea": 1, "Tottenham": 1, "Manchester United": 1, "Ajax": 1, "PSV": 1,
             "Inter Miami": 1, "Celtic": 0.5, "Galatasaray": 0.5, "Fenerbahce": 0.5}

LOW, HIGH = 1.45, 1.73          # betr's price band
COMBO_MARGIN = 1.08             # assumed bookmaker margin on bet-builder combos
SINGLE_MARGIN = 1.05            # assumed margin on single markets we have no price for
MAXG = 10
SHEET_MATCHES = 8               # matches on the fair-odds sheet


def api_key():
    return open(os.path.expanduser("~/.config/oddsapi/key")).read().strip()


def get(path, **params):
    params["apiKey"] = api_key()
    url = f"{API}{path}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(url, timeout=30) as r:
        left = r.headers.get("x-requests-remaining")
        return json.load(r), left


def devig(prices):
    inv = [1 / p for p in prices]
    return [x / sum(inv) for x in inv]


def _plain(text):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).lower()


def fame(name):
    n = _plain(name)
    return max([w for k, w in BIG_CLUBS.items() if _plain(k) in n], default=0)


def market_probs(game):
    """Fair 1X2 and over/under chances: Pinnacle if it prices the game, else the median book."""
    books = game["bookmakers"]
    pin = next((b for b in books if b["key"] == "pinnacle"), None)
    def h2h_of(b):
        m = next((m for m in b["markets"] if m["key"] == "h2h"), None)
        if not m:
            return None
        o = {x["name"]: x["price"] for x in m["outcomes"]}
        return [o.get(game["home_team"]), o.get("Draw"), o.get(game["away_team"])]
    def ou_of(b):
        """(line, over price, under price) for the book's main goals line, whatever it is."""
        m = next((m for m in b["markets"] if m["key"] == "totals"), None)
        if not m:
            return None
        lines = {}
        for x in m["outcomes"]:
            lines.setdefault(x.get("point"), {})[x["name"]] = x["price"]
        main = [(pt, o["Over"], o["Under"]) for pt, o in lines.items()
                if pt is not None and "Over" in o and "Under" in o]
        return min(main, key=lambda t: abs(t[1] - t[2])) if main else None
    src = [pin] if pin and h2h_of(pin) and ou_of(pin) else books
    h2hs = [h for h in map(h2h_of, src) if h and None not in h]
    ous = [o for o in map(ou_of, src) if o]
    if not h2hs or not ous:
        return None
    h2h = [median(x) for x in zip(*h2hs)]
    line = median(o[0] for o in ous)
    ou = [(o[1], o[2]) for o in ous if o[0] == line] or [(o[1], o[2]) for o in ous]
    ou = [median(x) for x in zip(*ou)]
    best = [max(x) for x in zip(*[h for h in map(h2h_of, books) if h and None not in h])]
    return {"p1x2": devig(h2h), "p_over": devig(ou)[0], "line": line, "best_h2h": best,
            "source": "Pinnacle" if src == [pin] else "median bookmaker"}


def fit_goals(p1x2, p_over, line=2.5):
    """Expected goals for each side that reproduce the market's chances.
    For a whole-number line (e.g. 4.0) exactly that many goals refunds the bet,
    so the market's 'over' chance is P(more) / (1 - P(exactly))."""
    g = np.arange(MAXG + 1)
    def probs(lh, la):
        m = np.outer(poisson.pmf(g, lh), poisson.pmf(g, la))
        i, j = np.indices(m.shape)
        t = i + j
        more, exact = m[t > line].sum(), m[t == line].sum()
        po = more / max(1 - exact, 1e-9)
        return m, m[i > j].sum(), m[i == j].sum(), m[i < j].sum(), po
    def loss(x):
        _, ph, pd, pa, po = probs(*x)
        return (ph - p1x2[0]) ** 2 + (pd - p1x2[1]) ** 2 + (pa - p1x2[2]) ** 2 + (po - p_over) ** 2
    best = min((minimize(loss, x0, method="L-BFGS-B", bounds=[(0.05, 6), (0.05, 6)])
                for x0 in ([1.4, 1.1], [2.5, 0.5], [0.5, 2.5])), key=lambda r: r.fun)
    lh, la = best.x
    return lh, la, probs(lh, la)[0]


def spec_mask(spec, shape):
    """Turn a bet spec like 'A_win&under:5.5' into a mask over (home goals, away goals).
    Tokens (joined with &): H_win A_win draw | H_dc A_dc (double chance: win or draw) | over:X under:X | btts:yes btts:no |
    H_by:N A_by:N (wins by N+) | H_over:X A_over:X (team goals)."""
    i, j = np.indices(shape)
    mask = np.ones(shape, bool)
    for tok in spec.split("&"):
        name, _, arg = tok.partition(":")
        x = float(arg) if arg and arg not in ("yes", "no") else None
        m = {
            "H_win": i > j, "A_win": i < j, "draw": i == j,
            "H_dc": i >= j, "A_dc": i <= j,  # double chance: win or draw
            "over": (i + j) > (x or 0), "under": (i + j) < (x or 0),
            "btts": ((i >= 1) & (j >= 1)) if arg == "yes" else ((i == 0) | (j == 0)),
            "H_by": (i - j) >= (x or 0), "A_by": (j - i) >= (x or 0),
            "H_over": i > (x or 0), "A_over": j > (x or 0),
        }.get(name)
        if m is None:
            raise ValueError(f"unknown token {tok!r} in spec {spec!r}")
        mask &= m
    return mask


def spec_prob(spec, mat):
    return float(mat[spec_mask(spec, mat.shape)].sum())


def candidates(home, away, mat, best_h2h):
    fav_home = spec_prob("H_win", mat) >= spec_prob("A_win", mat)
    fav, F = (home, "H") if fav_home else (away, "A")
    best_ml = best_h2h[0] if fav_home else best_h2h[2]
    c = [  # (market family, selection, spec, is a combo, real price if known)
        ("Win", f"{fav} win", f"{F}_win", False, best_ml),
        ("Win+goals", f"{fav} win & Under 5.5", f"{F}_win&under:5.5", True, None),
        ("Win+goals", f"{fav} win & Under 6.5", f"{F}_win&under:6.5", True, None),
        ("Win+goals", f"{fav} win & Over 1.5", f"{F}_win&over:1.5", True, None),
        ("Win+goals", f"{fav} win & Over 2.5", f"{F}_win&over:2.5", True, None),
        ("Double chance+goals", f"{fav} double chance & Over 1.5", f"{F}_dc&over:1.5", True, None),
        ("Double chance+goals", f"{fav} double chance & Under 3.5", f"{F}_dc&under:3.5", True, None),
        ("Handicap", f"{fav} -1 (win by 2+)", f"{F}_by:2", False, None),
        ("Team total", f"{fav} over 1.5 goals", f"{F}_over:1.5", False, None),
        ("BTTS", "Both teams to score - Yes", "btts:yes", False, None),
        ("BTTS", "Both teams to score - No", "btts:no", False, None),
        ("BTTS+goals", "BTTS & Over 2.5", "btts:yes&over:2.5", True, None),
        ("Goals", "Over 2.5 goals", "over:2.5", False, None),
        ("Goals", "Under 2.5 goals", "under:2.5", False, None),
    ]
    out = []
    for fam, sel, spec, combo, real in c:
        p = spec_prob(spec, mat)
        fair = 1 / max(p, 1e-9)
        price = real or fair / (COMBO_MARGIN if combo else SINGLE_MARGIN)
        out.append({"family": fam, "selection": sel, "spec": spec, "p": p, "fair": fair,
                    "price": price, "price_is_estimate": real is None})
    return fav, out


def story(mat, p1x2):
    i, j = np.indices(mat.shape)
    fav_p = max(p1x2[0], p1x2[2])
    lh = (mat * i).sum(); la = (mat * j).sum()
    if fav_p >= 0.55:
        return "favourite", ["Win", "Win+goals", "Handicap", "Team total"]
    if min(lh, la) < 0.8:
        return "one side can't score", ["BTTS"]
    if fav_p >= 0.45:  # slight favourite (e.g. Sevilla at Elche): back them not to lose
        return "slight favourite", ["Double chance+goals", "BTTS", "BTTS+goals"]
    return "open game", ["BTTS", "BTTS+goals"]


def kickoff(g):
    return datetime.fromisoformat(g["commence_time"].replace("Z", "+00:00"))


def confidence(value):
    """1-10 score from expected return per bet: 0% = 5, each +2% adds a point."""
    return int(min(10, max(1, round(5 + value * 50))))


def stake_for(conf):
    return "1u" if conf >= 7 else "0.5u" if conf == 6 else "skip"


def tips_table(scored, rows=5):
    """betr-style tips table: one bet per match, with an honest chance from the market."""
    out = []
    for profile, g, mp, mat, lh, la in scored[:rows]:
        kind, families = story(mat, mp["p1x2"])
        _, cands = candidates(g["home_team"], g["away_team"], mat, mp["best_h2h"])
        band = [c for c in cands if LOW <= c["price"] <= HIGH]
        pool = [c for c in band if c["family"] in families] or band
        if not pool:
            continue
        c = min(pool, key=lambda c: abs(c["price"] - 1.55))
        value = c["p"] * c["price"] - 1
        conf = confidence(value)
        out.append({"match": f"{g['home_team']} v {g['away_team']}",
                    "time": f"{kickoff(g).astimezone(NZ):%a %H:%M}", "bet": c["selection"],
                    "odds": c["price"], "est": c["price_is_estimate"], "chance": c["p"],
                    "fair": c["fair"], "value": value, "conf": conf, "stake": stake_for(conf)})
    return out


def table_lines(tips):
    lines = ["| Match | Time (NZ) | Bet | Odds | Chance | Fair odds | Value | Confidence | Stake |",
             "|---|---|---|---|---|---|---|---|---|"]
    for t in tips:
        odds = f"{t['odds']:.2f}{'*' if t['est'] else ''}"
        lines.append(f"| {t['match']} | {t['time']} | {t['bet']} | {odds} | {t['chance']:.0%} | "
                     f"{t['fair']:.2f} | {t['value']:+.1%} | {t['conf']}/10 | {t['stake']} |")
    lines += ["", "\\* estimated bookmaker price (combo bets aren't in the odds feed). "
              "Confidence comes from value: 5/10 = fair price, each +2% value adds a point. "
              "Bet only if Betcha pays more than the fair odds.", ""]
    return lines


def write_sheet(scored, now, tips=None):
    path = os.path.join(HERE, "fair_odds_latest.md")
    lines = [f"# Fair odds sheet ({now.astimezone(NZ):%a %d %b %Y, %H:%M} NZ time)", "",
             "Fair odds come from Pinnacle's prices (or the median bookmaker when Pinnacle has none).",
             "**Only bet if Betcha pays more than the fair odds.** At or below fair, the bet loses money over time.", ""]
    if tips:
        lines += ["## Tonight's tips table", ""] + table_lines(tips)
    for profile, g, mp, mat, lh, la in scored[:SHEET_MATCHES]:
        _, cands = candidates(g["home_team"], g["away_team"], mat, mp["best_h2h"])
        ko = kickoff(g).astimezone(NZ)
        lines += [f"## {g['home_team']} v {g['away_team']}",
                  f"{g['comp'].replace('soccer_', '').replace('_', ' ').title()} · kickoff {ko:%a %d %b %H:%M} NZ · "
                  f"expected goals {lh:.2f}-{la:.2f} ({mp['source']})", "",
                  "| Market | Chance | Fair odds (Betcha must beat) |", "|---|---|---|"]
        for c in cands:
            lines.append(f"| {c['selection']} | {c['p']:.0%} | {c['fair']:.2f} |")
        lines.append("")
    open(path, "w").write("\n".join(lines))
    return path


def slate_end(now):
    """Noon NZ time on the next morning after `now` (the end of betr's next slate)."""
    local = now.astimezone(NZ)
    noon = local.replace(hour=12, minute=0, second=0, microsecond=0)
    if local.hour >= 6:  # evening/daytime run: the slate ends tomorrow at noon
        noon += timedelta(days=1)
    return noon.astimezone(timezone.utc)


def main():
    now = datetime.now(timezone.utc)
    end = slate_end(now)
    # every active competition (or just the main leagues with --cheap) that has a game in the slate;
    # the sports and events lists are free, so only competitions with games cost credits
    pool_comps = CHEAP if "--cheap" in sys.argv else COMPETITIONS
    active = {x["key"] for x in get("/sports")[0]}
    comps = []
    for comp in pool_comps:
        if comp not in active:
            continue
        try:
            evs, _ = get(f"/sports/{comp}/events")
        except Exception:
            continue
        if any(now + timedelta(hours=1) <= kickoff(e) <= end for e in evs):
            comps.append(comp)
    if not comps:  # nothing before noon tomorrow (e.g. a winter break): no pick, no credits spent
        print("No games in the slate (until noon NZ tomorrow): no pick tonight.")
        cache = os.path.join(HERE, "..", "data", "odds_latest.json")  # empty, so value.py buys nothing either
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        json.dump({"fetched_utc": now.isoformat(), "games": []}, open(cache, "w"))
        return
    print(f"Competitions with games in the slate: {', '.join(c.replace('soccer_', '') for c in comps)}")
    games, left = [], None
    for comp in comps:
        try:
            data, left = get(f"/sports/{comp}/odds", regions="eu", markets="h2h,totals", oddsFormat="decimal")
        except Exception as e:
            print(f"skip {comp}: {e}")
            continue
        for g in data:
            g["comp"] = comp
            games.append(g)
    if not games:
        print("No games found.")
        return
    # keep the raw odds so value.py can reuse them without spending more credits
    cache = os.path.join(HERE, "..", "data", "odds_latest.json")
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    json.dump({"fetched_utc": now.isoformat(), "games": games}, open(cache, "w"))
    # next slate only: games from 1h from now until noon NZ time the next morning
    # (betr posts in the NZ evening and picks from the overnight/morning games)
    window = [g for g in games if now + timedelta(hours=1) <= kickoff(g) <= slate_end(now)]
    if not window:  # only the --cheap path gets here with nothing in the slate
        print("No games in the slate (until noon NZ tomorrow): no pick tonight.")
        return
    pool = window

    scored = []
    for g in pool:
        mp = market_probs(g)
        if not mp:
            continue
        lh, la, mat = fit_goals(mp["p1x2"], mp["p_over"], mp["line"])
        profile = COMPETITIONS.get(g["comp"], 1) + fame(g["home_team"]) + fame(g["away_team"])
        scored.append((profile, g, mp, mat, lh, la))
    scored.sort(key=lambda s: -s[0])

    print(f"Credits left: {left}\n")
    print("Top candidates by betr's profile (competition + famous teams):")
    for profile, g, *_ in scored[:5]:
        print(f"  {profile:4.1f}  {g['home_team']} v {g['away_team']}  "
              f"({g['comp'].replace('soccer_', '')}, {kickoff(g).astimezone(NZ):%a %H:%M} NZ)")

    profile, g, mp, mat, lh, la = scored[0]
    kind, families = story(mat, mp["p1x2"])
    fav, cands = candidates(g["home_team"], g["away_team"], mat, mp["best_h2h"])
    in_band = [c for c in cands if c["family"] in families and LOW <= c["price"] <= HIGH]
    pick = min(in_band, key=lambda c: abs(c["price"] - 1.55)) if in_band else None
    # betr's favourite bet lately: a big club to win & Under 5.5 goals
    if kind == "favourite" and fame(fav) >= 1.5:
        w55 = [c for c in in_band if c["spec"].endswith("_win&under:5.5")]
        if w55:
            pick = w55[0]
    print(f"\nPick of the night: {g['home_team']} v {g['away_team']}")
    print(f"  Story: {kind}.  Expected goals {lh:.2f} - {la:.2f} (from {mp['source']} odds)")
    if pick:
        est = " (estimated bookmaker price)" if pick["price_is_estimate"] else " (best price on offer)"
        print(f"  Bet: {pick['selection']} @ {pick['price']:.2f}{est}")
        print(f"  Fair chance {pick['p']:.0%}, fair odds {pick['fair']:.2f}, "
              f"expected return {pick['p'] * pick['price'] - 1:+.1%} per bet")
    else:
        print("  No market in the 1.45-1.73 band: betr would likely skip tonight.")

    if pick and "--no-log" not in sys.argv:
        import track
        track.add_row({
            "source": "generator", "posted_utc": now.isoformat(timespec="minutes"),
            "sport": g["comp"], "event_id": g["id"], "home": g["home_team"], "away": g["away_team"],
            "kickoff_utc": g["commence_time"], "selection": pick["selection"], "family": pick["family"],
            "spec": pick["spec"], "price": round(pick["price"], 2),
            "price_is_estimate": pick["price_is_estimate"], "stake": 1,
            "post_fair_odds": round(pick["fair"], 3),
        })
        print("  Logged to tracked.csv")

    tips = tips_table(scored)
    print("\nTips table (betr's format, honest chances):")
    for t in tips:
        print(f"  {t['match']:34s} {t['time']:9s} {t['bet']:36s} {t['odds']:.2f}{'*' if t['est'] else ' '} "
              f"{t['chance']:4.0%}  fair {t['fair']:.2f}  {t['value']:+.1%}  {t['conf']}/10  {t['stake']}")
    print(f"\nFair-odds sheet written: {write_sheet(scored, now, tips)}")


if __name__ == "__main__":
    main()
