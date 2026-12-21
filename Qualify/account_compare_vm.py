"""«Comparar cuentas» on «Ideas para tus reels» — the words and shapes of RF-10
(m-25119468, under m-24872324; `docs/epica-filtrado-reels.md`). Pure — no database, no
network, no Reflex — so every sentence and every cell is tested offline
(`Qualify/test_account_compare_vm.py`).

Deivid's design of 2026-11-30:

- the way in is the «Cuenta» filter: under its list, `PICK_HINT` and «Comparar cuentas»,
  live only with 2 or 3 accounts ticked (`picker`); and, over the list, a soft panel
  «Estás viendo N cuentas.» with the same button while «Cuenta» holds 2 or 3 (`shortcut`);
- the comparison takes the list's place, with its own address (`?comparar=red:handle,…`,
  `compare_param` / `parse_compare_param`) so a phone's «atrás» comes back to the list;
- ten figures, each in its own row (a card per figure on a phone, a table on a computer),
  the accounts always in the same order; «Mejor» is a word and a bold figure, never a
  colour alone; «Sin dato» is never 0; no total, no ranking. No «me gusta», no dates.

The figures' words reuse the creators' comparison (m-24946132, `creators_vm`): the
number formats, «Mejor», «Sin dato», the handle's break points and the load error.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from urllib.parse import quote

from qualify_api.creators import account_compare as ac
from qualify_api.creators.metrics import MIN_SAMPLE, MetricValue
from qualify_api.referentes.reel_store import Idea
from qualify_api.referentes.reels import NETWORK_LABELS
from qualify_api.referentes.reviewed_reels import KIND_COMPETENCIA

from . import reels_badges_vm, reels_ideas_vm
from .creators_vm import (
    BEST,
    COMPARE_LOAD_FAILED,
    MISSING,
    ago_text,
    count_of,
    days_between,
    format_count,
    format_percent,
    handle_wrap,
    reels_per_week_text,
)
from .reels_filters_vm import DURATION_OPTIONS, account_key, parse_account_key

# --- the ticket's exact words (m-25119468) -----------------------------------------------

TITLE = "Comparar cuentas"
PICK_HINT = "Elige entre 2 y 3 cuentas para compararlas."
#: Why «Comparar cuentas» is off (`picker`): one ticked, or more than 3.
PICK_ONE_MORE = "Marcaste 1. Elige 1 más para compararlas."
PICK_TOO_MANY = "Marcaste {n}. Quita {extra} para compararlas: son 3 como máximo."
#: The soft panel over the list while «Cuenta» holds 2 or 3 accounts.
SHORTCUT = "Estás viendo {n} cuentas."
#: The comparison's head (Deivid, 2026-11-30, after the live review: «Mejor» only goes on
#: the figures that can be compared, so the sentence no longer says «de cada fila»).
INTRO = (
    "Con sus últimos reels guardados. Marcamos el mejor en las cifras que se pueden "
    "comparar; tú decides qué pesa más para tu negocio."
)
BACK = "Volver a los reels"
LOAD_FAILED = COMPARE_LOAD_FAILED
#: Under an account's name: measured on fewer than 12 reels / on too few to say anything.
WITH_REELS = "con {n} reels"
#: No reel of it kept yet (ux-designer: «Pocos … 0» read oddly).
NO_REELS = "Aún no tenemos reels suyos"
FEW_REELS = "Pocos reels guardados: {n}"
REMOVE_NAME = "Quitar a {handle} de la comparación"
#: The table's first header cell (its accessible name) and the list of figures (phone).
TABLE_LABEL = "Lo que comparamos"
FIGURES_LABEL = "Las cuentas, cifra por cifra"
#: The foot: how old the figures are, per account.
FRESHNESS = "Datos de"
FRESHNESS_LINE = "Datos de: {parts}"

# --- each account's foot (Deivid's close, 2026-11-30) -------------------------------------

#: A competitor: the Monday read (RF-05's 6), with the same toggle as «Tus competidores».
WEEKLY_ADD = "Revisarla cada lunes"
WEEKLY_ON = "Se revisa cada lunes"
#: The accessible names start with the visible words (WCAG 2.5.3, ux-designer).
WEEKLY_ON_NAME = "Se revisa cada lunes: {handle}"
WEEKLY_ADD_NAME = "Revisarla cada lunes: {handle}"
WEEKLY_FULL = (
    "Ya revisamos 6 competidores cada lunes, que es el máximo. Para sumar este, quita otro "
    "en «Cambiar competidores»."
)
WEEKLY_FULL_ACTION = "Cambiar competidores"
#: An inspiration: its reels in the list («Cuenta» = that account), free.
SEE_REELS = "Ver sus reels"
SEE_REELS_NAME = "Ver sus reels: {handle}"
RETRY = "Intentar de nuevo"
#: Over the figures when no account has `MIN_SAMPLE` reels kept (ux-designer): what to do.
EMPTY_COMPETITORS = (
    "Todavía no tenemos sus reels. Las que se revisan cada lunes tendrán sus cifras aquí "
    "después del lunes."
)
EMPTY_INSPIRING = "Todavía no tenemos suficientes reels de estas cuentas para compararlas."

# --- the rows ----------------------------------------------------------------------------

#: row key → (label, visible hint). Plain words; never «me gusta» (decision of the epic).
ROW_TEXT: dict[str, tuple[str, str]] = {
    ac.ROW_VIEWS: ("Vistas por video", "Cuántas personas suelen ver un video suyo"),
    ac.ROW_FITS: (
        "Reels que encajan con tus productos",
        "De sus reels que revisamos, cuántos van con lo que vendes",
    ),
    ac.ROW_RISING: ("Reels en ascenso", "Con el doble o más de sus vistas de siempre"),
    ac.ROW_REACH: (
        "Llega a gente que no la sigue",
        "Si pasa de 100 %, la ven más personas de las que la siguen",
    ),
    ac.ROW_ENGAGEMENT: ("Interacción", "De cada 100 que la ven, cuántos reaccionan o comentan"),
    ac.ROW_PACE: ("Qué tan seguido publica", ""),
    ac.ROW_DURATION: ("Duración que mejor le funciona", ""),
    ac.ROW_FOLLOWERS: ("Seguidores", ""),
    ac.ROW_TOP_RUBRO: ("Top 10 % de tu rubro", "Reels entre los más vistos de tu rubro"),
}
BEST_REEL = "Su mejor reel"
#: The rows of the body, in order; the best reel goes after them, then «Top 10 %».
BODY_ROWS = (
    ac.ROW_VIEWS,
    ac.ROW_FITS,
    ac.ROW_RISING,
    ac.ROW_REACH,
    ac.ROW_ENGAGEMENT,
    ac.ROW_PACE,
    ac.ROW_DURATION,
    ac.ROW_FOLLOWERS,
)
_DURATION_WORDS = dict(DURATION_OPTIONS)

#: The address of the comparison (`/create?modo=ideas&comparar=instagram:a,tiktok:b`).
COMPARE_PARAM = "comparar"


# --- the way in ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Picker:
    """The line under «Cuenta»'s list and whether «Comparar cuentas» is live."""

    line: str
    ready: bool


def picker(count: int) -> Picker:
    """`count` accounts ticked in «Cuenta»: live with 2 or 3; otherwise the line says why."""
    if ac.MIN_ACCOUNTS <= count <= ac.MAX_ACCOUNTS:
        return Picker(PICK_HINT, True)
    if count == 1:
        return Picker(PICK_ONE_MORE, False)
    if count > ac.MAX_ACCOUNTS:
        return Picker(PICK_TOO_MANY.format(n=count, extra=count - ac.MAX_ACCOUNTS), False)
    return Picker(PICK_HINT, False)


def shortcut(count: int) -> str:
    """The panel over the list («Estás viendo 2 cuentas.»), "" when it does not show."""
    if ac.MIN_ACCOUNTS <= count <= ac.MAX_ACCOUNTS:
        return SHORTCUT.format(n=count)
    return ""


def compare_param(keys: Sequence[str]) -> str:
    """`?comparar=`'s value: «instagram:a,tiktok:b» (each handle escaped, `:` and `,` kept)."""
    parts = []
    for key in keys:
        pair = parse_account_key(key)
        if pair is not None:
            parts.append(f"{pair[0]}:{quote(pair[1], safe='._-')}")
    return ",".join(parts)


def parse_compare_param(raw: object) -> list[str]:
    """The `account_key`s of `?comparar=` (in order, no repeats, at most one past the
    maximum so a 4-account address is refused rather than cut); [] when malformed."""
    if not isinstance(raw, str) or not raw:
        return []
    keys: list[str] = []
    for part in raw.split(",")[: ac.MAX_ACCOUNTS + 1]:
        network, sep, handle = part.strip().partition(":")
        key = account_key(network, handle.strip().lstrip("@").lower()) if sep else ""
        if key and parse_account_key(key) and key not in keys:
            keys.append(key)
    return keys


def query_value(search: str) -> str | None:
    """`comparar` from a `window.location.search` string; None when absent."""
    from urllib.parse import parse_qs

    values = parse_qs((search or "").lstrip("?"), keep_blank_values=True).get(COMPARE_PARAM)
    return values[0] if values else None


# --- the comparison ------------------------------------------------------------------------


@dataclass(frozen=True)
class CompareCell:
    """One account's value in one row: the handle it belongs to (a phone shows it on the
    row), the text, whether it is «Mejor», and the sentence a screen reader says."""

    handle: str
    handle_wrap: str
    text: str
    best: bool
    missing: bool
    spoken: str


@dataclass(frozen=True)
class CompareRow:
    key: str
    label: str
    hint: str
    cells: list[CompareCell] = field(default_factory=list)


@dataclass(frozen=True)
class CompareScreen:
    #: One per account, in the compared order — its head, its foot and its best reel
    #: (the screen's reel card keys: `key`, `cover`, `video`, `embed`, …).
    columns: list[dict[str, str]]
    rows: list[CompareRow]
    #: «Top 10 % de tu rubro» — empty while every account is «Sin dato».
    tail_rows: list[CompareRow]
    #: «Datos de: @a hoy · @b hace 3 días».
    freshness: str
    kind: str
    #: `EMPTY_COMPETITORS` / `EMPTY_INSPIRING` when no account has enough reels, else "".
    notice: str = ""


def _of(value: MetricValue) -> str:
    """«4 de 12» from a share and its sample."""
    return f"{round((value.value or 0) * value.sample)} de {value.sample}"


def value_text(row: str, value: MetricValue) -> str:
    """One figure as its cell says it. Anything not `ok` → «Sin dato» (never 0)."""
    if value.status != "ok" or value.value is None:
        return MISSING
    if row in (ac.ROW_VIEWS, ac.ROW_FOLLOWERS):
        return format_count(value.value)
    if row in (ac.ROW_FITS, ac.ROW_RISING):
        return _of(value)
    if row == ac.ROW_TOP_RUBRO:
        return f"{round(value.value)} de {value.sample}"
    if row == ac.ROW_REACH:
        # under 10 % with a decimal: a big account's «0,3 %» must never read as «0 %»
        return format_percent(value.value, 0 if value.value >= 0.1 else 1)
    if row == ac.ROW_ENGAGEMENT:
        return format_percent(value.value, 1)
    if row == ac.ROW_PACE:
        return f"{pace_words(value.value)} por semana"
    return format_count(value.value)


def pace_words(per_week: float) -> str:
    """The creators' pace words (`reels_per_week_text`: «unos 3», «menos de 1»), without
    the «unos 1» they give near one."""
    words = reels_per_week_text(per_week)
    return "1" if words == "unos 1" else words


def duration_text(band: str) -> str:
    return _DURATION_WORDS.get(band, MISSING) if band else MISSING


def reels_note(used: int) -> tuple[str, str]:
    """Under the name: «Pocos reels guardados: 2» (warn) under 3, «con 7 reels» under 12."""
    if used == 0:
        return NO_REELS, "warn"
    if used < MIN_SAMPLE:
        return FEW_REELS.format(n=used), "warn"
    if used < ac.COMPARE_REELS:
        return WITH_REELS.format(n=used), "neutral"
    return "", ""


def _cell(label: str, handle: str, text: str, best: bool) -> CompareCell:
    missing = text == MISSING
    spoken = f"{label}, {handle}: {text}" + (f", {BEST.lower()}" if best else "")
    return CompareCell(
        handle=handle,
        handle_wrap=handle_wrap(handle),
        text=text,
        best=best,
        missing=missing,
        spoken=spoken,
    )


def _row(key: str, accounts: Sequence[ac.ComparedAccount], best: Sequence[int]) -> CompareRow:
    label, hint = ROW_TEXT[key]
    cells = []
    for i, account in enumerate(accounts):
        handle = f"@{account.handle}"
        text = (
            duration_text(account.best_duration)
            if key == ac.ROW_DURATION
            else value_text(key, account.values[key])
        )
        cells.append(_cell(label, handle, text, i in best and text != MISSING))
    return CompareRow(key=key, label=label, hint=hint, cells=cells)


def _reel_fields(account: ac.ComparedAccount, *, now: datetime) -> dict[str, str]:
    """The account's best reel in the screen's reel card keys (`reels_ideas_vm.idea_card`)
    — its cover plays it in place — without RF-09's overlay (the lift and the badges): «en
    ascenso» and «Top 10 %» are rows of the comparison already; its views in words."""
    # RF-09's overlay (`reels_badges_view`) reads these keys: «no badge», nothing painted,
    # and the cover button keeps its accessible name («Ver el reel aquí»)
    quiet = dict(reels_badges_vm.NO_BADGES)
    reel = account.best_reel
    if reel is None:
        return {"key": "", "has_reel": "", "reel_views": MISSING, **quiet}
    card = reels_ideas_vm.idea_card(Idea(rank=0, window_days=0, reel=reel, verdict=None), now=now)
    fields = {
        name: str(card.get(name, ""))
        for name in ("key", "cover", "network_label", "seconds", "video", "play", "embed", "url")
    }
    fields.update(
        has_reel="1",
        reel_views=count_of(reel.views, "vistas") if reel.views is not None else MISSING,
        **quiet,
    )
    return fields


def screen(
    comparison: ac.AccountComparison, *, now: datetime, zone: tzinfo | None = None
) -> CompareScreen:
    """The comparison as the view paints it."""
    accounts = list(comparison.accounts)
    total = len(accounts)
    columns: list[dict[str, str]] = []
    ages: list[str] = []
    for account in accounts:
        handle = f"@{account.handle}"
        note, tone = reels_note(account.reels_used)
        ago = ago_text(days_between(account.read_at, now, zone)) if account.read_at else ""
        if ago:
            ages.append(f"{handle} {ago}")
        column = {
            "account_key": account_key(account.network, account.handle),
            "handle": handle,
            "handle_wrap": handle_wrap(handle),
            "network": NETWORK_LABELS.get(account.network, account.network),
            "note": note,
            "note_tone": tone,
            # ✕ only with 3: removing one of 2 would leave nothing to compare
            "remove_label": REMOVE_NAME.format(handle=handle) if total > ac.MIN_ACCOUNTS else "",
            "ago": ago or MISSING,
            "kind": account.kind,
            "weekly_add_name": WEEKLY_ADD_NAME.format(handle=handle),
            "weekly_on_name": WEEKLY_ON_NAME.format(handle=handle),
            "see_reels_name": SEE_REELS_NAME.format(handle=handle),
        }
        column.update(_reel_fields(account, now=now))
        columns.append(column)
    rows = [_row(key, accounts, comparison.best.get(key, ())) for key in BODY_ROWS]
    tail = (
        [_row(ac.ROW_TOP_RUBRO, accounts, comparison.best.get(ac.ROW_TOP_RUBRO, ()))]
        if comparison.shows_top_rubro
        else []
    )
    kind = accounts[0].kind if accounts else ""
    freshness = FRESHNESS_LINE.format(parts=" · ".join(ages)) if ages else ""
    notice = ""
    if accounts and all(a.reels_used < MIN_SAMPLE for a in accounts):
        notice = EMPTY_COMPETITORS if kind == KIND_COMPETENCIA else EMPTY_INSPIRING
    return CompareScreen(
        columns=columns, rows=rows, tail_rows=tail, freshness=freshness, kind=kind, notice=notice
    )


#: The phone cards' copy of each best reel plays under its own key: the table and the
#: cards are both mounted (CSS shows one), and one key would start two players at once.
PHONE_KEY = "m:"


def phone_columns(columns: Sequence[Mapping[str, str]]) -> list[dict[str, str]]:
    """`columns` for the phone cards: the best reel's `key` prefixed (`PHONE_KEY`), so a
    press there plays only that copy — never the hidden table's too."""
    return [
        {**column, "key": f"{PHONE_KEY}{column['key']}" if column.get("key") else ""}
        for column in columns
    ]


def is_competitors(kind: str) -> bool:
    return kind == KIND_COMPETENCIA


def without(keys: Sequence[str], key: str) -> list[str]:
    """The compared accounts after ✕ on `key` (never under 2: ✕ shows only with 3)."""
    left = [k for k in keys if k != key]
    return left if len(left) >= ac.MIN_ACCOUNTS else list(keys)


def weekly_keys(rows: Sequence[Mapping[str, str]]) -> list[str]:
    """The competitors the Monday run reads (RF-05's panel rows with `weekly`)."""
    return [row["key"] for row in rows if row.get("weekly")]


__all__ = [
    "BACK",
    "BEST_REEL",
    "BODY_ROWS",
    "COMPARE_PARAM",
    "FEW_REELS",
    "FIGURES_LABEL",
    "FRESHNESS",
    "INTRO",
    "LOAD_FAILED",
    "PICK_HINT",
    "PICK_ONE_MORE",
    "PICK_TOO_MANY",
    "REMOVE_NAME",
    "ROW_TEXT",
    "SEE_REELS",
    "SHORTCUT",
    "TABLE_LABEL",
    "TITLE",
    "WEEKLY_ADD",
    "WEEKLY_FULL",
    "WEEKLY_FULL_ACTION",
    "WEEKLY_ON",
    "WITH_REELS",
    "CompareCell",
    "CompareRow",
    "CompareScreen",
    "Picker",
    "compare_param",
    "duration_text",
    "is_competitors",
    "parse_compare_param",
    "picker",
    "query_value",
    "reels_note",
    "screen",
    "shortcut",
    "value_text",
    "weekly_keys",
    "without",
]
