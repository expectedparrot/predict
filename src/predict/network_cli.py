"""The predict net command grammar and human-readable views."""

import json

from .common import probability, require


def csv(value):
    if not value:
        return []
    values = [item.strip() for item in value.split(",")]
    require(all(values), "Empty item in comma-separated list.")
    return values


def assignments(net, value):
    from .network_inference import selector

    pairs = [selector(net, x) for x in csv(value)]
    result = {e["node"]: e["state"] for e in pairs}
    require(len(result) == len(pairs), "Repeated node in state assignment.")
    return result


def query_settings(net, args):
    from .network_inference import selector, settings

    soft = []
    for text in args.soft:
        event, sep, p = text.rpartition(":")
        require(sep, "Soft evidence uses NODE=STATE:P.")
        soft.append({**selector(net, event), "probability": probability(float(p))})
    return settings((selector(net, e) for e in args.observe), (selector(net, e) for e in args.do), soft)


def add_commands(commands):
    net = commands.add_parser("net", help="Build, query and audit a discrete event network")
    actions = net.add_subparsers(dest="net_group", required=True)

    def leaf(parent, action, name="name"):
        parser = parent.add_parser(action)
        parser.add_argument(name)
        parser.set_defaults(net_action=action)
        parser.add_argument("--format", choices=["text", "json"], default="json")
        return parser

    def write(parser):
        parser.add_argument("--expected-revision", type=int)
        parser.add_argument("--author", help="Author recorded in the network log")

    def query(parser):
        parser.add_argument("--target")
        for flag in ("observe", "do", "soft"):
            parser.add_argument("--" + flag, action="append", default=[])
        parser.add_argument("--group-by")
        parser.add_argument("--marginals", action="store_true")

    for action in (
        "new",
        "import",
        "export",
        "from-run",
        "save",
        "show",
        "query",
        "rank",
        "disagree",
        "paths",
        "sensitivity",
        "explain",
        "diagram",
        "next",
        "export-widget",
        "sync",
        "resolve",
        "promote",
        "start-study",
        "propose-revision",
        "check",
        "support",
        "log",
        "archive",
    ):
        ap = leaf(actions, action, "run" if action == "from-run" else "name")
        if action in (
            "new",
            "import",
            "from-run",
            "save",
            "sync",
            "resolve",
            "promote",
            "start-study",
            "propose-revision",
            "archive",
        ):
            write(ap)
        if action == "new":
            ap.add_argument("--target", required=True)
            ap.add_argument("--forecaster", default="user")
            ap.add_argument("--arrows", choices=("associational", "causal"), default="associational")
            ap.add_argument("--coherent-tolerance", type=float, default=0.005)
            ap.add_argument("--drift-tolerance", type=float, default=0.03)
        if action == "from-run":
            ap.add_argument("--name", required=True)
        if action == "import":
            source = ap.add_mutually_exclusive_group(required=True)
            source.add_argument("--from", dest="input")
            source.add_argument("--from-condition-map")
        if action in ("export", "diagram", "export-widget"):
            ap.add_argument("--output", required=True)
        if action in ("query", "support", "rank", "paths", "next"):
            query(ap)
        if action == "disagree":
            ap.add_argument("other", help="Second network in this project (NAME or NAME@VERSION)")
        if action == "paths":
            ap.add_argument("--top", type=int, default=10)
        if action == "sensitivity":
            ap.add_argument("--input")
            ap.add_argument("--samples", type=int)
        if action == "explain":
            ap.add_argument("--from", dest="before", required=True)
            ap.add_argument("--to", dest="after", required=True)
        if action in ("resolve", "promote", "start-study"):
            ap.add_argument("node")
        if action == "resolve":
            ap.add_argument("--resolution", required=True)
        if action == "promote":
            for flag in ("deadline", "yes", "source"):
                ap.add_argument("--" + flag, required=True)
            ap.add_argument("--question-id")
            ap.add_argument(
                "--start-study",
                action="store_true",
                help="Save this version and start research on the promoted state",
            )
        if action == "propose-revision":
            ap.add_argument("--scenario", required=True)
            ap.add_argument("--evidence", action="append", required=True)
        if action == "archive":
            ap.add_argument("--reason", required=True)
    for group, verbs in (
        ("table", ("set", "solve")),
        ("node", ("add", "link")),
        ("scenario", ("save", "list", "compare")),
    ):
        sub = actions.add_parser(group).add_subparsers(dest="net_subcommand", required=True)
        for verb in verbs:
            ap = leaf(sub, verb)
            ap.set_defaults(net_action=group + " " + verb)
            if verb not in ("list", "compare"):
                write(ap)
            if group in ("table", "node"):
                ap.add_argument("node")
            if verb == "set":
                source = ap.add_mutually_exclusive_group(required=True)
                source.add_argument("--probs")
                source.add_argument("--from-run")
                ap.add_argument("--model-input")
                ap.add_argument("--basis", default="guess")
                ap.add_argument("--range")
                ap.add_argument("--evidence", action="append", default=[])
            if group == "table":
                ap.add_argument("--given", default="")
                ap.add_argument("--reason")
            if verb == "solve":
                ap.add_argument("--match", required=True, action="append")
            if verb == "add":
                ap.add_argument("--label", required=True)
                ap.add_argument("--states", required=True)
                ap.add_argument("--parents", default="")
                ap.add_argument("--note")
            if verb == "link":
                ap.add_argument("--question", required=True)
            if verb == "save":
                ap.add_argument("scenario")
                query(ap)
                ap.add_argument("--note", default="")
            if verb == "compare":
                ap.add_argument("scenarios", nargs="+")
    return net


def render(data):
    lines = []

    def visit(name, value, indent):
        if isinstance(value, dict):
            if name:
                lines.append(indent + name)
                indent += "  "
            for k, v in value.items():
                visit(k.replace("_", " "), v, indent)
        elif isinstance(value, list) and any(isinstance(x, (dict, list)) for x in value):
            lines.append(indent + name)
            for i, v in enumerate(value, 1):
                visit(str(i), v, indent + "  ")
        else:
            text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
            lines.append(f"{indent}{name}: {text}")

    visit("", data, "")
    return "\n".join(lines)
