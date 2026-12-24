"""The ledger of the paid evals (`qualify_api.evals.ledger`): it never counts from zero by accident,
and it stops a run rather than guess. m-25042550."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

import pytest

from qualify_api import claude_tools
from qualify_api.evals import ledger
from qualify_api.evals.ledger import LedgerError, Purse, one_try, one_try_client, purse_meter

ONE = Decimal("1.00")


@pytest.fixture
def purse(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Purse:
    monkeypatch.setattr(ledger, "LEDGERS", tmp_path / "libros")
    made = Purse("prueba", ONE)
    made.create()
    return made


def test_it_lives_outside_every_checkout() -> None:
    assert ledger.LEDGERS == Path.home() / ".qualify-evals"
    assert not ledger.LEDGERS.is_relative_to(Path(ledger.__file__).parents[5])


def test_a_missing_ledger_is_never_zero(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(ledger, "LEDGERS", tmp_path / "libros")
    purse = Purse("prueba", ONE)
    for use in (
        lambda: purse.left,
        lambda: purse.write("a", ONE, "x"),
        lambda: purse.alone().__enter__(),
        lambda: purse_meter(purse, ONE, "x"),
    ):
        with pytest.raises(LedgerError, match="missing"):
            use()
    assert not purse.path.exists()  # and no use of it creates it


def test_creating_it_again_keeps_what_it_says(purse: Purse) -> None:
    purse.write("a", Decimal("0.40"), "x")
    purse.create()
    assert Purse("prueba", ONE).left == Decimal("0.60")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "\n",
        "not json\n",
        '{"libro": "otra"}\n',
        '{"libro": "prueba"}\n{"id": "a", "usd"',  # cut in the middle of a line
        '{"libro": "prueba"}\n{"id": "a"}\n',
        '{"libro": "prueba"}\n{"id": "a", "usd": "-5"}\n',
        '{"libro": "prueba"}\n{"id": "a", "usd": "NaN"}\n',
        '{"libro": "prueba"}\n{"id": "a", "usd": "x"}\n',
    ],
)
def test_one_that_cannot_be_read_spends_nothing(purse: Purse, text: str) -> None:
    purse.path.write_text(text, "utf-8")
    with pytest.raises(LedgerError, match="cannot be read"):
        _ = purse.left
    with pytest.raises(LedgerError):
        purse.write("a", ONE, "x")


def test_it_stops_the_run_if_it_disappears_changes_or_shrinks(purse: Purse) -> None:
    text = purse.path.read_text("utf-8")
    with purse.alone():
        purse.write("a", Decimal("0.10"), "x")
        whole = purse.path.read_text("utf-8")
        purse.path.unlink()
        with pytest.raises(LedgerError, match="missing"):
            purse.write("b", Decimal("0.10"), "x")
        assert not purse.path.exists()
        purse.path.write_text(whole, "utf-8")  # another file with the same words
        with pytest.raises(LedgerError, match="replaced"):
            purse.write("b", Decimal("0.10"), "x")
    with purse.alone():
        purse.path.write_text(text, "utf-8")
        with pytest.raises(LedgerError, match="lost lines"):
            purse.write("b", Decimal("0.10"), "x")


def test_writing_never_creates_it(purse: Purse, monkeypatch: pytest.MonkeyPatch) -> None:
    """Deleted just between reading it and writing."""
    monkeypatch.setattr(purse, "_entries", lambda: purse.path.unlink(missing_ok=True) or [])
    with pytest.raises(LedgerError, match="cannot be written"):
        purse.write("a", ONE, "x")
    assert not purse.path.exists()


def test_an_eval_cannot_go_on_after_it() -> None:
    """An eval turns `Exception` into a failed row and asks for the next piece."""
    assert not issubclass(LedgerError, Exception)


def test_two_runs_cannot_spend_at_once(purse: Purse) -> None:
    with purse.alone(), pytest.raises(LedgerError, match="another run"):
        with Purse("prueba", ONE).alone():
            pass
    with purse.alone():  # and it is free again
        pass


def test_a_meter_writes_down_the_worst_before_and_the_real_cost_after(purse: Purse) -> None:
    meter = purse_meter(purse, Decimal("0.25"), "P01")
    _, reserved = meter.fit_turn("claude-haiku-5-5", 1_000, 1_000)
    assert reserved > 0 and Purse("prueba", ONE).spent == reserved
    meter.settle_turn("claude-haiku-5-5", reserved, None)
    assert Purse("prueba", ONE).spent == meter.spent_usd
    purse.write("a", Decimal("0.90"), "x")
    assert purse_meter(purse, Decimal("0.25"), "P02").limit_usd < Decimal("0.10") + reserved


def test_notes_cost_nothing_and_stay(purse: Purse) -> None:
    purse.note("veredicto", {"split": "dev"})
    purse.write("a", Decimal("0.10"), "veredicto")  # money is not a note
    assert Purse("prueba", ONE).notes("veredicto") == [{"split": "dev"}]
    assert purse.spent == Decimal("0.10") and purse.notes("otra") == []
    assert all("usd" in json.loads(line) for line in purse.path.read_text().splitlines()[1:])


def test_the_client_does_not_repeat_on_its_own() -> None:
    assert one_try_client("k").max_retries == 0


def test_many_threads_write_and_no_line_is_lost(purse: Purse) -> None:
    with purse.alone(), ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: purse.write(f"k{n}", Decimal(1), "x"), range(200)))
    assert purse.spent == 200


def test_one_try_also_reaches_a_deadline_that_takes_its_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Newer:
        MAX_RETRIES = 2

        def __init__(self, *, retries: int = MAX_RETRIES) -> None:
            self.retries = retries

    monkeypatch.setattr(claude_tools, "Deadline", Newer)
    with one_try():
        assert (Newer().retries, Newer.MAX_RETRIES) == (0, 0)
    assert (Newer().retries, Newer.MAX_RETRIES) == (2, 2)
