# Replay two independent CPI forecasts

Two independent Gemini calls received the same frozen evidence about the September 2026 US CPI release. Both assigned 60% to their high-gasoline-price scenario and 95% to the target in that scenario. Their other scenarios differed. A researcher can ask which case warrants examining those differences.

This retrospective comparison groups the scenarios in each submitted model by whether gasoline stays elevated or rises in late September. Each model's first scenario meets that description. The two remaining scenarios describe declines of varying sizes. This alignment is an analyst judgment about those descriptions. The original submissions used qualitative wording and gave no common numerical threshold. For prospective elicitation, register a common measurable threshold before the forecasters start.

| Submitted model | Elevated gas | Moderate decline | Larger decline | Headline |
| --- | --- | --- | --- | --- |
| A | 60% × 95% | 30% × 70% | 10% × 15% | 79.5% |
| B | 60% × 95% | 25% × 60% | 15% × 10% | 73.5% |

The first number in each cell is the scenario weight. The second is the target probability given that scenario. These are the initial assessments from the pilot. [Submission A](https://github.com/expectedparrot/predict/blob/main/examples/cpi_partition_20260918/run/assessment/submissions/trial_9d71b6a5f76fe8b611818069.json) · [Submission B](https://github.com/expectedparrot/predict/blob/main/examples/cpi_partition_20260918/run/assessment/submissions/trial_50544874fcd0733ca98a3c73.json)

Run in a fresh directory. The two condition maps preserve each assessment's original headline when collapsing its two decline scenarios.

```bash
predict init cpi-replay
cd cpi-replay
predict question add "Will September's published US CPI-U monthly increase exceed 0.2% (seasonally adjusted)?" --kind simulation --id cpi --deadline 2026-11-01 --yes "The published change exceeds 0.2%." --source "BLS CPI release"
predict question add "Does gasoline stay elevated in the model's late-September scenario?" --kind simulation --id gas --deadline 2026-10-01 --yes "The scenario describes prices holding at mid-month highs or rising." --source "Archived scenario descriptions and EIA weekly gasoline prices"
for name in a b; do
  predict condition-map new "$name" cpi --forecaster "$name"
  predict condition-map split "$name" root gas
  predict condition-map forecast "$name" root 60% --reason "Weight of the high-gas scenario."
  predict condition-map forecast "$name" root.yes 95% --reason "Submitted target probability in the high-gas scenario."
done
predict condition-map forecast a root.no 56.25% --reason "(0.30 × 0.70 + 0.10 × 0.15) / 0.40"
predict condition-map forecast b root.no 41.25% --reason "(0.25 × 0.60 + 0.15 × 0.10) / 0.40"
for name in a b; do
  predict net import "$name" --from-condition-map "$name"
  predict net save "$name"
done
predict net disagree a@1 b@1 --format text
```

The headline gap is 6 percentage points. If gas stays elevated, both estimates become 95%. On the decline branch the gap widens to 15 points. Both forecasters give that branch 40%. Look at the late-September weekly gasoline readings first. If prices fell, inspect how each forecaster combined the size of the decline with core inflation.
