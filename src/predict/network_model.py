"""Event-network document validation, project links and immutable revisions."""

import itertools
import math

from .common import Error, digest, now, require
from .network_inference import LIMIT, Distribution, combinations, row_key, selector, settings
from .schemas import check
from .store import Store
from .workflow import verify_refs


def state_ref(node, state):
    return {"node": node, "state": state}


def node_record(key, label, states, parents=()):
    return {
        "id": key,
        "label": label,
        "states": list(states),
        "parents": list(parents),
        "links": [],
        "rows": [],
    }


def link_record(question, state):
    return {
        "question_id": question["specification"]["id"],
        "question_version": question["version"],
        "state": state,
    }


def fresh(name, forecaster, question, arrows="associational", coherent=0.005, drift=0.03):
    key = question["specification"]["id"]
    node = node_record(key, question["specification"]["text"], ["Yes", "No"])
    node["links"].append(link_record(question, "Yes"))
    return {
        "name": name,
        "forecaster": forecaster,
        "revision": 0,
        "version": 0,
        "target": state_ref(key, "Yes"),
        "arrows": arrows,
        "coherent_tolerance": coherent,
        "drift_tolerance": drift,
        "nodes": [node],
        "scenarios": [],
    }


def row_record(given, probs, reason, refs=(), grade="guess", source=None, bounds=None):
    row = {
        "given": dict(given),
        "probs": list(probs),
        "basis": [grade] * len(probs),
        "reason": reason,
        "evidence_refs": list(refs),
        "source": [source] * len(probs),
    }
    if bounds is not None:
        row["range"] = list(bounds)
    return row


def put_row(node, row):
    for i, existing in enumerate(node["rows"]):
        if existing["given"] == row["given"]:
            node["rows"][i] = row
            return
    node["rows"].append(row)


def validate(c, net):
    check(net, "network")
    require("@" not in net["name"], "Network names cannot contain @.")
    require(
        net["coherent_tolerance"] <= net["drift_tolerance"], "Coherent tolerance must be the smaller threshold."
    )
    nodes = {}
    linked = set()
    missing = []
    count = math.prod(len(n["states"]) for n in net["nodes"])
    # Reject before generating combinations or allocating inference arrays.
    require(count <= LIMIT, "Network exceeds one million end states.")
    for node in net["nodes"]:
        key, states, parents = node["id"], node["states"], node["parents"]
        require(
            key not in nodes and all(x in nodes for x in parents) and len(set(parents)) == len(parents),
            f"Duplicate node, unknown parent or cycle at {key}. Supply nodes in topological order.",
        )
        require(
            all(k.strip() == k and not any(ch in k for ch in ",=:") for k in [key, *states]),
            "Node and state names cannot contain delimiters or surrounding whitespace.",
        )
        require(len(set(states)) == len(states), f"Repeated state at {key}.")
        nodes[key] = node
        linked_states = set()
        for link in node["links"]:
            q = link["question_id"], link["question_version"]
            require(
                q not in linked and link["state"] in states and link["state"] not in linked_states,
                "A question version and a linked state can each appear only once.",
            )
            Store.question(c, *q)
            linked.add(q)
            linked_states.add(link["state"])
        if "resolved" in node:
            fixed = node["resolved"]
            resolution = Store.artifact(c, fixed["resolution_id"], "resolution")
            require(
                resolution_matches(node, fixed["state"], resolution),
                "Resolution does not support the fixed node state.",
            )
        seen = set()
        for row in node["rows"]:
            require(
                set(row["given"]) == set(parents)
                and all(row["given"][p] in nodes[p]["states"] for p in parents),
                f"Supply one valid state for each parent of {key}.",
            )
            combo = row_key(node, row)
            require(combo not in seen, f"Duplicate row in {key}.")
            seen.add(combo)
            require(
                all(len(row[k]) == len(states) for k in ("probs", "basis", "source"))
                and math.isclose(math.fsum(row["probs"]), 1, abs_tol=1e-10, rel_tol=0),
                f"Supply one probability and basis per state of {key}, summing to one.",
            )
            if "range" in row:
                bounds = row["range"]
                require(
                    len(bounds) == 2 and bounds[0] <= row["probs"][0] <= bounds[1],
                    "Range must contain first-state probability.",
                )
            verify_refs(c, row["evidence_refs"], now())
            require(
                all(b == "guess" or isinstance(s, dict) for b, s in zip(row["basis"], row["source"])),
                "Derived grades require provenance.",
            )
        expected = math.prod(len(nodes[p]["states"]) for p in parents)
        if len(seen) != expected:
            missing.append(
                {
                    "node": key,
                    "missing_count": expected - len(seen),
                    "examples": [
                        dict(zip(parents, k))
                        for k in itertools.islice((k for k in combinations(node, nodes) if k not in seen), 5)
                    ],
                }
            )
    target = selector(net, net["target"]["node"] + "=" + net["target"]["state"])
    require(
        any(l["state"] == target["state"] for l in nodes[target["node"]]["links"]),
        "Link the default target state to its registered question.",
    )
    names = set()
    for scenario in net["scenarios"]:
        require(scenario["name"] not in names, "Duplicate scenario name.")
        names.add(scenario["name"])
        if "target" in scenario:
            target = scenario["target"]
            selector(net, target["node"] + "=" + target["state"])
        groups = scenario.get("group_by", [])
        require(
            len(groups) == len(set(groups)) and all(k in nodes for k in groups), "Invalid scenario grouping."
        )
        for mode in ("do", "observe", "soft"):
            for event in scenario[mode]:
                selector(net, event["node"] + "=" + event["state"])
    return missing


def resolution_matches(node, state, resolution):
    if state not in node["states"]:
        return False
    for link in node["links"]:
        if (link["question_id"], link["question_version"]) == (
            resolution["question_id"],
            resolution["question_version"],
        ):
            if resolution["outcome"] == "yes":
                return state == link["state"]
            return resolution["outcome"] == "no" and len(node["states"]) == 2 and state != link["state"]
    return False


def key_for(name, version):
    return "network_save_" + digest([name, version])


def latest(c, name):
    result = c.execute(
        "SELECT id FROM artifacts WHERE kind='network_edit' AND run_id=? ORDER BY rowid DESC LIMIT 1",
        ("network:" + name,),
    ).fetchone()
    return Store.artifact(c, result[0]) if result else None


def read(c, ref):
    name, sep, version = ref.partition("@")
    if sep:
        require(version.isdigit() and int(version) > 0, "Use NAME@VERSION with a positive integer.")
        return Store.artifact(c, key_for(name, int(version)), "network_save")
    record = latest(c, name)
    require(record, f"Unknown network: {name}", "not_found")
    return record["network"]


def address(net):
    if net["version"] and net["revision"] == net.get("saved_revision"):
        return f"{net['name']}@{net['version']}"
    return f"{net['name']} (draft revision {net['revision']})"


def record(c, net, action, reason, save=False, author=None):
    net["revision"] += 1
    if save:
        net["version"] += 1
        net["saved_revision"] = net["revision"]
        Store.put(c, "network_save", net, id=key_for(net["name"], net["version"]))
    entry = {
        "network": net,
        "action": action,
        "reason": reason,
        "author": author or net["forecaster"],
        "recorded_at": now(),
    }
    Store.put(c, "network_edit", entry, run_id="network:" + net["name"])


def linked_forecasts(c, net):
    forecasts = {}
    for f in Store.all(c, "forecast"):
        if f["forecaster"] == net["forecaster"]:
            k = f["question_id"], f["question_version"], f["mode"]
            if k not in forecasts or f["issued_at"] > forecasts[k]["issued_at"]:
                forecasts[k] = f
    for node in net["nodes"]:
        for link in node["links"]:
            q = Store.question(c, link["question_id"], link["question_version"])
            mode = "simulation" if q["specification"]["kind"] == "simulation" else "prospective"
            yield node, link, forecasts.get((link["question_id"], link["question_version"], mode))


def coherence(c, net, distribution):
    rows = []
    for node, link, forecast in linked_forecasts(c, net):
        latest_version = Store.question(c, link["question_id"])["version"]
        row = {"node": node["id"], **link, "latest_question_version": latest_version, "status": "unissued"}
        if forecast:
            row.update(
                forecast_id=forecast["id"], issued_probability=forecast["probability"], status="incomplete"
            )
            if distribution is not None:
                p = float(distribution.weights[distribution.mask(node["id"], link["state"])].sum())
                gap = abs(p - forecast["probability"])
                status = "coherent" if gap <= net["coherent_tolerance"] + 1e-12 else "drift"
                if gap > net["drift_tolerance"] + 1e-12:
                    status = "incoherent"
                row.update(probability=p, gap=gap, status=status)
        rows.append(row)
    return rows


def scenario_settings(scenario):
    return {k: scenario[k] for k in ("observe", "do", "soft")}


def scenario_named(net, name):
    value = next((s for s in net["scenarios"] if s["name"] == name), None)
    require(value, f"Unknown scenario: {name}")
    return value


def audit(c, net):
    missing = validate(c, net)
    infeasible = None
    try:
        dist = None if missing else Distribution(net, settings())
    except Error as exc:
        if exc.code != "infeasible_settings":
            raise
        infeasible, dist = str(exc), None
    constraints = {}
    for node in net["nodes"]:
        for row in node["rows"]:
            for grade, source in zip(row["basis"], row["source"]):
                if grade == "solved" and source and "matches" in source:
                    for match in source["matches"]:
                        constraints[digest(match)] = match
    checks = []
    if dist is not None:
        for match in constraints.values():
            mass = dist.weights.copy()
            for key, state in match["event"].items():
                mass *= dist.mask(key, state)
            p = float(mass.sum())
            checks.append({**match, "actual": p, "holds": abs(p - match["probability"]) < 1e-8})
    links = coherence(c, net, dist)
    warnings = []
    for node in net["nodes"]:
        if "resolved" in node:
            resolution = Store.artifact(c, node["resolved"]["resolution_id"], "resolution")
            history = [
                r
                for r in Store.all(c, "resolution")
                if r["question_id"] == resolution["question_id"]
                and r["question_version"] == resolution["question_version"]
            ]
            if history[-1]["id"] != node["resolved"]["resolution_id"]:
                warnings.append(
                    f"Resolution for {node['id']} has been superseded; the network pins its original resolution."
                )
    if net["arrows"] == "associational" and any(s["do"] for s in net["scenarios"]):
        warnings.append("Intervention scenarios assume causal direction on associational arrows.")
    ok = (
        not infeasible
        and not missing
        and all(x["holds"] for x in checks)
        and all(
            r["status"] not in ("drift", "incoherent") and r["latest_question_version"] == r["question_version"]
            for r in links
        )
    )
    return {
        "ok": ok,
        "missing_rows": missing,
        "infeasible_settings": infeasible,
        "constraints": checks,
        "links": links,
        "warnings": warnings,
    }
