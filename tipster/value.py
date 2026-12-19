"""Value bets: prices that beat Pinnacle's fair odds (the one method that made money in the back-test).

For each game in the next slate (until noon NZ the next morning) it removes Pinnacle's margin to get
fair odds for win/draw/win and the .5 goal lines, then finds the best price at any other bookmaker.
Bets with a value of at least MIN_EDGE are listed; the best one per match (top MAX_PICKS) is logged
to tracked.csv as source "value", so the tracker settles and reports them next to betr and the generator.

The best price is usually at a European bookmaker, not Betcha: the test measures whether the method
works, and on Betcha the rule stays "only bet above the fair odds".

  python3 tipster/value.py            # uses the generator's cached odds if under 3 hours old
  python3 tipster/value.py --no-log   # list only
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import generator as G

EXCHANGES = {"betfair_ex_eu", "betfair_ex_uk", "betfair_ex_au", "matchbook", "smarkets", "betfair_sb_uk"}  # commission (~2-5%) eats the edge
MIN_EDGE = 0.02   # at least 2% above fair
MAX_ODDS = 3.0    # the back-test only made money below 3.0
MAX_PICKS = 3     # one per match, best first


def load_games(now):
    cache = os.path.join(G.HERE, "..", "data", "odds_latest.json")
    if os.path.exists(cache):
        c = json.load(open(cache))
        if now - datetime.fromisoformat(c["fetched_utc"]) < timedelta(hours=3):
            return c["games"], "cached"
    games = []
    for comp in G.CHEAP:
        data, left = G.get(f"/sports/{comp}/odds", regions="eu", markets="h2h,totals", oddsFormat="decimal")
        for g in data:
            g["comp"] = comp
            games.append(g)
    return games, f"fetched, credits left {left}"


def spec_of(g, market, name, point):
    if market == "h2h":
        return {g["home_team"]: "H_win", g["away_team"]: "A_win", "Draw": "draw"}[name]
    return f"{name.lower()}:{point}"


def value_bets(games, now):
    end = G.slate_end(now)
    out = []
    for g in games:
        k = G.kickoff(g)
        if not (now + timedelta(hours=1) <= k <= end):
            continue
        pin = next((b for b in g["bookmakers"] if b["key"] == "pinnacle"), None)
        if not pin:
            continue
        for mk in pin["markets"]:
            if mk["key"] not in ("h2h", "totals"):
                continue
            groups = {}
            for o in mk["outcomes"]:
                groups.setdefault(o.get("point"), []).append(o)
            for pt, outs in groups.items():
                if len(outs) < 2 or (pt is not None and pt % 1 != 0.5):
                    continue  # whole and quarter goal lines can push: skip them
                inv = sum(1 / o["price"] for o in outs)
                for o in outs:
                    fair = o["price"] * inv
                    best, book = 0, None
                    for b in g["bookmakers"]:
                        if b["key"] == "pinnacle" or b["key"] in EXCHANGES:
                            continue
                        for m in b["markets"]:
                            if m["key"] != mk["key"]:
                                continue
                            for x in m["outcomes"]:
                                if x["name"] == o["name"] and x.get("point") == pt and x["price"] > best:
                                    best, book = x["price"], b["title"]
                    edge = best / fair - 1 if book else -1
                    if edge >= MIN_EDGE and best <= MAX_ODDS:
                        sel = o["name"] + (" win" if mk["key"] == "h2h" and o["name"] != "Draw" else "")
                        if pt is not None:
                            sel = f"{o['name']} {pt} goals"
                        out.append({"g": g, "edge": edge, "price": best, "book": book, "fair": fair,
                                    "selection": sel, "spec": spec_of(g, mk["key"], o["name"], pt),
                                    "family": "Win" if mk["key"] == "h2h" else "Goals"})
    out.sort(key=lambda v: -v["edge"])
    picks, seen = [], set()
    for v in out:
        if v["g"]["id"] not in seen:
            seen.add(v["g"]["id"])
            picks.append(v)
    return picks[:MAX_PICKS]


def main():
    now = datetime.now(timezone.utc)
    games, how = load_games(now)
    picks = value_bets(games, now)
    print(f"Odds: {how}")
    if not picks:
        print(f"No value bets tonight (none at least {MIN_EDGE:.0%} above fair odds, under {MAX_ODDS}).")
        return
    print("\n| Match | Time (NZ) | Bet | Best price | Where | Fair odds | Value |\n|---|---|---|---|---|---|---|")
    for v in picks:
        g = v["g"]
        print(f"| {g['home_team']} v {g['away_team']} | {G.kickoff(g).astimezone(G.NZ):%a %H:%M} | {v['selection']} "
              f"| {v['price']:.2f} | {v['book']} | {v['fair']:.2f} | {v['edge']:+.1%} |")
    if "--no-log" in sys.argv:
        return
    import track
    n = 0
    for v in picks:
        g = v["g"]
        n += track.add_row({
            "source": "value", "posted_utc": now.isoformat(timespec="minutes"), "sport": g["comp"],
            "event_id": g["id"], "home": g["home_team"], "away": g["away_team"],
            "kickoff_utc": g["commence_time"], "selection": v["selection"], "family": v["family"],
            "spec": v["spec"], "price": round(v["price"], 2), "price_is_estimate": False, "stake": 1,
            "post_fair_odds": round(v["fair"], 3), "notes": f"best price at {v['book']}",
        })
    print(f"\nLogged {n} value bet(s) to tracked.csv")


if __name__ == "__main__":
    main()
