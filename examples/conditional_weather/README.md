# Did knowing today's high improve tomorrow's forecast?

At Chicago Midway, using today's observed high lowered the average Brier loss for tomorrow's high by **0.00357** across 20 held-out days. At New York Central Park, it raised loss by **0.01173** across 11 days. Both maps expected a small benefit from observing the condition.

| Station | Training transitions | Held-out targets (hot / cool previous day) | P(hot tomorrow) | P(hot tomorrow given hot / cool today) | Expected Brier reduction | Held-out headline → branch loss |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Chicago Midway | 39 | 20 (16 / 4) | 65.24% | 67.86% / 60.00% | 0.00137 | 0.18179 → 0.17822 |
| New York Central Park | 19 | 11 (4 / 7) | 52.15% | 50.00% / 54.55% | 0.00052 | 0.26025 → 0.27198 |

We used every daily maximum in two archived station series. “Hot” meant at least 80°F for both the condition and the target. We fixed the threshold and the chronological two-thirds split before calculating the held-out scores. Training ended August 26 in Chicago and September 4 in New York. Both holdouts ended September 15, 2026. [Chicago observations](../market_workbench/chicago_20260917/research/raw/observed_history.csv) · [New York observations](../market_workbench/nyc_20260916/research/raw/observed_history.csv)

For each city, we fitted one map to consecutive pairs in the training period. The root condition uses the observed frequency of a hot first day. Each branch uses the proportion of hot second days, with one extra hot and one extra cool count for smoothing. We froze the map, then chose each held-out branch using only the previous day's observation. The headline and realized branch were scored against exactly the same target day. The first held-out target uses the last training day as its condition.

In New York the training data actually put the hot-day branch *below* the cool-day branch. The map's expected Brier reduction measures the value of knowing the branch if its probabilities are right. A short series can estimate those probabilities poorly. These overlapping day pairs come from one late-summer period per station, and this replay fits models to historical observations. It cannot establish a general advantage for weather forecasting.

## Reproduce

From the repository root, with Predict installed in the Python environment, run this command. It creates temporary projects, builds both maps through the CLI, and prints source hashes, probabilities, and each held-out score. The saved results use positive reductions for lower Brier loss.

```bash
python examples/conditional_weather/replay.py
```

[Replay code](replay.py) · [Per-day results](results.json)
