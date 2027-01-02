"""Metricas por archivo Python alcanzable desde los servicios de produccion.

Solo lee: AST del checkout y `git log`. Uso: python metricas_archivos.py <repo> <salida.csv> [dias]
"""

import ast
import csv
import datetime as dt
import io
import re
import statistics
import subprocess
import sys
import tokenize
from collections import Counter, defaultdict
from pathlib import Path

repo, out = Path(sys.argv[1]), sys.argv[2]
dias = int(sys.argv[3]) if len(sys.argv) > 3 else 60


def git(*a: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *a], capture_output=True, text=True, check=True
    ).stdout


FUN = (ast.FunctionDef, ast.AsyncFunctionDef)

mod = {}
for f in git("ls-files", "*.py").split():
    m = re.match(r"packages/[^/]+/src/(.+)\.py$", f) or re.match(r"(Qualify/.+)\.py$", f)
    if m:
        name = m[1].replace("/", ".")
        mod[name.removesuffix(".__init__")] = f


def sin_coment(f: str) -> str:
    lineas = (repo / f).read_text().splitlines()
    return "\n".join(x for x in lineas if not x.lstrip().startswith("#"))


compose, docker = sin_coment("deploy/docker-compose.prod.yml"), sin_coment("deploy/Dockerfile")
MANUAL = {"qualify_api.connections.purge_cli"}  # servicio de soporte: solo corre a mano
roots = {
    x for x in re.findall(r"\b((?:qualify_\w+|Qualify)(?:\.\w+)+)", compose + docker) if x in mod
} - MANUAL | {"Qualify.Qualify"}
trees = {}


def tree(n):
    if n not in trees:
        trees[n] = ast.parse((repo / mod[n]).read_text())
    return trees[n]


def deps(n):
    pkg = n if mod[n].endswith("__init__.py") else n.rpartition(".")[0]
    for x in ast.walk(tree(n)):
        c = []
        if isinstance(x, ast.Import):
            c = [a.name for a in x.names]
        elif isinstance(x, ast.ImportFrom):
            b = x.module or ""
            if x.level:
                p = pkg.split(".")
                b = ".".join(p[: len(p) - x.level + 1] + ([b] if b else []))
            c = [b] + [f"{b}.{a.name}" for a in x.names]
        elif (
            isinstance(x, ast.Constant)
            and isinstance(x.value, str)
            and x.value in mod
            and "." in x.value
        ):
            c = [x.value]  # import_module("...")
        for d in c:
            while d:
                if d in mod:
                    yield d
                d = d.rpartition(".")[0]


seen, cola, imp = set(), list(roots), defaultdict(set)
while cola:
    n = cola.pop()
    if n in seen:
        continue
    seen.add(n)
    for d in set(deps(n)) - {n}:
        imp[d].add(n)
        cola.append(d)
# imp solo cuenta importadores alcanzables
RAMA = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.ExceptHandler,
    ast.IfExp,
    ast.comprehension,
    ast.Assert,
    ast.match_case,
)


def cc(f):
    return (
        1
        + sum(isinstance(x, RAMA) for x in ast.walk(f))
        + sum(len(x.values) - 1 for x in ast.walk(f) if isinstance(x, ast.BoolOp))
    )


def cod(src, t):
    doc = set()
    for x in ast.walk(t):
        if (
            isinstance(x, (ast.Module, ast.ClassDef, *FUN))
            and x.body
            and isinstance(x.body[0], ast.Expr)
            and isinstance(getattr(x.body[0], "value", None), ast.Constant)
            and isinstance(x.body[0].value.value, str)
        ):
            doc |= set(range(x.body[0].lineno, x.body[0].end_lineno + 1))
    s = set()
    for k in tokenize.generate_tokens(io.StringIO(src).readline):
        if k.type not in (
            tokenize.COMMENT,
            tokenize.NL,
            tokenize.NEWLINE,
            tokenize.INDENT,
            tokenize.DEDENT,
            tokenize.ENDMARKER,
        ):
            s |= set(range(k.start[0], k.end[0] + 1))
    return len(s - doc)


fecha = git("log", "-1", "--format=%cI", "HEAD").strip()

desde = (dt.datetime.fromisoformat(fecha) - dt.timedelta(days=dias)).isoformat()
commits, cur = [], None
for linea in git(
    "log", "--no-merges", f"--since={desde}", "--format=@%h%x09%s", "--numstat", "--no-renames"
).splitlines():
    if linea.startswith("@"):
        h, s = linea[1:].split("\t", 1)
        cur = (s, {})
        commits.append(cur)
    elif linea:
        a, b, p = linea.split("\t")
        cur[1][p] = 0 if a == "-" else int(a) + int(b)
nc, fx, ch, co = Counter(), Counter(), Counter(), defaultdict(Counter)
for s, fs in commits:
    fix = bool(re.match(r"(fix|revert)\b", s, re.I))
    for p, k in fs.items():
        nc[p] += 1
        fx[p] += fix
        ch[p] += k
# por PR: primer padre de main, merges
prs, cur = [], None
for linea in git(
    "log",
    "--merges",
    "--first-parent",
    "-m",
    f"--since={desde}",
    "--format=@%h",
    "--name-only",
    "--no-renames",
    "origin/main",
).splitlines():
    if linea.startswith("@"):
        cur = set()
        prs.append(cur)
    elif linea:
        cur.add(linea)
prn = defaultdict(list)
for fs in prs:
    py = [p for p in fs if p.endswith(".py")]
    for p in py:
        prn[p].append(len(py))
        for q in py:
            if q != p:
                co[p][q] += 1
rows = []
for n in seen:
    f = mod[n]
    src = (repo / f).read_text()
    t = tree(n)
    fs = [x for x in ast.walk(t) if isinstance(x, FUN)]
    cl = [x for x in ast.walk(t) if isinstance(x, ast.ClassDef)]
    big = max(cl, key=lambda c: c.end_lineno - c.lineno, default=None)
    ccs = [cc(x) for x in fs]
    L = len(src.splitlines())
    top = next(
        (
            (q, k)
            for q, k in sorted(co[f].items(), key=lambda i: (-i[1], i[0]))
            if "test" not in Path(q).name
        ),
        ("", 0),
    )
    rows.append(
        dict(
            archivo=f,
            lineas=L,
            lineas_codigo=cod(src, t),
            funciones=len(fs),
            clase_mayor=big.name if big else "",
            lineas_clase_mayor=big.end_lineno - big.lineno + 1 if big else 0,
            complejidad_max=max(ccs, default=0),
            funciones_complejidad_mayor_15=sum(c > 15 for c in ccs),
            importado_por=len(imp[n]),
            commits=nc[f],
            pct_commits_fix=round(100 * fx[f] / nc[f]) if nc[f] else "",
            lineas_cambiadas=ch[f],
            prs=len(prn[f]),
            mediana_py_por_pr=statistics.median(prn[f]) if prn[f] else "",
            cambia_junto_a=top[0],
            pct_prs_juntos=round(100 * top[1] / len(prn[f])) if prn[f] and top[1] else "",
            enredo=L * nc[f],
        )
    )
rows.sort(key=lambda r: (-r["enredo"], r["archivo"]))
tot = sum(r["enredo"] for r in rows)
for i, r in enumerate(rows, 1):
    r["puesto"] = i
    r["pct_enredo_total"] = round(100 * r["enredo"] / tot, 1)
with open(out, "w", newline="") as g:
    w = csv.DictWriter(g, ["puesto", *[k for k in rows[0] if k != "puesto"]], lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
print(
    "pct fix global",
    round(100 * sum(bool(re.match(r"(fix|revert)\b", s, re.I)) for s, _ in commits) / len(commits)),
    "archivos con commits",
    sum(r["commits"] > 0 for r in rows),
)
print("raices", len(roots), sorted(roots))
print(
    "modulos",
    len(mod),
    "alcanzables",
    len(seen),
    "lineas",
    sum(r["lineas"] for r in rows),
    "commits",
    len(commits),
    "prs",
    len(prs),
    "desde",
    desde,
)
