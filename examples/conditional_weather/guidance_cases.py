"""Emit a dated baseline and two branch forecasts from archived NBS daily highs."""

import argparse
import csv
import json
from datetime import date, datetime, timedelta
from math import isfinite

from replay import ARCHIVE, STATIONS


def observations_for(station):
    raw = ARCHIVE / STATIONS[station] / "research/raw"
    observations = {}
    with (raw / "observed_history.csv").open() as stream:
        for row in csv.DictReader(stream):
            day = date.fromisoformat(row["day"])
            high = float(row["max_temp_f"])
            if row["station"] != station or day in observations or not isfinite(high):
                raise ValueError(f"Invalid {station} observation for {day}")
            observations[day] = high

    return observations


def forecast_samples(station, observations):
    raw = ARCHIVE / STATIONS[station] / "research/raw"
    guidance = {}
    with (raw / "nbs_history.csv").open() as stream:
        for row in csv.DictReader(stream):
            issued = datetime.fromisoformat(row["runtime"])
            valid = datetime.fromisoformat(row["ftime"])
            if (
                issued.hour != 6
                or valid - issued != timedelta(hours=42)
                or not row["txn"]
            ):
                continue
            day = issued.date() + timedelta(days=1)
            forecast = float(row["txn"])
            if (
                row["model"] != "NBS"
                or row["station"] != "K" + station
                or day in guidance
                or not isfinite(forecast)
            ):
                raise ValueError(f"Invalid {station} guidance for {day}")
            guidance[day] = forecast

    dates = sorted(observations)
    previous = timedelta(days=1)
    if any(d - previous not in observations or d not in guidance for d in dates[1:]):
        raise ValueError(
            "Expected a previous observation and matching guidance for every target"
        )
    cutoff = len(dates) * 2 // 3
    all_errors = []
    branch_errors = {"yes": [], "no": []}
    for day in dates[1:cutoff]:
        error = observations[day] - guidance[day]
        all_errors.append(error)
        branch = "yes" if observations[day - previous] >= 80 else "no"
        branch_errors[branch].append(error)

    for day in dates[cutoff:]:
        high = guidance[day]
        yield {
            "station": station,
            "date": day.isoformat(),
            "train_through": dates[cutoff - 1].isoformat(),
            "guidance_f": high,
            "branch": "yes" if observations[day - previous] >= 80 else "no",
            "baseline": [high + e for e in all_errors],
            "conditional": {
                k: [high + e for e in errors] for k, errors in branch_errors.items()
            },
        }


def cases(station):
    observations = observations_for(station)

    def estimate(samples):
        return (1 + sum(value >= 80 for value in samples)) / (len(samples) + 2)

    return {
        "cases": [
            {
                "date": row["date"],
                "baseline": estimate(row["baseline"]),
                "conditional": {
                    k: estimate(samples) for k, samples in row["conditional"].items()
                },
                "branch": row["branch"],
                "outcome": int(observations[date.fromisoformat(row["date"])] >= 80),
            }
            for row in forecast_samples(station, observations)
        ]
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("station", choices=STATIONS)
    print(json.dumps(cases(parser.parse_args().station), indent=2, allow_nan=False))
