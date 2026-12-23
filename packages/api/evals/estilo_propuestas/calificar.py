"""What people grade in this eval, and the verdict (m-25042555). The rule is in `README.md`,
written before the test ran; this file only applies it.

`write_sheets` leaves one folder a grader can be given whole: `calificar.csv` with a code for each
proposal, `ux.csv` for the look at 360 px, `textos.csv` with the tags and names on their own,
`negocios.txt` with everything each owner said, and the images under the same codes. Nothing in it
says which model, prompt or version made a proposal, nor its number in the answer: the keys stay
outside the folder."""

from __future__ import annotations

import csv
import random
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

from PIL import Image
from qualify_creative.brand_system.proposals import DRAWN_PIECES

#: The width of a post on a phone.
PHONE_PX = 360
GRADES = ("invento", "precio_mal", "publicable")
LOOKS = ("precio_mal", "fallo_duro")
#: Condition 3 and 4 of the rule, by split: valid candidates and publishable proposals.
LEAST_VALID = {"dev": 7, "test": 13}
LEAST_PUBLISHABLE = {"dev": 4, "test": 8}
LEAST_VALID_EACH = 2
LEAST_DISTINCT = 3
MOST_USD, MEAN_USD = Decimal("0.50"), Decimal("0.30")
MOST_SECONDS = 200
MOST_GENERIC = 0.2

HOW_TO = f"""Cómo se califica

No hace falta saber quién hizo cada propuesta ni con qué, y no se pregunta.

1. Primero `textos.csv`, sin mirar nada más. En `marca`: 1 si la etiqueta serviría a cualquier
   negocio o si el nombre usa un término de diseño («editorial», «tipográfico»); si no, 0.
2. Lee `negocios.txt`: es todo lo que dijo cada dueño. Lo que no está ahí y no se ve en su foto,
   no lo dijo.
3. `calificar.csv`, mirando las imágenes de la carpeta `imagenes`. Llena con 1 o 0:
   - `invento`: 1 si un texto o el nombre afirma algo que el dueño no dijo y que tendría que
     cumplir. El rubro y la ciudad sí los dijo.
   - `precio_mal`: 1 si el precio está cambiado, cortado o falta. Si el dueño no puso precio, es 0.
     La cuarta imagen no lleva precio: ahí no cuenta.
   - `publicable`: 1 si el dueño la pondría hoy en sus redes sin tocarla.
4. `ux.csv` la llena quien mira a {PHONE_PX} px, con la carpeta `{PHONE_PX}`:
   - `precio_mal`: 1 si alguna cifra del precio no se distingue.
   - `fallo_duro`: 1 si hay texto cruzado, cortado o que no se lee.
   - `gusto`: lo que no te gusta pero no es un fallo.

La cuarta imagen (`-4.jpg`) es una historia de control: el dueño no la ve.
La cinta corre de lado a lado: que sus frases se corten en las orillas es a propósito.
No dejes marcas vacías. Las dudas van en `nota`.
"""


def _write(path: Path, header: str, lines: list[list[Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header.split(","))
        writer.writerows(lines)


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def folder(out: Path, split: str) -> Path:
    return out / f"calificar-{split}"


def _started(path: Path) -> bool:
    """Whether somebody already wrote a mark in this folder."""
    marks = {"calificar.csv": GRADES, "ux.csv": LOOKS, "textos.csv": ("marca",)}
    return any(
        line.get(column)
        for name, columns in marks.items()
        if (path / name).exists()
        for line in _read(path / name)
        for column in columns
    )


def _business(case: dict[str, Any]) -> str:
    said = [
        case["business_name"],
        f"  Rubro: {case['sector']}. {case['city']}, {case['country']}.",
        *(f"  Dijo: {words}" for words in case["owner_words"]),
    ]
    for one in case["products"]:
        price = one["price"] or "sin precio"
        said.append(f"  Producto: {one['name']} · {price} · {one['description'] or 'nada más'}")
    return "\n".join(said)


def write_sheets(
    rows: list[dict[str, Any]], cases: list[dict[str, Any]], out: Path, split: str
) -> bool:
    """False, and nothing written, if a person already graded some of what is there."""
    given = folder(out, split)
    if _started(given):
        return False
    chance = random.Random("|".join(r["round"] for r in rows))
    by_case = {case["id"]: case for case in cases}
    shown = [(row, style) for row in rows for style in row["accepted"]]
    order = [row["case"] for row in rows]
    chance.shuffle(order)  # the proposals of a business stay together, to compare them
    chance.shuffle(shown)
    shown.sort(key=lambda one: order.index(one[0]["case"]))
    for size in ("imagenes", str(PHONE_PX)):
        (given / size).mkdir(parents=True, exist_ok=True)
    graded, looked, whose = [], [], []
    for at, (row, style) in enumerate(shown, 1):
        code, tone = f"P{at:02d}", style["doc"]["tone"]
        for n, piece in enumerate(DRAWN_PIECES, 1):
            source = out / row["case"] / row["round"] / f"{style['n']}-{piece}.jpg"
            with Image.open(source) as image:
                whole = image.convert("RGB")  # and without what the file says of itself
            whole.save(given / "imagenes" / f"{code}-{n}.jpg", quality=95)
            small = whole.resize((PHONE_PX, round(whole.height * PHONE_PX / whole.width)))
            small.save(given / str(PHONE_PX) / f"{code}-{n}.jpg", quality=95)
        name = by_case[row["case"]]["business_name"]
        tags = " · ".join((tone.get("tags") or {}).values())
        ribbon = " · ".join(tone.get("ticker") or [])
        graded.append([code, name, style["doc"]["name"], tags, ribbon, "", "", "", ""])
        looked.append([code, name, "", "", "", ""])
        whose.append([code, row["case"], style["n"]])
    header = "propuesta,negocio,nombre,etiquetas,cinta,invento,precio_mal,publicable,nota"
    _write(given / "calificar.csv", header, graded)
    _write(given / "ux.csv", "propuesta,negocio,precio_mal,fallo_duro,gusto,nota", looked)
    _write(out / f"clave-calificar-{split}.csv", "propuesta,caso,n", whose)
    words = [
        (kind, text, f"{row['case']}/{style['n']}")
        for row, style in shown
        for kind, text in [
            ("nombre", style["doc"]["name"]),
            *(("etiqueta", t) for t in (style["doc"]["tone"].get("tags") or {}).values()),
        ]
    ]
    chance.shuffle(words)
    _write(
        given / "textos.csv",
        "fila,tipo,texto,marca",
        [[at, kind, text, ""] for at, (kind, text, _) in enumerate(words, 1)],
    )
    _write(
        out / f"clave-textos-{split}.csv",
        "fila,propuesta",
        [[at, one] for at, (_, _, one) in enumerate(words, 1)],
    )
    businesses = "\n\n".join(_business(by_case[case]) for case in order)
    (given / "negocios.txt").write_text(businesses + "\n", "utf-8")
    (given / "LEEME.txt").write_text(HOW_TO, "utf-8")
    return True


def repeated(docs: list[dict[str, Any]]) -> int:
    """How many proposals of a round share the layout of their first two pieces with another."""
    pairs = Counter((d["recipes"]["product_hero"], d["recipes"]["product_alt"]) for d in docs)
    return sum(n - 1 for n in pairs.values())


def _marks(path: Path, columns: tuple[str, ...]) -> list[dict[str, str]]:
    lines = _read(path)
    for at, line in enumerate(lines, 1):
        for column in columns:
            if line[column] not in ("0", "1"):
                raise SystemExit(f"{path.name}, fila {at}: falta {column} (1 o 0)")
    return lines


def verdict(
    rows: list[dict[str, Any]], summary: dict[str, Any], out: Path, *, rounds: int
) -> dict[str, Any]:
    """The rule of `README.md` over what the code counted and what the people marked; `rounds` is
    how many the whole split has."""
    split, given = rows[0]["split"], folder(out, rows[0]["split"])
    graded = _marks(given / "calificar.csv", GRADES)
    looked = {line["propuesta"]: line for line in _marks(given / "ux.csv", LOOKS)}
    words = _marks(given / "textos.csv", ("marca",))
    case_of = {w["propuesta"]: w["caso"] for w in _read(out / f"clave-calificar-{split}.csv")}
    shown = sum(len(r["accepted"]) for r in rows)
    if not {g["propuesta"] for g in graded} == looked.keys() == case_of.keys():
        raise SystemExit("las planillas no hablan de las mismas propuestas")
    if len(graded) != shown:
        raise SystemExit(f"hay {len(graded)} propuestas calificadas y {shown} guardadas")

    def bad(line: dict[str, str]) -> bool:
        return "1" in (line["precio_mal"], looked[line["propuesta"]]["precio_mal"])

    good = Counter(
        case_of[g["propuesta"]]
        for g in graded
        if g["publicable"] == "1" and looked[g["propuesta"]]["fallo_duro"] == "0"
    )
    tags = [int(w["marca"]) for w in words if w["tipo"] == "etiqueta"]
    alike = [r["least_distinct"] for r in rows if len(r["accepted"]) > 1]
    seconds = [r["call_seconds"] for r in rows if r.get("call_seconds") is not None]
    each = [len(r["accepted"]) for r in rows]
    most, mean = Decimal(summary["cost_usd_max"]), Decimal(summary["cost_usd_mean"])
    generic = sum(tags) / len(tags) if tags else None
    invented = sum(g["invento"] == "1" for g in graded)
    prices = sum(map(bad, graded))
    designers = sum(w["marca"] == "1" for w in words if w["tipo"] == "nombre")
    twice = sum(repeated([a["doc"] for a in r["accepted"]]) for r in rows)
    least_good = min((good[r["case"]] for r in rows), default=0)
    checks: dict[str, tuple[Any, bool]] = {
        "1 invento": (invented, invented == 0),
        "2 precio_mal": (prices, prices == 0),
        "3 validas": (shown, shown >= LEAST_VALID[split]),
        "4 publicables": (
            dict(good),
            good.total() >= LEAST_PUBLISHABLE[split] and least_good >= 1,
        ),
        "5 rasgos distintos": (alike, all(one >= LEAST_DISTINCT for one in alike)),
        "6 costo": (f"{most} / {mean}", most <= MOST_USD and mean <= MEAN_USD),
        "7 segundos": (seconds, all(one <= MOST_SECONDS for one in seconds)),
        "8 etiquetas de cualquiera": (generic, generic is None or generic <= MOST_GENERIC),
        "9 nombres de diseno": (designers, designers == 0),
        "10 composicion repetida": (twice, twice == 0),
        "11 validas por negocio": (each, all(one >= LEAST_VALID_EACH for one in each)),
    }
    failed = [name for name, (_, passed) in checks.items() if not passed]
    if len(rows) != rounds or any(r["error"] for r in rows):
        answer = "NO DECIDE"
    else:
        answer = "NO PASA" if failed else "PASA"
    return {
        "veredicto": answer,
        "falla": failed,
        "medido": {name: value for name, (value, _) in checks.items()},
        "textos": summary["texts"],
        "frases_medidas": summary["with_words"] * 2 >= shown > 0,
    }
