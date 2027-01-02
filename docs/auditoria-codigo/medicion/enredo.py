"""How tied are the topics of a big class: python enredo.py <file.py> <Class> <out.csv>

Per topic (first topic word of the name, as in `filtro_agentes.py`): lines, methods, fields it
uses, how many of those another topic also uses, and calls that go out of and into the topic.
`compartidos_pct` near 0 means the topic could be a state of its own; near 100, only a move.
"""

import ast
import csv
import sys
from collections import defaultdict

from filtro_agentes import first_line, topic

source, name, out = sys.argv[1:4]
tree = ast.parse(open(source, encoding="utf-8").read())
body = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name).body
fields = {n.target.id for n in body if isinstance(n, ast.AnnAssign)}
methods = {n.name: n for n in body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)}
uses = {
    m: {
        x.attr
        for x in ast.walk(n)
        if isinstance(x, ast.Attribute)
        and isinstance(x.value, ast.Name)
        and x.value.id in ("self", "cls", "state", name)
    }
    for m, n in methods.items()
}
group = defaultdict(list)
for method in methods:
    group[topic(method)].append(method)
by_field: dict[str, set[str]] = defaultdict(set)
for method, used in uses.items():
    for field in used & fields:
        by_field[field].add(topic(method))
rows = []
for key, members in group.items():
    mine = set().union(*(uses[m] for m in members))
    used = mine & fields
    shared = {f for f in used if len(by_field[f]) > 1}
    rows.append(
        {
            "tema": key,
            "metodos": len(members),
            "lineas": sum(methods[m].end_lineno - first_line(methods[m]) + 1 for m in members),
            "campos": len(used),
            "campos_compartidos": len(shared),
            "compartidos_pct": round(100 * len(shared) / max(1, len(used))),
            "llama_a_otros_temas": len({m for m in mine & methods.keys() if topic(m) != key}),
            "lo_llaman_de_fuera": len(
                {m for m in members if any(m in u for o, u in uses.items() if topic(o) != key)}
            ),
        }
    )
rows.sort(key=lambda r: -r["lineas"])
with open(out, "w", newline="") as handle:
    writer = csv.DictWriter(handle, rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)
print(
    f"{name}: {len(methods)} methods, {len(fields)} fields, {len(rows)} topics;",
    f"fields used by 2+ topics: {sum(len(t) > 1 for t in by_field.values())} of {len(by_field)};",
    "most shared:",
    [(f, len(t)) for f, t in sorted(by_field.items(), key=lambda x: -len(x[1]))[:8]],
)
