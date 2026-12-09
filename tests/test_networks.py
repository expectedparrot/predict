import contextlib
import io
import json
import shlex

import pytest

from predict import cli, condition_maps, network_model, report_context
from predict.common import Error, now
from predict.store import Store
from predict.workflow import Workflow
from test_workflow import finish, packet, question, run_spec


@pytest.fixture
def project(tmp_path):
    workflow = Workflow(tmp_path)
    workflow.store.init("Network fixture")
    for key in ("target", "signal", "cause"):
        workflow.question({**question(key), "text": key})
    parser = cli.parser()

    def call(command):
        args = parser.parse_args(["--project", str(tmp_path), *shlex.split(command)])
        return cli.dispatch(args)

    call("net new fork --target target --forecaster tester")
    call("net node add fork cause --states Yes,No --label Cause")
    call("net node link fork cause --question cause")
    call("net node add fork signal --states Yes,No --label Signal --parents cause")
    call("net node link fork signal --question signal")
    call("net node add fork target --states Yes,No --label Target --parents cause")
    call("net table set fork cause --probs .5,.5 --range .2,.8 --reason fixture")
    for parent, weights in (("Yes", ".8,.2"), ("No", ".2,.8")):
        for node in ("signal", "target"):
            call(f"net table set fork {node} --given cause={parent} --probs {weights} --reason fixture")
    return workflow, call


def test_causal_queries_and_ipf(project):
    _, call = project
    base = call("net query fork --group-by cause --marginals")
    assert base["probability"] == pytest.approx(0.5)
    assert sum(g["contribution"] for g in base["groups"]) == pytest.approx(0.5)
    assert call("net query fork --observe signal")["probability"] == pytest.approx(0.68)
    assert call("net query fork --do signal")["probability"] == pytest.approx(0.5)
    assert call("net query fork --soft signal:.8")["probability"] == pytest.approx(0.608)
    jointly = call("net query fork --soft signal:.8 --soft cause:.6 --marginals")
    assert jointly["marginals"]["signal"]["Yes"] == pytest.approx(0.8)
    assert jointly["marginals"]["cause"]["Yes"] == pytest.approx(0.6)
    for flags in [
        "--observe cause=No --do cause",
        "--soft cause:0 --observe cause",
        "--soft signal:1 --do signal=No",
    ]:
        with pytest.raises(Error) as exc:
            call("net query fork " + flags)
        assert exc.value.code == "infeasible_settings"
    assert call("net rank fork")["ranking"][0]["node"] == "cause"
    assert call("net rank fork")["ranking"][0]["expected_move"] == pytest.approx(0.3)
    assert sum(r["probability"] for r in call("net paths fork --top 8")["paths"]) == pytest.approx(1)
    assert call("net support fork")["support"]["guess"] == pytest.approx(1)
    assert call("net next fork")["next_actions"][0]["argv"][-2:] == ["fork", "cause=Yes"]


def test_scenarios_versions_exports_and_history(project, tmp_path):
    w, call = project
    initial = call("net save fork")
    assert initial["network"] == "fork@1"
    with pytest.raises(Error, match="Stale"):
        call("net table set fork cause --probs .6,.4 --reason change --expected-revision 0")
    call("net scenario save fork forced --do signal")
    call("net scenario save fork seen --observe signal")
    assert call("net check fork")["warnings"]
    assert call("net scenario compare fork forced seen")["scenarios"][1]["probability"] == pytest.approx(0.68)
    change = call("net explain fork --from forced --to seen")
    assert sum(s["contribution"] for s in change["steps"]) == pytest.approx(0.18)
    assert not call("net scenario list fork@1")["scenarios"]
    assert call("net save fork")["version"] == 2
    for command, file in (("export", "net.json"), ("diagram", "net.svg"), ("export-widget", "net.html")):
        call(f"net {command} fork@2 --output {tmp_path / file}")
    assert "<svg" in (tmp_path / "net.svg").read_text()
    assert "<script" in (tmp_path / "net.html").read_text()
    call(f"net import clone --from {tmp_path / 'net.json'}")
    assert call("net query clone --observe signal")["probability"] == pytest.approx(0.68)
    assert call("net log fork@1")["changes"][-1]["revision"] == initial["revision"]
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        cli.main(["--project", str(tmp_path), "net", "next", "fork", "--json"])
    envelope = json.loads(output.getvalue())
    assert envelope["command"] == "net next" and envelope["next_actions"]
    run_id = call("net start-study fork@2 cause")["run_id"]
    assert not w.next(run_id)["task"]["network_dependency"]["stale"]
    call("net table set fork cause --probs .6,.4 --reason update")
    assert w.next(run_id)["task"]["network_dependency"]["stale"]
    assert call(f"run archive {run_id} --reason abandoned")["disposition"] == "archived"
    assert w.next(run_id)["disposition"] == "archived"
    call("net archive fork --reason superseded")
    with pytest.raises(Error, match="archived"):
        call("net table set fork cause --probs .1,.9 --reason update")
    assert call("net query fork@1")["probability"] == pytest.approx(0.5)


def test_solution_security_and_sensitivity(project, tmp_path):
    _, call = project
    for case in ("study", "judged", "solved"):
        with pytest.raises(Error):
            call(f"net table set fork cause --probs .6,.4 --basis {case} --reason forged")
    call("net table solve fork target --match cause=Yes,target=Yes:.45 --match cause=No,target=Yes:.15")
    assert call("net query fork --observe cause")["probability"] == pytest.approx(0.9)
    assert call("net query fork --observe cause=No")["probability"] == pytest.approx(0.3)
    assert call("net check fork")["ok"]
    rev = call("net show fork")["document"]["revision"]
    with pytest.raises(Error, match="feasible"):
        call("net table solve fork target --given cause=Yes --match cause=Yes,target=Yes:.9")
    assert call("net show fork")["document"]["revision"] == rev
    result = call("net sensitivity fork --input cause:0 --samples 10")
    assert result["inputs"][0]["endpoints"] == pytest.approx([0.42, 0.78])
    assert result["samples"] == call("net sensitivity fork --samples 10")["samples"]
    path = tmp_path / "exchange.json"
    call(f"net export fork --output {path}")
    call(f"net import roundtrip --from {path}")
    model = json.loads(path.read_text())
    model["nodes"][-1]["rows"][0]["probs"] = [0.2, 0.8]
    path.write_text(json.dumps(model))
    with pytest.raises(Error, match="original project records"):
        call(f"net import forged --from {path}")
    call("net table set fork cause --probs .7,.3 --reason drift")
    assert not call("net check fork")["ok"]


def test_links_promote_sync_resolution_and_report(project):
    w, call = project
    refs = [w.import_packet(packet())["records"][0]["evidence_ref"]]
    run_id = w.start({**run_spec("tester"), "question_id": "target"})["run_id"]
    finish(w, run_id, refs)
    assert call("net check fork")["links"][-1]["status"] == "incoherent"
    call("net new single --target target --forecaster tester")
    call("net sync single")
    assert call("net query single")["weakest_grade"] == "study"
    call("net save single")
    call("net scenario save single base")
    call("net save single")
    data = w.report("target")["forecasts"]
    proposal = call(
        "net propose-revision single@2 --scenario base --evidence "
        + refs[0]["packet_id"]
        + ":"
        + refs[0]["record_id"]
    )
    assert w.next(proposal["run_id"])["task"]["network_dependency"]["scenario"] == "base"
    assert w.report("target")["forecasts"] == data
    assert report_context.export(w.store, run_id=proposal["run_id"])["material"]["network"][0]["scenarios"][
        "base"
    ]["probability"] == pytest.approx(data[0]["probability"])
    rid = w.resolve(
        {
            "question_id": "cause",
            "question_version": 1,
            "outcome": "no",
            "known_at": now(),
            "reason": "fixture",
            "evidence_refs": refs,
            "previous_resolution_id": None,
            "idempotency_key": "resolved",
        }
    )["resolution_id"]
    call(f"net resolve fork cause=No --resolution {rid}")
    assert call("net query fork")["probability"] == pytest.approx(0.2)
    with pytest.raises(Error):
        call("net query fork --do cause=Yes")
    call("net node add fork permit --label Permit --states Approved,Delayed,Rejected")
    promoted = call(
        'net promote fork permit=Approved --yes "Permit granted" --source "Clerk" --deadline 2030-01-01'
    )
    assert promoted["question_id"]
    assert call("net check fork")["missing_rows"][0]["node"] == "permit"


def test_condition_map_lift_and_archive(project):
    w, call = project
    s = w.store
    condition_maps.create(s, "tree", "target")
    condition_maps.split(s, "tree", "root", "cause")
    condition_maps.split(s, "tree", "root.yes", "signal")
    for path, p in (
        ("root", 0.4),
        ("root.yes", 0.6),
        ("root.no", 0.2),
        ("root.yes.yes", 0.8),
        ("root.yes.no", 0.1),
    ):
        result = condition_maps.forecast(s, "tree", path, p, "fixture")
    call("net import lifted --from-condition-map tree")
    assert call("net query lifted")["probability"] == pytest.approx(result["probability"])
    call("condition-map archive tree --reason imported")
    with pytest.raises(Error, match="archived"):
        condition_maps.forecast(s, "tree", "root", 0.2, "edited")


def test_challenged_scenario_mixture_and_parameter_transfer(tmp_path):
    from test_research_v2 import advance, begin, submit
    from test_study import challenge, model_map, support, study_payload
    from predict import study

    w, refs = begin(tmp_path)
    parser = cli.parser()

    def call(command):
        return cli.dispatch(parser.parse_args(["--project", str(w.store.root), *shlex.split(command)]))

    task = advance(w, refs, "assessment")
    run_id = task["run_id"]
    a = {
        "method": "scenario_mixture",
        "rationale": "Two trajectories.",
        "limitations": [],
        "evidence_refs": refs,
        "partition_justification": "Stable or disrupted.",
        "scenarios": [
            {
                "id": k,
                "description": k,
                "weight": wgt,
                "probability": p,
                "rationale": "Fixture.",
                "evidence_refs": [],
                "unknowns": [],
            }
            for k, wgt, p in [("stable", 0.6, 0.8), ("disrupted", 0.4, 0.2)]
        ],
    }
    a["parameter_support"] = support(a)
    a["model_map"] = model_map(a, task["context"])
    submit(w, a)
    with pytest.raises(Error, match="model challenge"):
        call(f"net from-run {run_id} --name mixture")
    submit(w, challenge(study.next_task(w)["context"], ["stable", "disrupted"]))
    call(f"net from-run {run_id} --name mixture")
    result = call("net query mixture")
    assert result["probability"] == pytest.approx(0.56)
    assert result["weakest_grade"] == "judged"
    call(
        f"net table set mixture factory --given scenario=stable --from-run {run_id} --model-input scenarios/stable/probability"
    )
    call("net save mixture")
    t = study.next_task(w)
    review = study_payload("review", refs, context=t["context"])
    review["sensitivity_review"]["influential_inputs"] = ["scenarios/stable/weight"]
    submit(w, review)
    issue = study_payload("issue", refs)
    issue["network_rank"] = "mixture@1"
    submit(w, issue)
    with w.store.connect() as c:
        forecast = Store.all(c, "forecast")[-1]
        rank = Store.artifact(c, forecast["network_rank_id"], "network_rank")
        assert rank["ranking"][0]["node"] == "scenario"


def test_snapshot_limits_missing_rows_and_atomicity(project, tmp_path):
    _, call = project
    before = call("net show fork")["document"]
    with pytest.raises(Error):
        call("net node add fork loop --states A,B --label Loop --parents loop")
    with pytest.raises(Error):
        call("net table set fork signal --given cause=Yes --probs .4,.9 --reason invalid")
    with pytest.raises(Error):
        call(
            "net table set fork signal --given cause=Yes --probs .4,.6 --reason input --evidence unknown:record"
        )
    assert call("net show fork")["document"] == before
    path = tmp_path / "large.json"
    before["nodes"] += [network_model.node_record(f"n{i}", "Binary", ["a", "b"]) for i in range(17)]
    path.write_text(json.dumps(before))
    with pytest.raises(Error, match="million"):
        call(f"net import large --from {path}")
    call("net node add fork other --states first,second,third --label Other")
    assert not call("net check fork")["ok"]
    with pytest.raises(Error, match="Incomplete"):
        call("net save fork")


def test_permanent_resolution_preserves_now_impossible_scenario(project):
    w, call = project
    call("net scenario save fork passed --observe signal")
    call("net save fork")
    ref = w.import_packet(packet())["records"][0]["evidence_ref"]
    result = w.resolve(
        {
            "question_id": "signal",
            "question_version": 1,
            "outcome": "no",
            "known_at": now(),
            "reason": "Observed",
            "evidence_refs": [ref],
            "previous_resolution_id": None,
            "idempotency_key": "no",
        }
    )
    info = call("net resolve fork signal=No --resolution " + result["resolution_id"])
    assert info["version"] == 2
    assert call("net query fork@1 --observe signal")["probability"] == pytest.approx(0.68)
    with pytest.raises(Error) as exc:
        call("net query fork@2 --observe signal")
    assert exc.value.code == "infeasible_settings"
    with w.store.connect() as c:
        report = Store.artifact(c, "results_" + network_model.key_for("fork", 2))
    assert report["scenarios"]["passed"]["status"] == "infeasible_settings"


def test_coherence_thresholds_and_optimistic_concurrent_writes(project):
    from concurrent.futures import ThreadPoolExecutor

    w, call = project
    ref = w.import_packet(packet())["records"][0]["evidence_ref"]
    run = w.start({**run_spec("tester"), "question_id": "target"})
    finish(w, run["run_id"], [ref], estimate=0.6)
    call("net new linked --target target --forecaster tester")
    for p, status in [(0.595, "coherent"), (0.57, "drift"), (0.56, "incoherent")]:
        call(f"net table set linked target --probs {p},{1 - p} --reason fixture")
        assert call("net check linked")["links"][0]["status"] == status
    revision = call("net show linked")["document"]["revision"]
    command = f"net table set linked target --probs .5,.5 --reason changed --expected-revision {revision}"

    def edit():
        try:
            return call(command)["revision"]
        except Error as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: edit(), range(2)))
    assert set(results) == {revision + 1, "version_conflict"}


def test_promote_can_start_research_and_pin_before_return(project):
    w, call = project
    call("net node add fork permit --states Yes,No --label Permit")
    call("net table set fork permit --probs .1,.9 --reason fixture")
    created = call("net promote fork permit --deadline 2030-01-01 --yes approved --source clerk --start-study")
    assert created["network"] == "fork@1"
    task = w.next(created["run_id"])
    assert task["task"]["network_dependency"]["target"] == {"node": "permit", "state": "Yes"}
    assert call("net start-study fork@1 permit")["run_id"] == created["run_id"]


def test_disagreement_at_equal_headline(project, tmp_path, capsys):
    _, call = project
    call("net save fork")
    call(f"net export fork@1 --output {tmp_path / 'fork.json'}")
    call(f"net import alternate --from {tmp_path / 'fork.json'}")
    for parent, weights in (("Yes", ".3,.7"), ("No", ".7,.3")):
        call(f"net table set alternate target --given cause={parent} --probs {weights} --reason fixture")
    call("net save alternate")
    before = call("net log fork")
    result = call("net disagree fork@1 alternate@1")
    assert result["baseline_gap"] == pytest.approx(0)
    assert [row["question_id"] for row in result["ranking"]] == ["cause", "signal"]
    cause = result["ranking"][0]
    assert cause["max_gap"] == pytest.approx(.5)
    assert cause["expected_gap"] == pytest.approx(.5)
    assert cause["outcomes"][0]["left"] == pytest.approx({"chance": .5, "forecast": .8})
    assert cause["outcomes"][0]["right"]["forecast"] == pytest.approx(.3)
    assert call("net log fork") == before
    call("net table set alternate cause --probs 1,0 --reason certainty")
    draft = call("net disagree fork alternate")["ranking"][0]
    assert draft["expected_gap"] is None
    assert draft["outcomes"][1]["right"]["forecast"] is None
    assert call("net disagree fork@1 alternate@1") == result
    cli.main(["--project", str(tmp_path), "net", "disagree", "alternate@1", "fork@1", "--format", "text"])
    assert "30.0% vs 80.0%" in capsys.readouterr().out


def test_disagreement_matches_registered_state_and_version(project, tmp_path):
    workflow, call = project
    path = tmp_path / "network.json"
    call(f"net export fork --output {path}")
    doc = json.loads(path.read_text())
    cause = next(node for node in doc["nodes"] if node["id"] == "cause")
    cause["id"] = "readiness"
    cause["states"] = ["ready", "delayed"]
    cause["links"][0]["state"] = "ready"
    for node in doc["nodes"]:
        if node["parents"] == ["cause"]:
            node["parents"] = ["readiness"]
            for row in node["rows"]:
                row["given"] = {"readiness": "ready" if row["given"]["cause"] == "Yes" else "delayed"}
        if node["id"] == "signal":
            node["links"] = []
    path.write_text(json.dumps(doc))
    call(f"net import renamed --from {path}")
    data = call("net disagree fork renamed")
    assert len(data["ranking"]) == 1 and data["ranking"][0]["max_gap"] == pytest.approx(0)
    assert data["unlinked_nodes"]["right"] == ["signal"]
    assert data["skipped"][0]["question_id"] == "signal"
    call("net new other --target cause")
    with pytest.raises(Error, match="same registered question version"):
        call("net disagree fork other")
    workflow.question({**question("target"), "text": "Target with revised criteria"}, expected_version=1)
    call("net new updated --target target")
    with pytest.raises(Error, match="same registered question version"):
        call("net disagree fork updated")
