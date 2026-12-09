"""Traceable sources for probability tables and constrained row fitting."""

import copy
import math

import numpy as np

from . import condition_maps
from .common import probability, require
from .network_inference import LIMIT, Distribution, by_id, combinations, settings
from .network_model import fresh, link_record, linked_forecasts, node_record, put_row, row_record
from .store import Store


def assessment(c, run_id):
    run, state, _ = Store.run(c, run_id)
    last = challenge = None
    for entry in c.execute(
        "SELECT id FROM artifacts WHERE kind='task_result' AND run_id=? ORDER BY rowid", (run_id,)
    ):
        a = Store.artifact(c, entry[0])
        if a["task"]["kind"] == "assessment":
            last = (entry[0], a["payload"])
            challenge = None
        if a["task"]["kind"] == "model_challenge":
            challenge = entry[0]
    require(
        last and challenge and state.get("model_challenge"),
        "A judged input needs an assessment followed by a model challenge.",
    )
    sources = {}
    for support in last[1].get("parameter_support", []):
        path = support["model_input"]
        sources[path] = {
            "run_id": run_id,
            "model_input": path,
            "assessment_id": last[0],
            "challenge_id": challenge,
            "parameter_support": support,
        }
    return run, last[1], sources


def judged_row(given, source):
    s = source["parameter_support"]
    p = probability(s["value"])
    return row_record(
        given, [p, 1 - p], s["transfer_assumptions"], s["evidence_refs"], "judged", source, s["plausible_range"]
    )


def from_run(c, name, run_id):
    run, p, sources = assessment(c, run_id)
    require(p["method"] == "scenario_mixture", "from-run requires a scenario-mixture assessment.")
    q = Store.question(c, run["question_id"], run["question_version"])
    net = fresh(name, run["forecaster"], q)
    target = net["nodes"][0]
    cases = p["scenarios"]
    split = node_record(
        "scenario" if target["id"] != "scenario" else "scenario_split",
        p["partition_justification"],
        [r["id"] for r in cases],
    )
    target["parents"] = [split["id"]]
    weights = row_record({}, [r["weight"] for r in cases], p["partition_justification"])
    for i, case in enumerate(cases):
        prefix = "scenarios/" + case["id"] + "/"
        require(
            all(prefix + f in sources for f in ("weight", "probability")),
            "Scenario lacks challenged parameter support.",
        )
        weight = sources[prefix + "weight"]
        weights["source"][i], weights["basis"][i] = weight, "judged"
        for ref in weight["parameter_support"]["evidence_refs"]:
            if ref not in weights["evidence_refs"]:
                weights["evidence_refs"].append(ref)
        if i == 0:
            weights["range"] = weight["parameter_support"]["plausible_range"]
        target["rows"].append(judged_row({split["id"]: case["id"]}, sources[prefix + "probability"]))
    split["rows"].append(weights)
    net["nodes"] = [split, target]
    return net


def from_map(c, name, map_name):
    """Each layer encodes its reached branch. Shorter paths carry forward exactly."""
    tree = condition_maps._snapshot(c, map_name)
    q = tree["target"]
    net = fresh(name, tree["forecaster"], Store.question(c, q["id"], q["version"]))
    target = net["nodes"].pop()
    original = tree["nodes"]
    frontier = ["root"]
    parent = None
    outcomes = {}
    while any("condition" in original[path] for path in frontier):
        split = [path for path in frontier if "condition" in original[path]]
        cond = original[split[0]]["condition"]
        simple = len(split) == len(frontier) and all(original[k]["condition"] == cond for k in split)
        keys = [cond["id"]] if simple else []
        if not simple or keys[0] in by_id(net):
            simple = False
        key = cond["id"] if simple else "branch_" + str(len(net["nodes"]) + 1)
        while key in by_id(net) or key == target["id"]:
            key += "_"
        next_paths = [
            child for path in frontier for child in ([path + ".yes", path + ".no"] if path in split else [path])
        ]
        # Once two paths share a state, their distinct histories must still index future rows.
        parents = [n["id"] for n in net["nodes"]] if simple or parent else []
        states = ["Yes", "No"] if simple else next_paths
        node = node_record(key, cond["text"] if simple else "Reached branch at this layer", states, parents)
        if simple:
            node["links"] = [link_record(Store.question(c, cond["id"], cond["version"]), "Yes")]
        net["nodes"].append(node)
        require(
            math.prod(len(n["states"]) for n in net["nodes"]) * 2 <= LIMIT,
            "Lifted map exceeds one million end states.",
        )
        known = by_id(net)
        for given in combinations(node, known):
            history = dict(zip(parents, given))
            path = outcomes.get(given, "root" if not parents else None)
            probs = [0.0] * len(states)
            refs = []
            why = "Deterministic carry of a reached leaf."
            if path is None:
                probs[0] = 1.0
                why = "Unreachable off-tree parent configuration; convention for this observational view."
            elif path in split:
                estimate = original[path].get("condition_forecast")
                require(estimate, f"Missing sub-forecast at {path}.")
                refs, why = estimate["evidence_refs"], estimate["reason"]
                for answer, value in (("yes", estimate["probability"]), ("no", 1 - estimate["probability"])):
                    state = answer.title() if simple else path + "." + answer
                    probs[states.index(state)] = value
            else:
                probs[states.index(path)] = 1.0
            node["rows"].append(row_record(history, probs, why, refs))
        previous = outcomes or {(): "root"}
        outcomes = {}
        for given, path in previous.items():
            for child in [path + ".yes", path + ".no"] if path in split else [path]:
                state = child.rsplit(".", 1)[-1].title() if simple else child
                outcomes[(*given, state)] = child
        frontier, parent = next_paths, node
    target["parents"] = [n["id"] for n in net["nodes"]]
    for given in combinations(target, by_id(net)):
        path = outcomes.get(given, "root" if not given else None)
        estimate = original[path].get("target_forecast") if path else None
        require(not path or estimate, f"Missing target sub-forecast at {path}.")
        p = estimate["probability"] if estimate else 0
        target["rows"].append(
            row_record(
                dict(zip(target["parents"], given)),
                [p, 1 - p],
                estimate["reason"] if estimate else "Unreachable off-tree configuration.",
                estimate["evidence_refs"] if estimate else [],
            )
        )
    net["nodes"].append(target)
    return net


def sync(c, net):
    """Only an unconditional table entry can be supplied by a marginal forecast."""
    sources = {}
    for node, link, forecast in linked_forecasts(c, net):
        if forecast and not node["parents"]:
            sources.setdefault(node["id"], {})[link["state"]] = forecast
    for key, linked in sources.items():
        node = by_id(net)[key]
        states = node["states"]
        old = node["rows"][0] if node["rows"] else None
        mass = sum(f["probability"] for f in linked.values())
        free = [s for s in states if s not in linked]
        require(
            mass <= 1 + 1e-10 and (free or abs(mass - 1) <= 1e-10), f"Linked root forecasts conflict at {key}."
        )
        require(old or len(free) <= 1, f"Enter a guessed row for {key} to allocate the remaining mass.")
        other = sum(old["probs"][states.index(s)] for s in free) if old else 0
        probs = []
        for i, s in enumerate(states):
            if s in linked:
                probs.append(linked[s]["probability"])
            else:
                ratio = old["probs"][i] / other if other else 1 / len(free)
                probs.append(max(0.0, 1 - mass) * ratio)
        row = row_record({}, probs, "Synchronized root marginal. Remaining mass allocated proportionally.")
        for i, s in enumerate(states):
            if s in linked:
                row["basis"][i], row["source"][i] = "study", {"forecast_id": linked[s]["id"]}
            elif old and probs[i] == old["probs"][i]:
                row["basis"][i], row["source"][i] = old["basis"][i], old["source"][i]
        if old:
            row["evidence_refs"] = old["evidence_refs"]
            if "range" in old and old["range"][0] <= probs[0] <= old["range"][1]:
                row["range"] = old["range"]
        put_row(node, row)


def solve(net, key, given, matches, reason):
    """Joint constraints are linear in any subset of rows of a single CPT."""
    from scipy.optimize import linprog

    nodes = by_id(net)
    node = nodes[key]
    selected = [
        dict(zip(node["parents"], combo))
        for combo in combinations(node, nodes)
        if all(combo[node["parents"].index(k)] == v for k, v in given.items())
    ]
    require(selected, "No rows match the supplied parent states.")
    # Unrelated incomplete descendants do not affect these marginal constraints.
    needed = {key} | {k for m in matches for k in m["event"]} | {k for k, n in nodes.items() if "resolved" in n}
    for n in reversed(net["nodes"]):
        if n["id"] in needed:
            needed.update(n["parents"])
    model = copy.deepcopy({**net, "nodes": [n for n in net["nodes"] if n["id"] in needed]})
    edited = by_id(model)[key]
    count = len(node["states"])

    def key_of(given):
        return tuple(given[p] for p in node["parents"])

    rows = {key_of(r["given"]): r for r in edited["rows"]}
    for g in selected:
        rows[key_of(g)] = row_record(g, [1 / count] * count, "Solver reference distribution.")
    edited["rows"] = list(rows.values())
    dist = Distribution(model, settings())
    row_numbers = {combo: i for i, combo in enumerate(combinations(node, nodes))}
    selected_index = np.full(len(row_numbers), -1, dtype=np.int32)
    for i, g in enumerate(selected):
        selected_index[row_numbers[key_of(g)]] = i
    cells = selected_index[dist.row_indices(key)] * count + dist.indices(key)
    variables = len(selected) * count
    from scipy.sparse import csr_matrix, eye, kron, vstack

    matrix = [kron(eye(len(selected)), np.ones((1, count)))]
    rhs = [1.0] * len(selected)
    fitted = cells >= 0
    for match in matches:
        mask = np.ones(len(cells), dtype=bool)
        for k, s in match["event"].items():
            mask &= dist.mask(k, s)
        linear = dist.weights * (mask.astype(float) - match["probability"])
        matrix.append(
            csr_matrix(np.bincount(cells[fitted], weights=linear[fitted] * count, minlength=variables))
        )
        rhs.append(-linear[~fitted].sum())
    result = linprog(np.zeros(variables), A_eq=vstack(matrix), b_eq=rhs, bounds=(0, 1), method="highs")
    require(
        result.success,
        "No feasible table satisfies the joint constraints: " + result.message,
        "infeasible_constraints",
    )
    source = {"matches": matches, "method": "bounded linear feasibility; one feasible solution"}
    for i, g in enumerate(selected):
        vals = np.clip(result.x[i * count : (i + 1) * count], 0, 1)
        rows[key_of(g)] = row_record(g, (vals / vals.sum()).tolist(), reason, grade="solved", source=source)
    edited["rows"] = list(rows.values())
    final = Distribution(model, settings())
    for match in matches:
        mass = final.weights.copy()
        for k, s in match["event"].items():
            mass *= final.mask(k, s)
        require(
            abs(mass.sum() - match["probability"]) <= 1e-8,
            "Solved constraint failed the probability check.",
            "infeasible_constraints",
        )
    node["rows"] = edited["rows"]
