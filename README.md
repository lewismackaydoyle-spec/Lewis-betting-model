# Over/Under 2.5 goals model

Predicts the chance of 3+ goals in matches in the top two divisions of England, Spain,
Germany, Italy and France. It compares that chance with bookmaker odds and back-tests
the betting rules on past matches.

## Run

    pip install numpy scipy pandas
    python3 backtest.py      # walk-forward back-test (about 15 s)
    python3 evaluate.py      # accuracy and profit of each rule
    python3 predict.py       # download latest data, price upcoming fixtures,
                             # write output/*.json for the dashboard

Data comes from football-data.co.uk. Weekend fixtures usually appear there on Thursday or Friday.

## Files

- `model.py`: team attack and defence ratings (goals blended with shots on target,
  time-weighted, Dixon-Coles low-score correction), giving P(over 2.5).
- `backtest.py`: refits every week on past matches only, then predicts the next week.
- `evaluate.py`: log loss against the market, and flat-stake profit for each rule.
- `predict.py`: upcoming fixtures, plus the JSON files the dashboard reads.

## Results (back-test, July 2021 to Dec 2026, about 17,000 matches)

| Forecast | Log loss (lower is better) |
|---|---|
| Coin flip | 0.693 |
| This model | 0.681 |
| Bookmakers' average price | 0.676 |
| Pinnacle | 0.676 |

| Rule | Bets | Return per bet |
|---|---|---|
| Model edge >= 5%, average odds | 5,035 | -7.0% |
| Model edge >= 5%, best odds | 8,875 | -3.0% |
| Best odds beat Pinnacle's fair price by 2%+ | 647 | +13.9% |

The model doesn't beat the market. Fitted together with the market price, the model gets a
weight of about 0.03, so it adds almost nothing. Only line shopping against Pinnacle made
money. Pinnacle prices disappear from this data source in 2025, so that rule needs a
live odds feed that includes Pinnacle (e.g. The Odds API) to run now.
