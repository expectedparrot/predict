import json
import shlex

import pytest

from predict.cli import main


def test_discover_read_and_install_skills(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)

    def data(*argv):
        main(["skills", *argv])
        return json.loads(capsys.readouterr().out)["data"]

    catalog = data("list")["results"]
    assert len(catalog) >= 3
    assert (
        data("search", "shared", "causes")["results"][0]["name"]
        == "predict-event-network"
    )
    folder = tmp_path / "agent"
    name = "predict-event-network"
    with pytest.raises(SystemExit):
        main(
            [
                "skills",
                "install",
                "--skill",
                name,
                "--skill",
                "../unknown",
                "--target",
                str(folder),
            ]
        )
    assert not folder.exists()
    data("install", "--skill", name, "--target", str(folder))
    assert [p.name for p in folder.iterdir()] == [name]
    ref = "references/compare-cpi.md"
    snippet = data("show", name, "--reference", ref)["content"]
    assert (folder / name / ref).read_text() == snippet
    assert data("show", name)["references"][ref] == snippet
    assert data("search", "gasoline", "gemini")["results"][0]["name"] == name
    data("install", "--target", str(folder))
    for item in catalog:
        name = item["name"]
        bundle = (folder / name / "SKILL.md").read_text()
        assert data("show", name)["content"] == bundle
        main(["skills", "guide", name, "--human"])
        assert capsys.readouterr().out.strip() == bundle.strip()
    assert not (tmp_path / ".vorhersage").exists()


def test_follow_agent_commands_from_json(capsys):
    def run(command):
        executable, *args = shlex.split(command)
        assert executable == "predict"
        main(args)
        response = json.loads(capsys.readouterr().out)
        assert response["status"] == "ok"
        return response["data"]

    skill = run(run("predict guide")["show_command"])
    assert skill["name"] == "predict-forecast" and skill["content"]
    result = run("predict skills search disagreement")["results"][0]
    network = run(result["show_command"])
    routes = run("predict skills list --routing")["results"]
    route = next(row for row in routes if row["name"] == network["name"])
    assert route["reference_commands"] == network["reference_commands"]
    assert network["reference_commands"]
    for path, command in route["reference_commands"].items():
        assert run(command)["content"] == network["references"][path]
    entry = run(result["show_command"] + " --reference SKILL.md")
    assert entry["content"] == network["content"]
