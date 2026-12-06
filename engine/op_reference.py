"""The op reference (docs/op-reference.md), made from the edit registry so it always matches the code.

    python map.py ops            print it
    python map.py ops --write    write docs/op-reference.md (a test checks the file is up to date)

For each edit: the feature module it lives in (and that module's own summary), the fields its function reads
from the op (op["x"] must be there, op.get("x") may be left out), whether it writes test card steps, and an
example taken from the golden test cases (tests/golden/cases.json) when there is one. Then the "Fix it for me"
kinds and the addresses each feature adds to the web server.
"""

import ast
import inspect
import json
import os
import textwrap

from . import registry

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOC = os.path.join(HERE, "docs", "op-reference.md")
CASES = os.path.join(HERE, "tests", "golden", "cases.json")


def fields(fn):
    """{field: (strict, default)} for the op fields fn reads directly: strict when read as op["x"]; read as
    op.get("x", d), with its default when that is a plain value. (op.get without a default doesn't mean the field
    may be left out: many edits read it gently, then say what is missing.)"""
    tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    out = {}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Subscript)
            and isinstance(node.value, ast.Name)
            and node.value.id == "op"
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, str)
        ):
            out[node.slice.value] = (True, None)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "op"
            and node.args
            and isinstance(node.args[0], ast.Constant)
        ):
            name = node.args[0].value
            default = (
                node.args[1].value if len(node.args) > 1 and isinstance(node.args[1], ast.Constant) else None
            )
            if name not in out:
                out[name] = (False, default)
    out.pop("op", None)
    return dict(sorted(out.items()))


def _examples():
    """The first golden case op of each kind."""
    try:
        with open(CASES, encoding="utf-8") as f:
            cases = json.load(f)
    except (OSError, ValueError):
        return {}
    out = {}
    for case in cases:
        for op in case.get("ops", []):
            out.setdefault(op.get("op"), op)
    return out


def _summary(module):
    doc = inspect.getdoc(module) or ""
    return doc.split("\n\n", 1)[0].replace("\n", " ").strip()


def build():
    """The whole reference as Markdown."""
    registry.load()
    examples = _examples()
    edits = registry.edits()
    by_module = {}
    for name, e in sorted(edits.items()):
        by_module.setdefault(e.apply.__module__, []).append((name, e))
    lines = [
        "# Op reference",
        "",
        "Made from the edit registry by `python map.py ops --write` (engine/op_reference.py); don't edit by hand.",
        "",
        'An op is one edit as JSON, e.g. `{"op": "move", "provinces": ["x28CEC2"], "to": "STATE_POSEN"}`. The '
        "browser sends ops to `/api/edit/op`; on the command line, `python map.py edit ops edits.json` takes a list of "
        "them. A field with a default may be left out; when a field an edit needs is missing or wrong, the edit "
        "says so in plain words and changes nothing. Only the fields an edit's own function reads are listed; "
        "an edit can pass the op on to shared helpers that read more (the module says which).",
        "",
        f"{len(edits)} edits in {len(by_module)} feature modules.",
        "",
    ]
    for module in [f"{registry.__package__}.{m}" for m in registry.FEATURES]:
        if module not in by_module:
            continue
        mod = __import__(module, fromlist=["x"])
        lines += [f"## {module.split('.')[-1]}", "", _summary(mod), ""]
        for name, e in by_module[module]:
            lines += [f"### `{name}`", ""]
            doc = inspect.getdoc(e.apply)
            if doc:
                lines += [doc.split("\n\n", 1)[0].replace("\n", " "), ""]
            f = fields(e.apply)
            if f:
                for k, (required, default) in f.items():
                    extra = "" if required or default is None else f" (default `{json.dumps(default)}`)"
                    lines.append(f"- `{k}`{extra}")
            else:
                lines.append("- no fields")
            lines.append("")
            lines.append(
                "Test card steps: " + ("its own." if e.card else "a general 'check this change' step.")
            )
            lines.append("")
            if name in examples:
                lines += [
                    "Example:",
                    "",
                    "```json",
                    json.dumps(examples[name], ensure_ascii=False),
                    "```",
                    "",
                ]
    lines += [
        "## Fix it for me",
        "",
        'Kinds of problem with a "Fix it for me" button, and the function behind each:',
        "",
    ]
    for kind, fn in sorted(registry.fixes().items()):
        lines.append(f"- `{kind}`: `{fn.__qualname__}`")
    lines += ["", "## Addresses the features add", "", "| Address | Method | Needs |", "| --- | --- | --- |"]
    for r in sorted(registry.routes(), key=lambda r: (r.path, r.method)):
        needs = "an editable mod" if r.workspace else "an open mod" if r.project else "nothing"
        lines.append(f"| `{r.path}{'*' if r.prefix else ''}` | {r.method} | {needs} |")
    return "\n".join(lines) + "\n"


def write():
    os.makedirs(os.path.dirname(DOC), exist_ok=True)
    with open(DOC, "w", encoding="utf-8", newline="\n") as f:
        f.write(build())
    return DOC
