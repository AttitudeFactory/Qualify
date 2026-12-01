"""RF-10 (m-25119468) «Comparar cuentas»: the words and cells, offline.

Pins the ticket's exact texts, the 2-3 limit of the way in, the address, «Sin dato» never
0, «Mejor» as a word on the best figure only, the notes under each name, and the
epic's banned words (no «me gusta», no ordering)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from qualify_api.creators import account_compare as ac
from qualify_api.creators.metrics import MetricValue
from qualify_api.referentes.reel_store import PublicReel

from . import account_compare_vm as vm

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)


def test_the_tickets_exact_words() -> None:
    assert vm.TITLE == "Comparar cuentas"
    assert vm.PICK_HINT == "Elige entre 2 y 3 cuentas para compararlas."
    # Deivid, 2026-11-30 (live review): «Mejor» only on the figures that can be compared
    assert vm.INTRO == (
        "Con sus últimos reels guardados. Marcamos el mejor en las cifras que se pueden "
        "comparar; tú decides qué pesa más para tu negocio."
    )


@pytest.mark.parametrize(
    ("count", "ready", "line"),
    [
        (0, False, vm.PICK_HINT),
        (1, False, vm.PICK_ONE_MORE),
        (2, True, vm.PICK_HINT),
        (3, True, vm.PICK_HINT),
        (4, False, "Marcaste 4. Quita 1 para compararlas: son 3 como máximo."),
        (6, False, "Marcaste 6. Quita 3 para compararlas: son 3 como máximo."),
    ],
)
def test_the_button_is_live_only_with_two_or_three(count: int, ready: bool, line: str) -> None:
    picked = vm.picker(count)
    assert picked.ready is ready
    assert picked.line == line


def test_the_shortcut_panel_only_with_two_or_three() -> None:
    assert vm.shortcut(1) == "" and vm.shortcut(4) == ""
    assert vm.shortcut(2) == "Estás viendo 2 cuentas."
    assert vm.shortcut(3) == "Estás viendo 3 cuentas."


def test_the_address_round_trips() -> None:
    keys = ["instagram:la.casa_1", "tiktok:otra"]
    value = vm.compare_param(keys)
    assert value == "instagram:la.casa_1,tiktok:otra"
    assert vm.parse_compare_param(value) == keys
    assert vm.query_value("?modo=ideas&comparar=" + value) == value
    assert vm.query_value("?modo=ideas") is None


@pytest.mark.parametrize("raw", ["", None, 3, "nada", "facebook:x,instagram:", ":x"])
def test_a_malformed_address_compares_nothing(raw: object) -> None:
    assert vm.parse_compare_param(raw) == []


def test_four_in_the_address_are_kept_so_they_are_refused() -> None:
    raw = ",".join(f"instagram:c{i}" for i in range(6))
    assert len(vm.parse_compare_param(raw)) == ac.MAX_ACCOUNTS + 1


def test_never_zero_for_unknown() -> None:
    for row in ac.ROWS:
        assert vm.value_text(row, MetricValue(row, None, "unknown", 0)) == "Sin dato"
        assert vm.value_text(row, MetricValue(row, None, "insufficient", 2)) == "Sin dato"


def test_value_texts() -> None:
    assert vm.value_text(ac.ROW_VIEWS, MetricValue("v", 12400.0, "ok", 12)) == "12,4 mil"
    assert vm.value_text(ac.ROW_FITS, MetricValue("f", 4 / 12, "ok", 12)) == "4 de 12"
    assert vm.value_text(ac.ROW_RISING, MetricValue("r", 2 / 9, "ok", 9)) == "2 de 9"
    assert vm.value_text(ac.ROW_REACH, MetricValue("p", 1.5, "ok", 12)) == "150 %"
    assert vm.value_text(ac.ROW_REACH, MetricValue("p", 0.0031, "ok", 12)) == "0,3 %"
    assert vm.value_text(ac.ROW_PACE, MetricValue("w", 1.3, "ok", 4)) == "1 por semana"
    assert vm.value_text(ac.ROW_ENGAGEMENT, MetricValue("e", 0.041, "ok", 12)) == "4,1 %"
    assert vm.value_text(ac.ROW_PACE, MetricValue("w", 3.1, "ok", 8)) == "3 por semana"
    assert vm.value_text(ac.ROW_PACE, MetricValue("w", 0.4, "ok", 2)) == "menos de 1 por semana"
    assert vm.value_text(ac.ROW_TOP_RUBRO, MetricValue("t", 2.0, "ok", 12)) == "2 de 12"
    assert vm.duration_text("15_30") == "De 15 a 30 segundos"
    assert vm.duration_text("") == "Sin dato"


def test_notes_under_the_name() -> None:
    assert vm.reels_note(12) == ("", "")
    assert vm.reels_note(7) == ("con 7 reels", "neutral")
    assert vm.reels_note(2) == ("Pocos reels guardados: 2", "warn")
    assert vm.reels_note(0) == ("Aún no tenemos reels suyos", "warn")


def _account(
    handle: str, used: int, views: float | None, **values: MetricValue
) -> ac.ComparedAccount:
    status = "ok" if views is not None else "insufficient"
    base = {row: MetricValue(row, None, "unknown", 0) for row in ac.ROWS}
    base[ac.ROW_VIEWS] = MetricValue(ac.ROW_VIEWS, views, status, used)
    base.update(values)
    reel = PublicReel(
        network="instagram",
        reel_id=f"{handle}-1",
        handle=handle,
        taken_at=NOW - timedelta(days=10),
        metrics_at=NOW - timedelta(days=2),
        parser_version=2,
        views=1500,
    )
    return ac.ComparedAccount(
        network="instagram",
        handle=handle,
        kind="referente",
        reels_used=used,
        read_at=NOW - timedelta(days=2) if used else None,
        values=base,
        best_duration="lt15" if used >= 3 else "",
        best_reel=reel if used else None,
    )


def _comparison(*accounts: ac.ComparedAccount, top: bool = False) -> ac.AccountComparison:
    best = {row: ac.best_of([a.values[row] for a in accounts]) for row in ac.BEST_ROWS}
    return ac.AccountComparison(accounts=tuple(accounts), best=best, shows_top_rubro=top)


def test_screen_marks_mejor_as_a_word_and_keeps_the_order() -> None:
    shown = vm.screen(
        _comparison(
            _account("uno", 12, 900.0), _account("dos", 7, 300.0), _account("tres", 2, None)
        ),
        now=NOW,
    )
    assert [c["handle"] for c in shown.columns] == ["@uno", "@dos", "@tres"]
    views = shown.rows[0]
    assert views.label == "Vistas por video"
    assert [c.handle for c in views.cells] == ["@uno", "@dos", "@tres"]
    assert [c.best for c in views.cells] == [True, False, False]
    assert views.cells[0].spoken == "Vistas por video, @uno: 900, mejor"
    assert views.cells[2].text == "Sin dato" and views.cells[2].missing
    # under each name
    assert [c["note"] for c in shown.columns] == ["", "con 7 reels", "Pocos reels guardados: 2"]
    # ✕ only with 3
    assert all(c["remove_label"].startswith("Quitar a @") for c in shown.columns)
    assert shown.columns[0]["remove_label"] == "Quitar a @uno de la comparación"
    # the best reel, with its views in words
    assert shown.columns[0]["has_reel"] == "1"
    assert shown.columns[0]["reel_views"] == "1.500 vistas"
    assert shown.columns[0]["lift"] == ""
    # RF-09's overlay stays off the comparison's reel: its badges are rows here
    for column in shown.columns:
        assert column["rising"] == column["top_rubro"] == column["lift_views"] == ""
        # …and its cover button keeps its accessible name
        assert column["cover_label"] == "Ver el reel aquí"
    assert shown.freshness == "Datos de: @uno hace 2 días · @dos hace 2 días · @tres hace 2 días"


def test_no_cross_with_two() -> None:
    shown = vm.screen(_comparison(_account("uno", 12, 9.0), _account("dos", 12, 3.0)), now=NOW)
    assert all(c["remove_label"] == "" for c in shown.columns)


def test_top_rubro_hidden_while_all_are_sin_dato() -> None:
    shown = vm.screen(_comparison(_account("uno", 12, 9.0), _account("dos", 12, 3.0)), now=NOW)
    assert shown.tail_rows == []
    top = MetricValue(ac.ROW_TOP_RUBRO, 2.0, "ok", 12)
    shown = vm.screen(
        _comparison(_account("uno", 12, 9.0, top_rubro=top), _account("dos", 12, 3.0), top=True),
        now=NOW,
    )
    assert [r.label for r in shown.tail_rows] == ["Top 10 % de tu rubro"]
    assert [c.text for c in shown.tail_rows[0].cells] == ["2 de 12", "Sin dato"]
    assert not any(c.best for c in shown.tail_rows[0].cells)


def test_ten_figures_in_order_and_no_banned_words() -> None:
    labels = [vm.ROW_TEXT[k][0] for k in vm.BODY_ROWS]
    assert labels == [
        "Vistas por video",
        "Reels que encajan con tus productos",
        "Reels en ascenso",
        "Llega a gente que no la sigue",
        "Interacción",
        "Qué tan seguido publica",
        "Duración que mejor le funciona",
        "Seguidores",
    ]
    assert vm.BEST_REEL == "Su mejor reel"
    words = " ".join(
        [
            *(t for pair in vm.ROW_TEXT.values() for t in pair),
            vm.INTRO,
            vm.BACK,
            vm.WEEKLY_ADD,
            vm.WEEKLY_ON,
            vm.WEEKLY_FULL,
            vm.SEE_REELS,
        ]
    ).lower()
    for banned in ("me gusta", "like", "ordenar", "detractor", "post", "score", "puntaje"):
        assert banned not in words
    assert "reaccionan o comentan" in vm.ROW_TEXT[ac.ROW_ENGAGEMENT][1]


def test_remove_never_leaves_fewer_than_two() -> None:
    assert vm.without(["a", "b", "c"], "b") == ["a", "c"]
    assert vm.without(["a", "b"], "b") == ["a", "b"]


def test_weekly_keys() -> None:
    rows = [{"key": "instagram:a", "weekly": "1"}, {"key": "instagram:b", "weekly": ""}]
    assert vm.weekly_keys(rows) == ["instagram:a"]


def test_a_notice_says_what_to_do_when_nobody_has_reels() -> None:
    empty = _comparison(_account("uno", 0, None), _account("dos", 2, None))
    assert vm.screen(empty, now=NOW).notice == vm.EMPTY_INSPIRING
    rivals = ac.AccountComparison(
        accounts=tuple(
            ac.ComparedAccount(
                network=a.network,
                handle=a.handle,
                kind="competencia",
                reels_used=a.reels_used,
                read_at=a.read_at,
                values=a.values,
            )
            for a in empty.accounts
        ),
        best={},
        shows_top_rubro=False,
    )
    assert vm.screen(rivals, now=NOW).notice == vm.EMPTY_COMPETITORS
    some = _comparison(_account("uno", 12, 9.0), _account("dos", 0, None))
    assert vm.screen(some, now=NOW).notice == ""


def test_accessible_names_start_with_the_visible_words() -> None:
    shown = vm.screen(_comparison(_account("uno", 12, 9.0), _account("dos", 12, 3.0)), now=NOW)
    column = shown.columns[0]
    assert column["weekly_add_name"].startswith(vm.WEEKLY_ADD)
    assert column["weekly_on_name"].startswith(vm.WEEKLY_ON)
    assert column["see_reels_name"].startswith(vm.SEE_REELS)
