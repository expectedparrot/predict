# How much can missing forecasts change a model comparison?

In the original 80-response pilot, both Gemini Pro prompt variants had usable forecasts for all 20 questions. The strict evaluator compared them on four questions shared by every model and baseline. Structured prompting had lower Brier loss on both sets, but the estimated advantage changed from **0.0191** on four questions to **0.0437** on twenty.

We reran the original strict and post-hoc evaluation policies against copies of their stored projects. We then recomputed each pair's mean loss difference twice from the archived forecast probabilities and outcomes. The first calculation uses the intersection across all six forecasters. The second uses the intersection for that pair alone. Both sides always face identical questions within a comparison. Each evaluation contains 15 pairs.

| Import policy | Left and right forecasters | All six, N | Left minus right Brier | Pair only, N | Left minus right Brier |
| --- | --- | ---: | ---: | ---: | ---: |
| Strict | Pro plain / Pro structured | 4 | +0.0191 | 20 | +0.0437 |
| Strict | Flash plain / Pro plain | 4 | +0.0552 | 5 | −0.0758 |
| Post-hoc JSON-block parser | Pro plain / Pro structured | 8 | +0.0186 | 20 | +0.0437 |
| Post-hoc JSON-block parser | Flash plain / Pro plain | 8 | +0.0282 | 10 | −0.0351 |

**Three of 15 strict comparisons and four of 15 post-hoc comparisons reversed direction.** For the strict Flash plain / Pro plain pair, the extra case asked whether another recognized AI-risk statement would appear by May 31, 2023. It resolved YES. Flash gave it 65% and Pro 15%, for losses of 0.1225 and 0.7225. That one −0.6000 paired difference reversed the ordering. The missingness came from elsewhere in the panel.

Use the all-forecaster results to compare multiple arms on a fixed set. For a question specifically about two arms, inspect their pairwise overlap and the extra case IDs. Model/prompt parsing failures can be selective, and most parsed responses in this historical pilot reported recognizing outcomes. Neither cohort supports a general model ranking. The two parser policies reuse the same original responses. [Pilot design and limitations](README.md)

## Reproduce

Run these from the repository root with Predict installed. Omit `--pair` to return all 15 comparisons and filter the JSON on `direction_reversed`. Each cohort includes the case-level differences and event groups.

```bash
predict benchmark compare --from examples/backtesting/model_pilot_01/evaluation.json \
  --pair gemini-2.5-flash:plain gemini-3.1-pro-preview:plain
predict benchmark compare --from examples/backtesting/model_pilot_01/posthoc_evaluation.json \
  --pair gemini-2.5-flash:plain gemini-3.1-pro-preview:plain
```

[Strict evaluation export](evaluation.json) · [Post-hoc evaluation export](posthoc_evaluation.json)
