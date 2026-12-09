import pytest

from predict import condition_maps as maps
from predict.common import Error, now
from predict.workflow import Workflow
from test_workflow import packet, question


@pytest.fixture
def project(tmp_path):
    w = Workflow(tmp_path)
    w.store.init("Map fixture")
    for name in ("target", "early", "local"):
        w.question({**question(name), "text": name})
    maps.create(w.store, "demo", "target")
    maps.split(w.store, "demo", "root", "early")
    return w


def test_nested_forecasts_and_open_branches(project):
    s = project.store
    maps.forecast(s, "demo", "root", .4, "Gate")
    maps.forecast(s, "demo", "root.no", .1, "Target if late")
    direct = maps.forecast(s, "demo", "root.yes", .8, "Target if early")
    assert direct["probability"] == pytest.approx(.38)
    assert direct["nodes"][0]["expected_brier_reduction"] == pytest.approx(.4 * .6 * .7 ** 2)
    expanded = maps.split(s, "demo", "root.yes", "local")
    assert expanded["probability"] is None
    assert expanded["nodes"][0]["expected_brier_reduction"] is None
    assert expanded["nodes"][1]["target_forecast"]["probability"] == .8
    maps.forecast(s, "demo", "root.yes", .5, "Second gate given first")
    maps.forecast(s, "demo", "root.yes.yes", .9, "Both gates met")
    result = maps.forecast(s, "demo", "root.yes.no", .3, "Only first met")
    assert result["probability"] == pytest.approx(.3)
    assert result["nodes"][0]["conditional_difference"] == pytest.approx(.5)
    assert maps.show(s, "demo", direct["revision"]) == direct


def test_zero_weight_and_rejected_edits(project):
    s = project.store
    maps.forecast(s, "demo", "root", 0, "Impossible in this fixture")
    baseline = maps.forecast(s, "demo", "root.no", .4, "Reachable branch")
    assert baseline["probability"] == .4
    assert baseline["nodes"][0]["expected_brier_reduction"] == 0
    with pytest.raises(Error, match="Stale"):
        maps.forecast(s, "demo", "root", .6, "Retry", expected_revision=1)
    for invalid in ("early", "target"):
        with pytest.raises(Error, match="ancestor"):
            maps.split(s, "demo", "root.no", invalid)
    with pytest.raises(Error, match="Unknown branch"):
        maps.forecast(s, "demo", "root.no.no", .3, "Bad path")
    with pytest.raises(Error, match="Unknown artifact"):
        maps.forecast(s, "demo", "root", .5, "Bad ref", [{"packet_id": "missing", "record_id": "absent"}])
    assert maps.show(s, "demo") == baseline


def test_score_requires_realized_path_and_forecast_before_knowledge(project):
    w = project
    s = w.store
    refs = [w.import_packet(packet())["records"][0]["evidence_ref"]]
    maps.forecast(s, "demo", "root", .4, "Gate", refs)
    maps.forecast(s, "demo", "root.yes", .8, "If early")
    first = maps.forecast(s, "demo", "root.no", .1, "If late")
    assert all(r["status"] == "unresolved" for r in maps.score(s, "demo")["scores"])
    for name in ("early", "target"):
        w.resolve({"question_id": name, "question_version": 1, "outcome": "yes", "known_at": now(),
                   "reason": "Fixture", "evidence_refs": refs, "previous_resolution_id": None,
                   "idempotency_key": name})
    maps.forecast(s, "demo", "root.yes", 1, "Recorded after outcome")
    historical = {r["path"]: r for r in maps.score(s, "demo", first["revision"])["scores"]}
    assert historical["root"]["brier"] == pytest.approx(.36)
    assert historical["root.yes"]["brier"] == pytest.approx(.04)
    assert historical["root.no"]["status"] == "unrealized_branch"
    assert historical["root.no"]["brier"] is None
    assert next(r for r in maps.score(s, "demo")["scores"] if r["path"] == "root.yes")["status"] == "late_forecast"
