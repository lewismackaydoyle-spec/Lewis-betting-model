"""Track betr's picks and the generator's picks: prices before kickoff, results, and a report.

  python3 tipster/track.py add-betr --sport soccer_spain_la_liga --team Barcelona \
        --selection "Barcelona win & Under 5.5" --spec "A_win&under:5.5" --price 1.52 \
        [--stake 1] [--family Win+goals] [--posted "2026-12-11 22:30"]   # NZ time, default now
  python3 tipster/track.py close     # odds before kickoff for picks starting within 4 hours
  python3 tipster/track.py settle    # final scores for finished matches
  python3 tipster/track.py report    # writes report.md and prints it

Specs are relative to the API's home and away teams (H_ / A_); see generator.spec_mask.
"""
import argparse
import csv
import os
from datetime import datetime, timedelta, timezone

import numpy as np

import generator as G

PATH = os.path.join(G.HERE, "tracked.csv")
COLS = ["source", "posted_utc", "sport", "event_id", "home", "away", "kickoff_utc", "selection",
        "family", "spec", "price", "price_is_estimate", "stake", "post_fair_odds",
        "close_fair_odds", "close_checked_utc", "home_goals", "away_goals", "result", "profit", "notes"]
CLOSE_WINDOW = timedelta(hours=4)


def now():
    return datetime.now(timezone.utc)


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def load():
    if not os.path.exists(PATH):
        return []
    with open(PATH, newline="") as f:
        return list(csv.DictReader(f))


def save(rows):
    with open(PATH, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in COLS})


def add_row(row):
    rows = load()
    if any(r["source"] == row["source"] and r["event_id"] == row["event_id"] and r["spec"] == row["spec"]
           for r in rows):
        return False
    rows.append(row)
    save(rows)
    return True


def fair_odds(game, spec):
    mp = G.market_probs(game)
    if not mp:
        return None
    _, _, mat = G.fit_goals(mp["p1x2"], mp["p_over"], mp["line"])
    return 1 / max(G.spec_prob(spec, mat), 1e-9)


def odds_for(sport):
    data, left = G.get(f"/sports/{sport}/odds", regions="eu", markets="h2h,totals", oddsFormat="decimal")
    return {g["id"]: g for g in data}, left


def add_betr(a):
    games, left = odds_for(a.sport)
    hits = [g for g in games.values() if a.team.lower() in (g["home_team"] + " " + g["away_team"]).lower()]
    hits.sort(key=lambda g: g["commence_time"])
    if not hits:
        raise SystemExit(f"No upcoming {a.sport} game found for {a.team!r}")
    g = hits[0]
    G.spec_mask(a.spec, (3, 3))  # validates the spec
    posted = (datetime.strptime(a.posted, "%Y-%m-%d %H:%M").replace(tzinfo=G.NZ).astimezone(timezone.utc)
              if a.posted else now())
    fo = fair_odds(g, a.spec)
    row = {"source": "betr", "posted_utc": posted.isoformat(timespec="minutes"), "sport": a.sport,
           "event_id": g["id"], "home": g["home_team"], "away": g["away_team"],
           "kickoff_utc": g["commence_time"], "selection": a.selection, "family": a.family,
           "spec": a.spec, "price": a.price, "price_is_estimate": False, "stake": a.stake,
           "post_fair_odds": round(fo, 3) if fo else "",
           "notes": "" if not a.posted else "fair odds taken when logged, not when posted"}
    added = add_row(row)
    print(f"{'Logged' if added else 'Already logged'}: {g['home_team']} v {g['away_team']} "
          f"({g['commence_time']}) | {a.selection} @ {a.price} | fair now {fo:.2f} | credits left {left}")


def close(_):
    rows, t = load(), now()
    due = [r for r in rows if not r["result"] and not r["event_id"].startswith("manual-")
           and timedelta(0) < ts(r["kickoff_utc"]) - t <= CLOSE_WINDOW]
    if not due:
        print("No picks kicking off within 4 hours.")
        return
    for sport in sorted({r["sport"] for r in due}):
        games, left = odds_for(sport)
        for r in due:
            if r["sport"] != sport:
                continue
            g = games.get(r["event_id"])
            fo = fair_odds(g, r["spec"]) if g else None
            if fo:
                r["close_fair_odds"], r["close_checked_utc"] = round(fo, 3), t.isoformat(timespec="minutes")
                print(f"{r['source']:9} {r['home']} v {r['away']} | {r['selection']}: "
                      f"taken {r['price']}, fair before kickoff {fo:.2f}")
        print(f"credits left {left}")
    save(rows)


def settle(_):
    rows, t = load(), now()
    due = [r for r in rows if not r["result"] and not r["event_id"].startswith("manual-")  # not in the feed: settle by hand
           and t - ts(r["kickoff_utc"]) > timedelta(hours=2, minutes=30)]
    if not due:
        print("Nothing to settle.")
        return
    for sport in sorted({r["sport"] for r in due}):
        data, left = G.get(f"/sports/{sport}/scores", daysFrom=3)
        by_id = {g["id"]: g for g in data}
        for r in due:
            g = by_id.get(r["event_id"]) if r["sport"] == sport else None
            if not g or not g.get("completed") or not g.get("scores"):
                continue
            s = {x["name"]: int(x["score"]) for x in g["scores"]}
            hg, ag = s[r["home"]], s[r["away"]]
            n = max(hg, ag) + 1
            won = bool(G.spec_mask(r["spec"], (n, n))[hg, ag])
            stake = float(r["stake"] or 1)
            r.update(home_goals=hg, away_goals=ag, result="W" if won else "L",
                     profit=round(stake * (float(r["price"]) - 1) if won else -stake, 3))
            print(f"{r['source']:9} {r['home']} {hg}-{ag} {r['away']} | {r['selection']}: {r['result']}")
        print(f"credits left {left}")
    save(rows)


def night(r):
    # betr posts late evening NZ time, sometimes after midnight: shift 6h so a post belongs to its evening
    return (ts(r["posted_utc"]).astimezone(G.NZ) - timedelta(hours=6)).date()


def report(_):
    rows = load()
    out = ["# Tracking report", "", f"Updated {now().astimezone(G.NZ):%a %d %b %Y %H:%M} NZ time", ""]
    out += ["## 1. Does the generator pick what betr picks?", ""]
    nights = {}
    for r in rows:
        nights.setdefault(night(r), {}).setdefault(r["source"], r)
    both = {n: v for n, v in nights.items() if "betr" in v and "generator" in v}
    if both:
        same_match = sum(v["betr"]["event_id"] == v["generator"]["event_id"] for v in both.values())
        same_family = sum(v["betr"]["family"] == v["generator"]["family"] for v in both.values())
        exact = sum(v["betr"]["event_id"] == v["generator"]["event_id"] and v["betr"]["spec"] == v["generator"]["spec"]
                    for v in both.values())
        out += [f"Nights with both picks: **{len(both)}**", "",
                "| Agreement | Nights |", "|---|---|",
                f"| Same match | {same_match} of {len(both)} |",
                f"| Same type of bet | {same_family} of {len(both)} |",
                f"| Exactly the same bet | {exact} of {len(both)} |", "",
                "| Night | betr | Generator |", "|---|---|---|"]
        for n in sorted(both):
            b, gpk = both[n]["betr"], both[n]["generator"]
            out.append(f"| {n:%a %d %b} | {b['home']} v {b['away']}: {b['selection']} @ {b['price']} "
                       f"| {gpk['home']} v {gpk['away']}: {gpk['selection']} @ {gpk['price']} |")
    else:
        out.append("No nights with both picks logged yet.")
    out.append("")

    out += ["## 2. Do the picks beat the price before kickoff?", "",
            "Price edge = price taken ÷ fair odds just before kickoff − 1. Positive on average means skill; "
            "negative means the market disagreed.", "",
            "| Source | Picks with a pre-kickoff price | Average price edge | Beat fair price | Fair odds shortened after posting |",
            "|---|---|---|---|---|"]
    for src in ("betr", "generator", "value"):
        rs = [r for r in rows if r["source"] == src and r["close_fair_odds"]]
        if not rs:
            out.append(f"| {src} | 0 | – | – | – |")
            continue
        edge = [float(r["price"]) / float(r["close_fair_odds"]) - 1 for r in rs]
        moved = [r for r in rs if r["post_fair_odds"]]
        short = sum(float(r["close_fair_odds"]) < float(r["post_fair_odds"]) for r in moved)
        out.append(f"| {src} | {len(rs)} | {np.mean(edge):+.1%} | {sum(e > 0 for e in edge)} of {len(rs)} "
                   f"| {short} of {len(moved)} |")
    out += ["", "## 3. Results", "", "| Source | Settled | Won | Profit (units) | Return per unit staked |",
            "|---|---|---|---|---|"]
    for src in ("betr", "generator", "value"):
        rs = [r for r in rows if r["source"] == src and r["result"]]
        stake = sum(float(r["stake"] or 1) for r in rs)
        prof = sum(float(r["profit"]) for r in rs)
        out.append(f"| {src} | {len(rs)} | {sum(r['result'] == 'W' for r in rs)} | {prof:+.2f} | "
                   f"{(prof / stake if stake else 0):+.1%} |")
    out += ["", f"Pending (not settled): {sum(not r['result'] for r in rows)}", ""]
    text = "\n".join(out)
    open(os.path.join(G.HERE, "report.md"), "w").write(text)
    print(text)


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add-betr")
    a.add_argument("--sport", required=True)
    a.add_argument("--team", required=True)
    a.add_argument("--selection", required=True)
    a.add_argument("--spec", required=True)
    a.add_argument("--price", type=float, required=True)
    a.add_argument("--stake", type=float, default=1)
    a.add_argument("--family", default="")
    a.add_argument("--posted", default="")
    a.set_defaults(fn=add_betr)
    for name, fn in [("close", close), ("settle", settle), ("report", report)]:
        sub.add_parser(name).set_defaults(fn=fn)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
