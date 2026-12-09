# Work on one forecast

Use these commands to make a forecast yourself or with an agent. They manage the
question and research run for you. You supply the evidence and judgments; the
package checks the records, performs declared calculations, and preserves the
forecast. No model or research service is called automatically.

## Start with a question

```bash
predict start "Will our app launch before January 1, 2030?" --project launch
```

This saves your question and asks you to define the deadline, success criteria,
and outcome sources. It assigns no probability. Record those choices with:

```bash
predict define --project launch \
  --deadline "2030-01-01T00:00:00Z" \
  --yes "Customers can sign up and use the public release before the deadline." \
  --source "Our public release log" \
  --forecaster Alice
```

If you already have that definition, supply the same options directly to `start`
in a fresh folder:

```bash
predict start "Will our app launch before January 1, 2030?" \
  --project another-launch \
  --deadline "2030-01-01T00:00:00Z" \
  --yes "Customers can sign up and use the public release before the deadline." \
  --source "Our public release log" \
  --forecaster Alice
```

Both routes register the question and begin the research workflow. An invalid
complete definition leaves no partially initialized project. Existing ordinary
files are preserved; an existing forecast project is never replaced. Repeating
an identical `define` is safe; a different definition is rejected once work has
begun.

Dates without a time mean midnight UTC at the start of that date. Use a timestamp
with an explicit timezone for local deadlines. NO defaults to failure to meet
the YES criteria by the deadline; void covers defective criteria or resolution
evidence, not ordinary delay or cancellation. `define --help` lists the overrides.

The default forecaster is `user`. Set `--forecaster` to the person or agent making
the judgments and `--method` to your method's description. Declare
`--research-status in_progress` or `completed` if research has already begun.
These settings belong on the command supplying the complete definition.

## Inspect progress

```bash
predict show --project launch
```

The readable view includes the event definition, current estimate, research
stage, evidence used with source links, recorded reasoning, uncertainties,
review objections, and the next task. An initial estimate is labeled as a
working estimate until review and issuance are complete. Research uncertainties
are attributed to the submissions that recorded them; they are not automatically
resolved by later findings. Issued forecasts display their review date and
update triggers.

## Do the next piece of work

Export the task and its answer template:

```bash
predict next --project launch --output first-task.json
```

Open `first-task.json`. It contains:

- `task`: what to investigate or assess.
- `context`: the question, previous work, and evidence already used.
- `payload_schema`: the fields required in your answer.
- `submission`: an answer template with the task and retry bookkeeping filled in.

The first task is **intake**, before any probability is assigned. Name the inputs
you need to estimate and link missing facts to them. For example, save this
payload as `intake.json`:

```json
{
  "rationale": "The release owner's current QA status could change the launch estimate.",
  "inputs": [{"id": "launch_chance", "target": "Probability of public access before the deadline."}],
  "unknowns": [{
    "id": "qa_status",
    "question": "Has QA passed, and what blockers remain?",
    "input_ids": ["launch_chance"],
    "route": "ask_user",
    "why_it_matters": "Unresolved QA blockers could delay public access.",
    "action": "Ask the release owner for the latest QA result and remaining blockers."
  }]
}
```

Submit the answer against the exported task. The package retains its identifiers:

```bash
predict submit --project launch --task first-task.json --answer intake.json
predict next --project launch --output second-task.json
```

The next task asks you to obtain that answer. Routes are `ask_user`, `search`,
`assumption`, and `unobservable`. Each unknown gets an inquiry task; submit
`status: "answered"` with the answer and evidence references, or `status:
"unresolved"` with the reason uncertainty remains. User answers and search
findings require captured evidence. An `unobservable` question remains unresolved.
An inquiry may also declare `coverage: [{"domain": "current_state",
"interpretation": "What this answer establishes about the current state."}]`.
Use the actual domain names in `context.run.profile.domains`. The package reuses
the answer and evidence for these domains and removes their duplicate research
tasks. An unresolved answer records unknown coverage rather than a finding.
An intake with no unknowns needs a rationale explaining why no further intake is
needed. Completing the form does not establish that the plan is adequate.

Use a new filename for each export: `next --output` refuses to overwrite an
existing answer. You can edit the files yourself or ask an agent to investigate
and fill them. Preserve `run_id`, `submission.task_id`, `expected_revision`, and
`idempotency_key` if editing a full task file and using `submit --from`.
With `--task`/`--answer`, write only the payload and leave the original task alone;
`--usage usage.json` supplies a separate usage record. An exact retry is accepted once; altered retries, stale tasks,
and task files from another forecast are rejected. A rejected answer does not
advance the workflow.

After intake and inquiries, the standard workflow asks for a starting estimate.
Its payload includes `research_status_at_estimate`: `not_started`, `in_progress`,
`completed`, or `unspecified`. Recorded searches, cited evidence, and answered
inquiries prevent it from being labeled before-research, even if the run began
before any research. This remains a declaration, not independent proof that the
agent has no outside knowledge.

Subsequent tasks cover mechanisms and paths to YES/NO, base
rates, current state, actors and process, contrary evidence, assessment, model challenge, review,
and issuance. A research answer must cite saved evidence or explain an unknown.
Capture a finding without constructing a packet. For a fictional owner answer:

```bash
predict evidence add "The release owner reports that QA passed." --project launch \
  --url "urn:interview:release-owner" --title "Release owner answer" \
  --excerpt "QA passed today; public signup is still being prepared." \
  --claim-type observation
```

This captures supplied text; it does not fetch or verify a URL. The tool records
capture and retrieval time and returns an `evidence_ref` with `packet_id` and
`record_id`. An optional `--observed-at` records when the underlying event was
observed, without changing the current capture time. Keep the owner's observation
separate from your inference about the launch probability. Do not backdate evidence
to fit a forecast's cutoff. Future-dated packet imports are rejected.
Capture one claim at a time. For an inference, use `--claim-type inference` and
`--inference-rationale "How the source passage supports this inference"`.
The captured passage is linked to this claim through `claim_support`; its
presence does not prove the claim follows from the passage.

You can also use [research capture](RESEARCH_AND_MONITORING.md) or
[packet import](AGENT_GUIDE.md#obtain-evidence-through-epiq) to save findings;
copy their returned evidence references into the answer. A citation is a traceable
input, not a guarantee of truth or relevance.

### Offer a short survey for the user

When several influential unknowns are facts the user knows, an agent should
offer to turn them into a short survey if `ep` is available. This can help during
initial intake or when refining an existing forecast. For example:

> A few facts about your release could change this estimate: QA status, remaining
> blockers, and who controls the launch date. I can make a short survey for you,
> then use your answers to update the relevant assumptions. Would that be useful?

The respondent is the human user who knows the case facts. Link every question
to an intake unknown and its `input_ids`, and explain why the answer matters.
For a launch forecast, the mapping might be:

| Survey question | Model input it informs |
|---|---|
| Has QA passed? | Remaining QA duration or probability of readiness |
| What public-signup work remains? | Time from readiness to public access |
| Is a launch date committed, tentative, or undecided? | Timing assumptions and their uncertainty |

Keep it brief, ask neutral factual questions, and include “don't know” or “not
applicable” where appropriate. Elicit the facts before displaying the current
forecast to avoid anchoring the answers. A few questions can also be answered in
chat; a survey is optional. If `ep` is unavailable, collect the same facts in chat.

When the user chooses the survey, check the installed commands, author an EDSL
survey with stable question names, and save it as `intake-survey.json`. Keep the
question-name → unknown ID → input IDs mapping alongside it. Then create the
human survey:

```bash
ep humanize create --help
ep humanize create --survey intake-survey.json --name "Forecast follow-up"
```

Save the returned survey UUID and give the user its respondent link. After the
user completes it, retrieve the responses. Replace `SURVEY_UUID` with that UUID:

```bash
ep humanize responses SURVEY_UUID --output intake-responses.json
ep results columns --file intake-responses.json
ep results export intake-responses.json --format json --output intake-answers.json
```

Preserve the original responses and their timestamps. Capture each relevant
answer with `predict evidence add --claim-type observation`, attributing the
claim to the user and citing the survey and question. For example, record “The
owner reports that QA passed,” then separately explain what that implies for
launch timing. A user answer may narrow uncertainty without establishing a
probability or a population base rate.

Use the returned evidence references to answer the corresponding inquiry tasks.
For an already issued forecast, start `predict revise` with those references,
update the affected scenario assumptions and `parameter_support`, and complete
assessment, review, and issuance before regenerating the report. Explain which
answers changed which inputs, what remains uncertain, and whether the forecast
moved. An unchanged estimate is also a valid result. Creating a survey or
recording a signal alone does not revise the forecast.

### Connect evidence to each model input

The assessment supports direct judgments, conditional paths, scenario mixtures,
odds ledgers, and timeline models. New studies require `parameter_support` for
each supplied input. A judgment assessment might include this record:

```json
{
  "input_id": "launch_chance",
  "model_input": "probability",
  "value": 0.6,
  "target": "Probability of public signup before the deadline.",
  "evidence_measures": "The owner reports QA completion, not a launch frequency.",
  "transfer_assumptions": "Assume the remaining signup work is usually short; no comparable-release sample was found.",
  "basis": "assumed",
  "plausible_range": [0.35, 0.8],
  "evidence_refs": []
}
```

This is an illustrative assumption, not a researched estimate. `input_id` links
to intake; `model_input` identifies the actual number in the model. A scenario
mixture needs separate records for `scenarios/CASE/weight` and
`scenarios/CASE/probability`. `predict guide` lists paths for other methods.
Values must match the model. A range has two endpoints containing its value.
`measured`, `calculated`, and `extrapolated` bases require evidence references;
unsupported values remain `assumed`. In each case, describe the target, what the
evidence measured, and the assumptions needed to transfer between them. A valid
record does not prove that the transfer is justified.

New studies also require a versioned `model_map` alongside `parameter_support`.
For the illustrative judgment above, add:

```json
{
  "version": 1,
  "previous_version": 0,
  "rationale": "QA readiness informs the launch judgment; it does not directly measure a launch frequency.",
  "inputs": [{
    "model_input": "probability",
    "input_ids": ["launch_chance"],
    "target": "Probability of public signup before the deadline.",
    "quantity": "probability"
  }]
}
```

Every assessment pass increments the map version. If you switch model structure,
remap research to the new inputs explicitly. Scenario weights have quantity
`scenario_weight`; event probabilities within them have `conditional_probability`.
The [model challenge guide](MODEL_CHALLENGE.md) includes submission examples,
reference-case selection, and the repair loop. Existing studies retain their
original workflow contract; new studies use `structured_v2`.

For mixtures, support ranges feed the existing bounded sensitivity calculation.
If a scenario also declares `weight_range` or `probability_range`, they must agree
with its support records. The resulting bounds vary declared assumptions, not
statistical sampling error. Reports and `show` expose them alongside the estimate.

After assessment, **model_challenge** inspects the evidence transfer for each
input and tests concrete scenario boundaries, including reversals before the
deadline. Mismatches and partition gaps need named concerns. This is substantive
work for the forecaster; the package checks coverage and links, not truth.

Review must challenge the estimate in both directions and include
`sensitivity_review`: an `interpretation`, `influential_inputs` listing actual
model-input paths, and `next_evidence` explaining what obtainable evidence could
narrow uncertainty, or why further research is unlikely to help. The task supplies
the calculation in `context.sensitivity`. Methods without a joint bound still
require review of their declared input ranges. Review resolves every challenge
concern: investigate now, await evidence with an observable trigger, or retain an
assumption with reasons. Investigations become linked inquiries followed by
assessment, challenge, and review. `decision: "revise"` returns to assessment to
repair the model without new research; it cannot directly replace the probability.
The final task records a stopping
reason, review date, and observable triggers; submitting it issues the forecast.
There is no separate command that bypasses these steps to publish a number.

The default budget is 60 reported searches and eight additional research tasks;
`--max-searches` and `--max-extra-tasks` can change these at definition. Report
usage in `submission.usage` or `--usage` when measured. Count only newly performed
searches, not repeated citations to the same search. Do not reduce actual usage
to pass a budget check. Omitted usage is not evidence of zero-cost research.

New deep runs use [widening reference research](DEEP_RESEARCH.md) before ordinary
inquiries and estimation. Search close and broader classes; retain partial
outcomes and useful analogies with explicit transfer assumptions. An analysis
can request more verification or add broader classes instead of stopping at an
exception. Budgets are ceilings, not requirements to spend every search.

For an unfinished ordinary study, extend the budget without restarting:

```bash
predict budget --max-searches 90 --max-extra-tasks 12 \
  --reason "Verify completion dates and investigate broader repair analogies"
```

These are new total ceilings. Existing usage and initial budgets are preserved;
fetch a fresh task file afterward. Frozen experiment budgets cannot be extended.
`--research-effort standard` opts out of the additional reference-class stages
when supplied to `start` or `define`.

## Start from a timeline model

Use `--workflow timeline` on the command supplying the complete definition to
start with prerequisites and uncertain durations instead of a starting estimate.
Intake and inquiries still come first. The structure task links a registered model; parameter tasks then supply evidence
or assumptions for each scenario. `show` displays the model calculation separately
from the working or issued forecast.

Timeline runs use a **fixed information cutoff** at definition, and each model
has its own cutoff. Use previously captured evidence, or collect your evidence
before defining the timeline run and declare `--research-status completed`.
Later captures are not silently admitted to the fixed snapshot. Updating the
model's cutoff and remaining durations requires explicit new model/run records.
The [timeline guide](TIMELINE_MODELS.md#model-first-workflow) covers model authoring,
parameter submissions, and revisions. The standard prospective workflow instead
advances its evidence cutoff as you submit work.

## Share the report

For a report written for the reader, export the evidence and writing handoff:

```bash
predict report context --project launch \
  --output analysis/forecast-report-context.json
```

The handoff contains the selected forecast, model, research, citations, and
limitations, with a full snapshot alongside the bounded writing view. The author
chooses the narrative. In `ep-agent`, follow `report-authoring` to write
`writeup/report.md` and compile the branded `writeup/report.html` through its
existing review and checking workflow. See [reporting material](REPORTS.md).

The original generated inspection views remain available:

```bash
predict report --project launch
predict report --project launch --output launch.tex
```

The first command writes `launch/report.html`. The second writes LaTeX to
`launch.tex`. Reports can be exported before issuance and describe the work
actually recorded; they do not manufacture a completed forecast. Re-exporting to
the same report path replaces the generated file. Use another path to keep an
older export.

## Resume, revise, or use the machine interface

Reopen the same folder with `show` or `next`; no IDs need to be remembered.
`--project` can appear before or after these single-question commands. Without
it, the current directory is used. Add `--json` for a machine-readable envelope;
`next --json` includes the same answer template as the exported task file.
`report --json` returns the question's forecast history on stdout without writing
an HTML file. To request a JSON export receipt instead, use `--output ... --json`.

A study selects its run through an explicit saved binding. When new evidence
arrives, capture it and start a revision (replace the reference with the one
returned by `evidence add`):

```bash
predict revise --project launch --reason "The owner reported a new blocker" \
  --evidence PACKET:RECORD
predict next --project launch --output revision-intake.json
```

`revise` preserves the old forecast, starts a linked run with a fresh cutoff, and
appends a new binding. It carries forward the earlier evidence and model records.
For a standard revision, intake and its inquiries lead to assessment, review, and
issuance; the earlier research coverage remains available. A timeline revision
also revisits structure and parameter research. It does not silently advance the
model's own cutoff or shorten remaining durations.

Use the same `next`/`submit`/`report` commands to finish. `show` and reports
distinguish the previous issued forecast, the pending revision, and its issued
replacement. Repeating an identical revision request while that revision is open
reuses it; a different request is rejected until the active work is completed.
`--expected-forecast ID` additionally guards against revising an unexpected
forecast. A signal records a reason to review and never changes a probability;
signals associated with the question are included in its report.

Portfolio commands (`init`, `question add`, `run start`, `next --run`,
`submit --run`, and `report --question`) retain their JSON interface. The
single-question shortcuts intentionally require a project created with `start`;
they do not guess which question or run to select in an existing portfolio.
Existing runs retain their original tasks. New portfolio runs can opt into the
same intake and parameter-support contract by setting
`"research_contract": "structured_v1"` in their run JSON.
