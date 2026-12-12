"""Download 1-minute Nasdaq-100 futures bars from Databento into data/.

    python3 fetch_databento.py --cost                     # price check only, free
    python3 fetch_databento.py                            # download; refuses if over --max-cost
    python3 fetch_databento.py --start 2019-01-01 --max-cost 30

The key comes from the DATABENTO_API_KEY environment variable. If that isn't set,
a placeholder is sent and the environment's network secret for hist.databento.com
supplies the real key on the way out.

Symbol NQ.v.0 is Databento's continuous front-month contract, rolled on volume.
Prices are not back-adjusted, so there is a jump at each quarterly roll; the
bot is flat every night, so this mainly affects indicators that span days.
"""
import argparse
import base64
import csv
import io
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

API = "https://hist.databento.com/v0"
DATA = Path(__file__).parent / "data"


def _ctx():
    ca = os.environ.get("SSL_CERT_FILE") or os.environ.get("REQUESTS_CA_BUNDLE")
    if not ca and Path("/root/.ccr/ca-bundle.crt").exists():
        ca = "/root/.ccr/ca-bundle.crt"
    return ssl.create_default_context(cafile=ca) if ca else ssl.create_default_context()


def call(endpoint, params):
    key = os.environ.get("DATABENTO_API_KEY", "db-placeholder")
    auth = base64.b64encode(f"{key}:".encode()).decode()
    req = urllib.request.Request(f"{API}/{endpoint}", data=urllib.parse.urlencode(params).encode(),
                                 headers={"Authorization": f"Basic {auth}"})
    try:
        with urllib.request.urlopen(req, context=_ctx(), timeout=600) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:500]
        if e.code == 401:
            sys.exit("Databento refused the key (401). Add it as a network secret for "
                     "hist.databento.com or set DATABENTO_API_KEY, then start a new session.")
        sys.exit(f"Databento error {e.code}: {body}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="NQ.v.0", help="continuous symbol (NQ.v.0 or MNQ.v.0)")
    ap.add_argument("--start", default="2019-01-01")
    ap.add_argument("--end", default=date.today().isoformat())
    ap.add_argument("--max-cost", type=float, default=25.0, help="refuse above this many US$")
    ap.add_argument("--cost", action="store_true", help="only print the price")
    a = ap.parse_args()

    params = {"dataset": "GLBX.MDP3", "symbols": a.symbol, "stype_in": "continuous",
              "schema": "ohlcv-1m", "start": a.start, "end": a.end}
    cost = float(json.loads(call("metadata.get_cost", params)))
    print(f"{a.symbol} 1-minute bars {a.start} to {a.end}: US${cost:.2f}")
    if a.cost:
        return
    if cost > a.max_cost:
        sys.exit(f"Over the US${a.max_cost:.2f} limit; nothing downloaded. Raise --max-cost to proceed.")

    raw = call("timeseries.get_range", {**params, "encoding": "csv", "pretty_px": "true",
                                        "pretty_ts": "true", "map_symbols": "true"})
    rows = csv.DictReader(io.StringIO(raw.decode()))
    DATA.mkdir(exist_ok=True)
    out = DATA / f"{a.symbol.split('.')[0].lower()}_1min.csv"
    n = 0
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["timestamp", "open", "high", "low", "close", "volume", "contract"])
        for r in rows:
            w.writerow([r["ts_event"], r["open"], r["high"], r["low"], r["close"],
                        r["volume"], r.get("symbol", "")])
            n += 1
    print(f"Saved {n:,} bars to {out.relative_to(Path(__file__).parent)} (timestamps in UTC).")
    print(f"Next: python3 backtest.py --csv {out.relative_to(Path(__file__).parent)} --tz UTC")


if __name__ == "__main__":
    main()
