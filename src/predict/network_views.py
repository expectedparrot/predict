"""Portable SVG and standalone, offline network explorer exports."""

import html
import json
import re
from pathlib import Path

from .network_inference import GRADES, Distribution, settings
from .network_model import address


def diagram(net):
    from xml.etree.ElementTree import Element, SubElement, tostring

    depths, levels, positions = {}, {}, {}
    for node in net["nodes"]:
        level = 1 + max((depths[p] for p in node["parents"]), default=-1)
        depths[node["id"]] = level
        positions[node["id"]] = (20 + level * 240, 32 + levels.get(level, 0) * 84)
        levels[level] = levels.get(level, 0) + 1
    w, h = len(levels) * 240 + 20, max(levels.values()) * 84 + 50
    root = Element("svg", xmlns="http://www.w3.org/2000/svg", viewBox=f"0 0 {w} {h}", role="img")
    SubElement(root, "title").text = address(net)
    marker = SubElement(
        SubElement(root, "defs"),
        "marker",
        id="arrow",
        viewBox="0 0 10 10",
        refX="10",
        refY="5",
        markerWidth="7",
        markerHeight="7",
        orient="auto",
    )
    SubElement(marker, "path", d="M 0 0 L 10 5 L 0 10 z", fill="#475569")
    for node in net["nodes"]:
        x, y = positions[node["id"]]
        for parent in node["parents"]:
            px, py = positions[parent]
            SubElement(
                root,
                "line",
                x1=str(px + 200),
                y1=str(py + 23),
                x2=str(x),
                y2=str(y + 23),
                stroke="#475569",
                **{"marker-end": "url(#arrow)"},
            )
    colors = {
        "study": "#bcdfcc",
        "judged": "#bcd9f3",
        "solved": "#ebd3a5",
        "guess": "#f4c4ba",
        "empty": "#e2e8f0",
    }
    for node in net["nodes"]:
        x, y = positions[node["id"]]
        grades = [g for row in node["rows"] for g in row["basis"]]
        grade = max(grades, key=GRADES.index) if grades else "empty"
        group = SubElement(root, "g")
        SubElement(group, "title").text = node["label"] + " — " + ", ".join(node["states"])
        SubElement(group, "rect", x=str(x), y=str(y), width="200", height="48", rx="5", fill=colors[grade])
        for offset, value in [(19, node["id"]), (38, grade)]:
            SubElement(
                group,
                "text",
                x=str(x + 8),
                y=str(y + offset),
                **{"font-family": "sans-serif", "font-size": "13"},
            ).text = value
    return tostring(root, encoding="unicode")


def widget(net):
    template = Path(__file__).with_name("network_widget.html").read_text()
    dist = Distribution(net, settings())
    marginals = {
        key: {s: float(dist.weights[dist.mask(key, s)].sum()) for s in node["states"]}
        for key, node in dist.nodes.items()
    }
    data = json.dumps({**net, "baseline_marginals": marginals}, allow_nan=False, ensure_ascii=True).replace(
        "<", r"\u003c"
    )
    replacements = {"NETWORK_TITLE": html.escape(address(net)), "NETWORK_DATA": data}
    return re.sub(r"NETWORK_TITLE|NETWORK_DATA", lambda m: replacements[m[0]], template)
