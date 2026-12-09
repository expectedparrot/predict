"""Discover and install the forecasting guidance bundled with this release."""

import re
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile

from .common import require

ROOT = Path(__file__).with_name("skills")


def add_commands(commands):
    group = commands.add_parser(
        "skills", help="Find, read, or install bundled agent skills"
    )
    actions = group.add_subparsers(dest="action", required=True)
    for verb in ("list", "search", "show", "guide", "install"):
        parser = actions.add_parser(verb)
        parser.add_argument("--human", action="store_true", help="Print plain text")
        if verb == "list":
            parser.add_argument(
                "--routing",
                action="store_true",
                help="Include commands to read individual references",
            )
        elif verb in ("show", "guide"):
            parser.add_argument("name")
            if verb == "show":
                parser.add_argument(
                    "--reference",
                    help="Read one bundled reference by its relative path",
                )
        elif verb == "search":
            parser.add_argument("terms", nargs="+")
        elif verb == "install":
            parser.add_argument(
                "--target",
                required=True,
                type=Path,
                help="Parent directory for skill folders",
            )
            parser.add_argument(
                "--skill",
                action="append",
                default=[],
                help="Install a named bundle (repeatable)",
            )


def _catalog():
    catalog = {}
    for path in sorted(ROOT.glob("*/SKILL.md")):
        content = path.read_text(encoding="utf-8")
        frontmatter = content.split("---", 2)[1]
        fields = dict(line.split(": ", 1) for line in frontmatter.strip().splitlines())
        name = fields["name"]
        bundle = path.parent
        refs = {
            p.relative_to(bundle).as_posix(): p.read_text(encoding="utf-8")
            for p in sorted((bundle / "references").rglob("*.md"))
        }
        catalog[name] = {
            "name": name,
            "description": fields["description"],
            "content": content,
            "references": refs,
        }
    return catalog


def _install(target, names, catalog):
    target = target.expanduser().resolve()
    copies = []
    installed = []
    for name in names:
        require(name in catalog, f"Unknown skill {name}. Run predict skills list.")
        bundle = ROOT / name
        folder = target / name
        installed.append(str(folder))
        for source in sorted(bundle.rglob("*")):
            if not source.is_file():
                continue
            path = folder / source.relative_to(bundle)
            parent = path.parent
            while parent != target:
                require(
                    not parent.is_symlink()
                    and (not parent.exists() or parent.is_dir()),
                    f"Skill directory conflicts with {parent}.",
                )
                parent = parent.parent
            require(
                not path.is_symlink() and (not path.exists() or path.is_file()),
                f"Skill file conflicts with {path}.",
            )
            copies.append((source, path))
    for source, path in copies:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            shutil.copyfile(source, temporary)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    return {"target": str(target), "installed": installed}


def _reference_commands(item):
    return {
        path: f"predict skills show {item['name']} --reference {path}"
        for path in item["references"]
    }


def execute(args):
    catalog = _catalog()
    if args.action in ("guide", "show"):
        require(
            args.name in catalog, f"Unknown skill {args.name}. Run predict skills list."
        )
        item = catalog[args.name]
        if args.action == "guide":
            return {key: item[key] for key in ("name", "description", "content")}
        if args.reference == "SKILL.md":
            return {
                "name": args.name,
                "path": args.reference,
                "content": item["content"],
            }
        if args.reference:
            require(
                args.reference in item["references"],
                f"Unknown bundled reference {args.reference}.",
            )
            return {
                "name": args.name,
                "path": args.reference,
                "content": item["references"][args.reference],
            }
        return {**item, "reference_commands": _reference_commands(item)}
    if args.action == "install":
        return _install(
            args.target, list(dict.fromkeys(args.skill or catalog)), catalog
        )
    terms = re.findall(r"\w+", " ".join(getattr(args, "terms", [])).casefold())
    if args.action == "search":
        require(terms, "Enter a word to search for.")
    matches = []
    for item in catalog.values():
        searchable = "\n".join(
            [item["content"], *item["references"].values()]
        ).casefold()
        if all(term in searchable for term in terms):
            match = {
                "name": item["name"],
                "description": item["description"],
                "show_command": "predict skills show " + item["name"],
            }
            if getattr(args, "routing", False):
                match["reference_commands"] = _reference_commands(item)
            matches.append(match)
    return {"results": matches}


def render(data):
    if "content" in data:
        sections = [data["content"], *data.get("references", {}).values()]
        return "\n\n".join(section.rstrip() for section in sections)
    if "installed" in data:
        return "\n".join(data["installed"])
    lines = []
    for row in data["results"]:
        lines.append(f"{row['name']}  {row['description']}")
        lines.extend(
            f"  {command}" for command in row.get("reference_commands", {}).values()
        )
    return "\n".join(lines) or "No matching skills."
