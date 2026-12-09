# Mapping conditions and forecasting branches

A condition map answers two questions separately. How likely is an event, and how would learning its outcome change the target forecast? Each split has a registered binary question, a probability of YES given the path so far, and two branches. At a leaf you estimate the target given **all** the answers on that path. You can split any leaf again.

## Reproduce the Waymo example

In this reconstruction the target is a qualifying Boston launch before 2029. The condition is effective state permission before 2028. Four scenarios in the saved model meet that condition, with weights of 22%, 8%, 5%, and 3%. Only the first launches in time. Among the remaining scenarios, 17 percentage points of the 62% launch in time. These are judgments from the archived model. [Original scenario inputs](../examples/waymo_boston_2029/independent_20260915/walkthrough/model.json)

Run this in a fresh directory with Predict installed. The questions use simulation mode so the reconstruction stays identifiable in the project.

```bash
predict init waymo-map
cd waymo-map
predict question add "Will Waymo open qualifying paid driverless service in Boston before 2029?" \
  --id launch --kind simulation --deadline 2029-01-01 \
  --yes "A paid driverless ride is available to the Boston public before the deadline." \
  --source "Archived Boston timeline model"
predict question add "Will state permission be effective before 2028?" \
  --id permission --kind simulation --deadline 2028-01-01 \
  --yes "The modeled effective state permission date precedes the deadline." \
  --source "Archived Boston timeline model"
predict condition-map new boston launch
predict condition-map split boston root permission
predict condition-map forecast boston root 38% --reason "Four early-permission scenarios sum to 38%."
predict condition-map forecast boston root.yes 0.5789473684210527 --reason "22 of 38 probability points launch."
predict condition-map forecast boston root.no 0.2741935483870968 --reason "17 of 62 probability points launch."
predict condition-map show boston
```

The implied launch forecast is **39%**. Learning that permission arrived early gives **57.9%**. Learning that it did not gives **27.4%**. The **30.5 percentage point** difference measures how informative this condition is in the model. A policy that accelerates permission could also change readiness, the rollout plan, and which scenarios occur. Estimating its effect would require assumptions about those changes.

## Add detail or revise a sub-forecast

To investigate local approvals specifically in the early-permission branch, register a binary question with an observable deadline and resolution rule. Then run `predict condition-map split boston root.yes LOCAL_QUESTION_ID`. Forecast `root.yes` for the chance of local approval **given early state permission**. Forecast `root.yes.yes` and `root.yes.no` for the target under those two outcomes. The previous direct target estimate remains in the revision history and in that node's JSON. The expanded tree calculates its own implied estimate.

An open input is shown as `open`. Missing estimates in a branch assigned exactly zero weight do not affect its parent's total. Run `predict condition-map show boston --json` for the branch probabilities, rationales, evidence references and signed differences. Supply `--evidence PACKET:RECORD` to attach a project finding, `--expected-revision N` to guard an edit, or `show NAME --revision N` to inspect an earlier map. Each question is pinned to its version at registration in the map.

## What is the expected value of observing a split?

In `condition-map show --json`, each split has an `expected_brier_reduction` in squared-probability units. If the condition has chance *w*, and the two conditional target probabilities are *a* and *b*, the model expects Brier loss to fall by *w(1 − w)(a − b)²* after learning this answer. For a nested split the calculation assumes its parent path has occurred. A certain answer yields zero if the reachable target estimate exists. Missing required inputs yield null. Compare with the reduction actually observed on held-out targets. [Two-city weather replay](../examples/conditional_weather/README.md)

## Backtest a split against an existing forecast

Run `predict condition-map backtest --from series.json` in any directory, or use `--from -` for standard input. Supply the target date, baseline probability, forecasts for both possible branches, observed branch, and binary target outcome for each held-out case. Choose forecasts from the information available before the target outcome was known. The command scores supplied probabilities and accepts a baseline that can vary with each case.

```json
{
  "cases": [
    {"date": "2026-09-07", "baseline": 0.49, "conditional": {"yes": 0.55, "no": 0.40}, "branch": "no", "outcome": 1}
  ]
}
```

Dates use YYYY-MM-DD. The date serves as the default case ID. Supply a distinct `case_id` per target when several share a date. Use null for an unavailable probability, unknown branch, or unresolved target. A case enters both means when its baseline, realized branch forecast, branch, and outcome are known. The output lists exclusions and their reasons. A missing forecast on the unrealized branch leaves the pair eligible.

A positive `brier_reduction` means lower average loss after conditioning. For the rounded example above the loss rises from 0.2601 to 0.36, giving a reduction of −0.0999. Each branch shows how often it occurred, how often it could be scored, and its contribution to the overall reduction. The case list ranks dates by absolute change in loss and retains the sign. Read `predict schema condition_backtest` for the input contract. [Weather-guidance replay](../examples/conditional_weather/README.md#does-yesterdays-high-add-information-to-weather-guidance)

## Backtest saved map revisions in a project

For a prospective comparison, record your **unconditional target forecast before splitting the root**. Then record the chance of the condition and the target forecasts on both branches, as in this example with two already registered questions. The numbers illustrate the workflow.

```bash
predict condition-map new launch-study launch --forecaster analyst
predict condition-map forecast launch-study root 0.40 --reason "Initial launch estimate."
predict condition-map split launch-study root permission
predict condition-map forecast launch-study root 0.50 --reason "Early permission estimate."
predict condition-map forecast launch-study root.yes 0.80 --reason "Launch estimate given early permission."
predict condition-map forecast launch-study root.no 0.20 --reason "Launch estimate without early permission."
predict condition-map show launch-study --json
```

Record the revision you intend to evaluate before observing the outcomes. In a new map the six commands above produce revision 6. Resolve the two pinned question versions with the usual `predict resolve --from resolution.json` workflow, giving the time each answer became known. Then run:

```bash
predict condition-map backtest --project . --map launch-study@6
```

Repeat `--map NAME@REVISION` to include more cases. Each selected revision contributes one case, dated by the target deadline in UTC. For a series of independent targets, select one revision per target. The default baseline is the direct root forecast. For a map that only has branch estimates, use `--baseline implied` to compare with the map's probability-weighted headline. The output labels that choice.

The latest resolution of the pinned condition question selects the root branch. The latest resolution of the pinned target supplies its binary outcome. If a selected branch was later split, Predict uses the direct target forecast preserved at that branch. If it has only a subtree, Predict averages its target estimates over the further possibilities. This keeps the comparison about learning the first answer.

Every scored or excluded case includes its forecast input paths, probabilities, recording times, question versions, resolution history, and eligibility cutoffs in `source`. Inputs must predate both the event deadlines and the earliest recorded knowledge of their outcomes. Derived estimates also account for the deadlines and knowledge times of contributing conditions. Late inputs, missing estimates, and unresolved, void, or disputed outcomes appear in `excluded`. A corrected resolution can change the branch or outcome on a rerun. A fresh forecast made after observing the condition belongs in a separate study arm.

## Evaluate and extend

Record outcomes through the ordinary `predict resolve` workflow. Then use `predict condition-map score boston --revision N` to evaluate the judgments in a specific map revision against the latest resolutions. The condition probability receives its own binary Brier score. A target sub-forecast receives a score when its path occurred and its target resolved. The output identifies unrealized paths, missing or disputed outcomes, and forecasts recorded after an applicable deadline or outcome became known. The implied target probability is a derived number and is displayed by `show`.

Scott Alexander asks how to tell whether forecasters are good at conditioning and how to discover questions worth asking. A practical experiment in Predict would freeze several independent maps before any condition resolves, elicit each forecaster's unconditional estimate first, and compare that estimate with the realized branch estimate on the same targets using paired Brier losses. Report realized branch counts alongside losses. Signed branch differences can surface candidate cruxes, and branch frequencies show how often each crux matters. [The AI Forecasting Agenda](https://www.astralcodexten.com/p/the-ai-forecasting-agenda)

For policy interventions, joint sessions already support explicit intervention assumptions and matched forecaster comparisons. A separate causal benchmark could start two simulator runs from the same state and randomize the intervention, then evaluate forecasts against outcomes observed in each arm. [Joint forecasting sessions](JOINT_SESSIONS.md)
