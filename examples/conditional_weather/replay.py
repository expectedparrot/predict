"""Fit two condition maps and score a chronological holdout using archived daily highs."""

import csv
import hashlib
import json
import math
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from statistics import mean

ARCHIVE = Path(__file__).resolve().parents[1] / "market_workbench"
STATIONS = {"MDW": "chicago_20260917", "NYC": "nyc_20260916"}


def cli(project, *args):
    command = [sys.executable, "-m", "predict", "--project", str(project), *args, "--json"]
    return json.loads(subprocess.check_output(command))["data"]


def station_replay(station, folder, project):
    path = ARCHIVE / folder / "research/raw/observed_history.csv"
    with path.open() as stream:
        rows = list(csv.DictReader(stream))
    days = [date.fromisoformat(row["day"]) for row in rows]
    if any(row["station"] != station for row in rows) or any(
        b - a != timedelta(days=1) for a, b in zip(days, days[1:])
    ):
        raise ValueError("Expected consecutive dates for one station")
    highs = [float(row["max_temp_f"]) for row in rows]
    if not all(map(math.isfinite, highs)):
        raise ValueError("Missing temperature")

    split = len(days) * 2 // 3
    hot = [value >= 80 for value in highs]
    train = list(zip(hot[:split - 1], hot[1:split]))
    cli(project, "init", str(project))
    for key, text in (("today", "Does today's high reach 80 F?"), ("tomorrow", "Does tomorrow's high reach 80 F?")):
        cli(project, "question", "add", text, "--kind", "simulation", "--id", key,
            "--deadline", days[-1].isoformat(), "--yes", "Station daily maximum >= 80 F.",
            "--source", f"{station} archived daily high. Relative day in a historical transition.")
    cli(project, "condition-map", "new", "weather", "tomorrow", "--forecaster", "historical-frequency")
    cli(project, "condition-map", "split", "weather", "root", "today")
    prior = mean(before for before, _ in train)
    cli(project, "condition-map", "forecast", "weather", "root", str(prior),
        "--reason", "Fraction of training transitions starting on a hot day.")
    for branch, answer in (("yes", True), ("no", False)):
        targets = [after for before, after in train if before == answer]
        probability = (1 + sum(targets)) / (2 + len(targets))
        cli(project, "condition-map", "forecast", "weather", "root." + branch, str(probability),
            "--reason", f"{sum(targets)} hot targets in {len(targets)} transitions, plus one count per outcome.")
    model = cli(project, "condition-map", "show", "weather")
    nodes = {row["path"]: row for row in model["nodes"]}
    headline = model["probability"]
    held_out = []
    for i in range(split, len(days)):
        branch = "yes" if hot[i - 1] else "no"
        estimate = nodes["root." + branch]["target_probability"]
        held_out.append({"date": days[i].isoformat(), "branch": branch, "outcome": int(hot[i]),
                         "headline_brier": (headline - hot[i]) ** 2,
                         "conditional_brier": (estimate - hot[i]) ** 2})
    headline_loss = mean(row["headline_brier"] for row in held_out)
    branch_loss = mean(row["conditional_brier"] for row in held_out)
    return {"station": station, "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "training_transitions": len(train), "train_through": days[split - 1].isoformat(),
            "target_probability": headline, "hot_today_probability": prior,
            "target_if_hot": nodes["root.yes"]["target_probability"],
            "target_if_cool": nodes["root.no"]["target_probability"],
            "expected_brier_reduction": nodes["root"]["expected_brier_reduction"],
            "headline_brier": headline_loss, "conditional_brier": branch_loss,
            "realized_brier_reduction": headline_loss - branch_loss, "held_out": held_out}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        runs = [station_replay(station, folder, Path(work) / station) for station, folder in STATIONS.items()]
    print(json.dumps(runs, indent=2, allow_nan=False))
