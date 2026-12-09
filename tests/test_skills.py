import json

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
