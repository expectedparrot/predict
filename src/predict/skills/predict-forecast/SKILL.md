---
name: predict-forecast
description: Start or resume a Predict study, capture evidence, issue a forecast, and explain what drives the probability.
---

# Forecast with Predict

For an existing study, run `predict show --project FOLDER --json` first. For a new question, run `predict start "QUESTION" --project FOLDER`. Agree on the deadline, what counts as YES, and the source that will settle it. Record those rules with `predict define --project FOLDER --deadline DATE --yes "CRITERIA" --source "SOURCE" --forecaster NAME`. Use your own forecaster name.

1. Read the current task with `predict next --project FOLDER --output task.json`. Use its answer schema and identifiers. Collect dated evidence eligible at the study cutoff and explain how the cited passage changes a specific model input.
2. Submit the answer with `predict submit --project FOLDER --task task.json --answer answer.json`. Read the next task and continue through issuance. On returning to an unfinished study, use `predict resume --project FOLDER`.
3. Export `predict report context --project FOLDER --output context.json`. Use the issued probability, evidence, contrary case, and sensitivity results to explain what would change the forecast. Check completion status before calling a forecast issued.

For a split such as “what if permission arrives early?”, run `predict skills show predict-condition-map --human`. For shared causes, observations, or comparing two forecasters' assumptions, run `predict skills show predict-event-network --human`. Use `predict guide` for the full installed workflow.
