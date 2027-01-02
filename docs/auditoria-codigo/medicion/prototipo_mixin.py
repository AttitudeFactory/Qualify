"""H01, option «mixins»: moves one topic of CreativeState to its own file, mechanically.

    python prototipo_mixin.py <worktree> <topic>     (only in a disposable worktree)

creative_state.py becomes three files: `creative_state_base.py` (what was above the class),
`creative_<topic>_mixin.py` (the topic's fields, vars and handlers) and creative_state.py (the
rest). No statement changes, but for a late import where a moved method names CreativeState
or something below it (absolute: Reflex cannot follow a relative import inside a computed var).
"""

import ast
import subprocess
import sys
from pathlib import Path

from filtro_agentes import first_line, names_used, topic

folder, key = Path(sys.argv[1]) / "Qualify", sys.argv[2]
path = folder / "creative_state.py"
text = path.read_text()
lines = text.splitlines(keepends=True)
tree = ast.parse(text)
cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "CreativeState")


def bound(nodes: list[ast.stmt]) -> list[str]:
    out: list[str] = []
    for n in nodes:
        if isinstance(n, ast.Import | ast.ImportFrom):
            if getattr(n, "module", "") != "__future__":
                out += [a.asname or a.name.split(".")[0] for a in n.names]
        elif isinstance(n, ast.Assign):
            out += [x.id for t in n.targets for x in ast.walk(t) if isinstance(x, ast.Name)]
        elif isinstance(n, ast.AnnAssign):
            out.append(n.target.id)  # type: ignore[union-attr]
        elif hasattr(n, "name"):
            out.append(n.name)
        elif isinstance(n, ast.If | ast.Try):
            out += bound(n.body)
    return list(dict.fromkeys(out))


def name_of(n: ast.stmt) -> str:
    if isinstance(n, ast.AnnAssign):
        return n.target.id  # type: ignore[union-attr]
    return getattr(n, "name", "")


start = min([cls.lineno, *(d.lineno for d in cls.decorator_list)])
prefix = [n for n in tree.body if n.lineno < cls.lineno]
prefix_end = prefix[-1].end_lineno or 0
# helpers below the class go up to the base file too: Reflex reads what a computed var calls
# while the class is being built, when a late import cannot find them yet
helpers = [n for n in tree.body if n.lineno > cls.lineno and "CreativeState" not in names_used(n)]
rest = [n for n in tree.body if n.lineno > cls.lineno and n not in helpers]
names = bound(prefix + helpers)
late = {"CreativeState", *bound(rest)}


def cut(nodes: list[ast.stmt]) -> str:
    return "".join("\n\n" + "".join(lines[first_line(n) - 1 : n.end_lineno]) for n in nodes)


moved, kept, used = [], [], set()
last = cls.body[0].lineno - 1
for node in cls.body:
    chunk = lines[last : node.end_lineno]
    last = node.end_lineno or 0
    if name_of(node) and topic(name_of(node)) == key:
        used |= names_used(node)
        later = ", ".join(sorted(late & names_used(node)))
        if later:
            body = node.body  # type: ignore[attr-defined]
            is_doc = isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
            at = (body[0].end_lineno if is_doc else first_line(body[0]) - 1) - last + len(chunk)
            chunk.insert(
                at, f"        from Qualify.creative_state import {later}  # noqa: PLC0415\n\n"
            )
        moved += chunk
    else:
        kept += chunk
base, mixin = "creative_state_base", f"creative_{key}_mixin"
title = f"{key.capitalize()}Mixin"
root = folder.parent.resolve()
git = ["git", "-C", str(root)]
top = subprocess.run([*git, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
if top.returncode or Path(top.stdout.strip()).resolve() != root:
    raise SystemExit(f"{root} is not a git checkout: refusing to write")
targets = [f"Qualify/{n}.py" for n in (base, mixin, "creative_state")]
status = [*git, "status", "--porcelain", "--untracked-files=all", "--ignored", "--", *targets]
if subprocess.run(status, capture_output=True, text=True, check=True).stdout:
    raise SystemExit("the files to write have uncommitted changes: refusing to write")
(folder / f"{base}.py").write_text("".join(lines[:prefix_end]) + cut(helpers))
listed = "".join(f"    {n},\n" for n in names if n in used)
(folder / f"{mixin}.py").write_text(
    f'"""The {key} part of CreativeState."""\n\nfrom __future__ import annotations\n\n'
    f"import reflex as rx\n\nfrom .{base} import (\n{listed})\n\n\n"
    f"class {title}(rx.State, mixin=True):\n" + "".join(moved)
)
head = "".join(lines[start - 1 : cls.body[0].lineno - 1]).replace(
    "class CreativeState(", f"class CreativeState({title}, "
)
path.write_text(
    f"from __future__ import annotations\n\nfrom .{mixin} import {title}\nfrom .{base} import (\n"
    + "".join(f"    {n},\n" for n in names)
    + ")\n\n\n"
    + head
    + "".join(kept)
    + cut(rest)
)
print(f"moved {len(moved)} lines; left {len(kept)} in the class")
