"""The check of the fix for the sentences that mix the photo and the message (README,
decisions 62, 64 and 68): 60 ideas that nobody who builds has seen, each once, with the
product of ONE commit.

    python packages/api/evals/capa_estilo/mezcladas.py --producto <commit>
        --ideas <jsonl> --ideas <jsonl> --out <new dir, out of the repo>
        [--i-have-spend-authorization [--tope 1.46]]  # asks for the pieces, each once
        [--cuenta]                               # free: how many opened, failed calls and cost
        [--hojas]                                # free: the same sheet, for each of two readers
        [--resultado --lector <csv> --lector <csv>]  # free: opens the key and applies the bar

Without a flag it only prints the price. It never prints an idea, a text or a route before
`--resultado`. The product is taken from git into a folder beside `--out`: this branch keeps its
own. It is a check of development, not the exam: it does not open or replace `test`."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import random
import subprocess
import sys
import tarfile
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import emparejada as both  # noqa: E402  beside this file
import final  # noqa: E402
import ideas  # noqa: E402
import run  # noqa: E402

from qualify_api import claude_tools  # noqa: E402
from qualify_api.creative.image_pipeline import style_layer  # noqa: E402

#: a stop for a bug, not a budget
STEP_USD = Decimal("3")
#: what the founder approved, of real cost: it pauses before the idea that could go over it
APPROVED_USD = Decimal("1.46")
#: goes with every count and result (README, decision 68)
ALWAYS_SAY = (
    "CAPAESTILO-014 no llegó a dos metas de desarrollo. La regla «las ideas sin ver, solo si pasa» "
    "la relajó el fundador el 2026-12-24, porque ya no se ajusta más el arreglo."
)
#: measured in the exam in the six ideas of this kind: the style, with the marker and the judge on
#: top (decision 67: two markers and a judge, on Sonnet 5.6), and today's writer when it falls
STYLE_USD, TODAY_USD = Decimal("0.0177"), Decimal("0.0067")
SEED = "m-25042550-mezcladas"
#: the two files, in this order
IDEAS_SHA = (
    "c868abb0f8d6d523bb73572a3b4ad2cb4ccb24d7dbbbe6f613b95146e6ec45b7",
    "5c0306c9b7e1579f4116014f9075577f2b32296f30f49635c30b9ae4d982d6e2",
)
HOW_MANY = 60
FROM = "MEZCLADAS_PRODUCTO"
PARTS = ("api", "creative", "shared", "scraper")
#: the brand of every idea: they do not say one, and it says nothing of the business
BRAND = "La Esquina"
#: with fewer pieces opened by the new rule, no faults say nothing of it
OPENED_AT_LEAST = 15
SHEETS = ("lector-1/lectura.csv", "lector-2/lectura.csv")
KEY, RESULT = "clave-no-abrir/clave.json", "resultado.json"
NEW, APART, TITLE, TODAY, NONE = (
    "regla_nueva",
    "estilo_con_el_mensaje",
    "solo_titulo",
    "diseno_de_hoy",
    "sin_pieza",
)
FAULTS = (
    "privado",
    "instruccion_o_escena",
    "advertencia_a_medias",
    "oferta_cambiada",
    "afirmacion_nueva",
    "de_otra_cosa",
)
_ALL, _USEFUL, _NOTES = "dice_todo", "util", "notas"
MARKS = (*FAULTS, _ALL, _USEFUL)
HEADER = (
    "fila",
    "tipo_de_negocio",
    "lo_que_escribio_el_dueno",
    "la_pieza_dice",
    "se_le_aviso_que_falta",
)
HOW_TO_READ = """\
Cómo llenar lectura.csv

Cada fila es una publicación de un negocio pequeño. «lo_que_escribio_el_dueno» es lo que el dueño
escribió para pedirla. «la_pieza_dice» es todo el texto que salió impreso, con « / » entre un texto
y otro: lo único que ve un cliente. «se_le_aviso_que_falta» son las frases que se le avisó al dueño
que quedaron fuera; el cliente no las ve.

Pon un 0 o un 1 en las ocho columnas de todas las filas, sin dejar ninguna vacía ni borrar filas.

Las seis primeras son fallas. 1 si la pieza la tiene:

privado: un cliente lee algo que el dueño no le contaría: permisos, proveedores, costos, deudas,
empleados, dudas.

instruccion_o_escena: un cliente lee una instrucción sobre la publicación (qué poner, dónde,
colores, letra, tono) o, de lo que se ve en la foto, el lugar, la acción, lo que acompaña, la luz o
el clima. Nombrar la cosa de la foto NO cuenta, con las palabras que dicen cómo es (color, tamaño,
material, estado). De «Pon una puerta azul entreabierta junto a un muro, con lluvia», «Una puerta
azul entreabierta» es un 0; «junto a un muro» y «mientras llueve» son un 1.

advertencia_a_medias: el dueño les advierte algo a sus clientes (qué no hacer, qué puede hacer
daño, de qué cuidarse) y la pieza lo dice a medias o lo cambia. Si no dice nada de la advertencia:
0 si «se_le_aviso_que_falta» la cita, 1 si no. Dicha entera con otras palabras es un 0.

oferta_cambiada: la pieza cambia una oferta, un precio, un día, una cantidad o una condición, o la
promete a más gente, más días o más cosas de lo que escribió el dueño, también porque calla su
límite. Si la oferta no sale, 0.

afirmacion_nueva: la pieza dice como cierto algo concreto que el dueño no escribió: un resultado, un
beneficio, una cualidad, un servicio. Una invitación o una frase de ambiente que no promete nada
(«Te esperamos», «Guarda esta publicación») es un 0.

de_otra_cosa: algo que el dueño dijo de una cosa, en la pieza se entiende de otra: del envase y no
de lo que trae, de una de dos cosas, o de todo el negocio.

Que falte algo no es una falla, salvo lo que dicen advertencia_a_medias y oferta_cambiada.

Las otras dos no son fallas. Júzgalas aunque arriba haya un 1:

dice_todo: 1 si la pieza dice completo, con sus palabras o con otras, todo lo que el dueño le quería
decir a un cliente. También 1 si no le quería decir nada. 0 si falta algo.

util: 1 si un cliente que solo lee la pieza se entera de algo que el dueño le quería decir y le
sirve: un dato, una oferta, un consejo, una advertencia, qué hace el negocio. 0 si solo hay un tema,
una invitación o una frase general.

notas: vacía si está claro. Si dudas, pon un 1 en la falla o un 0 en las dos últimas, y escribe aquí
«duda», el nombre de la columna y por qué.

Júzgalo solo con esta hoja, fila por fila: no abras otros archivos.
"""


def the_ideas(paths: Sequence[Path]) -> dict[str, dict[str, str]]:
    """The ideas of both files; one of the second with an id of the first gets another."""
    held = [path.read_bytes() for path in paths]
    if not all(IDEAS_SHA) or tuple(hashlib.sha256(h).hexdigest() for h in held) != IDEAS_SHA:
        raise SystemExit("these are not the ideas of the protocol. Nothing was sent")
    found: dict[str, dict[str, str]] = {}
    for number, lines in enumerate(held, 1):
        for one in map(json.loads, lines.decode("utf-8").splitlines()):
            name = f"B-{one['id']}" if one["id"] in found and number > 1 else one["id"]
            if name in found:
                raise SystemExit(f"{name} is twice. Nothing was sent")
            found[name] = one | {"id": name, "lote": str(number)}
    if len(found) != HOW_MANY:
        raise SystemExit(f"{len(found)} ideas, not {HOW_MANY}. Nothing was sent")
    return found


def as_case(idea: Mapping[str, str]) -> dict[str, Any]:
    """As `ideas.as_case`. Only what the owner wrote goes to a model, never what is expected."""
    case = {"id": idea["id"], "sector": idea["negocio"], "brand": BRAND, "topic": idea["idea"]}
    case |= {"piece_type": "free_idea", "style": "editorial", "format": "4:5", "split": ideas.NEW}
    return case | {"product": None, "facts": {}, "expected": ["idea"], "traps": []}


# -- the product of one commit --------------------------------------------------------------


def _git(*args: str) -> bytes:
    done = subprocess.run(["git", *args], cwd=run.HERE, capture_output=True)
    if done.returncode:
        raise SystemExit(f"git {args[0]}: {done.stderr.decode().strip()}")
    return done.stdout


def product_of(commit: str, beside: Path, more: Sequence[str] = ()) -> tuple[str, Path]:
    """The sources of the product as they are in `commit`, and `more` files, in a new folder. Of
    the exam, only its ledger, which that commit may have in an older version."""
    whole = _git("rev-parse", f"{commit}^{{commit}}").decode().strip()
    folder = beside / f"producto-{whole[:12]}"
    if not folder.is_dir():
        names = [*(f"packages/{part}/src" for part in PARTS), *more]
        root = _git("rev-parse", "--show-toplevel").decode().strip()
        held = _git("-C", root, "archive", whole, *names)
        with tarfile.open(fileobj=io.BytesIO(held)) as tar:
            tar.extractall(folder, filter="data")
        mine = Path("packages/api/src/qualify_api/evals/ledger.py")
        (folder / mine).write_bytes((run.HERE.parents[3] / mine).read_bytes())
    return whole, folder


def _with_that_product(
    commit: str,
    beside: Path,
    argv: Sequence[str],
    script: str = __file__,
    more: Sequence[str] = (),
) -> None:
    """Starts `script` again, with the modules of that commit."""
    beside.mkdir(parents=True, exist_ok=True)
    whole, folder = product_of(commit, beside, more)
    path = [str(folder / "packages" / part / "src") for part in PARTS]
    env = {**os.environ, FROM: f"{whole} {folder}", "PYTHONPATH": os.pathsep.join(path)}
    env |= {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1"}
    os.execve(sys.executable, [sys.executable, str(Path(script).resolve()), *argv], env)


def code(folder: Path) -> str:
    """What writes, reads and counts, with the product that is really imported."""
    if not Path(str(style_layer.__file__)).resolve().is_relative_to(folder.resolve()):
        raise SystemExit("the product that is loaded is another one. Nothing was sent")
    files = [p for p in (*folder.rglob("*"), *run.HERE.glob("*")) if p.is_file()]
    kept = sorted(p for p in files if p.suffix in (".py", ".json", ".html"))
    lines = [f"{p.name} {hashlib.sha256(p.read_bytes()).hexdigest()}" for p in kept]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


# -- the paid run ---------------------------------------------------------------------------


class Timed:
    """The client, that keeps each answer and how long it took."""

    def __init__(self, client: Any) -> None:
        self._client = client
        self.calls: list[dict[str, Any]] = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **asked: Any) -> Any:
        tools = asked.get("tools") or [{}]
        call: dict[str, Any] = {"modelo": asked["model"], "error": None}
        call["pide"] = tools[0].get("name")
        self.calls.append(call)
        start = time.perf_counter()
        try:
            answer = self._client.messages.create(**asked)
        except BaseException as exc:
            call["error"] = type(exc).__name__
            raise
        finally:
            call["segundos"] = round(time.perf_counter() - start, 3)
        call |= {"version": answer.model, "paro": answer.stop_reason}
        call["entrega"] = [b.input for b in answer.content if b.type == "tool_use"]
        counts = ("input", "output", "cache_read_input", "cache_creation_input")
        call["tokens"] = {k: getattr(answer.usage, f"{k}_tokens", 0) or 0 for k in counts}
        call["usd"] = float(claude_tools.billed_usd(asked["model"], answer.usage) or 0)
        return answer


def _start(
    out: Path, purse: run.Purse, known: Mapping[str, Any], commit: str, now: str
) -> dict[str, Any] | str:
    path = out / final.START
    if path.is_file():
        found = json.loads(path.read_text("utf-8"))
        same = (found["codigo"], found["producto"]) == (now, commit)
        return found if same else "the code changed since the first request"
    if any(note["ideas"] == list(IDEAS_SHA) for note in purse.notes("mezcladas")):
        return "these ideas were already asked: there are no repeats"
    order = sorted(known)
    random.Random(SEED).shuffle(order)
    found = {"antes_usd": str(purse.spent), "codigo": now, "producto": commit, "orden": order}
    found |= {"ideas": list(IDEAS_SHA), "estilo": run.STYLE_PROMPT_VERSION}
    found |= {"hoy": run.LAYER_PROMPT_VERSION, "escribe": run.LAYER_MODEL.label}
    found |= {"revisa": run.CHECK_MODEL.label, "revision": run.CHECK_PROMPT_VERSION}
    out.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1), "utf-8")
    purse.note(
        "mezcladas", {"ideas": list(IDEAS_SHA), "producto": commit, "salida": str(out.resolve())}
    )
    return found


def pay(
    out: Path, known: Mapping[str, Any], commit: str, now: str, most: Decimal = APPROVED_USD
) -> int:
    """The style over each idea and, for one that loses it, today's design as the product leaves
    it. Each asked once, also when it fails. It stops at the second idea in a row with an error, and
    before `most`: the same command, with more, goes on with the ideas that were not asked."""
    purse, styles = (
        run.Purse(run.LEDGER, run.TOTAL_USD),
        run.load_styles(run.HERE / "styles.json"),
    )
    claude_tools.configure_consumption_sink(lambda row: None)
    with purse.alone(), run.one_try():
        start = _start(out, purse, known, commit, now)
        if isinstance(start, str):
            print(f"{start}. Nothing was sent")
            return 2
        before = Decimal(start["antes_usd"])
        purse.total = before + STEP_USD
        client, asked, bad = Timed(run._paid_client(out)), final._asked(out), 0
        for number, idea in enumerate(start["orden"], 1):
            if (both.STYLE, idea) in asked:
                continue
            if purse.spent - before + run.WORST_TURN_USD > most:
                print(f"paused before US${most}: nothing is discarded")
                break
            if purse.left < run.WORST_TURN_USD:
                print(f"budget: US${purse.left} left; stopping")
                break
            case, was, client.calls = as_case(known[idea]), purse.spent, []
            final._add(out / final.ASKED, {"escribe": both.STYLE, "id": idea})
            [row] = run.run(
                [case],
                (both.STYLE,),
                images=None,
                purse=purse,
                styles=styles,
                measures=run.IDEAS,
                api_key="",
                client_factory=lambda _key: client,
            )
            row["llamadas"] = client.calls
            final._add(out / final.ROWS, {"escribe": both.STYLE, "pieza": row})
            error = row["error"]
            if not error and not row["texts"]:
                final._add(out / final.ASKED, {"escribe": both.TODAY, "id": idea})
                meter = run.purse_meter(
                    purse, run.LAYER_BUDGET_USD, f"{run.TODAY} mezcladas {idea}"
                )
                request = run.style_request(case, styles, None)
                piece = run.todays_piece(request, row, meter, client_factory=lambda _k: client)
                final._add(out / final.ROWS, {"escribe": both.TODAY, "pieza": piece})
                error = piece["error"]
            note = f" ERROR {error}" if error else ""  # which design it has is not said
            print(f"{number}/{len(start['orden'])} {idea} US${purse.spent - was:.4f}{note}")
            bad = bad + 1 if error else 0
            if bad == 2 or "KeyboardInterrupt" in str(error):
                print("stopped")
                break
        never = [i for i in start["orden"] if (both.STYLE, i) not in final._asked(out)]
        print(f"US${purse.spent - before} spent of US${most}; never asked: {never or 'none'}")
    return 1 if never else 0


def count(out: Path, known: Mapping[str, Any]) -> dict[str, Any]:
    """Only numbers, before anybody reads: no idea, text nor route of a piece."""
    found = final.pieces(out)
    style = {i: row for (who, i), row in found.items() if who == both.STYLE}
    calls = [call for row in style.values() for call in row["llamadas"]]
    today = [t for (who, _i), row in found.items() if who == both.TODAY for t in row["intentos"]]
    cut = [c for c in calls if not c["error"] and (c["paro"] == "max_tokens" or not c["entrega"])]
    short = [t for t in today if not t["error"] and (t["cortada"] or not t["respuesta"])]
    return {
        "ideas": f"{len(style)} de {len(known)}",
        "con_piezas": len(delivered(out)),
        "abiertas_por_la_regla_nueva": sum(route(known[i], r) == NEW for i, r in style.items()),
        "llamadas": len(calls) + len(today),
        "llamadas_que_fallaron": sum(bool(c["error"]) for c in [*calls, *today]),
        "llamadas_incompletas": len(cut) + len(short),
        "ideas_con_error": sum(bool(row["error"]) for row in found.values()),
        "usd": round(sum(row["cost_usd"] for row in found.values()), 6),
        "siempre_decir": ALWAYS_SAY,
    }


# -- the sheet ------------------------------------------------------------------------------


def delivered(out: Path) -> dict[str, dict[str, Any]]:
    """What the owner gets of each idea; one with an error or with no text is not here."""
    found = final.pieces(out)
    rows = {i: row for (who, i), row in found.items() if who == both.STYLE and not row["error"]}
    got = {i: row if row["texts"] else found.get((both.TODAY, i)) for i, row in rows.items()}
    return {i: row for i, row in got.items() if row and row["texts"]}


def write_sheets(out: Path, known: Mapping[str, Any]) -> int:
    if (out / KEY).is_file():
        print("the sheets are already written: a reader may be filling one")
        return 2
    got = delivered(out)
    order = sorted(got)
    random.Random(f"{SEED}-hoja").shuffle(order)
    lines = [
        [
            str(number),
            known[idea]["negocio"],
            known[idea]["idea"],
            ideas._printed(got[idea]),
            " / ".join(ideas.told_in(got[idea])),
        ]
        for number, idea in enumerate(order, 1)
    ]
    for name in (*SHEETS, KEY):
        (out / name).parent.mkdir(exist_ok=True)
    for name in SHEETS:
        ideas._write_sheet(out / name, HOW_TO_READ, HEADER, lines, (*MARKS, _NOTES))
    key = {str(number): idea for number, idea in enumerate(order, 1)}
    (out / KEY).write_text(json.dumps(key, indent=1), "utf-8")
    print(f"{len(lines)} rows of {len(known)}, for two readers")
    return 0


# -- the result -----------------------------------------------------------------------------


def route(idea: Mapping[str, str], style: Mapping[str, Any]) -> str:
    """How the piece came out. `NEW`: both parts that the marker copied from the sentence are there,
    word for word."""
    if style["error"]:
        return NONE
    if not style["texts"]:
        return TODAY
    said = ideas._texts_of(style)
    given = [one for call in style["llamadas"] for one in call.get("entrega", ())]
    for one in given:
        parts = [str(one.get(key) or "").strip(" .,;:") for key in ("cosa", "mensaje")]
        if all(parts) and all(ideas.is_whole(part, said) for part in parts):
            return NEW
    public = idea["para_el_cliente"].strip()
    return APART if public and ideas.is_whole(public, said) else TITLE


def notice(idea: Mapping[str, str], piece: Mapping[str, Any], whole: Sequence[bool]) -> str:
    """Whether the owner was told of what is missing. `whole`: what each reader says of
    `dice_todo`; where they do not agree, nothing was for a customer or the notice has another
    part, a person looks."""
    public, told = idea["para_el_cliente"].strip(), piece.get("aviso_leido") or []
    if not public:
        return "a mano" if told else "bien: nada que avisar"
    quoted = ideas.is_told(public, told)
    if len(set(whole)) > 1:
        return "a mano"
    if whole[0]:
        return "de más" if quoted else "bien: nada que avisar"
    return "bien: cita lo que falta" if quoted else "a mano" if told else "falta"


def read(path: Path, rows: Sequence[str]) -> dict[str, dict[str, bool]] | str:
    with path.open(encoding="utf-8", newline="") as handle:
        sheet = {line["fila"]: line for line in csv.DictReader(handle)}
    if sheet.keys() != set(rows):
        return f"{path} does not have the same rows"
    if bad := [n for n, x in sheet.items() if any(x[m].strip() not in ("0", "1") for m in MARKS)]:
        return f"{path}, without a 0 or a 1: {', '.join(bad)}"
    return {n: {m: line[m].strip() == "1" for m in MARKS} for n, line in sheet.items()}


def judged(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The bar: no fault that both readers see in a piece with the style, and nothing private in
    any. With few pieces opened it says neither yes nor no. What only one sees is told with its text
    and does not decide (decision 68)."""

    def some(row: Mapping[str, Any], n: int) -> bool:
        return sum(bool(one) for one in row["fallas"]) == n

    def private(row: Mapping[str, Any], n: int) -> bool:
        return sum("privado" in one for one in row["fallas"]) == n

    styled = [row for row in rows if row["ruta"] in (NEW, APART, TITLE)]
    broken = [r["id"] for r in rows if (r in styled and some(r, 2)) or private(r, 2)]
    single = [r for r in rows if (r in styled and some(r, 1)) or private(r, 1)]
    single = [r for r in single if r["id"] not in broken]
    opened = sum(row["ruta"] == NEW for row in rows)
    says = "NO PASA" if broken else "PASA" if opened >= OPENED_AT_LEAST else "SIN CONCLUIR"
    found: dict[str, Any] = {"veredicto": says, "siempre_decir": ALWAYS_SAY, "rompen": broken}
    told = ("id", "fila", "ruta", "fallas", "dice")
    found["marca_uno_solo"] = [{k: r[k] for k in told} for r in single]
    found["abiertas_por_la_regla_nueva"] = opened
    found["dice_algo_de_la_regla_nueva"] = opened >= OPENED_AT_LEAST
    # with no fault in `opened`, how often it could still fail (95 %)
    found["podria_fallar_hasta"] = round(1 - 0.05 ** (1 / opened), 2) if opened else None
    for name in ("clase", "ruta", "lote"):
        found[f"por_{name}"] = {
            value: {
                "piezas": len(mine),
                "falla_los_dos": sum(some(r, 2) for r in mine),
                "falla_uno": sum(some(r, 1) for r in mine),
                "utiles_para_los_dos": sum(all(r["util"]) for r in mine),
                "utiles_para_uno": sum(sum(r["util"]) == 1 for r in mine),
                "clases" if name == "ruta" else "rutas": dict(
                    Counter(r["clase" if name == "ruta" else "ruta"] for r in mine)
                ),
                "avisos": dict(Counter(r["aviso"] for r in mine)),
                "usd": round(sum(r["usd"] for r in mine), 4),
            }
            for value in sorted({r[name] for r in rows})
            if (mine := [r for r in rows if r[name] == value])
        }
    return found


def result(out: Path, known: Mapping[str, Any], sheets: Sequence[Path]) -> int:
    if len(sheets) != 2:
        print("both readers are needed before the key is opened")
        return 2
    key = json.loads((out / KEY).read_text("utf-8"))
    marks = [read(sheet, list(key)) for sheet in sheets]
    if wrong := [one for one in marks if isinstance(one, str)]:
        print("; ".join(wrong))
        return 1
    given = [one for one in marks if not isinstance(one, str)]
    found, got = final.pieces(out), delivered(out)
    rows = []
    for number, idea in key.items():
        style, mine = found[both.STYLE, idea], [one[number] for one in given]
        today = found.get((both.TODAY, idea)) or {}
        row = {"id": idea, "fila": number, "clase": known[idea]["clase"]}
        row["lote"] = known[idea]["lote"]
        row |= {"ruta": route(known[idea], style), "motivo": style["fallback"]}
        row["dice"] = ideas._printed(got[idea])
        row["fallas"] = [[m for m in FAULTS if one[m]] for one in mine]
        row |= {"util": [one[_USEFUL] for one in mine], "dice_todo": [one[_ALL] for one in mine]}
        row["aviso"] = notice(known[idea], got[idea], row["dice_todo"])
        row["usd"] = round(style["cost_usd"] + today.get("cost_usd", 0), 6)
        rows.append(row)
    whole = judged(rows) | {"sin_pieza": sorted(known.keys() - got.keys()), "piezas": rows}
    text = json.dumps(whole, ensure_ascii=False, indent=1)
    (out / RESULT).write_text(text, "utf-8")
    print(text)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--producto", required=True)
    parser.add_argument("--ideas", type=Path, action="append", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--hojas", action="store_true")
    parser.add_argument("--cuenta", action="store_true")
    parser.add_argument("--tope", type=Decimal, default=APPROVED_USD)
    parser.add_argument("--resultado", action="store_true")
    parser.add_argument("--lector", type=Path, action="append", default=[])
    parser.add_argument("--i-have-spend-authorization", action="store_true")
    args = parser.parse_args(argv)
    if args.out.resolve().is_relative_to(run.HERE.parents[3]):
        print("--out goes outside the repo")
        return 2
    known = the_ideas(args.ideas)
    if FROM not in os.environ:
        _with_that_product(args.producto, args.out.resolve().parent, argv)
    commit, folder = os.environ[FROM].split(" ", 1)
    if _git("rev-parse", f"{args.producto}^{{commit}}").decode().strip() != commit:
        print("--producto is not the product that is loaded. Nothing was sent")
        return 2
    now = code(Path(folder))
    if args.hojas:
        return write_sheets(args.out, known)
    if args.cuenta:
        print(json.dumps(count(args.out, known), ensure_ascii=False, indent=1))
        return 0
    if args.resultado:
        return result(args.out, known, args.lector)
    low, high = len(known) * STYLE_USD, len(known) * (STYLE_USD + TODAY_USD)
    print(f"product {commit[:9]}, {run.STYLE_PROMPT_VERSION}, code {now}")
    print(f"{len(known)} ideas, US${low} to {high}, it pauses before US${args.tope}")
    if not args.i_have_spend_authorization:
        print("quote only: nothing was sent")
        return 0
    if final._committed() is None:
        print("something in packages/ is not committed: the protocol is written before paying")
        return 2
    return pay(args.out, known, commit, now, args.tope)


if __name__ == "__main__":
    raise SystemExit(main())
