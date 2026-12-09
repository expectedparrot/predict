"""Emit a dated baseline and two branch forecasts from archived NBS daily highs."""

import argparse
import csv
import json
from datetime import date, datetime, timedelta
from math import isfinite

from replay import ARCHIVE, STATIONS


def cases(station):
    raw = ARCHIVE / STATIONS[station] / "research/raw"
    observations = {}
    with (raw / "observed_history.csv").open() as stream:
        for row in csv.DictReader(stream):
            day = date.fromisoformat(row["day"])
            high = float(row["max_temp_f"])
            if row["station"] != station or day in observations or not isfinite(high):
                raise ValueError(f"Invalid {station} observation for {day}")
            observations[day] = high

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

    def estimate(high, errors):
        return (1 + sum(high + error >= 80 for error in errors)) / (len(errors) + 2)

    return {
        "cases": [
            {
                "date": day.isoformat(),
                "baseline": estimate(guidance[day], all_errors),
                "conditional": {
                    k: estimate(guidance[day], errors)
                    for k, errors in branch_errors.items()
                },
                "branch": "yes" if observations[day - previous] >= 80 else "no",
                "outcome": int(observations[day] >= 80),
            }
            for day in dates[cutoff:]
        ]
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("station", choices=STATIONS)
    print(json.dumps(cases(parser.parse_args().station), indent=2, allow_nan=False))
