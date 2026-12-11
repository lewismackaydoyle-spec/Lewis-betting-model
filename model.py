"""Over/under 2.5 goals model for European football.

Approach (Dixon-Coles style):
  home goals ~ Poisson(exp(mu + home + att[home] - def[away]))
  away goals ~ Poisson(exp(mu +        att[away] - def[home]))
  - recent matches weigh more (exponential time decay)
  - a small ridge penalty keeps teams with few games near average
  - a Dixon-Coles "rho" corrects the 0-0 / 1-0 / 0-1 / 1-1 scores
Each country's top two divisions are fitted together, so promoted
teams already have a rating when they arrive.
"""
from __future__ import annotations

import glob
import os

import numpy as np
import pandas as pd
from scipy.optimize import minimize, minimize_scalar
from scipy.stats import poisson

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

COUNTRIES = {
    "England": ["E0", "E1"],
    "Spain": ["SP1", "SP2"],
    "Germany": ["D1", "D2"],
    "Italy": ["I1", "I2"],
    "France": ["F1", "F2"],
}
DIV_TO_COUNTRY = {d: c for c, ds in COUNTRIES.items() for d in ds}
DIV_NAMES = {
    "E0": "Premier League", "E1": "Championship",
    "SP1": "La Liga", "SP2": "La Liga 2",
    "D1": "Bundesliga", "D2": "2. Bundesliga",
    "I1": "Serie A", "I2": "Serie B",
    "F1": "Ligue 1", "F2": "Ligue 2",
}

XI = 0.0019          # time decay per day (half-life ~1 year)
RIDGE = 2.0          # penalty on team ratings
SHOT_WEIGHT = 0.7    # 0 = rate teams on goals only, 1 = on shots on target only
WINDOW_DAYS = 3 * 365
MAX_GOALS = 10


def _odds_cols(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    for key, over, under in [("avg", "Avg>2.5", "Avg<2.5"),
                             ("max", "Max>2.5", "Max<2.5"),
                             ("pin", "P>2.5", "P<2.5"),
                             ("b365", "B365>2.5", "B365<2.5"),
                             ("avgc", "AvgC>2.5", "AvgC<2.5"),
                             ("pinc", "PC>2.5", "PC<2.5")]:
        out[f"{key}_over"] = pd.to_numeric(df.get(over), errors="coerce")
        out[f"{key}_under"] = pd.to_numeric(df.get(under), errors="coerce")
    # older files name the average columns BbAv>2.5
    if "BbAv>2.5" in df:
        out["avg_over"] = out["avg_over"].fillna(pd.to_numeric(df["BbAv>2.5"], errors="coerce"))
        out["avg_under"] = out["avg_under"].fillna(pd.to_numeric(df["BbAv<2.5"], errors="coerce"))
    odds = [c for c in out.columns]
    out[odds] = out[odds].where(out[odds] > 1.01)   # 0 or 1.0 means missing
    return out


def _read(path: str) -> pd.DataFrame:
    try:
        return pd.read_csv(path, encoding="utf-8-sig", on_bad_lines="skip")
    except UnicodeDecodeError:
        return pd.read_csv(path, encoding="latin-1", on_bad_lines="skip")


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df.rename(columns=lambda c: str(c).replace("\ufeff", "").replace("\u00ef\u00bb\u00bf", "").strip())
    df = df.dropna(subset=["HomeTeam", "AwayTeam"])
    base = pd.DataFrame({
        "div": df["Div"],
        "date": pd.to_datetime(df["Date"], dayfirst=True, format="mixed"),
        "time": df.get("Time"),
        "home": df["HomeTeam"].str.strip(),
        "away": df["AwayTeam"].str.strip(),
        "hg": pd.to_numeric(df.get("FTHG"), errors="coerce"),
        "ag": pd.to_numeric(df.get("FTAG"), errors="coerce"),
        "hst": pd.to_numeric(df.get("HST"), errors="coerce"),
        "ast": pd.to_numeric(df.get("AST"), errors="coerce"),
    })
    return pd.concat([base, _odds_cols(df)], axis=1)


def load_results() -> pd.DataFrame:
    frames = []
    for f in sorted(glob.glob(os.path.join(DATA, "*_*.csv"))):
        div, season = os.path.basename(f)[:-4].split("_")
        if div not in DIV_TO_COUNTRY:
            continue
        try:
            raw = _read(f)
        except pd.errors.EmptyDataError:
            continue
        d = _clean(raw)
        d["season"] = season
        frames.append(d)
    df = pd.concat(frames, ignore_index=True).dropna(subset=["hg", "ag"])
    df["country"] = df["div"].map(DIV_TO_COUNTRY)
    return df.sort_values("date").reset_index(drop=True)


def load_fixtures() -> pd.DataFrame:
    raw = _read(os.path.join(DATA, "fixtures.csv"))
    df = _clean(raw)
    df = df[df["div"].isin(DIV_TO_COUNTRY)].copy()
    df["country"] = df["div"].map(DIV_TO_COUNTRY)
    return df.reset_index(drop=True)


class GoalsModel:
    def __init__(self, shot_weight: float = SHOT_WEIGHT):
        self.shot_weight = shot_weight

    def fit(self, matches: pd.DataFrame, as_of: pd.Timestamp) -> "GoalsModel":
        m = matches[(matches["date"] < as_of) &
                    (matches["date"] >= as_of - pd.Timedelta(days=WINDOW_DAYS))]
        teams = sorted(set(m["home"]) | set(m["away"]))
        self.idx = {t: i for i, t in enumerate(teams)}
        n = len(teams)
        hi = m["home"].map(self.idx).to_numpy()
        ai = m["away"].map(self.idx).to_numpy()
        hg = m["hg"].to_numpy(float)
        ag = m["ag"].to_numpy(float)
        w = np.exp(-XI * (as_of - m["date"]).dt.days.to_numpy())
        # Shots on target turned into "expected goals" at the league's
        # conversion rate, then mixed with real goals. Goals are noisy;
        # shots on target say more about how many chances a team creates.
        hg0, ag0 = hg.copy(), ag.copy()
        hs, as_ = m["hst"].to_numpy(float), m["ast"].to_numpy(float)
        has = ~np.isnan(hs) & ~np.isnan(as_)
        if self.shot_weight > 0 and has.sum() > 50:
            conv = (hg[has].sum() + ag[has].sum()) / (hs[has].sum() + as_[has].sum())
            sw = self.shot_weight
            hg = np.where(has, (1 - sw) * hg + sw * conv * np.nan_to_num(hs), hg)
            ag = np.where(has, (1 - sw) * ag + sw * conv * np.nan_to_num(as_), ag)

        def nll(x):
            mu, home = x[0], x[1]
            att, dfn = x[2:2 + n], x[2 + n:]
            lh = np.exp(mu + home + att[hi] - dfn[ai])
            la = np.exp(mu + att[ai] - dfn[hi])
            f = np.sum(w * (lh - hg * np.log(lh) + la - ag * np.log(la)))
            f += RIDGE * (att @ att + dfn @ dfn)
            rh, ra = w * (lh - hg), w * (la - ag)   # d/d(log lambda)
            g = np.zeros_like(x)
            g[0] = rh.sum() + ra.sum()
            g[1] = rh.sum()
            g[2:2 + n] = np.bincount(hi, rh, n) + np.bincount(ai, ra, n) + 2 * RIDGE * att
            g[2 + n:] = -np.bincount(ai, rh, n) - np.bincount(hi, ra, n) + 2 * RIDGE * dfn
            return f, g

        x0 = np.zeros(2 + 2 * n)
        x0[0] = np.log(max(hg.mean(), 0.1))
        res = minimize(nll, x0, jac=True, method="L-BFGS-B")
        x = res.x
        self.mu, self.home = x[0], x[1]
        self.att, self.dfn = x[2:2 + n], x[2 + n:]

        # Dixon-Coles low-score correction, fitted on its own
        lh = np.exp(self.mu + self.home + self.att[hi] - self.dfn[ai])
        la = np.exp(self.mu + self.att[ai] - self.dfn[hi])

        def rho_nll(r):
            tau = np.ones_like(lh)
            tau = np.where((hg0 == 0) & (ag0 == 0), 1 - lh * la * r, tau)
            tau = np.where((hg0 == 0) & (ag0 == 1), 1 + lh * r, tau)
            tau = np.where((hg0 == 1) & (ag0 == 0), 1 + la * r, tau)
            tau = np.where((hg0 == 1) & (ag0 == 1), 1 - r, tau)
            return -np.sum(w * np.log(np.clip(tau, 1e-9, None)))

        self.rho = minimize_scalar(rho_nll, bounds=(-0.2, 0.2), method="bounded").x
        return self

    def rates(self, home: str, away: str):
        h, a = self.idx.get(home), self.idx.get(away)
        if h is None or a is None:
            return None
        lh = np.exp(self.mu + self.home + self.att[h] - self.dfn[a])
        la = np.exp(self.mu + self.att[a] - self.dfn[h])
        return lh, la

    def score_matrix(self, lh: float, la: float) -> np.ndarray:
        g = np.arange(MAX_GOALS + 1)
        mat = np.outer(poisson.pmf(g, lh), poisson.pmf(g, la))
        r = self.rho
        mat[0, 0] *= 1 - lh * la * r
        mat[0, 1] *= 1 + lh * r
        mat[1, 0] *= 1 + la * r
        mat[1, 1] *= 1 - r
        return mat / mat.sum()

    def p_over(self, home: str, away: str):
        r = self.rates(home, away)
        if r is None:
            return None
        mat = self.score_matrix(*r)
        i, j = np.indices(mat.shape)
        return float(mat[(i + j) >= 3].sum()), r[0], r[1]


def market_prob_over(over: float, under: float) -> float:
    """Bookmaker's implied P(over), with the margin removed proportionally."""
    po, pu = 1 / over, 1 / under
    return po / (po + pu)
