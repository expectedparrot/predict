import json

import pytest

from predict import condition_maps as maps
from predict.cli import main
from predict.common import Error, now
from predict.condition_map_replay import backtest_maps
from predict.workflow import Workflow
from test_workflow import packet, question


@pytest.fixture
def project(tmp_path):
    workflow = Workflow(tmp_path)
    workflow.store.init("Conditional replay fixture")
    for name in ("launch", "permit", "staff"):
        workflow.question(question(name))
    refs = [workflow.import_packet(packet())["records"][0]["evidence_ref"]]

    def resolve(name, outcome, previous=None, version=1, known=None):
        return workflow.resolve(
            {
                "question_id": name,
                "question_version": version,
                "outcome": outcome,
                "known_at": known or now(),
                "reason": "Fixture result",
                "evidence_refs": refs,
                "previous_resolution_id": previous,
                "idempotency_key": f"{name}-{version}-{outcome}",
            }
        )["resolution_id"]

    return workflow, resolve


def register(store, name="demo", headline=0.4):
    maps.create(store, name, "launch", name)
    if headline is not None:
        maps.forecast(store, name, "root", headline, "Prewritten headline")
    maps.split(store, name, "root", "permit")
    maps.forecast(store, name, "root", 0.5, "Gate")
    maps.forecast(store, name, "root.no", 0.2, "Late permission")
    return maps.forecast(store, name, "root.yes", 0.8, "Early permission")["revision"]


def test_pinned_cli_replay_and_late_update(project, tmp_path, capsys):
    w, resolve = project
    first = register(w.store)
    other = register(w.store, "second", headline=0.5)

    def run(*args):
        main(["--project", str(tmp_path), "condition-map", "backtest", *args])
        return json.loads(capsys.readouterr().out)["data"]

    ref = f"demo@{first}"
    assert (
        run("--map", ref)["excluded"][0]["source"]["target"]["outcome"] == "unresolved"
    )
    permit = resolve("permit", "yes")
    late = maps.forecast(
        w.store, "demo", "root.yes", 0.99, "Edited after permit was known"
    )
    launch = resolve("launch", "yes")
    good = run("--map", ref, "--map", f"second@{other}")
    assert good["scored"] == 2 and good["by_branch"]["yes"]["observed"] == 2
    row = next(r for r in good["cases"] if r["case_id"] == ref)
    assert row["brier_reduction"] == pytest.approx(0.32)
    assert row["source"]["target"]["resolutions"][-1]["id"] == launch
    assert row["source"]["condition"]["resolutions"][-1]["id"] == permit
    assert (
        row["source"]["baseline"]["inputs"][0]["recorded_at"]
        < row["source"]["conditional"]["inputs"][0]["recorded_at"]
    )
    bad = run("--map", f"demo@{late['revision']}")
    assert bad["scored"] == 0 and bad["excluded"][0]["reasons"] == [
        "late_conditional_forecast"
    ]
    assert bad["excluded"][0]["source"]["conditional"]["late_inputs"] == ["root.yes"]
    resolve("permit", "no", previous=permit)
    corrected = run("--map", ref)["cases"][0]
    assert corrected["conditional"] == 0.2 and corrected["branch"] == "no"
    assert len(corrected["source"]["condition"]["resolutions"]) == 2
    assert run("--map", ref, "--baseline", "implied")["cases"][0][
        "baseline"
    ] == pytest.approx(0.5)


def test_nested_split_averages_over_future_information(project):
    w, resolve = project
    s = w.store
    maps.create(s, "nested", "launch")
    maps.forecast(s, "nested", "root", 0.4, "Direct estimate")
    maps.split(s, "nested", "root", "permit")
    maps.split(s, "nested", "root.yes", "staff")
    maps.forecast(s, "nested", "root.yes", 0.25, "Staff rate")
    maps.forecast(s, "nested", "root.yes.yes", 1, "Ready")
    revision = maps.forecast(s, "nested", "root.yes.no", 0.6, "Not ready")["revision"]
    resolve("permit", "yes")
    resolve("launch", "no")
    row = backtest_maps(s, [f"nested@{revision}"])["cases"][0]
    assert row["conditional"] == pytest.approx(0.7)
    assert row["source"]["conditional"]["kind"] == "implied"
    assert len(row["source"]["conditional"]["inputs"]) == 3


def test_pinned_versions_missing_headline_and_late_implied_inputs(project):
    w, resolve = project
    s = w.store
    revision = register(s, headline=None)
    ref = f"demo@{revision}"
    w.question(
        {**question("permit"), "text": "Revised permit criteria"}, expected_version=1
    )
    resolve("permit", "no", version=2)
    assert "condition_unresolved" in backtest_maps(s, [ref])["excluded"][0]["reasons"]
    first = resolve("permit", "yes")
    resolve("launch", "no")
    assert "missing_baseline" in backtest_maps(s, [ref])["excluded"][0]["reasons"]
    late = maps.forecast(s, "demo", "root.no", 0.1, "Changed unrealized branch")
    excluded = backtest_maps(s, [f"demo@{late['revision']}"], "implied")["excluded"][0]
    assert excluded["reasons"] == ["late_baseline"]
    assert excluded["source"]["baseline"]["late_inputs"] == ["root.no"]
    resolve("permit", "disputed", previous=first)
    assert (
        "condition_disputed"
        in backtest_maps(s, [ref], "implied")["excluded"][0]["reasons"]
    )
    with pytest.raises(Error, match="NAME@REVISION"):
        backtest_maps(s, ["demo"])
    with pytest.raises(Error, match="Repeated map revision"):
        backtest_maps(s, [ref, ref])


def test_knowledge_boundary_and_direct_nested_forecast(project):
    w, resolve = project
    revision = register(w.store)
    direct = maps.show(w.store, "demo", revision)
    entry = next(row for row in direct["nodes"] if row["path"] == "root.yes")[
        "target_forecast"
    ]
    expanded = maps.split(w.store, "demo", "root.yes", "staff")
    resolve("permit", "yes", known=entry["recorded_at"])
    resolve("launch", "yes")
    result = backtest_maps(
        w.store, [f"demo@{revision}", f"demo@{expanded['revision']}"]
    )
    assert result["scored"] == 0
    for row in result["excluded"]:
        assert row["reasons"] == ["late_conditional_forecast"]
        assert row["source"]["conditional"]["kind"] == "recorded"
        assert row["source"]["conditional"]["probability"] == 0.8
