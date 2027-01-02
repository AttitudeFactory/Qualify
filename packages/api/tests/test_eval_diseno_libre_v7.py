"""DISENOLIBRE v7 (eval): the code picks the direction, the exploration sees no piece made before,
the direction reaches every design turn and nothing is bought or counted twice. No call leaves
this test."""

from __future__ import annotations

import importlib.util
import json
import sys
from decimal import Decimal
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from PIL import Image, ImageDraw

from qualify_api.creative.image_pipeline import free_prompt
from qualify_api.evals import ledger

EVAL = Path(__file__).parents[1] / "evals" / "diseno_libre"
FONT = next((Path(__file__).parents[2] / "creative/src/qualify_creative/fonts").rglob("*.ttf"))
SONNET = "claude-sonnet-5-6"


def _load(name: str, file: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, EVAL / file)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # its dataclasses look themselves up
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def v7() -> ModuleType:
    return _load("eval_diseno_libre_v7", "v7.py")


@pytest.fixture(scope="module")
def comparar() -> ModuleType:
    return _load("eval_diseno_libre_comparar", "comparar.py")


@pytest.fixture
def cases_file(tmp_path: Path) -> Path:
    Image.new("RGBA", (400, 200), (200, 0, 0, 128)).save(tmp_path / "logo.png")
    Image.new("RGB", (300, 200), (0, 120, 0)).save(tmp_path / "foto.jpg")
    Image.new("RGB", (300, 300), (0, 0, 200)).save(tmp_path / "referencia.jpg")
    product = {
        "facts": {"precio": "$ 5"},
        "assets": [{"name": "plato", "path": "foto.jpg", "description": "plato"}],
    }
    path = tmp_path / "cases.json"
    path.write_text(
        json.dumps(
            {
                "brand": {
                    "name": "Marca",
                    "palette": ["#112233"],
                    "fonts": [{"family": "Marca", "path": str(FONT)}],
                    "logo": "logo.png",
                    "reference_images": ["referencia.jpg"],
                },
                "cases": [
                    {"id": "c1", "request": "Anuncia el plato", "format": "4x5", **product},
                    {"id": "c2", "request": "Anuncia el horario", "format": "9x16"},
                ],
            }
        ),
        "utf-8",
    )
    return path


@pytest.fixture
def purse(v7: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(ledger, "LEDGERS", tmp_path / "libros")
    made = ledger.Purse(v7.bench.LEDGER, v7.bench.BUDGET_USD)
    made.create()
    return made


def _direction(titular: str, logo: str, fondo: str, producto: str = "", precio: str = "") -> dict:
    more = {"producto": producto, "precio": precio}
    return {"titular": titular, "logo": logo, "fondo": fondo, "idea": "una idea"} | {
        key: value for key, value in more.items() if value
    }


ARRIBA = _direction("arriba", "abajo", "escena", "centrado", "etiqueta")
ABAJO = _direction("abajo", "arriba_izquierda", "patron", "enmarcado", "franja")
MEDIO = _direction("en_el_medio", "arriba_derecha", "dos_campos", "sale_del_borde", "texto_suelto")
LADO = _direction(
    "en_un_lado", "dentro_de_la_escena", "de_un_color", "dentro_de_una_escena", "junto_al_producto"
)


def _proposed(schema: dict[str, Any], four: list[dict]) -> str:
    fields = schema["properties"]["direcciones"]["items"]["required"]
    return json.dumps({"direcciones": [{key: one[key] for key in fields} for one in four]})


def _client(
    sent: list[dict[str, Any]],
    four: list[dict] | None = None,
    stop_reason: str = "end_turn",
) -> Any:
    """Sonnet proposes `four`; Opus answers a clean page, then approves it."""
    design = "```html\n<!doctype html><p>Hola</p>\n```"

    def create(**kwargs: Any) -> Any:
        sent.append(kwargs)
        if kwargs["model"] == SONNET:
            schema = kwargs["output_config"]["format"]["schema"]
            text = _proposed(schema, four or [ARRIBA, ABAJO, MEDIO, LADO])
            reason = stop_reason
        else:
            review = "Tu HTML actual" in str(kwargs["messages"])
            text, reason = ("approved" if review else design), "end_turn"
        usage = SimpleNamespace(input_tokens=10_000, output_tokens=2_000)
        block = SimpleNamespace(type="text", text=text)
        return SimpleNamespace(
            id="m", usage=usage, model=kwargs["model"], stop_reason=reason, content=[block]
        )

    return SimpleNamespace(
        messages=SimpleNamespace(
            create=create, count_tokens=lambda **_: SimpleNamespace(input_tokens=10_000)
        )
    )


def _draw(page: str, size: tuple[int, int], png: Path) -> None:
    Image.new("RGB", size).save(png)


def _rows(out: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (out / "results.jsonl").read_text("utf-8").splitlines()]


def _loaded(v7: ModuleType, cases_file: Path, repeats: tuple[str, ...] = ()) -> tuple:
    brand, cases = v7.bench.load_cases(cases_file)
    return brand, v7.plan(cases, None, repeats)


def test_distance_and_score_count_only_shared_slots(v7: ModuleType) -> None:
    short = _direction("arriba", "abajo", "patron")
    assert v7.distance(ARRIBA, short) == 1 and v7.distance(ARRIBA, ARRIBA) == 0
    assert v7.distance(ARRIBA, ARRIBA | {"idea": "otra"}) == 0
    assert v7.score(ARRIBA, []) == 0
    assert v7.score(ARRIBA, [ABAJO, short]) == 1  # the closest one


def test_the_highest_score_wins_and_a_tie_is_broken_the_same_way(v7: ModuleType) -> None:
    assert v7.choose([ARRIBA, ABAJO], [ARRIBA], "x") == 1
    four = [ARRIBA, ABAJO, MEDIO, LADO]
    picked = [v7.choose(four, [], f"out:c1:{take}") for take in range(20)]
    assert picked == [v7.choose(four, [], f"out:c1:{take}") for take in range(20)]
    assert len(set(picked)) > 1


def test_the_gate_asks_for_sixty_percent_of_the_shared_slots(v7: ModuleType) -> None:
    two = ARRIBA | {"titular": "abajo", "logo": "arriba_derecha"}  # 2 of 5
    three = two | {"fondo": "patron"}
    assert not v7.needs_more([ARRIBA], [])
    assert v7.needs_more([two], [ARRIBA]) and not v7.needs_more([two, three], [ARRIBA])
    assert v7.needs_more([three], [ARRIBA, three])  # from EVERY one
    short = _direction("arriba", "abajo", "patron")  # 3 slots: 2 are enough
    assert v7.needs_more([short | {"titular": "abajo"}], [short])
    assert not v7.needs_more([short | {"titular": "abajo", "fondo": "escena"}], [short])


def test_slots_that_do_not_apply_are_left_out(v7: ModuleType, cases_file: Path) -> None:
    _, cases = v7.bench.load_cases(cases_file)
    assert v7.slots_for(cases[0]) == ["titular", "logo", "producto", "fondo", "precio"]
    slots = v7.slots_for(cases[1])
    assert slots == ["titular", "logo", "fondo"]
    fields = v7.schema_for(slots)["properties"]["direcciones"]["items"]
    assert fields["required"] == [*slots, "idea"] and set(fields["properties"]) == {*slots, "idea"}
    text = v7.direction_block(_direction("arriba", "abajo", "patron"))["text"]
    assert "Precio" not in text and "Producto" not in text
    assert "- Fondo: un patrón" in text and "- Idea: una idea" in text


@pytest.mark.parametrize(
    "answer",
    [
        "no es json",
        "[]",
        {"direcciones": [ARRIBA] * 3},
        {"direcciones": [ARRIBA] * 3 + [ARRIBA | {"otro": "x"}]},
        {"direcciones": [ARRIBA] * 3 + [ARRIBA | {"titular": "diagonal"}]},
        {"direcciones": [ARRIBA] * 3 + [ARRIBA | {"titular": []}]},
    ],
)
def test_directions_outside_the_schema_are_refused(v7: ModuleType, answer: Any) -> None:
    text = answer if isinstance(answer, str) else json.dumps(answer)
    with pytest.raises(ValueError):
        v7.read_directions(text, list(v7.SLOTS))


def test_the_exploration_sees_no_reference_and_every_design_turn_sees_the_direction(
    v7: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    brand, pieces = _loaded(v7, cases_file)
    out, sent = tmp_path / "out", []
    assert v7.run(_client(sent), brand, pieces[:1], out, purse, _draw) == 0

    explored, first, review = sent
    reference = free_prompt.image_block(brand.references[0].read_bytes())
    content = explored["messages"][0]["content"]
    assert reference not in content and "referencia" not in str(content)
    assert sum(block["type"] == "image" for block in content) == 2  # logo and photo
    assert (explored["model"], explored["max_tokens"]) == (SONNET, 8_000)
    assert explored["system"] == v7.EXPLORE_SYSTEM
    assert explored["output_config"]["effort"] == "medium"
    assert explored["output_config"]["format"]["type"] == "json_schema"

    record = json.loads((out / "c1" / "direction.json").read_text("utf-8"))
    block = v7.direction_block(record["chosen"])
    order = v7.bench.order(brand, pieces[0].case)
    plain = free_prompt.first_turn(order)
    assert first["messages"][0]["content"] == [*plain[:-1], block, plain[-1]]
    assert reference in first["messages"][0]["content"]
    turn = review["messages"][0]["content"]
    assert turn[-2] == block and "Problemas que debes corregir" in turn[-1]["text"]
    for call in (first, review):
        assert call["system"] == free_prompt.SYSTEM
        assert call["output_config"] == {"effort": "medium"}
    (row,) = _rows(out)
    assert (row["status"], row["rounds"], row["version"]) == ("ok", 2, "diseno-libre-v7-eval")
    # US$0.04 the exploration, US$0.08 each design call: one piece in the ledger
    assert Decimal(row["usd"]) == Decimal("0.20") == purse.spent
    assert Decimal(row["usd_exploration"]) == Decimal("0.04")
    assert record["version"] == v7.VERSION and len(record["candidates"]) == 4


def test_without_the_seam_v6_sends_what_it_sent(
    v7: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    brand, cases = v7.bench.load_cases(cases_file)
    sent: list[dict[str, Any]] = []
    v7.bench.run(_client(sent), brand, cases[:1], tmp_path / "v6", purse, _draw)
    order = v7.bench.order(brand, cases[0])
    assert sent[0]["messages"][0]["content"] == free_prompt.first_turn(order)
    assert sent[0]["output_config"] == {"effort": "medium"}


def test_the_gate_asks_once_more_and_keeps_the_best_of_eight(
    v7: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    brand, pieces = _loaded(v7, cases_file, ("c1:1",))
    out, sent = tmp_path / "out", []
    # the four of every answer are the same: once one is chosen, no other piece is far from it
    assert v7.run(_client(sent, four=[ARRIBA] * 4), brand, pieces, out, purse, _draw) == 0
    rows = _rows(out)
    assert [row["gate_fired"] for row in rows] == [False, True, True]
    record = json.loads((out / "c1-toma2" / "direction.json").read_text("utf-8"))
    assert len(record["candidates"]) == len(record["scores"]) == 8
    assert record["against"] == ["c1", "c2"] and record["take"] == 2
    assert record["seed"] == "out:c1:2"
    assert sum(call["model"] == SONNET for call in sent) == 5


def test_a_cut_run_resumes_with_the_same_history_and_buys_nothing_twice(
    v7: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    brand, pieces = _loaded(v7, cases_file, ("c1:1",))
    out, sent = tmp_path / "out", []
    client = _client(sent)
    create = client.messages.create

    def cut(**kwargs: Any) -> Any:
        if kwargs["model"] != SONNET and "horario" in str(kwargs["messages"]):
            raise TimeoutError("no answer")
        return create(**kwargs)

    client.messages.create = cut
    assert v7.run(client, brand, pieces, out, purse, _draw) == 1
    (out / "history.json").unlink()  # cut before it was written: direction.json is enough
    client.messages.create = create
    assert v7.run(client, brand, pieces, out, purse, _draw) == 0

    history = json.loads((out / "history.json").read_text("utf-8"))["pieces"]
    assert [entry["id"] for entry in history] == ["c1", "c2", "c1-toma2"]
    assert [row["id"] for row in _rows(out)] == ["c1", "c2", "c1-toma2"]
    assert sum(call["model"] == SONNET for call in sent) == 3
    calls = len(sent)
    assert v7.run(client, brand, pieces, out, purse, _draw) == 0
    assert len(sent) == calls


def test_history_counts_the_last_six_only(
    v7: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    brand, pieces = _loaded(v7, cases_file, ("c1:7",))
    out = tmp_path / "out"
    assert v7.run(_client([]), brand, pieces, out, purse, _draw) == 0
    record = json.loads((out / "c1-toma8" / "direction.json").read_text("utf-8"))
    assert record["against"] == [piece.case["id"] for piece in pieces[-7:-1]]


@pytest.mark.parametrize("reason", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_a_piece_with_no_direction_is_not_made(
    v7: ModuleType, cases_file: Path, purse: Any, tmp_path: Path, reason: str
) -> None:
    brand, pieces = _loaded(v7, cases_file)
    out, sent = tmp_path / "out", []
    assert v7.run(_client(sent, stop_reason=reason), brand, pieces[:1], out, purse, _draw) == 0
    (row,) = _rows(out)
    assert (row["status"], row["reason"]) == ("not_made", f"no direction: {reason}")
    assert row["direction"] is None and Decimal(row["usd"]) == Decimal("0.04")
    assert [call["model"] for call in sent] == [SONNET]
    assert not (out / "history.json").exists() and not (out / "c1" / "final.png").exists()


def test_a_budget_that_does_not_pay_the_exploration_sends_nothing(
    v7: ModuleType, cases_file: Path, purse: Any, tmp_path: Path
) -> None:
    brand, pieces = _loaded(v7, cases_file)
    out, sent = tmp_path / "out", []
    purse.write("antes", v7.bench.BUDGET_USD - Decimal("0.05"), "otro|")
    assert v7.run(_client(sent), brand, pieces, out, purse, _draw) == 1
    assert not sent and not (out / "results.jsonl").exists()


def test_without_authorization_nothing_is_sent(
    v7: ModuleType, cases_file: Path, purse: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(v7, "one_try_client", lambda _: pytest.fail("a client was built"))
    assert v7.main(["--cases", str(cases_file), "--repeat", "c1:2"]) == 0
    assert v7.main(["--cases", str(cases_file), "--repeat", "nada:2"]) == 2
    assert purse.spent == 0


def _piece(folder: Path, box: tuple[int, int, int, int]) -> None:
    folder.mkdir(parents=True)
    image = Image.new("RGB", (1080, 1350), "white")
    ImageDraw.Draw(image).rectangle(box, fill="black")
    image.save(folder / "final.png")


def test_layouts_are_compared_and_the_sheets_do_not_name_a_version(
    comparar: ModuleType, tmp_path: Path
) -> None:
    top, bottom = (100, 100, 500, 400), (600, 900, 1000, 1200)
    v6, v7_out = tmp_path / "v6", tmp_path / "siete"
    for folder, box in ((v6 / "a", top), (v6 / "b", bottom), (v6 / "a2", top)):
        _piece(folder, box)
    for folder, box in ((v7_out / "a", top), (v7_out / "b", top), (v7_out / "a-toma2", bottom)):
        _piece(folder, box)
    old = comparar.given([f"a={v6 / 'a'}", f"b={v6 / 'b'}", f"a={v6 / 'a2'}"])
    before = comparar.summarize(old)
    assert (before.pairs, before.alike) == (1, 0) and before.takes["a"][0] == pytest.approx(1)
    after = comparar.summarize(comparar.made(v7_out))
    assert after.alike == 1 and after.top == pytest.approx(1) and after.takes["a"][0] < 0.5

    sheets = tmp_path / "hojas"
    args = ["--v6", f"a={v6 / 'a'}", "--v6", f"b={v6 / 'b'}", "--v7", str(v7_out)]
    assert comparar.main([*args, "--sheets", str(sheets)]) == 0
    names = sorted(path.name for path in sheets.iterdir())
    assert names == ["caso-a.png", "caso-b.png", "clave.json", "contacto.png"]
    key = json.loads((sheets / "clave.json").read_text("utf-8"))
    assert all(sorted(sides.values()) == ["v6", "v7"] for sides in key.values())
    assert set(key["a"]) == {"izquierda", "derecha"}
    assert comparar.main(["--v6", f"a={tmp_path}"]) == 2
