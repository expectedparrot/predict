---
name: predict-event-network
description: Build an event network, query shared causes, and find observations that expose disagreement between forecasters.
---

# Investigate an event network

Work in the project containing the registered questions. Start with `predict net new NAME --target QUESTION_ID --forecaster NAME` or import a filled tree with `predict net import NAME --from-condition-map MAP`. Use `predict net node add --help` and `predict net table set --help` to specify states, parents, and one probability row for every combination of parent states. Record the rationale or supporting evidence for each row.

Link each observable event to its registered YES criteria with `predict net node link NAME NODE=STATE --question QUESTION_ID`. Run `predict net check NAME` and `predict net save NAME`. A saved address such as `factory@1` pins the inputs.

- To update on a measurement, use `predict net query NAME --observe NODE=STATE`. To ask about forcing a state, use `--do NODE=STATE` and check that the arrows encode causal assumptions.
- For one forecaster, `predict net rank NAME` ranks observations by expected movement in the target. Inspect `predict net support NAME` to see how much depends on guessed inputs.
- For two independent forecasts, give each forecaster the same question versions, evidence, and cutoff. Keep their tables private from each other until both are saved. Run `predict net disagree FIRST@1 SECOND@1 --format text`. The first question has the largest possible gap after an answer that both models consider possible. Check the listed resolution source. Read the JSON for each answer's chance under each forecast and the expected gap across answers. An unlikely answer can lead the ranking.
- When the comparison skips a condition, inspect the registered links on each side. A shared label alone cannot establish identical resolution criteria. A null conditional forecast means that forecaster assigned the answer zero chance.

For a runnable comparison using two independent forecasts with frozen evidence, read [the CPI replay](references/compare-cpi.md).
