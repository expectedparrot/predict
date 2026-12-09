"""Freeze empirical temperature distributions, then score the frozen samples two ways."""

import argparse
import csv
import json
import sys
from datetime import date
from pathlib import Path

from guidance_cases import STATIONS, forecast_samples, observations_for
from predict.condition_backtest import backtest
from predict.session_reports import distribution_score


def freeze():
    for station in STATIONS:
        for row in forecast_samples(station, observations_for(station)):
            print(json.dumps(row, separators=(",", ":"), allow_nan=False))


def probability_hot(samples):
    return sum(high >= 80 for high in samples) / len(samples)


def score(path):
    observations = {station: observations_for(station) for station in STATIONS}
    cases, records = [], {}
    for line in path.read_text().splitlines():
        row = json.loads(line)
        station, day, branch = row["station"], row["date"], row["branch"]
        case_id = f"{station}-{day}"
        high = observations[station][date.fromisoformat(day)]
        baseline = row["baseline"]
        conditional = row["conditional"][branch]
        base_crps, cond_crps = [
            distribution_score({"samples": samples, "outcome": high})["score"]
            for samples in (baseline, conditional)
        ]
        threshold = {
            k: probability_hot(samples) for k, samples in row["conditional"].items()
        }
        cases.append(
            {
                "date": day,
                "case_id": case_id,
                "baseline": probability_hot(baseline),
                "conditional": threshold,
                "branch": branch,
                "outcome": int(high >= 80),
            }
        )
        records[case_id] = {
            "station": station,
            "date": day,
            "branch": branch,
            "observed_high_f": high,
            "baseline_p80": cases[-1]["baseline"],
            "conditional_p80": threshold[branch],
            "baseline_crps_f": base_crps,
            "conditional_crps_f": cond_crps,
        }
    report = backtest({"cases": cases})
    if report["excluded"]:
        raise ValueError(report["excluded"])
    for pair in report["cases"]:
        records[pair["case_id"]].update(
            baseline_brier=pair["baseline_brier"],
            conditional_brier=pair["conditional_brier"],
        )
    writer = csv.DictWriter(
        sys.stdout, fieldnames=next(iter(records.values())).keys(), lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(records.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("freeze")
    scoring = commands.add_parser("score")
    scoring.add_argument("forecasts", type=Path)
    args = parser.parse_args()
    if args.action == "freeze":
        freeze()
    else:
        score(args.forecasts)
