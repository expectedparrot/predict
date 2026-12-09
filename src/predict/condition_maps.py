"""Versioned trees of binary information conditions and path-specific forecasts."""

from .common import digest, now, probability, require, time
from .store import Store
from .workflow import verify_refs


def _snapshot(c, name, revision=None):
    query = "SELECT id FROM artifacts WHERE kind='condition_map' AND run_id=? ORDER BY rowid DESC LIMIT 1"
    row = c.execute(query, ("condition_map:" + name,)).fetchone()
    require(row, f"Unknown condition map: {name}", "not_found")
    if revision is not None:
        return Store.artifact(c, _id(name, revision), "condition_map")
    return Store.artifact(c, row["id"], "condition_map")


def _id(name, revision):
    return "condition_map_" + digest([name, revision])


def _save(c, spec):
    spec["revision"] += 1
    spec["recorded_at"] = now()
    Store.put(c, "condition_map", spec, run_id="condition_map:" + spec["name"], id=_id(spec["name"], spec["revision"]))


def _question(c, question_id):
    q = Store.question(c, question_id)
    return {"id": question_id, "version": q["version"], "text": q["specification"]["text"],
            "kind": q["specification"]["kind"], "deadline": q["specification"]["event_deadline"]}


def create(store, name, target, forecaster="user"):
    require(name.strip() and forecaster.strip(), "Supply a map name and forecaster.")
    with store.connect(True) as c:
        require(not c.execute("SELECT 1 FROM artifacts WHERE id=?", (_id(name, 1),)).fetchone(),
                "A condition map with this name already exists.")
        spec = {"name": name, "revision": 0, "forecaster": forecaster,
                "target": _question(c, target), "nodes": {"root": {}}}
        _save(c, spec)
    return analyze(spec)


def _editable(c, name, path, expected_revision):
    spec = _snapshot(c, name)
    require(expected_revision in (None, spec["revision"]), "Stale map revision.", "version_conflict")
    require(not spec.get("archived"), "Condition map has been archived.")
    require(path in spec["nodes"], "Unknown branch path: " + path)
    return spec


def _parents(path):
    while "." in path:
        path, answer = path.rsplit(".", 1)
        yield path, answer


def archive(store, name, reason, expected_revision=None):
    require(reason.strip(), "Supply an archive reason.")
    with store.connect(True) as c:
        spec = _editable(c, name, "root", expected_revision)
        spec["archived"] = reason
        _save(c, spec)
    return analyze(spec)


def split(store, name, path, question, expected_revision=None):
    with store.connect(True) as c:
        spec = _editable(c, name, path, expected_revision)
        nodes = spec["nodes"]
        require("condition" not in nodes[path], "Branch already has a condition.")
        require(question != spec["target"]["id"] and
                all(nodes[p]["condition"]["id"] != question for p, _ in _parents(path)),
                "The target or an ancestor cannot be a condition on this path.")
        condition = _question(c, question)
        require(condition["kind"] == spec["target"]["kind"], "Use the same question kind throughout a map.")
        nodes[path]["condition"] = condition
        for answer in ("yes", "no"):
            nodes[path + "." + answer] = {}
        _save(c, spec)
    return analyze(spec)


def forecast(store, name, path, value, reason, evidence=(), expected_revision=None):
    probability(value)
    require(reason.strip(), "Supply a reason for the probability.")
    with store.connect(True) as c:
        spec = _editable(c, name, path, expected_revision)
        at = now()
        verify_refs(c, evidence, at)
        node = spec["nodes"][path]
        field = "condition_forecast" if "condition" in node else "target_forecast"
        node[field] = {"probability": value, "reason": reason, "evidence_refs": list(evidence), "recorded_at": at}
        _save(c, spec)
    return analyze(spec)


def analyze(spec):
    nodes = spec["nodes"]
    estimates, gaps = {}, {}
    for path in sorted(nodes, key=len, reverse=True):
        node = nodes[path]
        if "condition" not in node:
            estimates[path] = node.get("target_forecast", {}).get("probability")
            continue
        weight = node.get("condition_forecast", {}).get("probability")
        yes, no = (estimates[path + "." + answer] for answer in ("yes", "no"))
        gaps[path] = yes - no if yes is not None and no is not None else None
        estimate = None
        if weight == 1:
            estimate = yes
        elif weight == 0:
            estimate = no
        elif weight is not None and yes is not None and no is not None:
            estimate = weight * yes + (1 - weight) * no
        estimates[path] = estimate
    rows = []
    stack = ["root"]
    while stack:
        path = stack.pop()
        node = nodes[path]
        row = {"path": path, **node, "target_probability": estimates[path]}
        if "condition" in node:
            gap = gaps[path]
            weight = node.get("condition_forecast", {}).get("probability")
            row["conditional_difference"] = gap
            # Variance of the two conditional target means under this split.
            reduction = None
            if estimates[path] is not None:
                reduction = 0.0 if weight in (0, 1) else weight * (1 - weight) * gap ** 2
            row["expected_brier_reduction"] = reduction
            stack.extend([path + ".no", path + ".yes"])
        rows.append(row)
    return {**{k: v for k, v in spec.items() if k != "nodes"}, "nodes": rows,
            "probability": estimates["root"]}


def show(store, name, revision=None):
    with store.connect() as c:
        return analyze(_snapshot(c, name, revision))


def render(result):
    def percent(value):
        return "open" if value is None else f"{value:.1%}"

    lines = [result["target"]["text"], f"Map {result['name']} (revision {result['revision']})"]
    if result.get("archived"):
        lines.append("Archived: " + result["archived"])
    for row in result["nodes"]:
        path = row["path"]
        question = row.get("condition", result["target"])["text"]
        entry = row.get("condition_forecast" if "condition" in row else "target_forecast", {})
        lines.append(f"{'  ' * path.count('.')}{path}  {question}  {percent(entry.get('probability'))}")
        indent = "  " * (path.count(".") + 1)
        if entry:
            lines.append(f"{indent}{entry['reason']}")
        gap = row.get("conditional_difference")
        if gap is not None:
            lines.append(f"{indent}Target forecast difference (YES minus NO): {100 * gap:+.1f} percentage points")
        reduction = row.get("expected_brier_reduction")
        if reduction is not None:
            lines.append(f"{indent}Model-expected Brier reduction from observing this split: {reduction:.5f}")
    lines.append("Implied target probability: " + percent(result["probability"]))
    return "\n".join(lines)


def resolution_histories(c):
    histories = {}
    for resolution in Store.all(c, "resolution"):
        key = resolution["question_id"], resolution["question_version"]
        histories.setdefault(key, []).append(resolution)
    return histories


def score(store, name, revision=None):
    """Score recorded judgments whose full conditioning path can be observed."""
    with store.connect() as c:
        spec = _snapshot(c, name, revision)
        histories = resolution_histories(c)
    rows = []
    for path, node in spec["nodes"].items():
        parents = [(spec["nodes"][p]["condition"], outcome) for p, outcome in reversed(list(_parents(path)))]
        for field in ("target_forecast", "condition_forecast"):
            if field not in node:
                continue
            entry = node[field]
            q = node["condition"] if field == "condition_forecast" else spec["target"]
            row = {"path": path, "question_id": q["id"], "version": q["version"],
                   "probability": entry["probability"], "recorded_at": entry["recorded_at"],
                   "resolution_ids": [], "brier": None}
            for event, required_outcome in [*parents, (q, None)]:
                history = histories.get((event["id"], event["version"]), [])
                row["resolution_ids"].extend(r["id"] for r in history)
                outcome = history[-1]["outcome"] if history else "unresolved"
                if outcome not in ("yes", "no"):
                    row["status"] = outcome
                    break
                if required_outcome and required_outcome != outcome:
                    row["status"] = "unrealized_branch"
                    break
                known = min(time(r["known_at"]) for r in history)
                if time(entry["recorded_at"]) >= min(known, time(event["deadline"])):
                    row["status"] = "late_forecast"
                    break
            else:
                row.update(status="scored", outcome=outcome, brier=(entry["probability"] - int(outcome == "yes")) ** 2)
            rows.append(row)
    return {"name": name, "revision": spec["revision"], "forecaster": spec["forecaster"], "scores": rows}
