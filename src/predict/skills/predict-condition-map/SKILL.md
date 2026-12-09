---
name: predict-condition-map
description: Elicit conditional sub-forecasts in a branching question tree and score the branches that resolve.
---

# Map a conditional forecast

Work in the initialized project folder. Register the target and observable conditions with `predict question add` and explicit resolution criteria. Reuse the same question IDs when forecasters mean the same event.

```bash
predict condition-map new launch-map launch --forecaster analyst
predict condition-map split launch-map root permission
predict condition-map forecast launch-map root 40% --reason "Illustrative chance of early permission."
predict condition-map forecast launch-map root.yes 60% --reason "Illustrative launch chance with early permission."
predict condition-map forecast launch-map root.no 25% --reason "Illustrative launch chance without early permission."
predict condition-map show launch-map --json
```

At a split, estimate the condition given the path so far. At a leaf, estimate the target given every answer on the path. The illustrative inputs imply 39% overall. Split a leaf again to model a further condition on that path. Include `--evidence PACKET:RECORD` when an estimate uses a captured finding.

To prioritize a split, inspect `expected_brier_reduction` in the JSON. It combines the chance of each answer with how far apart the branch forecasts are. It describes the expected gain under the map’s own assumptions.

To compare a prewritten branch with an independently stated headline, forecast the target at `root` before splitting it. Write down the completed map revision before the condition resolves. Once both outcomes are recorded, run `predict condition-map backtest --map NAME@REVISION`. Repeat `--map` for additional cases. Inspect `excluded` for late inputs and the per-case `source` for forecast times and resolution IDs. Choose `--baseline implied` when the comparison calls for a weighted headline.

For a dated series with an existing baseline, use `predict schema condition_backtest` and `predict condition-map backtest --from series.json`. Read the paired Brier reduction, each branch’s observed and scored counts, exclusions, and the dated cases with the largest changes.

After outcomes are recorded, run `predict condition-map score launch-map --revision N` on the forecast revision you want to evaluate. To compare two maps before resolution, import each with `predict net import NAME --from-condition-map MAP`, then follow `predict skills show predict-event-network`.
