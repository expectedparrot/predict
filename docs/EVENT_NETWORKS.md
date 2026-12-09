# Forecast with an event network

An event network represents a joint forecast for several discrete events. Each node has named states and a probability table. An entry in that table answers “Given these states of this node's parents, how likely is each outcome?” Predict enumerates the joint distribution to answer queries, rank open questions and trace which inputs support the result. The commands run locally.

## A forecast you can check by hand

Suppose a factory has a 50% chance of being ready. If it is ready, it has an 80% chance of passing inspection and, independently given readiness, an 80% chance of shipping on time. If it is unready, each probability falls to 20%. In this model, readiness causes both outcomes and inspection has no direct effect on shipment.

Run the following from an empty working folder. All probabilities and events in this example are fictional.

```bash
predict init factory-demo
cd factory-demo
predict question add "Will the factory ship by the deadline?" --id shipment \
  --kind simulation --deadline 2030-01-01 --yes "A shipment appears in the dispatch log." --source "Fixture dispatch log"
predict net new factory --target shipment --arrows causal
predict net node add factory ready --label "Factory ready" --states Yes,No
predict net node add factory pass --label "Passes inspection" --states Yes,No --parents ready
predict net node add factory shipment --label "Ships on time" --states Yes,No --parents ready
predict net table set factory ready --probs .5,.5 --range .3,.7 --reason "Assumed readiness."
predict net table set factory pass --given ready=Yes --probs .8,.2 --reason "Assumed inspection rate when ready."
predict net table set factory pass --given ready=No --probs .2,.8 --reason "Assumed inspection rate when unready."
predict net table set factory shipment --given ready=Yes --probs .8,.2 --reason "Assumed shipping rate when ready."
predict net table set factory shipment --given ready=No --probs .2,.8 --reason "Assumed shipping rate when unready."
predict net check factory
predict net save factory
predict net query factory@1 --observe pass=Yes --marginals
predict net query factory@1 --do pass=Yes
predict net query factory@1 --soft pass=Yes:.8
```

| Question | Chance of shipment | Interpretation |
| --- | ---: | --- |
| Before any news | 50% | The two readiness states are equally likely. |
| We learn that the inspection passed | 68% | The pass raises the chance of readiness to 80%. |
| We externally assign a passing result | 50% | Assigning the result leaves the factory's readiness distribution intact. |
| New information raises the inspection-pass probability to 80% | 60.8% | Both inspection outcomes still carry weight. |

A new network starts with the registered target question as a binary node. Add its parents first, then use `node add` to define the empty target's table structure. Alternatively, link a different node to the target question with `node link` while the initial target is still empty. Parent IDs refer to earlier nodes. Table probabilities follow the node's declared state order. A bare node in a query selects its first state. The maximum joint table size is one million end states.

## Explore the record

```bash
predict net scenario save factory passed --observe pass=Yes --note "Inspection result arrives."
predict net scenario save factory waived --do pass=Yes --note "A pass is assigned externally."
predict net save factory
predict net scenario compare factory@2 passed waived
predict net explain factory@2 --from waived --to passed
predict net query factory@2 --group-by ready,pass
predict net rank factory@2
predict net support factory@2 --observe pass
predict net paths factory@2 --top 3
predict net sensitivity factory@2 --input ready:0 --samples 100
predict net diagram factory@2 --output factory.svg
predict net export-widget factory@2 --output factory.html
```

Open `factory.html` locally to change the target, observe a state, apply an intervention, supply a soft probability or inspect a saved scenario. `--format text` renders CLI results for reading. The default JSON envelope includes navigation under `next_actions`.

The engine applies interventions first, fits soft marginal probabilities together, then filters observations. Permanent resolutions are background knowledge in every query. Incompatible settings return `infeasible_settings`. A zero-probability branch in a grouping has weight zero and an undefined conditional estimate. Use `--arrows causal` when the direction represents a causal assumption. The default is `associational`, and intervention queries carry a warning.

`rank` orders open nodes by the expected absolute change in the target if their state were learned. In this example readiness moves the estimate by 30 percentage points on average, and the inspection result by 18. `paths` shows each world's probability and contribution to the target. `explain` attributes a scenario difference by removing changed settings and adding their replacements in a recorded order. The individual contributions can depend on that order.

For sensitivity, a row's range applies to its first state. The remaining states share residual mass in their original proportions, or equally if their original mass was zero. Input indices start at zero in the row order shown by `net show`. Sampling uses a fixed seed and independent uniform draws over supplied ranges. The output measures the spread of those assumptions.

## Provenance, constraints and forecast revisions

| Command | What it records |
| --- | --- |
| `net table set NAME NODE --probs ... --reason ... --evidence PACKET:RECORD` | Manual probabilities graded `guess`, with optional project evidence and range. |
| `net table set NAME NODE --given ... --from-run RUN --model-input PATH` | A challenged binary probability and its complement, graded `judged`, with the assessment, evidence, original support and range. |
| `net from-run RUN --name NAME` | A challenged scenario mixture as a categorical scenario node and a conditional target node. |
| `net table solve NAME NODE --given ... --match NODE=STATE:P` | A bounded probability table graded `solved`. Repeat `--match` for more constraints. Comma-separated assignments before the colon specify a joint event. A partial parent assignment selects several rows. |
| `net node link NAME NODE=STATE --question ID` and `net sync NAME` | The pinned question version and latest issued forecast by the network forecaster in the question's simulation or prospective mode. Sync can fill linked root entries with grade `study`. Conditional rows retain their own provenance. |
| `net next NAME` | A study recommendation combining expected movement and weakest input grade, with a CLI action for the agent. |
| `net promote NAME NODE=STATE --deadline T --yes TEXT --source TEXT --start-study` | A new registered question and a research run citing the network version. For an already linked state use `net start-study NAME NODE=STATE`. |
| `net propose-revision NAME --scenario SCENARIO --evidence PACKET:RECORD` | An ordinary revision run with the what-if, affected settings and evidence in its task context. The forecaster reassesses the probability through the usual workflow. |
| `net resolve NAME NODE=STATE --resolution ID` | A new saved version conditioned on the project's matching resolution. A binary NO identifies the complementary state. A multi-state node requires a resolution that identifies one state. |

The solver returns one feasible assignment when several exist. Review the selected rows and supply additional constraints to identify a particular solution. For example, `--match ready=Yes,shipment=Yes:.40` constrains the joint probability. `net check` compares the resulting model with the stored constraints, linked question versions and issued probabilities. The default drift thresholds are 0.5 and 3 percentage points. Override these at creation with `--coherent-tolerance .005 --drift-tolerance .03` (probability units).

A result can agree with an issued forecast while depending on guessed inputs. Read `coherent_with` alongside `support`, which allocates target probability mass by the weakest input on each contributing path. Observed and forced nodes are settings. If settings alone determine a world, its share is reported separately. Grades track how numbers entered the model. Reviewing the sources and validating the forecasts against outcomes remain separate tasks.

## Where would two forecasters disagree?

Run `predict net disagree FIRST@1 SECOND@1 --format text` on two networks for the same registered target question version. Both networks must be in the same project. To compare condition maps, first run `predict net import NAME --from-condition-map MAP` and `predict net save NAME` for each.

Each ranked question has a state linked to the same question ID and version in both models. YES means that state occurred. NO combines all its alternative states, including for categorical nodes. The command uses observational conditioning in both models. It skips unlinked nodes, one-sided links, and target or resolved nodes. A zero-probability answer has an undefined conditional forecast in that model.

The ranking uses the largest absolute gap after an answer possible under both models. The JSON also gives the starting gap, the change from that gap, the probability of each answer under each model, and the expected gap weighted by the average of their answer probabilities. The expected gap is undefined if a positive-weight answer has an undefined forecast. For a replay of two independently elicited forecasts where one answer takes a 6-point gap to 15 points, run `predict skills show predict-event-network --reference references/compare-cpi.md --human`.

## Versions and integration

- Use `NAME` for the working copy and `NAME@VERSION` for a saved model. Edits accept `--expected-revision N` and `--author NAME`. `net log NAME` shows the history. Starting a study from a draft pins a saved version; later edits mark the dependency stale in the study's next task.
- Use `net export NAME --output network.json` and `net import NEW_NAME --from network.json` to exchange a document. Inspect `predict schema network` for the format. The destination needs the linked question versions and evidence. Privileged grades on imports are verified against originating project records. A portable hand-authored model uses `guess`.
- Use `net import NAME --from-condition-map MAP` to lift a filled condition map. Symmetric layers become binary nodes; an asymmetric layer uses named path states so a missing sub-question on one branch does not imply an opinion about it. Use this representation for observational queries.
- A parameter-support record can cite a specific table entry with `"network_input": {"network":"factory@2","node":"ready","row":0,"state":"Yes"}`. The value must match. On an issue task, add `"network_rank":"factory@2"` to attach an immutable ranking to the issued forecast. Both citations respect the run's information cutoff.
- `predict report context` includes saved scenario results for linked studies under `material.network`. Use the ordinary `report check` claim pointers to verify a reported what-if against that snapshot.
- Archive abandoned work with `predict run archive RUN --reason TEXT`, `predict condition-map archive MAP --reason TEXT`, or `predict net archive NAME --reason TEXT`. Historical records remain readable.
