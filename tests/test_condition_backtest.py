import json

import pytest

from predict.cli import main
from predict.condition_backtest import backtest


def case(day, **overrides):
    return {
        "date": day,
        "baseline": 0.5,
        "conditional": {"yes": 0.75, "no": 0.25},
        "branch": "yes",
        "outcome": 1,
        **overrides,
    }


def test_only_realized_branch_counts_for_matched_cases(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    series = {
        "cases": [
            case("2026-01-01", conditional={"yes": 0.75, "no": None}),
            case("2026-01-02", branch="no"),
            case("2026-01-03", case_id="one", outcome=None, baseline=None),
            case("2026-01-03", case_id="two", conditional={"yes": None, "no": 0.1}),
            case("2026-01-04", branch=None),
        ]
    }
    (tmp_path / "series.json").write_text(json.dumps(series))
    main(["condition-map", "backtest", "--from", "series.json"])
    result = json.loads(capsys.readouterr().out)["data"]
    assert result["total_cases"] == 5
    assert result["scored"] == 2
    assert result["by_branch"]["yes"]["observed"] == 3
    assert result["by_branch"]["no"]["scored"] == 1
    assert result["baseline_brier"] == 0.25
    assert result["conditional_brier"] == 0.3125
    assert result["brier_reduction"] == -0.0625
    assert (
        sum(
            row["contribution_to_mean_reduction"]
            for row in result["by_branch"].values()
        )
        == -0.0625
    )
    assert [row["case_id"] for row in result["cases"]] == ["2026-01-02", "2026-01-01"]
    assert [r["reasons"] for r in result["excluded"]] == [
        ["missing_baseline", "missing_outcome"],
        ["missing_realized_forecast"],
        ["missing_branch"],
    ]
    assert not (tmp_path / ".vorhersage").exists()


def test_no_scorable_cases_or_unseen_branch():
    result = backtest({"cases": [case("2026-01-01", outcome=None)]})
    assert result["scored"] == 0 and result["brier_reduction"] is None
    assert result["by_branch"]["no"]["observed"] == 0
    assert result["by_branch"]["yes"]["contribution_to_mean_reduction"] is None
    assert (
        backtest({"cases": [case("2026-01-01")]})["by_branch"]["no"][
            "contribution_to_mean_reduction"
        ]
        == 0
    )


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [case("2026-01-01")] * 2,
        [case("2026-02-30")],
        [case("20260101")],
        [case("2026-01-01", conditional={"yes": 0.2, "no": 2})],
        [case("2026-01-01", outcome=True)],
    ],
)
def test_reject_invalid_series(rows):
    with pytest.raises(ValueError):
        backtest({"cases": rows})
