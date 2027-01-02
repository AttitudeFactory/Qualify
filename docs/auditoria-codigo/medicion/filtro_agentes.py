"""Cheap filter for agent speed: how much code did the last merged PRs of an area need?

    python filtro_agentes.py <repo> <git ref> <out.csv> [prs]

For each area, takes the last PRs merged into <git ref> that changed its main file and reads the
file as it was before each one. Two figures per PR, today and after the option:

- `archivo`: lines of the files that hold the changed definitions and the ones they use directly.
  It is the ceiling: an agent that reads whole files.
- `necesario`: lines of the changed definitions plus the ones they use directly. It is the floor:
  an agent that reads only ranges. Moving code to other files cannot change it.

An option that splits a file groups each definition by the topic word of its name; a topic with
fewer than MIN_TOPIC lines stays in the common file. An option that splits long functions cuts them
at their top-level statements into steps of up to STEP lines.
"""

import ast
import csv
import re
import subprocess
import sys
from collections import Counter
from statistics import median

MIN_TOPIC, STEP = 400, 80
VERBS = set(
    "set on load open close save start toggle poll show add remove is has clear pick select move "
    "do run can ask the of cancel confirm retry apply use get with new give".split()
)
AREAS = [
    ("H01", "Qualify/creative_state.py", "temas"),
    ("H03", "packages/api/src/qualify_api/creative/service.py", "temas"),
    ("H04", "packages/api/src/qualify_api/creative/media.py", "temas"),
    ("H04", "packages/api/src/qualify_api/creative/media.py", "pasos"),
    ("H05", "Qualify/content_generator.py", "temas"),
    ("H06", "Qualify/creative_wizard_pages.py", "estados"),
    ("H07", "Qualify/whatsapp_menu_state.py", "temas"),
    ("H08", "Qualify/whatsapp_chats_state.py", "temas"),
]
Piece = tuple[str, int, int, set[str]]  # name, first line, last line, names it uses


def git(repo: str, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", repo, *args], capture_output=True, text=True, check=True
    ).stdout


def names_used(node: ast.AST) -> set[str]:
    out = {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}
    return out | {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def first_line(node: ast.stmt) -> int:
    return min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", []))])


def steps(node: ast.stmt, name: str) -> list[Piece]:
    """A long function as the steps its top-level statements allow."""
    out: list[Piece] = []
    start, used = first_line(node), set()
    for statement in node.body:  # type: ignore[attr-defined]
        used |= names_used(statement)
        if statement.end_lineno - start >= STEP or statement is node.body[-1]:  # type: ignore
            out.append((f"{name}#{len(out)}", start, statement.end_lineno, used))
            start, used = statement.end_lineno + 1, set()
    return out


def pieces(source: str, split_long: bool) -> tuple[list[Piece], dict[str, str]]:
    """Every definition of the file, and the class each one lives in."""
    found: list[Piece] = []
    owner: dict[str, str] = {}
    for top in ast.parse(source).body:
        big = isinstance(top, ast.ClassDef) and top.end_lineno - top.lineno > 300
        for node in top.body if big else [top]:  # type: ignore[attr-defined]
            if isinstance(node, ast.AnnAssign | ast.Assign):
                target = node.target if isinstance(node, ast.AnnAssign) else node.targets[0]
                name = getattr(target, "id", "_")
            else:
                name = getattr(node, "name", "_")
            owner[name] = top.name if big else ""  # type: ignore[attr-defined]
            is_function = isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
            if split_long and is_function and node.end_lineno - node.lineno > 2 * STEP:
                found += steps(node, name)
            else:
                found.append((name, first_line(node), node.end_lineno, names_used(node)))
    return found, owner


def topic(name: str) -> str:
    words = name.split("#")[0].strip("_").lower().split("_")
    return next((w for w in words if w not in VERBS), words[0])


def changed_lines(repo: str, merge: str, path: str) -> list[tuple[int, int]]:
    diff = git(repo, "diff", "-U0", f"{merge}^1", merge, "--", path)
    out = []
    for start, count in re.findall(r"^@@ -(\d+)(?:,(\d+))? ", diff, re.M):
        out.append((int(start), int(start) + max(int(count or 1), 1) - 1))
    return out


def measure(source: str, ranges: list[tuple[int, int]], option: str) -> dict[str, int]:
    total = source.count("\n")

    def needed(found: list[Piece]) -> tuple[list[Piece], list[Piece]]:
        touched = [p for p in found if any(a <= p[2] and b >= p[1] for a, b in ranges)]
        used = set().union(*(p[3] for p in touched)) if touched else set()
        near = [p for p in found if p[0].split("#")[0] in used and p not in touched]
        if option == "pasos":  # a step is read by its call, not entered
            near = [p for p in near if "#" not in p[0] or p[0].endswith("#0")]
        return touched, near

    size = lambda items: sum(p[2] - p[1] + 1 for p in items)  # noqa: E731
    found, owner = pieces(source, False)
    touched, near = needed(found)
    row = {"archivo_hoy": total, "necesario_hoy": size(touched + near)}
    if option == "pasos":
        after, _ = pieces(source, True)
        row |= {"archivo_opcion": total, "necesario_opcion": size(sum(needed(after), []))}
        return row
    weight: Counter[str] = Counter()
    if option == "estados":
        group = {p[0]: owner[p[0]] for p in found}
    else:
        for p in found:
            weight[topic(p[0])] += p[2] - p[1] + 1
        group = {p[0]: topic(p[0]) if weight[topic(p[0])] >= MIN_TOPIC else "" for p in found}
    files: Counter[str] = Counter()
    for p in found:
        files[group[p[0]]] += p[2] - p[1] + 1
    row["archivo_opcion"] = sum(files[g] for g in {group[p[0]] for p in touched + near})
    row["necesario_opcion"] = row["necesario_hoy"]
    row["archivos_opcion"] = len({group[p[0]] for p in touched + near})
    return row


def main() -> None:
    repo, ref, out = sys.argv[1:4]
    count = int(sys.argv[4]) if sys.argv[4:] else 5
    rows = []
    for finding, path, option in AREAS:
        log = git(
            repo,
            "log",
            ref,
            "--first-parent",
            "--merges",
            "--diff-merges=first-parent",
            "--no-patch",
            "--format=%H %s",
            f"-{count}",
            "--",
            path,
        )
        for line in log.splitlines():
            merge, subject = line.split(" ", 1)
            source = git(repo, "show", f"{merge}^1:{path}")
            row = measure(source, changed_lines(repo, merge, path), option)
            pr = (re.findall(r"#(\d+)", subject) or [merge[:9]])[0]
            cut = {
                k: round(100 * (row[f"{k}_opcion"] / row[f"{k}_hoy"] - 1))
                if row["necesario_hoy"]
                else 0
                for k in ("archivo", "necesario")
            }
            rows.append(
                {
                    "hallazgo": finding,
                    "opcion": option,
                    "archivo": path,
                    "pr": pr,
                    **row,
                    "archivo_pct": cut["archivo"],
                    "necesario_pct": cut["necesario"],
                }
            )
    keys = [
        "hallazgo",
        "opcion",
        "archivo",
        "pr",
        "archivo_hoy",
        "archivo_opcion",
        "archivo_pct",
        "archivos_opcion",
        "necesario_hoy",
        "necesario_opcion",
        "necesario_pct",
    ]
    with open(out, "w", newline="") as handle:
        writer = csv.DictWriter(handle, keys)
        writer.writeheader()
        writer.writerows(rows)
    for finding, path, option in AREAS:
        mine = [r for r in rows if (r["hallazgo"], r["opcion"]) == (finding, option)]
        print(
            finding,
            option,
            path.split("/")[-1],
            f"PRs={len(mine)}",
            *(
                f"{k}: hoy={median(r[k + '_hoy'] for r in mine):.0f} "
                f"cambio={median(r[k + '_pct'] for r in mine):+.0f}% "
                f"≥30% en {sum(r[k + '_pct'] <= -30 for r in mine)}"
                for k in ("archivo", "necesario")
            ),
        )


if __name__ == "__main__":
    main()
