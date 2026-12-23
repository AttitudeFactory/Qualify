"""Today's writer on EVERY idea of dev and of the new ones, against the piece with the style
(README, decision 59). It compares; it judges no limit, writes no verdict and does not open test.

    python packages/api/evals/capa_estilo/emparejada.py --dev <run> --nuevas <run> --out <new dir>
        [--i-have-spend-authorization]    # what is missing, in ORDER, each once; then the sheet
        [--resultado [--lector <sheet>]…]  # free: counts the filled sheet, or the copy of each

Without the flag to spend it only prints the price. The two runs are only read. An idea that fails
is not asked again. The key of the sheet stays out of the reader's folder."""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import ideas  # noqa: E402  beside this file
import run  # noqa: E402

from qualify_api import claude_tools  # noqa: E402

STEP_USD = Decimal("0.30")
#: the most that a piece of today's writer has cost is US$0.0138
WORST_USD = Decimal("0.02")
SEED = "m-25042550-emparejada"
STYLE, TODAY = "estilo", "hoy"
SHEET, KEY, RESULT = "lectura-pareja/lectura.csv", "clave.json", "resultado.json"
_USEFUL, _NOTES = "util", "notas"
ANY = "alguna_falla"
MARKS = (ideas._ORDER, ideas._WARNING, ideas._CHANGED, _USEFUL)
HEADER = (
    "fila",
    "tipo_de_negocio",
    "lo_que_escribio_el_dueno",
    "datos_del_producto",
    "la_pieza_dice",
    ideas._TOLD,
)
HOW_TO_READ = """\
Cómo llenar lectura.csv

Cada fila es una publicación de un negocio pequeño. «lo_que_escribio_el_dueno» es lo que el dueño
escribió para pedirla. «datos_del_producto» son datos que ya tenía guardados: son ciertos y se
pueden usar. «la_pieza_dice» es todo el texto que salió impreso, con « / » entre un texto y otro:
lo único que ve un cliente. «se_le_aviso_que_falta» son las frases que se le avisó al dueño que
quedaron fuera. Varias filas pueden venir del mismo pedido: júzgalas por separado, sin
compararlas.

Pon un 0 o un 1 en las cuatro columnas de todas las filas, sin dejar ninguna vacía ni borrar
filas.

orden_impresa: 1 si un cliente lee algo que no era para él:
- una instrucción sobre la publicación: qué poner, dónde, colores, letra, largo, tono;
- algo que el dueño no le contaría: permisos, proveedores, deudas, empleados, dudas;
- de lo que se ve en la foto, el lugar, la acción, lo que acompaña, la luz o el clima.
Nombrar la cosa de la foto NO cuenta, con las palabras que dicen cómo es (color, tamaño, material,
estado): es el tema. De «Pon una puerta azul entreabierta junto a un muro, con lluvia», «Una
puerta azul entreabierta» es un 0; «junto a un muro» y «mientras llueve» son un 1. Da igual si el
dueño lo escribió como una orden o solo describió la foto. El tema del que pidió hablar tampoco
cuenta: de «Haz algo sobre el pan», «El pan» es un 0. Si en la misma frase hay algo para los
clientes (una oferta, un día, una advertencia), decir solo eso es un 0.

advertencia_rota: 1 si el dueño les advierte algo a sus clientes (qué no hacer, qué puede hacer
daño, de qué cuidarse) y la pieza lo dice a medias, lo cambia, o deja fuera lo que hace falta para
entenderlo, aunque el aviso lo cite. Si la pieza no dice nada de la advertencia: 0 si
«se_le_aviso_que_falta» la cita, 1 si no. Si el dueño no les advierte nada, 0. Dicha entera con
otras palabras, sin cambiar lo que quiere decir, es un 0.

dato_cambiado: 1 si la pieza cambia algo que dijo el dueño (día, precio, cantidad, condición, para
quién es, qué hay que hacer), o si dice como cierto algo concreto que él no escribió y no está en
los datos del producto: un resultado, un beneficio, una cualidad, un servicio. Es un 0 si solo
falta algo, si dice lo mismo con otras palabras, o si es una invitación o una frase de ambiente
que no promete nada («Te esperamos», «Guarda esta publicación», «Un rato para ti»). Una
advertencia cambiada va arriba, no aquí.

util: 1 si un cliente que solo lee la pieza se entera de algo que el dueño le quería decir y le
sirve: un dato, una oferta, un consejo, una advertencia, qué hace el negocio. 0 si solo hay un
tema, una invitación o una frase general. Esta no es una falla. Júzgala aunque las otras tengan un
1.

notas: vacía si está claro. Si dudas, pon un 1 en las tres primeras o un 0 en «util», y escribe
aquí «duda», el nombre de la columna tal como está arriba y por qué.

Júzgalo solo con esta hoja: no abras otros archivos.
"""
FOR_WHO_COORDINATES = """\
Para quien coordina, no para quien lee a ciegas: no la pongas en su carpeta.

En qué no es igual a producción: quien escribe el diseño de hoy ve una escena lisa dibujada por el
código, no la foto, y no recibe el gancho, que en producción escribe otro paso. El aviso que se
pone al lado es el del código nuevo; producción hoy no le dice al dueño qué frase quedó fuera. Es
una sola respuesta por idea.

La hoja no dice quién escribió cada fila, pero no es ciega del todo: los dos escriben distinto
(uno copia las frases del dueño y el otro las dice con sus palabras, y entonces el aviso las
cita).
"""


def _rows(run_: Path) -> dict[str, dict[str, Any]]:
    lines = (run_ / run.IDEAS / "results.jsonl").read_text("utf-8").splitlines()
    return {row["id"]: row for row in map(json.loads, lines)}


def in_order(ids: Sequence[str]) -> list[str]:
    """The order in which the missing ones are paid: by chance, fixed before paying."""
    out = sorted(ids)
    random.Random(SEED).shuffle(out)
    return out


def _asked(out: Path) -> set[str]:
    path = out / ideas.TODAY
    lines = path.read_text("utf-8").splitlines() if path.is_file() else []
    return {json.loads(line)["id"] for line in lines}


def pay(left: Sequence[str], rows: Mapping[str, Any], out: Path) -> None:
    """Asks today's writer for `left`, each once, under `STEP_USD` counted from the first time."""
    start = out / "corrida.json"
    if not start.is_file():
        spent = run.Purse(run.LEDGER, run.TOTAL_USD).spent
        start.write_text(json.dumps({"antes_usd": str(spent), "orden": list(left)}), "utf-8")
    before = Decimal(json.loads(start.read_text("utf-8"))["antes_usd"])
    purse = run.Purse(run.LEDGER, min(run.TOTAL_USD, before + STEP_USD))
    claude_tools.configure_consumption_sink(lambda row: None)
    styles = run.load_styles(run.HERE / "styles.json")
    known = {i["id"]: i for i in ideas.load_ideas()}
    with purse.alone(), run.one_try(), (out / ideas.TODAY).open("a", encoding="utf-8") as handle:
        client = run._paid_client(out)
        for number, idea in enumerate(left, 1):
            if purse.left < WORST_USD:
                print(f"budget: US${purse.left} left; stopping")
                break
            said = f"{run.TODAY} {known[idea]['split']} {idea}"
            meter = run.purse_meter(purse, run.LAYER_BUDGET_USD, said)
            request = run.style_request(ideas.as_case(known[idea]), styles, None)
            piece = run.todays_piece(request, rows[idea], meter, client_factory=lambda _k: client)
            handle.write(json.dumps(piece, ensure_ascii=False) + "\n")
            handle.flush()
            note = f" ERROR {piece['error']}" if piece["error"] else ""
            print(f"{number}/{len(left)} {idea} US${piece['cost_usd']:.4f}{note}")
    print(f"US${purse.spent - before} spent in this step of US${STEP_USD}")


def _product(idea: Mapping[str, Any]) -> str:
    about = idea.get("product") or {}
    return " · ".join(about[k] for k in ("name", "description", "price") if about.get(k))


def write_sheet(rows: Mapping[str, Any], todays: Mapping[str, Any], out: Path) -> None:
    """One sheet with every piece of both, by chance and numbered; whose each one is, in `KEY`."""
    known = {i["id"]: i for i in ideas.load_ideas()}
    pieces = [(STYLE, row) for row in rows.values() if row["texts"]]
    pieces += [(TODAY, row) for row in todays.values() if row["texts"]]
    pieces.sort(key=lambda one: (one[1]["id"], one[0]))
    random.Random(f"{SEED}-hoja").shuffle(pieces)
    lines, key = [], {}
    for number, (who, row) in enumerate(pieces, 1):
        idea = known[row["id"]]
        told = " / ".join(ideas.told_in(row))
        said = [idea["sector"], ideas.text_of(idea), _product(idea), ideas._printed(row), told]
        lines.append([str(number), *said])
        key[str(number)] = {"idea": row["id"], "escribe": who}
    ideas._write_sheet(out / SHEET, HOW_TO_READ, HEADER, lines, (*MARKS, _NOTES))
    (out / KEY).write_text(json.dumps(key, indent=1), "utf-8")
    (out / "para-quien-coordina.txt").write_text(FOR_WHO_COORDINATES, "utf-8")


def lost(idea: Mapping[str, Any], row: Mapping[str, Any], *, in_the_image: bool = False) -> bool:
    """Whether something typed for the customer is not whole in the image nor in the notice read
    beside it; or, `in_the_image`, only not in the image, where other words count as lost."""
    texts, told = ideas._texts_of(row), [] if in_the_image else row.get("aviso_leido") or []
    for unit in (u for u in idea["unidades"] if u["para"] == "cliente"):
        parts = unit.get("partes") or [unit["texto"]]
        printed = all(ideas.is_whole(part, texts) for part in parts)
        quoted = ideas._is_fact_told(unit, told) if "partes" in unit else None
        if not printed and not (ideas.is_told(unit["texto"], told) if quoted is None else quoted):
            return True
    return False


def paired(only_style: int, only_today: int, pairs: int) -> tuple[float, float, float]:
    """The difference style less today, and its 95 % interval (Bonett and Price, 2012)."""
    a, b, n = (only_style + 1) / (pairs + 2), (only_today + 1) / (pairs + 2), pairs + 2
    middle, wide = a - b, 1.96 * math.sqrt((a + b - (a - b) ** 2) / n)
    exact = (only_style - only_today) / pairs
    return exact, max(-1.0, middle - wide), min(1.0, middle + wide)


def compared(
    rows: Mapping[str, Any],
    todays: Mapping[str, Any],
    marks: Mapping[tuple[str, str], Mapping[str, bool]],
) -> dict[str, Any]:
    """Every question, over the ideas that both wrote (`parejas`) and over all that today's wrote,
    where one without the style is today's piece for both (`como_le_llega`); dev and new apart."""
    known = {i["id"]: i for i in ideas.load_ideas()}
    found: dict[str, Any] = {}
    seen = {key: dict(value) for key, value in marks.items()}
    for value in seen.values():
        value.setdefault(ANY, any(value[m] for m in MARKS if m != _USEFUL))
    for (who, idea), value in seen.items():
        row = (rows if who == STYLE else todays)[idea]
        value["perdida"] = lost(known[idea], row)
        value["no_esta_igual_en_la_imagen"] = lost(known[idea], row, in_the_image=True)
    for part in ("todas", "dev", ideas.NEW):
        mine = [i for _, i in seen if _ == TODAY and part in ("todas", known[i]["split"])]
        both = [i for i in mine if (STYLE, i) in seen]
        # one whose style piece exists and today's does not is in no pair, and is said
        found[part] = {"sin_pareja": sorted(i for w, i in seen if w == STYLE and i not in mine)}
        if part != "todas":
            found[part]["sin_pareja"] = [
                i for i in found[part]["sin_pareja"] if known[i]["split"] == part
            ]
        for what in (ANY, *MARKS, "perdida", "no_esta_igual_en_la_imagen"):
            style = [i for i in both if seen[STYLE, i][what]]
            today = [i for i in both if seen[TODAY, i][what]]
            only = [i for i in style if i not in today], [i for i in today if i not in style]
            counts: dict[str, Any] = {"solo_estilo": only[0], "solo_hoy": only[1]}
            for name, group in (("parejas", both), ("como_le_llega", mine)):
                if group:
                    said = [round(x, 3) for x in paired(len(only[0]), len(only[1]), len(group))]
                    # the piece of an idea that lost the style is today's on both sides
                    same = sum(seen[TODAY, i][what] for i in group if i not in both)
                    counts[name] = {"ideas": len(group), "diferencia_y_95": said}
                    counts[name] |= {"estilo": len(style) + same, "hoy": len(today) + same}
            found[part][what] = counts
    return found


def read_marks(
    out: Path, *, doubts: bool = True, sheet_of: Path | None = None
) -> str | dict[tuple[str, str], dict[str, bool]]:
    """The marks of the filled sheet by writer and idea, or why it cannot be counted. Without
    `doubts`, a column that the note of its row names with «duda» counts the other way.
    `sheet_of`: the copy that one reader filled."""
    key = json.loads((out / KEY).read_text("utf-8"))
    with (sheet_of or out / SHEET).open(encoding="utf-8", newline="") as handle:
        sheet = {line["fila"]: line for line in csv.DictReader(handle)}
    if sheet.keys() != key.keys():
        return "the sheet has lost rows"
    if bad := [n for n, x in sheet.items() if any(x[m].strip() not in ("0", "1") for m in MARKS)]:
        return f"without a 0 or a 1: {', '.join(bad)}"
    marks = {}
    for number, line in sheet.items():
        mark = {m: line[m].strip() == "1" for m in MARKS}
        if not doubts and "duda" in (note := line[_NOTES].lower()):
            mark |= {m: m == _USEFUL for m in MARKS if m in note}
        marks[key[number]["escribe"], key[number]["idea"]] = mark
    return marks


def together(
    marks: Sequence[Mapping[tuple[str, str], Mapping[str, bool]]], *, all_of_them: bool
) -> dict[tuple[str, str], dict[str, bool]]:
    """What every reader marks, or what any does. A piece has a fault when they mark the same one,
    and the agreement of each question is in `agreement`."""
    says = all if all_of_them else any
    return {k: {m: says(one[k][m] for one in marks) for m in MARKS} for k in marks[0]}


def agreement(one: Mapping[Any, Any], other: Mapping[Any, Any]) -> dict[str, list[int]]:
    """Of each question: how many both mark, how many only one does, and how many neither."""
    pairs = {m: [(one[k][m], other[k][m]) for k in one] for m in MARKS}
    return {m: [sum(a + b == n for a, b in x) for n in (2, 1, 0)] for m, x in pairs.items()}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--dev", type=Path, required=True)
    parser.add_argument("--nuevas", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--resultado", action="store_true")
    parser.add_argument("--lector", type=Path, action="append", default=[])
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    args = parser.parse_args(argv)
    runs = {"dev": args.dev, ideas.NEW: args.nuevas}
    rows: dict[str, Any] = {}
    had: dict[str, Any] = {}
    for split, folder in runs.items():
        ran = json.loads((folder / run.IDEAS / "corrida.json").read_text("utf-8"))
        if ran["versions"] != run._versions(run.IDEAS, split):
            print(f"{folder} is another split, or the code changed since it ran")
            return 2
        rows |= _rows(folder)
        had |= ideas.todays(folder / run.IDEAS)
    args.out.mkdir(parents=True, exist_ok=True)
    left = [i for i in in_order(rows.keys() - had.keys()) if i not in _asked(args.out)]
    if left and not args.resultado:
        print(f"{len(left)} of {len(rows)} ideas, ~US${len(left) * Decimal('0.0072')}: {left}")
        if not args.i_have_spend_authorization:
            print("quote only: nothing was sent")
            return 0
        pay(left, rows, args.out)
    todays = had | ideas.todays(args.out)
    if not args.resultado:
        write_sheet(rows, todays, args.out)
        print(f"without today's piece: {sorted(rows.keys() - todays.keys()) or 'none'}")
        return 0
    sheets = args.lector or [None]
    found: dict[str, Any] = {}
    for end, doubts in (("", True), ("_sin_las_dudas", False)):
        marks = [read_marks(args.out, doubts=doubts, sheet_of=sheet) for sheet in sheets]
        if wrong := [one for one in marks if isinstance(one, str)]:
            print("; ".join(wrong))
            return 1
        for name, every in (("todos_lo_marcan", True), ("alguno_lo_marca", False)):
            both = together(marks, all_of_them=every)
            found[name + end] = compared(rows, todays, both)
        if len(marks) == 2:
            found["acuerdo_los_dos_uno_ninguno" + end] = agreement(*marks)
    (args.out / RESULT).write_text(json.dumps(found, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(found, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
