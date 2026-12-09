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

## Does yesterday's high add information to weather guidance?

We repeated the comparison on the same test dates using the archived National Blend of Models station guidance (NBS). For each target we used the previous day's 06 UTC run and its maximum-temperature value at a 42-hour lead. Both estimates use that same forecast. The baseline adds each training error (observed minus predicted high) to the current predicted high and counts how often the result reaches 80°F. The conditional version uses only errors following the matching hot or cool day. Both counts use one extra hot and one extra cool observation. This is a retrospective comparison after the previous day's observed maximum is available.

| Station | Paired dates | Guidance Brier | Guidance with split | Brier reduction |
| --- | ---: | ---: | ---: | ---: |
| Chicago Midway | 20 | 0.04658 | 0.05799 | −0.01141 |
| New York Central Park | 11 | 0.07029 | 0.07752 | −0.00723 |

In Chicago, the 16 dates following a hot day contributed +0.00019 to the overall reduction. The four dates following a cooler day contributed −0.01160. On September 7 the high reached 80°F, while applying the cool-day branch had lowered the estimated chance from 48.8% to 40%. In New York the largest deterioration was on September 5, when the hot-day branch raised the estimate from 42.9% to 50% and the high stayed below 80°F. The smaller branch samples and one-season holdouts limit what we can infer about future forecasts.

Generate the paired inputs and score them from the repository root. The report includes every held-out date in descending order of absolute change in Brier loss.

```bash
python examples/conditional_weather/guidance_cases.py MDW | predict condition-map backtest --from -
python examples/conditional_weather/guidance_cases.py NYC | predict condition-map backtest --from -
```

[Chicago guidance archive](../market_workbench/chicago_20260917/research/raw/nbs_history.csv) · [New York guidance archive](../market_workbench/nyc_20260916/research/raw/nbs_history.csv)

## Do the two scores agree when they use exactly the same samples?

They still point in opposite directions at both stations. Conditioning on yesterday’s high slightly improved the forecast distribution for the actual temperature, as measured by the continuous ranked probability score (CRPS). It worsened the probability forecast for reaching 80°F on those same dates. Lower values are better within each score.

| Station | Held-out days | CRPS, baseline → conditional (°F) | Brier at ≥80°F, baseline → conditional |
| --- | ---: | ---: | ---: |
| Chicago Midway | 20 | 1.48037 → 1.47337 | 0.04438 → 0.05577 |
| New York Central Park | 11 | 0.87056 → 0.84552 | 0.06396 → 0.06566 |

We kept the same chronological split, 42-hour guidance, and realized hot/cool branches. For each target day, the baseline distribution adds each training residual to that day’s guidance. Each branch uses the residuals from its own training subset. We saved those equally weighted temperature samples separately from the outcomes. We then derived the event probability as the fraction of the exact same samples at or above 80°F. A sample of exactly 80°F counts as a hit. The two extra counts used in the earlier binary replay are omitted here.

For these whole-degree observations and samples, CRPS equals the sum of Brier losses across all whole-degree thresholds, multiplied by the 1°F spacing. We checked this identity for every date and both scored distributions. Performance can improve across thresholds in aggregate while getting worse at the one threshold that matters for a decision. On September 7 in Chicago the high was exactly 80°F. Conditioning cut the event probability from 48.7% to 38.5%, producing the largest Brier deterioration there. In New York removing the smoothing reduced the mean Brier deterioration from 0.00723 to 0.00169. These results describe the same small historical holdouts; the samples were reconstructed retrospectively.

[Daily forecast samples before scoring](frozen_samples.jsonl) · [Per-day probabilities, outcomes, and scores](same_sample_scores.csv) · [Experiment code](same_samples.py)

Reproduce from the repository root with Predict installed. The scoring step reads the frozen distributions and observed highs. It runs Predict's distribution scorer and paired condition backtest without refitting either forecast.

```bash
python examples/conditional_weather/same_samples.py freeze > /tmp/predict-weather-samples.jsonl
python examples/conditional_weather/same_samples.py score /tmp/predict-weather-samples.jsonl > /tmp/predict-weather-scores.csv
diff examples/conditional_weather/frozen_samples.jsonl /tmp/predict-weather-samples.jsonl
diff examples/conditional_weather/same_sample_scores.csv /tmp/predict-weather-scores.csv
```
