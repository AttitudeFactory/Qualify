"""The A/B of the free design's REVIEW: both chains start from one first design, B differs only by
the added block, the caps hold, nothing is paid twice and the pairs are blind. No call leaves."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import random
import re
import sys
import threading
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from qualify_api.creative.image_pipeline import free_page, free_prompt
from qualify_api.evals import ledger

EVAL = Path(__file__).parents[1] / "evals" / "diseno_libre"
FONT = next((Path(__file__).parents[2] / "creative/src/qualify_creative/fonts").rglob("*.ttf"))
BLOCK = (EVAL / "criterios_impeccable.txt").read_text("utf-8").strip()
FIRST = "Diseña la pieza."


@pytest.fixture(scope="module")
def ab() -> ModuleType:
    name = "eval_diseno_libre_revision"
    spec = importlib.util.spec_from_file_location(name, EVAL / "revision_ab.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # its dataclasses look themselves up
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _ledgers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ledger, "LEDGERS", tmp_path / "libros")


@pytest.fixture
def cases_file(tmp_path: Path) -> Path:
    Image.new("RGBA", (400, 200), (200, 0, 0, 128)).save(tmp_path / "logo.png")
    Image.new("RGB", (300, 200), (0, 120, 0)).save(tmp_path / "foto.jpg")
    path = tmp_path / "cases.json"
    brand = {
        "name": "Marca de prueba",
        "palette": ["#112233"],
        "fonts": [{"family": "Marca", "path": str(FONT)}],
        "logo": "logo.png",
    }
    cases = [
        {
            "id": key,
            "request": "Anuncia el plato",
            "format": "4x5",
            "facts": {"precio": "$ 5"},
            "assets": [{"name": "plato", "path": "foto.jpg"}],
        }
        for key in ("c1", "c10")
    ]
    path.write_text(json.dumps({"brand": brand, "cases": cases}), "utf-8")
    return path


@pytest.fixture
def purse(ab: ModuleType) -> Any:
    made = ab.PairPurse(ab.LEDGER, ab.BUDGET_USD)
    made.create()
    return made


def _client(
    reply: Callable[[list[dict[str, Any]]], str],
    sent: list[dict[str, Any]],
    output: int = 2_000,
) -> Any:
    def create(**kwargs: Any) -> Any:
        sent.append(kwargs)
        usage = SimpleNamespace(input_tokens=10_000, output_tokens=output)
        block = SimpleNamespace(type="text", text=reply(kwargs["messages"][0]["content"]))
        return SimpleNamespace(
            id="m", usage=usage, model="claude-opus-5-6", stop_reason="end_turn", content=[block]
        )

    return SimpleNamespace(
        messages=SimpleNamespace(
            create=create, count_tokens=lambda **_: SimpleNamespace(input_tokens=10_000)
        )
    )


def _html(body: str) -> str:
    return f"```html\n<!doctype html><html><head></head><body>{body}</body></html>\n```"


GOOD, BAD = _html("<p>{{precio}}</p>"), _html("<p>Solo 5</p>")


def _is_b(content: list[dict[str, Any]]) -> bool:
    return content[-1]["text"] != FIRST and not content[-1]["text"].endswith(free_prompt.REVIEW)


def _reply(content: list[dict[str, Any]]) -> str:
    """Each arm redraws once in its own words, then approves."""
    if content[-1]["text"] == FIRST:
        return GOOD
    said = "".join(block["text"] for block in content if block["type"] == "text")
    if ">Muy rico " in said or ">Muy fresco " in said:
        return "approved"
    return _html(f"<p>Muy {'fresco' if _is_b(content) else 'rico'} {{{{precio}}}}</p>")


RED, BLUE = (200, 0, 0), (0, 0, 200)


def _draw(page: str, size: tuple[int, int], png: Path) -> None:
    color = RED if ">Muy rico " in page else BLUE if ">Muy fresco " in page else (0, 0, 0)
    Image.new("RGB", size, color).save(png)


def _run(
    ab: ModuleType,
    cases_file: Path,
    purse: Any,
    out: Path,
    sent: list[dict[str, Any]],
    count: int = 1,
    block: str = BLOCK,
    **more: Any,
) -> int:
    brand, cases = ab.bench.load_cases(cases_file)
    client = _client(more.pop("reply", _reply), sent, more.pop("output", 2_000))
    draw = more.pop("draw", _draw)
    return ab.run(client, brand, cases[:count], out, purse, ab.review_with(block), draw, **more)


def _rows(out: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (out / "results.jsonl").read_text("utf-8").splitlines()]


def _key(out: Path) -> dict[str, dict[str, str]]:
    return json.loads((out / "clave-no-abrir.json").read_text("utf-8"))


def test_b_only_adds_the_block_and_a_missing_split_point_fails(
    ab: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = free_prompt.REVIEW
    assert BLOCK.startswith("Antes de responder, revisa además:")
    assert ab.review_with(BLOCK).replace(f"\n\n{BLOCK}\n\n", " ") == before == free_prompt.REVIEW
    with pytest.raises(ValueError, match="REVIEW changed"):
        ab.review_with(BLOCK, "Mira el PNG.")
    with pytest.raises(ValueError, match="empty"):
        ab.review_with("  \n")
    monkeypatch.setattr(ab, "review_turn", lambda *_: [{"type": "text", "text": "otra cosa"}])
    with pytest.raises(ValueError, match="no longer ends"):
        ab.turn(before, None, "", None, [])


def test_one_first_design_then_two_chains_from_it(
    ab: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    out, sent, drawn = tmp_path / "out", [], []

    def draw(page: str, size: tuple[int, int], png: Path) -> None:
        drawn.append(png.name)
        _draw(page, size, png)

    assert _run(ab, cases_file, purse, out, sent, draw=draw) == 0
    contents = [call["messages"][0]["content"] for call in sent]
    assert [c[-1]["text"] for c in contents].count(FIRST) == 1
    assert len(contents) == 5 and drawn.count("round0.png") == 1
    a, b = contents[1], contents[3]
    brand, cases = ab.bench.load_cases(cases_file)
    png = (out / "trabajo-no-abrir" / "c1" / "primera" / "round0.png").read_bytes()
    document = free_page.read_answer(GOOD)[0]
    assert a == free_prompt.review_turn(ab.bench.order(brand, cases[0]), document, png, [])
    assert b[:-1] == a[:-1]
    joined = f"{ab.BEFORE} {ab.AFTER}"
    assert b[-1]["text"] == a[-1]["text"].replace(joined, f"{ab.BEFORE}\n\n{BLOCK}\n\n{ab.AFTER}")
    assert BLOCK not in a[-1]["text"]

    (row,) = _rows(out)
    assert (row["model"], row["prompt_version"]) == ("claude-opus-5-6", ab.PROMPT_VERSION)
    assert row["review_sha256"] == {
        "A": hashlib.sha256(free_prompt.REVIEW.encode()).hexdigest(),
        "B": hashlib.sha256(ab.review_with(BLOCK).encode()).hexdigest(),
    }
    assert Decimal(row["usd_first"]) == Decimal("0.08")
    assert Decimal(row["usd"]) == 5 * Decimal("0.08") == purse.spent
    for arm in ab.ARMS:
        result = row["arms"][arm]
        assert (result["rounds"], result["approved"], result["status"]) == (3, True, "ok")
        assert Decimal(result["usd"]) == 3 * Decimal("0.08") and result["seconds"] >= 0
        assert result["models_served"] == ["claude-opus-5-6"]


@pytest.mark.parametrize(
    "answers",
    [
        [BAD, "approved", GOOD, "approved"],  # a yes to a page with problems is asked again
        [GOOD, "no sé"],  # an answer the loop cannot use
        [GOOD, GOOD, GOOD, GOOD],  # the reviews run out
        ["approved"],  # a yes with nothing drawn
    ],
)
def test_each_arm_is_the_loop_of_run_py(
    ab: ModuleType, cases_file: Path, purse: Any, tmp_path: Path, answers: list[str]
) -> None:
    brand, cases = ab.bench.load_cases(cases_file)
    theirs = ledger.Purse(ab.bench.LEDGER, ab.bench.BUDGET_USD)
    theirs.create()
    in_order = iter(answers)
    client = _client(lambda _: next(in_order), [])
    stop = threading.Event()
    expected = ab.bench.run_case(client, brand, cases[0], tmp_path / "run", theirs, _draw, stop)

    after = {False: iter(answers[1:]), True: iter(answers[1:])}

    def reply(content: list[dict[str, Any]]) -> str:
        return answers[0] if content[-1]["text"] == FIRST else next(after[_is_b(content)])

    assert _run(ab, cases_file, purse, tmp_path / "out", [], reply=reply) == 0
    (row,) = _rows(tmp_path / "out")
    same = ("status", "stopped", "approved", "approved_round", "final_round", "rounds")
    for arm in ab.ARMS:
        for key in (*same, "violations"):
            assert row["arms"][arm][key] == expected[key], (arm, key)


def test_each_arm_gets_the_piece_allowance_and_the_total_holds(
    ab: ModuleType, cases_file: Path, tmp_path: Path
) -> None:
    tight = ab.PairPurse(ab.LEDGER, Decimal("2.00"))
    tight.create()
    out, sent = tmp_path / "out", []
    dear = {"reply": lambda _: GOOD, "output": 13_000}  # US$0.30 a call
    assert _run(ab, cases_file, tight, out, sent, count=2, **dear) == 1
    (row,) = _rows(out)  # the second case does not start: US$1.10 does not pay its worst
    assert row["id"] == "c1" and len(sent) == 3
    assert [call["max_tokens"] for call in sent] == [ab.bench.MAX_TOKENS] * 3
    for arm in ab.ARMS:
        assert row["arms"][arm]["stopped"] == "piece_cap"
        assert Decimal(row["arms"][arm]["usd"]) == Decimal("0.60") <= ab.PIECE_USD
    assert tight.spent == Decimal("0.90") <= tight.total


def test_a_case_the_total_cannot_pay_at_its_worst_is_not_started(
    ab: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    purse.write("antes", ab.BUDGET_USD - Decimal("1.49"), "otro|")
    out, sent = tmp_path / "out", []
    assert _run(ab, cases_file, purse, out, sent) == 1
    assert not sent and not (out / "results.jsonl").exists()


#: US$0.18 a call: the first design and three reviews, the last one short of room in its own arm
FULL = [16_000, 16_000, 16_000, 8_420]


def _tokens(row: dict[str, Any], arm: str) -> list[int]:
    return [call["max_tokens"] for call in row["arms"][arm]["calls"]]


class _Overloaded(Exception):
    status_code = 529


def _fails_once(arm: str, error: Exception) -> Callable[[list[dict[str, Any]]], str]:
    """The first review of `arm` raises `error`; every other call redraws."""
    pending = [error]

    def reply(content: list[dict[str, Any]]) -> str:
        if pending and content[-1]["text"] != FIRST and _is_b(content) == (arm == "B"):
            raise pending.pop()
        return GOOD

    return reply


@pytest.mark.parametrize(("arm", "error"), [("A", _Overloaded()), ("B", TimeoutError())])
def test_a_failed_call_takes_nothing_from_its_arm_and_stays_in_the_total(
    ab: ModuleType, cases_file: Path, purse: Any, tmp_path: Path, arm: str, error: Exception
) -> None:
    out, sent = tmp_path / "out", []
    dear = {"reply": _fails_once(arm, error), "output": 7_000}
    with pytest.raises(type(error)):
        _run(ab, cases_file, purse, out, sent, **dear)
    assert _run(ab, cases_file, purse, out, sent, **dear) == 0
    (row,) = _rows(out)
    for name in ab.ARMS:
        assert _tokens(row, name) == FULL and row["arms"][name]["stopped"] == ""
    assert Decimal(row["usd"]) == 7 * Decimal("0.18")
    assert purse.spent == 7 * Decimal("0.18") + Decimal("0.3616")  # and the hold left behind


def test_a_second_out_gives_both_arms_a_full_allowance(
    ab: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    dear = {"reply": lambda _: GOOD, "output": 7_000}
    _run(ab, cases_file, purse, tmp_path / "uno", [], **dear)
    other = "Otro bloque."
    assert _run(ab, cases_file, purse, tmp_path / "dos", [], block=other, **dear) == 0
    (row,) = _rows(tmp_path / "dos")
    assert [_tokens(row, arm) for arm in ab.ARMS] == [FULL, FULL]
    assert purse.spent == 14 * Decimal("0.18")


def test_a_hold_left_behind_never_lowers_what_the_case_can_still_cost(
    ab: ModuleType, cases_file: Path, tmp_path: Path
) -> None:
    tight = ab.PairPurse(ab.LEDGER, Decimal("1.60"))
    tight.create()
    out, sent = tmp_path / "out", []
    dear = {"reply": _fails_once("A", _Overloaded()), "output": 7_000}
    with pytest.raises(_Overloaded):
        _run(ab, cases_file, tight, out, sent, **dear)
    # US$1.06 left does not pay the US$1.32 the case can still cost: no call is made smaller to fit
    assert _run(ab, cases_file, tight, out, sent, **dear) == 1
    assert len(sent) == 2 and tight.spent <= tight.total
    roomy = ab.PairPurse(ab.LEDGER, ab.BUDGET_USD)
    assert _run(ab, cases_file, roomy, out, sent, **dear) == 0
    (row,) = _rows(out)
    assert [_tokens(row, arm) for arm in ab.ARMS] == [FULL, FULL]


def test_a_rerun_pays_nothing_and_keeps_the_sides(
    ab: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    out, sent = tmp_path / "out", []
    _run(ab, cases_file, purse, out, sent, count=2, rng=random.Random(1))
    calls, spent, key = len(sent), purse.spent, _key(out)
    assert _run(ab, cases_file, purse, out, sent, count=2, rng=random.Random(2)) == 0
    (out / "results.jsonl").unlink()  # cut before the rows: the paid answers are replayed
    assert _run(ab, cases_file, purse, out, sent, count=2, rng=random.Random(2)) == 0
    assert (len(sent), purse.spent, _key(out)) == (calls, spent, key)


def test_another_block_is_another_out(
    ab: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    out, sent = tmp_path / "out", []
    _run(ab, cases_file, purse, out, sent)
    with pytest.raises(SystemExit, match="use another --out"):
        _run(ab, cases_file, purse, out, sent, block="Otro bloque.")
    (out / "results.jsonl").unlink()
    with pytest.raises(SystemExit, match="use another --out"):
        _run(ab, cases_file, purse, out, sent, block="Otro bloque.")
    assert len(sent) == 5


def test_the_page_is_blind_and_the_key_says_which_side_is_which(
    ab: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    _run(ab, cases_file, purse, out, [], count=2)
    key = _key(out)
    assert set(key) == {"c1", "c10"}
    for case_id, sides in key.items():
        assert set(sides) == set(ab.SIDES) and sorted(sides.values()) == list(ab.ARMS)
        for side, arm in sides.items():
            with Image.open(out / "pares" / f"{case_id}-{side}.png") as image:
                assert image.getpixel((0, 0)) == {"A": RED, "B": BLUE}[arm]
    page = (out / "pares.html").read_text("utf-8")
    assert re.findall(r'src="([^"]+)"', page) == [
        f"pares/{case_id}-{side}.png" for case_id in ("c1", "c10") for side in ab.SIDES
    ]
    for word in ("href", "<script", "trabajo", "clave", "results", "rico", "fresco", "criterios"):
        assert word not in page


def test_the_sides_are_drawn_per_case_and_left_is_always_written_first(
    ab: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    written: list[tuple[str, str]] = []  # (arm, side) in the order of the writes

    def copy(source: Path, target: Path) -> None:
        written.append((source.name, target.stem.rsplit("-", 1)[1]))

    monkeypatch.setattr(ab.shutil, "copyfile", copy)
    finals = {arm: tmp_path / arm for arm in ab.ARMS}
    rng = random.Random(0)
    for number in range(20):
        ab.publish(tmp_path, f"c{number}", finals, rng)
    assert {tuple(sides.values()) for sides in _key(tmp_path).values()} == {("A", "B"), ("B", "A")}
    assert [side for _, side in written] == list(ab.SIDES) * 20
    assert {arm for arm, side in written if side == ab.SIDES[0]} == set(ab.ARMS)


def test_without_authorization_nothing_is_sent(
    ab: ModuleType,
    cases_file: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(ab, "one_try_client", lambda _: pytest.fail("a client was built"))
    out = tmp_path / "out"
    assert ab.main(["--cases", str(cases_file), "--out", str(out)]) == 0
    assert not out.exists() and not ledger.LEDGERS.exists()
    assert "US$3.00 at worst" in capsys.readouterr().out


def test_the_command_guards_come_first_and_then_it_takes_another_block(
    ab: ModuleType, cases_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(ab, "one_try_client", lambda _: _client(_reply, sent))
    monkeypatch.setattr(ab.claude_tools, "api_key_from_env", lambda: "fake")
    monkeypatch.setattr(ab.claude_tools, "configure_consumption_sink", lambda _: None)
    monkeypatch.setattr(ab.bench, "CHROME", cases_file)  # any file: nothing opens it
    monkeypatch.setattr(ab.bench, "render", _draw)
    extra = tmp_path / "otro.txt"
    extra.write_text("Revisa el aire.\n", "utf-8")
    command = ["--cases", str(cases_file), "--only", "c1", "--extra", str(extra)]
    command.append("--i-have-spend-authorization")

    assert ab.main([*command, "--out", str(EVAL / "dentro")]) == 2
    with pytest.raises(ledger.LedgerError):  # no ledger yet
        ab.main([*command, "--out", str(tmp_path / "out")])
    assert not sent and ab.main(["--create-ledger"]) == 0

    assert ab.main([*command, "--out", str(tmp_path / "out")]) == 0
    assert "Revisa el aire.\n\n" + ab.AFTER in sent[3]["messages"][0]["content"][-1]["text"]
    assert ledger.Purse(ab.LEDGER, ab.BUDGET_USD).spent == len(sent) * Decimal("0.08")
