"""Project-scoped commands for event-network drafts, queries and saved models."""

import copy
import json
import os
import tempfile
from pathlib import Path

from . import network_inputs, network_model as model, network_views, setup, study
from .common import Error, canonical, digest, load, now, probability, require
from .network_cli import assignments, csv, query_settings
from .network_inference import GRADES, Distribution, by_id, selector, sensitivity, settings
from .store import Store
from .workflow import verify_refs

READ_ONLY = {
    "query",
    "rank",
    "disagree",
    "paths",
    "support",
    "check",
    "show",
    "log",
    "next",
    "sensitivity",
    "explain",
    "scenario list",
    "scenario compare",
    "diagram",
    "export-widget",
    "export",
}
CREATE = {"new", "from-run", "import"}


def _output(store, path, content):
    path = Path(path).resolve()
    require(not path.is_relative_to(store.path.parent), "Choose an output outside the project state directory.")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
    return {"output": str(path)}


def _resolve_node(net, node_id):
    nodes = by_id(net)
    require(node_id in nodes, "Unknown node: " + node_id)
    return nodes[node_id]


def _summary(c, net, spec, target=None, *, group_by=(), marginals=False, baseline=None):
    target = target or net["target"]
    base = baseline or Distribution(net, settings())
    dist = Distribution(net, spec) if any(spec.values()) else base
    baseline_p = float(base.weights[base.event(target)].sum())
    result = dist.breakdown(target)
    links = model.coherence(c, net, base)
    result.update(
        network=model.address(net),
        revision=net["revision"],
        target=target,
        baseline=baseline_p,
        delta=result["probability"] - baseline_p,
        settings=spec,
        warnings=list(dist.notes),
        coherent_with=[
            r
            for r in links
            if r["node"] == target["node"]
            and r["state"] == target["state"]
            and "issued_probability" in r
            and abs(result["probability"] - r["issued_probability"]) <= net["coherent_tolerance"] + 1e-12
        ],
    )
    if spec["do"] and net["arrows"] == "associational":
        result["warnings"].append("These interventions assume causal direction on associational arrows.")
    if result["support"]["guess"] > 1 - 1e-10:
        result["warnings"].append("The target probability rests entirely on paths with guessed inputs.")
    if group_by:
        result["groups"] = dist.groups(group_by, target)
    if marginals:
        result["marginals"] = {
            k: {s: float(dist.weights[dist.mask(k, s)].sum()) for s in n["states"]}
            for k, n in dist.nodes.items()
        }
    return result, dist


def _scenario(c, net, name, baseline=None):
    scene = model.scenario_named(net, name)
    return _summary(
        c,
        net,
        model.scenario_settings(scene),
        scene.get("target"),
        group_by=scene.get("group_by", []),
        marginals=scene.get("marginals", False),
        baseline=baseline,
    )[0]


def _explain(c, net, before, after):
    first, last = (model.scenario_named(net, name) for name in (before, after))
    target = first.get("target", net["target"])
    require(target == last.get("target", net["target"]), "Compare scenarios for the same target.")
    work = copy.deepcopy(model.scenario_settings(first))
    start = _summary(c, net, work, target)[0]
    p = start["probability"]
    steps = []
    # Remove superseded settings first. This avoids impossible hybrids when both endpoints are feasible.
    for adding in (False, True):
        for mode in ("do", "soft", "observe") if adding else ("observe", "soft", "do"):
            entries = [
                e
                for e in (last[mode] if adding else first[mode])
                if e not in (first[mode] if adding else last[mode])
            ]
            for entry in entries:
                if adding:
                    work[mode].append(entry)
                else:
                    work[mode].remove(entry)
                dist = Distribution(net, work)
                current = float(dist.weights[dist.event(target)].sum())
                steps.append(
                    {
                        "operation": "add" if adding else "remove",
                        "setting": mode,
                        **entry,
                        "probability": current,
                        "contribution": current - p,
                    }
                )
                p = current
    return {
        "from": before,
        "to": after,
        "baseline": start["baseline"],
        "from_probability": start["probability"],
        "to_probability": p,
        "delta": p - start["probability"],
        "steps": steps,
        "attribution": "Sequential changes; contributions depend on the recorded order.",
    }


def _action(store, *argv, mutates=True):
    return {"argv": ["predict", "--project", str(store.root), *argv], "mutates": mutates, "network": False}


def _read(c, workflow, args, net):
    action = args.net_action
    ref = args.name
    store = workflow.store
    if action == "disagree":
        from .network_disagreement import compare

        return compare(c, net, model.read(c, args.other))
    if action == "show":
        return {"network": model.address(net), "document": net}
    if action == "export":
        return _output(store, args.output, json.dumps(net, indent=2, ensure_ascii=False) + "\n")
    if action == "diagram":
        return _output(store, args.output, network_views.diagram(net))
    if action == "export-widget":
        require(
            net.get("saved_revision") == net.get("revision"), "Export a saved network version (NAME@VERSION)."
        )
        return _output(store, args.output, network_views.widget(net))
    if action == "log":
        entries = (
            Store.artifact(c, r[0])
            for r in c.execute(
                "SELECT id FROM artifacts WHERE kind='network_edit' AND run_id=? ORDER BY rowid",
                ("network:" + net["name"],),
            )
        )
        return {
            "changes": [
                {
                    **{k: v for k, v in e.items() if k != "network"},
                    "revision": e["network"]["revision"],
                    "version": e["network"]["version"],
                }
                for e in entries
                if e["network"]["revision"] <= net["revision"]
            ]
        }
    if action == "check":
        result = model.audit(c, net)
        if any(r["status"] in ("drift", "incoherent") for r in result["links"]):
            actions = [_action(store, "net", "show", ref, mutates=False)]
            for link in result["links"]:
                if link["status"] not in ("drift", "incoherent"):
                    continue
                state = link["node"] + "=" + link["state"]
                for node in net["nodes"]:
                    solved = [r for r in node["rows"] if "solved" in r["basis"]]
                    if len(solved) == 1 or solved and len(solved) == len(node["rows"]):
                        argv = ["net", "table", "solve", net["name"], node["id"]]
                        if len(solved) == 1 and solved[0]["given"]:
                            argv += ["--given", ",".join(k + "=" + v for k, v in solved[0]["given"].items())]
                        actions.append(
                            _action(
                                store,
                                *argv,
                                "--match",
                                state + ":" + str(link["issued_probability"]),
                                "--expected-revision",
                                str(net["revision"]),
                            )
                        )
                if link["status"] == "incoherent" and net["target"] == {
                    "node": link["node"],
                    "state": link["state"],
                }:
                    actions.append(
                        _action(
                            store,
                            "net",
                            "propose-revision",
                            ref,
                            "--scenario",
                            "SCENARIO",
                            "--evidence",
                            "PACKET:RECORD",
                        )
                    )
            result["next_actions"] = actions
        return result
    if action == "sensitivity":
        return sensitivity(net, args.input, args.samples)
    if action == "scenario list":
        return {"scenarios": net["scenarios"]}
    if action == "scenario compare":
        require(len(args.scenarios) >= 2, "Choose at least two scenarios.")
        base = Distribution(net, settings())
        return {"scenarios": [{"name": name, **_scenario(c, net, name, base)} for name in args.scenarios]}
    if action == "explain":
        return _explain(c, net, args.before, args.after)
    target = selector(net, args.target) if args.target else net["target"]
    spec = query_settings(net, args)
    result, dist = _summary(c, net, spec, target, group_by=csv(args.group_by), marginals=args.marginals)
    if action == "paths":
        result["paths"] = dist.paths(target, args.top)
    if action in ("rank", "next"):
        result["ranking"] = dist.rank(target)
    if action == "next":
        for row in result["ranking"]:
            node = by_id(net)[row["node"]]
            grades = [GRADES.index(g) for r in node["rows"] for g in r["basis"]]
            row["weakest_grade"] = GRADES[max(grades)]
            row["priority"] = row["expected_move"] * (max(grades) / 3)
        best = max(result["ranking"], key=lambda r: r["priority"], default=None)
        result["recommendation"] = best if best and best["priority"] > 0 else None
        if result["recommendation"]:
            node = by_id(net)[best["node"]]
            if node["links"]:
                state = node["links"][0]["state"]
                command = ["net", "start-study", ref, node["id"] + "=" + state]
            else:
                command = [
                    "net",
                    "promote",
                    net["name"],
                    node["id"],
                    "--deadline",
                    "DEADLINE",
                    "--yes",
                    "RESOLUTION_CRITERIA",
                    "--source",
                    "RESOLUTION_SOURCE",
                    "--start-study",
                ]
            result["next_actions"] = [_action(store, *command)]
    return result


def _import(c, document):
    """Privileged grades must have a verbatim originating project record."""
    from .schemas import check

    check(document, "network")

    def attestation(node, row, net):
        return digest([net["forecaster"], node["id"], node["states"], node["parents"], node["links"], row])

    needed = {
        attestation(n, r, document)
        for n in document["nodes"]
        for r in n["rows"]
        if any(b != "guess" for b in r["basis"])
    }
    if needed:
        for entry in c.execute("SELECT id FROM artifacts WHERE kind='network_edit' ORDER BY rowid DESC"):
            old = Store.artifact(c, entry[0])["network"]
            needed.difference_update(attestation(n, r, old) for n in old["nodes"] for r in n["rows"])
            if not needed:
                break
        require(
            not needed,
            "Derived grades require the original project records. Import manual values as guess or use sync, from-run and solve.",
        )
    return document


def _start_research(c, workflow, args, net, target, refs):
    action = "start-study" if args.net_action == "promote" else args.net_action
    require(
        net["version"] and net.get("saved_revision") == net["revision"],
        "Save the network before starting a dependent study.",
    )
    node = by_id(net)[target["node"]]
    link = next((l for l in node["links"] if l["state"] == target["state"]), None)
    require(link, "Promote this state to a question first.")
    q = Store.question(c, link["question_id"], link["question_version"])
    context = {"name": net["name"], "version": net["version"], "revision": net["revision"], "target": target}
    identity = {"network": model.address(net), "target": target, "action": action}
    if action == "start-study":
        key = digest(identity)
        previous = Store.receipt(c, "network_research", key, identity)
        if previous:
            return previous
        run = workflow._start(
            c,
            {
                "question_id": link["question_id"],
                "question_version": link["question_version"],
                "mode": "simulation" if q["specification"]["kind"] == "simulation" else "prospective",
                "forecaster": net["forecaster"],
                "method": "event network follow-up",
                "information_as_of": now(),
                "research_contract": "structured_v2",
                "research_effort": "deep",
                "max_searches": 60,
                "max_extra_tasks": 8,
            },
        )
        run_id = run["run_id"]
    else:
        context["scenario"] = args.scenario
        scenario = _scenario(c, net, args.scenario)
        require(scenario["target"] == target, "Select a scenario for the network target question.")
        context["result"] = scenario
        context["affected_inputs"] = scenario["settings"]
        context["evidence_refs"] = refs(args.evidence)
        verify_refs(c, context["evidence_refs"], now())
        forecast = next(f for n, l, f in model.linked_forecasts(c, net) if n["id"] == node["id"] and l == link)
        require(forecast, "The linked target needs an issued forecast before revision.")
        identity.update(scenario=args.scenario, evidence=context["evidence_refs"], forecast=forecast["id"])
        key = digest(identity)
        previous = Store.receipt(c, "network_research", key, identity)
        if previous:
            return previous
        linked = {
            "run_id": forecast["run_id"],
            "question_id": link["question_id"],
            "question_version": link["question_version"],
        }
        binding = (
            study.active_binding(c)
            if c.execute("SELECT 1 FROM artifacts WHERE id=?", (study.BINDING,)).fetchone()
            else {}
        )
        bind = binding.get("question_id") == link["question_id"]
        if bind:
            linked = binding
        reason = f"Review {model.address(net)} scenario {args.scenario}"
        run_id = study.revise_in(
            c, workflow, linked, reason, context["evidence_refs"], forecast["id"], bind=bind
        )
    _, state, _ = Store.run(c, run_id)
    aid = Store.put(c, "network_dependency", context, run_id=run_id)
    state["artifact_ids"] = list(
        dict.fromkeys([*state["artifact_ids"], aid, model.key_for(net["name"], net["version"])])
    )
    state["network_dependency"] = context
    c.execute("UPDATE runs SET state=? WHERE id=?", (canonical(state), run_id))
    result = {
        "run_id": run_id,
        "context": context,
        "next_actions": [_action(workflow.store, "next", "--run", run_id, mutates=False)],
    }
    Store.remember(c, "network_research", key, identity, result)
    return result


def execute(workflow, args, refs):
    action, name = args.net_action, args.name
    reading = action in READ_ONLY
    research = action in ("start-study", "propose-revision")
    with workflow.store.connect(not reading) as c:
        if reading:
            return _read(c, workflow, args, model.read(c, name))
        require("@" not in name or research, "Saved versions are immutable. Edit the working network by name.")
        existing = model.latest(c, name.partition("@")[0])
        old = existing["network"] if existing else None
        require(
            args.expected_revision is None or args.expected_revision == (old["revision"] if old else 0),
            "Stale network revision.",
            "version_conflict",
        )
        require(not old or not old.get("archived"), "Network has been archived.")
        if action not in CREATE:
            require(old, f"Unknown network: {name}", "not_found")
        if action in ("new", "from-run"):
            require(not old, "Network already exists.")
        net = old
        reason = getattr(args, "reason", None) or action
        details = {}
        if action == "new":
            net = model.fresh(
                name,
                args.forecaster,
                Store.question(c, args.target),
                args.arrows,
                args.coherent_tolerance,
                args.drift_tolerance,
            )
        elif action == "from-run":
            net = network_inputs.from_run(c, name, args.run)
        elif action == "import":
            net = (
                network_inputs.from_map(c, name, args.from_condition_map)
                if args.from_condition_map
                else _import(c, load(args.input))
            )
            if old:
                fixed = {n["id"]: n["resolved"] for n in old["nodes"] if "resolved" in n}
                require(
                    all(by_id(net).get(k, {}).get("resolved") == r for k, r in fixed.items()),
                    "Import cannot remove or change a permanent resolution.",
                )
            for attr in ("saved_revision", "archived"):
                net.pop(attr, None)
            net.update(name=name, revision=old["revision"] if old else 0, version=old["version"] if old else 0)
        elif research:
            if "@" in name:
                net = model.read(c, name)
            elif net.get("saved_revision") != net["revision"]:
                validate_save(c, net)
                _record(c, net, "save", "Pin network for " + action, save=True, author=args.author)
            target = selector(net, args.node) if action == "start-study" else net["target"]
            return _start_research(c, workflow, args, net, target, refs)
        elif action == "node add":
            existing_node = by_id(net).get(args.node)
            node = model.node_record(args.node, args.label, csv(args.states), csv(args.parents))
            if args.note:
                node["note"] = args.note
            if existing_node:
                require(
                    existing_node["id"] == net["target"]["node"]
                    and not existing_node["rows"]
                    and not existing_node["parents"]
                    and not any(args.node in n["parents"] for n in net["nodes"]),
                    "Node already exists.",
                )
                if (
                    net["target"]["state"] not in node["states"]
                    and len(existing_node["links"]) == 1
                    and node["states"]
                ):
                    net["target"]["state"] = node["states"][0]
                    existing_node["links"][0]["state"] = node["states"][0]
                node["links"] = existing_node["links"]
                net["nodes"].remove(existing_node)
            net["nodes"].append(node)
        elif action in ("node link", "promote", "resolve"):
            event = selector(net, args.node)
            node = by_id(net)[event["node"]]
            if action == "promote":
                key = args.question_id or setup.slug(net["name"] + "-" + node["id"] + "-" + event["state"])
                template = by_id(net)[net["target"]["node"]]
                root_link = next(l for l in template["links"] if l["state"] == net["target"]["state"])
                original = Store.question(c, root_link["question_id"], root_link["question_version"])[
                    "specification"
                ]
                deadline = setup.timestamp(args.deadline)
                question = {
                    **original,
                    "id": key,
                    "text": node["label"] + " — " + event["state"],
                    "event_deadline": deadline,
                    "resolve_after": deadline,
                    "yes": args.yes,
                    "no": "The YES criteria are unmet by the deadline.",
                    "void": "The specified outcome cannot be resolved.",
                    "resolution_source": args.source,
                }
                workflow._question(c, question)
                node["links"].append(model.link_record(Store.question(c, key), event["state"]))
                details["question_id"] = key
            elif action == "node link":
                link = model.link_record(Store.question(c, args.question), event["state"])
                initial = by_id(net)[net["target"]["node"]]
                if (
                    node is not initial
                    and not initial["rows"]
                    and len(initial["links"]) == 1
                    and initial["links"][0]["question_id"] == args.question
                ):
                    require(
                        not any(initial["id"] in n["parents"] for n in net["nodes"]),
                        "The initial target is already a parent.",
                    )
                    net["nodes"].remove(initial)
                    net["target"] = event
                node["links"].append(link)
            else:
                r = Store.artifact(c, args.resolution, "resolution")
                history = workflow._resolutions(c, r["question_id"], r["question_version"])
                require(
                    history[-1]["id"] == args.resolution and model.resolution_matches(node, event["state"], r),
                    "Supply the current resolution supporting this linked state.",
                )
                require("resolved" not in node, "Node is already resolved.")
                node["resolved"] = {"state": event["state"], "resolution_id": args.resolution}
        elif action in ("table set", "table solve"):
            node = _resolve_node(net, args.node)
            given = assignments(net, args.given)
            require(set(given) <= set(node["parents"]), "Given must name parents of this node.")
            if action == "table solve":
                matches = []
                for text in args.match:
                    event, sep, value = text.rpartition(":")
                    require(sep and event, "A match is NODE=STATE[,NODE=STATE]:P.")
                    matches.append({"event": assignments(net, event), "probability": probability(float(value))})
                network_inputs.solve(net, node["id"], given, matches, reason)
            elif args.from_run:
                require(
                    args.model_input
                    and len(node["states"]) == 2
                    and args.basis == "guess"
                    and not (args.range or args.evidence or args.reason),
                    "Copy a binary studied input with --from-run and --model-input.",
                )
                _, _, sources = network_inputs.assessment(c, args.from_run)
                require(args.model_input in sources, "Unknown supported model input.")
                row = network_inputs.judged_row(given, sources[args.model_input])
                model.put_row(node, row)
                reason = row["reason"]
            else:
                require(
                    not args.model_input
                    and args.reason
                    and all(g == "guess" for g in csv(args.basis))
                    and len(csv(args.basis)) in (1, len(node["states"])),
                    "Hand-entered rows require --reason and grade guess.",
                )
                bounds = [float(x) for x in csv(args.range)] if args.range else None
                model.put_row(
                    node,
                    model.row_record(
                        given,
                        [float(x) for x in csv(args.probs)],
                        args.reason,
                        refs(args.evidence),
                        bounds=bounds,
                    ),
                )
        elif action == "scenario save":
            scene = {"name": args.scenario, **query_settings(net, args), "note": args.note}
            if args.target:
                scene["target"] = selector(net, args.target)
            if args.group_by:
                scene["group_by"] = csv(args.group_by)
            if args.marginals:
                scene["marginals"] = True
            net["scenarios"] = [s for s in net["scenarios"] if s["name"] != args.scenario] + [scene]
            details["result"] = _scenario(c, net, args.scenario)
        elif action == "sync":
            details["before"] = model.audit(c, net)["links"]
            network_inputs.sync(c, net)
            details["after"] = model.audit(c, net)["links"]
        elif action == "archive":
            net["archived"] = args.reason
        missing = model.validate(c, net)
        save = action in ("save", "resolve") or getattr(args, "start_study", False)
        if save:
            details["check"] = validate_save(c, net, allow_infeasible=action == "resolve")
        _record(c, net, action, reason, save, args.author)
        if getattr(args, "start_study", False):
            details.update(_start_research(c, workflow, args, net, event, refs))
        return {
            "network": model.address(net),
            "revision": net["revision"],
            "version": net["version"],
            "missing_rows": missing,
            **details,
        }


def _record(c, net, action, reason, save=False, author=None):
    model.record(c, net, action, reason, save, author)
    if save:
        material = {
            "network": model.address(net),
            "target": net["target"],
            "arrows": net["arrows"],
            "baseline": _report_result(c, net),
            "scenarios": {s["name"]: _report_result(c, net, s["name"]) for s in net["scenarios"]},
        }
        Store.put(c, "network_results", material, id="results_" + model.key_for(net["name"], net["version"]))


def validate_save(c, net, allow_infeasible=False):
    result = model.audit(c, net)
    require(
        not result["missing_rows"],
        f"Incomplete probability tables: {result['missing_rows']}",
        "incomplete_network",
    )
    if not allow_infeasible:
        require(not result.get("infeasible_settings"), result.get("infeasible_settings"), "infeasible_settings")
        require(
            all(m["holds"] for m in result["constraints"]),
            "Solved constraints have drifted; refit their rows before saving.",
        )
    for scene in net["scenarios"]:
        try:
            _scenario(c, net, scene["name"])
        except Error as exc:
            if exc.code != "infeasible_settings":
                raise
            result["warnings"].append(f"Scenario {scene['name']} is infeasible under this model: {exc}")
    return result


def dependency_status(c, dependency):
    latest = model.latest(c, dependency["name"])["network"]
    return {
        **dependency,
        "current_revision": latest["revision"],
        "stale": latest["revision"] != dependency["revision"],
    }


def _report_result(c, net, scene=None):
    try:
        return _scenario(c, net, scene) if scene else _summary(c, net, settings())[0]
    except Error as exc:
        if exc.code != "infeasible_settings":
            raise
        return {"status": exc.code, "reason": str(exc), "probability": None}


def report_material(c, run, state):
    """Snapshots pin scenario claims to the version actually used by the study."""
    dep = state.get("network_dependency")
    pins = {}
    for aid in state["artifact_ids"]:
        if aid.startswith("network_save_"):
            net = Store.artifact(c, aid, "network_save")
            pins[(net["name"], net["version"])] = net
    cited = set(pins)
    if not pins:
        for r in c.execute("SELECT id FROM artifacts WHERE kind='network_save' ORDER BY rowid DESC"):
            net = Store.artifact(c, r[0])
            if any(key[0] == net["name"] for key in pins):
                continue
            if any(
                l["question_id"] == run["question_id"] and l["question_version"] == run["question_version"]
                for node in net["nodes"]
                for l in node["links"]
            ):
                pins[(net["name"], net["version"])] = net
    material = []
    for key, net in pins.items():
        result_id = "results_" + model.key_for(*key)
        result = Store.artifact(c, result_id, "network_results")
        result["result_artifact_id"] = result_id
        result["role"] = "cited_input" if key in cited else "related_model"
        if dep and key == (dep["name"], dep["version"]):
            result["dependency"] = dependency_status(c, dep)
        material.append(result)
    return material


def _pin(c, run, state, ref):
    from .common import time

    require("@" in ref, "Cite a saved network as NAME@VERSION.")
    net = model.read(c, ref)
    aid = model.key_for(net["name"], net["version"])
    created = c.execute("SELECT created_at FROM artifacts WHERE id=?", (aid,)).fetchone()[0]
    require(
        time(created) <= time(run["information_as_of"]),
        "Network version was saved after the run information cutoff.",
    )
    if aid not in state["artifact_ids"]:
        state["artifact_ids"].append(aid)
    return net


def pin_input(c, run, state, support):
    citation = support["network_input"]
    net = _pin(c, run, state, citation["network"])
    node = _resolve_node(net, citation["node"])
    require(
        citation["state"] in node["states"] and 0 <= citation["row"] < len(node["rows"]),
        "Unknown network input.",
    )
    p = node["rows"][citation["row"]]["probs"][node["states"].index(citation["state"])]
    require(support["value"] == p, "Input value differs from the cited network table entry.")


def issue_ranking(c, run, state, ref):
    net = _pin(c, run, state, ref)
    node = by_id(net)[net["target"]["node"]]
    require(
        any(
            l["question_id"] == run["question_id"]
            and l["question_version"] == run["question_version"]
            and l["state"] == net["target"]["state"]
            for l in node["links"]
        ),
        "Rank events for this run's target question.",
    )
    rank = Distribution(net, settings()).rank(net["target"])
    aid = Store.put(
        c, "network_rank", {"network": ref, "target": net["target"], "ranking": rank}, run_id=run["id"]
    )
    state["artifact_ids"].append(aid)
    return aid
