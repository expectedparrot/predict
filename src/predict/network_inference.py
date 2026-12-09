"""Exact finite-state inference over discrete conditional probability tables."""

import itertools
import math

import numpy as np

from .common import Error, require

GRADES = ("study", "judged", "solved", "guess")
LIMIT = 1_000_000
QUALIFICATION = (
    "Computed from forecaster-supplied probability tables. Grades describe the origin of inputs. "
    "Calibration, supporting evidence and causal direction require independent review."
)


def by_id(net):
    return {node["id"]: node for node in net["nodes"]}


def combinations(node, nodes):
    return itertools.product(*(nodes[p]["states"] for p in node["parents"]))


def row_key(node, row):
    return tuple(row["given"][p] for p in node["parents"])


def selector(net, value):
    node_id, sep, state = value.partition("=")
    nodes = by_id(net)
    require(node_id in nodes, f"Unknown node: {node_id}")
    if not sep:
        state = nodes[node_id]["states"][0]
    require(state in nodes[node_id]["states"], f"Unknown state: {node_id}={state}")
    return {"node": node_id, "state": state}


def settings(observe=(), do=(), soft=()):
    return {"observe": list(observe), "do": list(do), "soft": list(soft)}


class Distribution:
    """Mixed-radix world indices keep enumeration bounded without a graph library."""

    def __init__(self, net, spec):
        self.nodes = by_id(net)
        self.spec = spec
        self.fixed = {node["id"]: node["resolved"]["state"] for node in net["nodes"] if "resolved" in node}
        forced = {}
        observed = dict(self.fixed)
        soft = {}
        conflict = f"Infeasible settings: {spec}; resolved states: {self.fixed}"
        for kind, entries in spec.items():
            for entry in entries:
                key, state = entry["node"], entry["state"]
                selector(net, f"{key}={state}")
                if kind == "soft":
                    p = entry["probability"]
                    require(0 <= p <= 1 and soft.get((key, state), p) == p, conflict, "infeasible_settings")
                    soft[key, state] = p
                else:
                    dest = forced if kind == "do" else observed
                    require(dest.get(key, state) == state, conflict, "infeasible_settings")
                    dest[key] = state
        self.open_nodes = [k for k in self.nodes if k not in observed and k not in forced]
        count = math.prod(len(n["states"]) for n in self.nodes.values())
        require(count <= LIMIT, "Network exceeds one million end states.")
        self.worlds = np.arange(count, dtype=np.int32)
        self.strides = {}
        stride = count
        self.weights = np.ones(count)
        self.grade = np.full(count, -1, dtype=np.int8)
        self.tables = {}
        for key, node in self.nodes.items():
            stride //= len(node["states"])
            self.strides[key] = stride
            state_indices = self.indices(key)
            if key in forced:
                self.weights *= state_indices == node["states"].index(forced[key])
                continue
            lookup = {row_key(node, row): row for row in node["rows"]}
            rows = []
            for given in combinations(node, self.nodes):
                require(
                    given in lookup, f"Missing probability row for {key} given {given}.", "incomplete_network"
                )
                rows.append(lookup[given])
            offsets = self.row_indices(key)
            self.weights *= np.array([r["probs"] for r in rows])[offsets, state_indices]
            if key not in observed:
                basis = np.array([[GRADES.index(b) for b in r["basis"]] for r in rows], dtype=np.int8)
                self.grade = np.maximum(self.grade, basis[offsets, state_indices])
                self.tables[key] = rows
        # A permanent project resolution is background knowledge in every scenario.
        for key, state in self.fixed.items():
            self.weights *= self.mask(key, state)
        self.normalize(conflict)
        if soft:
            masks = [(self.mask(k, s), p) for (k, s), p in soft.items()]
            for _ in range(2000):
                for mask, p in masks:
                    yes = float(self.weights[mask].sum())
                    no = float(self.weights[~mask].sum())
                    require((yes > 0 or p == 0) and (no > 0 or p == 1), conflict, "infeasible_settings")
                    if yes:
                        self.weights[mask] *= p / yes
                    if no:
                        self.weights[~mask] *= (1 - p) / no
                if all(abs(self.weights[m].sum() - p) < 1e-10 for m, p in masks):
                    break
            else:
                raise Error("infeasible_settings", f"Soft marginals did not converge: {spec}")
        for key, state in observed.items():
            self.weights *= self.mask(key, state)
        self.normalize(conflict)
        self.notes = [
            f"{k} is a root; forcing and observing its feasible state have the same effect in the base model."
            for k in forced
            if not self.nodes[k]["parents"]
        ]

    def normalize(self, conflict):
        total = self.weights.sum()
        require(total > 0 and np.isfinite(total), conflict, "infeasible_settings")
        self.weights /= total

    def indices(self, key):
        return self.worlds // self.strides[key] % len(self.nodes[key]["states"])

    def row_indices(self, key):
        result = np.zeros(len(self.worlds), dtype=np.int32)
        for parent in self.nodes[key]["parents"]:
            result = result * len(self.nodes[parent]["states"]) + self.indices(parent)
        return result

    def mask(self, key, state):
        return self.indices(key) == self.nodes[key]["states"].index(state)

    def event(self, target):
        return self.mask(target["node"], target["state"])

    def breakdown(self, target):
        mass = self.weights * self.event(target)
        p = float(mass.sum())
        shares = np.bincount(self.grade + 1, weights=mass, minlength=len(GRADES) + 1)
        support = {grade: float(shares[i + 1] / p) if p else 0.0 for i, grade in enumerate(GRADES)}
        weak = []
        for key, rows in self.tables.items():
            size = len(self.nodes[key]["states"])
            index = self.row_indices(key) * size + self.indices(key)
            totals = np.bincount(index, weights=mass, minlength=len(rows) * size)
            for i in np.flatnonzero(totals):
                row, state = divmod(int(i), size)
                grade = rows[row]["basis"][state]
                if grade in ("guess", "solved"):
                    weak.append(
                        {
                            "node": key,
                            "given": rows[row]["given"],
                            "state": self.nodes[key]["states"][state],
                            "basis": grade,
                            "target_mass": float(totals[i]),
                        }
                    )
        weak.sort(key=lambda r: (-GRADES.index(r["basis"]), -r["target_mass"]))
        return {
            "probability": p,
            "support": support,
            "weakest_grade": next((g for g in reversed(GRADES) if support[g]), None),
            "settings_only_share": float(shares[0] / p) if p else 0.0,
            "weakest_inputs": weak,
            "qualification": QUALIFICATION,
        }

    def groups(self, keys, target):
        require(
            len(set(keys)) == len(keys) and all(k in self.nodes for k in keys),
            "Unknown or repeated grouping node.",
        )
        dims = [self.nodes[k]["states"] for k in keys]
        indices = np.zeros(len(self.weights), dtype=np.int32)
        for key, states in zip(keys, dims):
            indices = indices * len(states) + self.indices(key)
        n = math.prod(map(len, dims))
        mass = np.bincount(indices, weights=self.weights, minlength=n)
        hits = np.bincount(indices, weights=self.weights * self.event(target), minlength=n)
        return [
            {
                "given": dict(zip(keys, states)),
                "weight": float(mass[i]),
                "contribution": float(hits[i]),
                "probability": float(hits[i] / mass[i]) if mass[i] else None,
            }
            for i, states in enumerate(itertools.product(*dims))
        ]

    def rank(self, target):
        mean = self.weights[self.event(target)].sum()
        ranking = []
        for key in self.open_nodes:
            if key == target["node"]:
                continue
            rows = self.groups([key], target)
            values = [r["probability"] for r in rows if r["weight"]]
            ranking.append(
                {
                    "node": key,
                    "states": rows,
                    "spread": max(values) - min(values),
                    "expected_move": sum(
                        r["weight"] * abs(r["probability"] - mean) for r in rows if r["weight"]
                    ),
                }
            )
        return sorted(ranking, key=lambda r: -r["expected_move"])

    def paths(self, target, limit):
        require(limit > 0, "Supply a positive number of paths.")
        order = np.argsort(-self.weights, kind="stable")[:limit]
        return [
            {
                "states": {
                    k: n["states"][int(i) // self.strides[k] % len(n["states"])] for k, n in self.nodes.items()
                },
                "probability": float(self.weights[i]),
                "contribution": float(self.weights[i] * hit),
                "weakest_grade": GRADES[self.grade[i]] if self.grade[i] >= 0 else None,
            }
            for i, hit in zip(order, self.event(target)[order])
            if self.weights[i] > 0
        ]


def sensitivity(net, input_name=None, samples=None):
    import copy
    import random

    model = copy.deepcopy(net)
    target = model["target"]

    def evaluate():
        dist = Distribution(model, settings())
        return float(dist.weights[dist.event(target)].sum())

    baseline = evaluate()
    ranged = []
    for node in model["nodes"]:
        for i, row in enumerate(node["rows"]):
            if "range" in row:
                ranged.append((f"{node['id']}:{i}", row, list(row["probs"])))
    if input_name:
        ranged = [r for r in ranged if r[0] == input_name]
        require(ranged, "Unknown ranged input. Use NODE:ROW with a zero-based table row index.")

    def vary(row, initial, value):
        rest = sum(initial[1:])
        proportions = [x / rest for x in initial[1:]] if rest else [1 / (len(initial) - 1)] * (len(initial) - 1)
        row["probs"] = [value, *[(1 - value) * x for x in proportions]]

    rows = []
    for name, row, initial in ranged:
        results = []
        for value in row["range"]:
            vary(row, initial, value)
            results.append(evaluate())
        row["probs"] = initial
        rows.append(
            {"input": name, "range": row["range"], "endpoints": results, "spread": abs(results[1] - results[0])}
        )
    result = {"baseline": baseline, "inputs": sorted(rows, key=lambda r: -r["spread"])}
    if samples is not None:
        require(samples >= 1, "Supply a positive sample count.")
        rng = random.Random(0)
        values = []
        for _ in range(samples):
            for _, row, initial in ranged:
                vary(row, initial, rng.uniform(*row["range"]))
            values.append(evaluate())
        result["samples"] = {
            "count": samples,
            "seed": 0,
            "min": min(values),
            "max": max(values),
            "spread": max(values) - min(values),
        }
    return result
