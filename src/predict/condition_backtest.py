"""Paired Brier losses for a dated series of binary conditional forecasts."""

from datetime import date
from math import fsum

from .common import require
from .evaluation import average
from .schemas import check


def _summary(rows):
    return {
        "scored": len(rows),
        "baseline_brier": average([r["baseline_brier"] for r in rows]),
        "conditional_brier": average([r["conditional_brier"] for r in rows]),
        "brier_reduction": average([r["brier_reduction"] for r in rows]),
    }


def backtest(series):
    check(series, "condition_backtest")
    return score_cases(series["cases"])


def score_cases(cases):
    scored, excluded = [], []
    seen = set()
    observed = {"yes": 0, "no": 0}
    for case in cases:
        day = case["date"]
        # fromisoformat also accepts compact dates and ISO week dates.
        require(
            date.fromisoformat(day).isoformat() == day,
            "Use YYYY-MM-DD for each case date.",
        )
        case_id = case.get("case_id", day)
        require(
            case_id not in seen,
            f"Duplicate case ID {case_id}. Supply distinct case_id values for same-day targets.",
        )
        seen.add(case_id)
        branch, outcome, baseline = case["branch"], case["outcome"], case["baseline"]
        reasons = [
            f"missing_{k}" for k in ("baseline", "branch", "outcome") if case[k] is None
        ]
        if branch is not None:
            observed[branch] += 1
            if case["conditional"][branch] is None:
                reasons.append("missing_realized_forecast")
        row = {"case_id": case_id, "date": day, "branch": branch, "outcome": outcome}
        if "source" in case:
            row["source"] = case["source"]
        reasons.extend(case.get("reasons", ()))
        if reasons:
            excluded.append({**row, "reasons": reasons})
            continue
        forecast = case["conditional"][branch]
        base_loss = (baseline - outcome) ** 2
        loss = (forecast - outcome) ** 2
        scored.append(
            {
                **row,
                "baseline": baseline,
                "conditional": forecast,
                "baseline_brier": base_loss,
                "conditional_brier": loss,
                "brier_reduction": base_loss - loss,
            }
        )

    by_branch = {}
    for branch, count in observed.items():
        rows = [row for row in scored if row["branch"] == branch]
        by_branch[branch] = {
            "observed": count,
            **_summary(rows),
            "contribution_to_mean_reduction": fsum(r["brier_reduction"] for r in rows)
            / len(scored)
            if scored
            else None,
        }
    scored.sort(
        key=lambda row: (-abs(row["brier_reduction"]), row["date"], row["case_id"])
    )
    return {
        "total_cases": len(seen),
        **_summary(scored),
        "by_branch": by_branch,
        "cases": scored,
        "excluded": excluded,
        "interpretation": "Positive Brier reduction favors the conditional forecast. "
        "Cases are ranked by absolute change in loss.",
    }
