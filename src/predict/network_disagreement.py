"""Compare target probabilities after observing shared registered questions."""

from . import network_model as model
from .common import require
from .network_inference import Distribution, settings
from .store import Store


def _events(net):
    return {
        (link["question_id"], link["question_version"]): (node, link["state"])
        for node in net["nodes"]
        for link in node["links"]
    }


def _target(net, events):
    target = net["target"]
    return next(
        key
        for key, (node, state) in events.items()
        if (node["id"], state) == (target["node"], target["state"])
    )


def _branches(dist, net, event):
    node, state = event
    match = dist.mask(node["id"], state)
    target = dist.event(net["target"])
    result = {}
    for outcome, mask in (("Yes", match), ("No", ~match)):
        weight = float(dist.weights[mask].sum())
        hit = float(dist.weights[mask & target].sum())
        result[outcome] = {
            "chance": weight,
            "forecast": hit / weight if weight else None,
        }
    return result


def compare(c, left, right):
    nets = (left, right)
    events = [_events(net) for net in nets]
    targets = [_target(net, table) for net, table in zip(nets, events)]
    require(
        targets[0] == targets[1],
        "Compare networks targeting the same registered question version.",
    )
    distributions = [Distribution(net, settings()) for net in nets]
    forecasts = [
        float(dist.weights[dist.event(net["target"])].sum())
        for net, dist in zip(nets, distributions)
    ]
    gap = abs(forecasts[0] - forecasts[1])
    ranking = []
    skipped = []
    for key in sorted(events[0].keys() | events[1].keys()):
        if key == targets[0]:
            continue
        question = {"question_id": key[0], "question_version": key[1]}
        if any(key not in table for table in events):
            skipped.append(
                {
                    **question,
                    "reason": "Linked on one side only",
                    "side": "left" if key in events[0] else "right",
                }
            )
            continue
        pair = [table[key] for table in events]
        if any(
            node["id"] == net["target"]["node"] or "resolved" in node
            for (node, _), net in zip(pair, nets)
        ):
            skipped.append({**question, "reason": "Target or resolved node"})
            continue
        specification = Store.question(c, *key)["specification"]
        branches = [
            _branches(dist, net, event)
            for dist, net, event in zip(distributions, nets, pair)
        ]
        outcomes = []
        for outcome in ("Yes", "No"):
            a, b = (branch[outcome] for branch in branches)
            comparable = a["forecast"] is not None and b["forecast"] is not None
            difference = abs(a["forecast"] - b["forecast"]) if comparable else None
            outcomes.append(
                {
                    "outcome": outcome,
                    "left": a,
                    "right": b,
                    "gap": difference,
                    "gap_change": difference - gap if comparable else None,
                }
            )
        supported = [row for row in outcomes if row["gap"] is not None]
        if not supported:
            skipped.append(
                {
                    **question,
                    "reason": "No jointly possible answer",
                    "outcomes": outcomes,
                }
            )
            continue
        best = max(supported, key=lambda row: round(row["gap"], 12))
        unsupported_mass = any(
            row["gap"] is None and (row["left"]["chance"] or row["right"]["chance"])
            for row in outcomes
        )
        expected = (
            None
            if unsupported_mass
            else sum(
                row["gap"] * (row["left"]["chance"] + row["right"]["chance"]) / 2
                for row in supported
            )
        )
        ranking.append(
            {
                **question,
                "text": specification["text"],
                "source": specification["resolution_source"],
                "deadline": specification["event_deadline"],
                "outcomes": outcomes,
                "top_outcome": best["outcome"],
                "max_gap": best["gap"],
                "expected_gap": expected,
            }
        )
    ranking.sort(key=lambda row: -round(row["max_gap"], 12))
    return {
        "target": {"question_id": targets[0][0], "question_version": targets[0][1]},
        "left": {
            "network": model.address(left),
            "forecaster": left["forecaster"],
            "forecast": forecasts[0],
        },
        "right": {
            "network": model.address(right),
            "forecaster": right["forecaster"],
            "forecast": forecasts[1],
        },
        "baseline_gap": gap,
        "ranking": ranking,
        "skipped": skipped,
        "unlinked_nodes": {
            side: [n["id"] for n in net["nodes"] if not n["links"]]
            for side, net in zip(("left", "right"), nets)
        },
    }


def render(data):
    lines = [
        f"{data[side]['network']}  {data[side]['forecast']:.1%}"
        for side in ("left", "right")
    ]
    lines.append(f"Headline gap  {100 * data['baseline_gap']:.1f} percentage points")
    if not data["ranking"]:
        lines.append("No shared open question has a jointly possible answer.")
    for row in data["ranking"]:
        lines.append(
            f"\n{row['text']} ({row['question_id']} v{row['question_version']})"
        )
        for result in row["outcomes"]:
            predictions = [result[side]["forecast"] for side in ("left", "right")]
            values = ["undefined" if p is None else f"{p:.1%}" for p in predictions]
            gap = result["gap"]
            difference = "undefined" if gap is None else f"{100 * gap:.1f} points"
            lines.append(
                f"  {result['outcome']}: {' vs '.join(values)} (gap {difference}, "
                f"answer chances {result['left']['chance']:.1%} and {result['right']['chance']:.1%})"
            )
        lines.append(f"  Check {row['source']} for the outcome by {row['deadline']}.")
    for row in data["skipped"]:
        lines.append(
            f"Skipped {row['question_id']} v{row['question_version']} ({row['reason']})."
        )
    for side, nodes in data["unlinked_nodes"].items():
        if nodes:
            lines.append(f"Unlinked on {side}: {', '.join(nodes)}")
    return "\n".join(lines)
