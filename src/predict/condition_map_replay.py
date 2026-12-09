"""Replay the forecast on either side of a map's first observable condition."""

from . import condition_maps as maps
from .common import require, time
from .condition_backtest import score_cases


def _event(question, histories):
    history = histories.get((question["id"], question["version"]), [])
    cutoff = min([time(question["deadline"]), *(time(r["known_at"]) for r in history)])
    return {
        "question_id": question["id"],
        "version": question["version"],
        "deadline": question["deadline"],
        "outcome": history[-1]["outcome"] if history else "unresolved",
        "resolutions": [
            {k: r[k] for k in ("id", "outcome", "known_at", "recorded_at")}
            for r in history
        ],
        "cutoff": cutoff.isoformat(),
    }


def _estimate(nodes, path, estimates, kind, histories, cutoff):
    inputs = []
    conditions = []
    stack = [path]
    while stack:
        current = stack.pop()
        node = nodes[current]
        derived = kind == "implied" and "condition" in node
        field = "condition_forecast" if derived else "target_forecast"
        if derived:
            event = _event(node["condition"], histories)
            conditions.append(event)
            cutoff = min(cutoff, time(event["cutoff"]))
        entry = node.get(field)
        if entry is None:
            continue
        inputs.append(
            {
                "path": current,
                "field": field,
                "recorded_at": entry["recorded_at"],
                "probability": entry["probability"],
            }
        )
        if derived:
            if entry["probability"] < 1:
                stack.append(current + ".no")
            if entry["probability"] > 0:
                stack.append(current + ".yes")
    if kind == "implied":
        value = estimates[path]
    else:
        value = nodes[path].get("target_forecast", {}).get("probability")
    return {
        "kind": kind,
        "path": path,
        "probability": value,
        "inputs": inputs,
        "conditions": conditions,
        "cutoff": cutoff.isoformat(),
        "late_inputs": [i["path"] for i in inputs if time(i["recorded_at"]) >= cutoff],
    }


def _case(spec, histories, baseline_kind):
    nodes = spec["nodes"]
    estimates = {
        row["path"]: row["target_probability"] for row in maps.analyze(spec)["nodes"]
    }
    target = _event(spec["target"], histories)
    condition = (
        _event(nodes["root"]["condition"], histories)
        if "condition" in nodes["root"]
        else None
    )
    cutoff = time(target["cutoff"])
    reasons = []
    branch = None
    if condition:
        cutoff = min(cutoff, time(condition["cutoff"]))
        if condition["outcome"] in ("yes", "no"):
            branch = condition["outcome"]
        else:
            reasons.append("condition_" + condition["outcome"])
    else:
        reasons.append("missing_split")
    if target["outcome"] not in ("yes", "no"):
        reasons.append("target_" + target["outcome"])

    baseline = _estimate(nodes, "root", estimates, baseline_kind, histories, cutoff)
    if baseline["late_inputs"]:
        reasons.append("late_baseline")
    forecasts = {"yes": None, "no": None}
    selected = None
    if branch:
        path = "root." + branch
        # A saved branch judgment uses only the first observation. If it was
        # modeled with further splits, integrate over them before scoring.
        kind = (
            "implied"
            if "condition" in nodes[path] and "target_forecast" not in nodes[path]
            else "recorded"
        )
        selected = _estimate(nodes, path, estimates, kind, histories, cutoff)
        forecasts[branch] = selected["probability"]
        if selected["late_inputs"]:
            reasons.append("late_conditional_forecast")
    ref = f"{spec['name']}@{spec['revision']}"
    return {
        "case_id": ref,
        "date": time(target["deadline"]).date().isoformat(),
        "branch": branch,
        "outcome": {"yes": 1, "no": 0}.get(target["outcome"]),
        "baseline": baseline["probability"],
        "conditional": forecasts,
        "reasons": reasons,
        "source": {
            "map": ref,
            "revision_recorded_at": spec["recorded_at"],
            "forecaster": spec["forecaster"],
            "target": target,
            "condition": condition,
            "baseline": baseline,
            "conditional": selected,
        },
    }


def backtest_maps(store, refs, baseline_kind="recorded"):
    require(baseline_kind in ("recorded", "implied"), "Unknown map baseline.")
    require(refs, "Supply at least one pinned map.")
    cases, pins = [], set()
    with store.connect() as c:
        histories = maps.resolution_histories(c)
        for ref in refs:
            name, _, revision = ref.rpartition("@")
            require(
                name
                and revision.isascii()
                and revision.isdigit()
                and int(revision) > 0,
                "Use a saved map as NAME@REVISION, with a positive revision.",
            )
            pin = (name, int(revision))
            require(pin not in pins, f"Repeated map revision: {ref}")
            pins.add(pin)
            cases.append(
                _case(maps._snapshot(c, name, int(revision)), histories, baseline_kind)
            )
    return {**score_cases(cases), "baseline_kind": baseline_kind}
