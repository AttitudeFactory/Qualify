"""`dev/screen_pr.py` (m-25456134): what a PR that changes a screen says, and the weekly count.

Offline: `gh` is a fake. The place of `check` in `just merge` is in `test_merge_gate.py`.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "dev" / "screen_pr.py"
NOW = datetime(2026, 12, 31, 12, tzinfo=timezone(timedelta()))

SEEN_AND_AUTHOR = """## Pantalla

- Vista a 360 px: sí — lista vacía y con datos
- Escrito por: programador
"""
ORIGIN_LINES = """- Origen: #41
- Lo encontró: cliente, por WhatsApp
- Lo habría atrapado: probar la pantalla
"""
FIX_BODY = SEEN_AND_AUTHOR + ORIGIN_LINES


@pytest.fixture(scope="module")
def screen() -> Iterator[ModuleType]:
    spec = importlib.util.spec_from_file_location("screen_pr", SCRIPT)
    assert spec and spec.loader
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = loaded  # dataclasses look their module up
    try:
        spec.loader.exec_module(loaded)
        yield loaded
    finally:
        sys.modules.pop(spec.name, None)


def _check(
    screen: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    body: str,
    *,
    title: str = "feat(ui): a screen",
    files: tuple[str, ...] = ("Qualify/menu.py",),
) -> int:
    def gh(*args: str) -> str:
        if "/files" not in args[0]:
            return json.dumps({"title": title, "body": body})
        assert "--paginate" in args  # a PR can have more than 100 files
        return "".join(f"{name}\n" for name in files)

    monkeypatch.setattr(screen, "gh", gh)
    return screen.main(["check", "7", "--repo", "o/r"])


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("Qualify/menu.py", True),
        ("Qualify/ui/timeline.py", True),
        ("assets/styles.css", True),
        ("Qualify/test_menu.py", False),
        ("Qualify/conftest.py", False),
        ("assets/tests/sample.png", False),
        ("Qualify/ui/tests/helpers.py", False),
        ("packages/api/src/qualify_api/inbox.py", False),
        ("tests/e2e/test_menu.py", False),
        ("docs/Qualify/notes.md", False),
    ],
)
def test_what_a_screen_file_is(screen: ModuleType, path: str, expected: bool) -> None:
    assert screen.is_screen_file(path) is expected


@pytest.mark.parametrize("files", [("packages/api/x.py",), ("Qualify/test_menu.py",), ()])
def test_a_pr_without_screen_files_passes_in_silence(
    screen: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    files: tuple[str, ...],
) -> None:
    assert _check(screen, monkeypatch, "", files=files) == 0
    assert capsys.readouterr() == ("", "")


def test_one_screen_file_among_many_is_enough(
    screen: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = (*(f"docs/{n}.md" for n in range(150)), "assets/logo.svg")
    assert _check(screen, monkeypatch, "", files=files) == 1


def test_a_screen_pr_without_the_section_fails_and_gets_the_two_lines(
    screen: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _check(screen, monkeypatch, "## Qué trae\n\nUna pantalla.") == 1
    said = capsys.readouterr().err
    assert "falta «Vista a 360 px»" in said and "falta «Escrito por»" in said
    assert "## Pantalla\n- Vista a 360 px: sí — <estados vistos>\n- Escrito por:" in said
    assert "Origen" not in said


def test_a_fix_needs_the_three_extra_lines(
    screen: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    title = "fix(chats): the reply box"
    assert _check(screen, monkeypatch, SEEN_AND_AUTHOR, title=title) == 1
    said = capsys.readouterr().err
    for key in ("Origen", "Lo encontró", "Lo habría atrapado"):
        assert f"falta «{key}»" in said and f"- {key}: <" in said
    assert "falta «Vista a 360 px»" not in said
    assert _check(screen, monkeypatch, FIX_BODY, title=title) == 0


@pytest.mark.parametrize(
    "body",
    [
        SEEN_AND_AUTHOR,
        SEEN_AND_AUTHOR.replace("\n", "\r\n"),
        "## Pantalla\n* **Vista a 360 px:** SI, con datos\n* **Escrito por**: Herwin",
        "## pantalla\nVista a 360px: no - el cambio es solo del servidor\nescrito por: x",
        "## Pantalla\n- Vista a 360 px: No aplica: nada visible\n- Escrito por: x\n## Más",
        "<!-- guía -->\n## Pantalla\n- Vista a 360 px: sí (vacía y llena)\n- Escrito por: x",
        "  <!-- guía -->\n" + SEEN_AND_AUTHOR,
        "```solo``` en una línea\n" + SEEN_AND_AUTHOR,
        "## Pantalla\n- Vista a 360 px: sí — ventanas de <500 px y >640 px\n- Escrito por: x",
        "## Pantalla\n- Vista a 360 px: sí — el `<select>` abierto\n- Escrito por: x",
        "## Pantalla\n- Vista a 360 px: sí — vacío (<https://example.com>)\n- Escrito por: x",
        "## Pantalla\n- Vista a 360 px: sí — vacío\n- Escrito por: Ana <ana@x.co>",
        SEEN_AND_AUTHOR.replace("## Pantalla", "## Pantalla:"),
        SEEN_AND_AUTHOR.replace("## Pantalla", " ## Pantalla"),
        SEEN_AND_AUTHOR.replace("\n- ", "\n- [x] "),
    ],
)
def test_a_complete_section_passes(
    screen: ModuleType, monkeypatch: pytest.MonkeyPatch, body: str
) -> None:
    assert _check(screen, monkeypatch, body) == 0


@pytest.mark.parametrize(
    "body",
    [
        f"<!--\n{SEEN_AND_AUTHOR}-->",
        f"<!--\n{SEEN_AND_AUTHOR}",
        f"```markdown\n{SEEN_AND_AUTHOR}```",
        f"~~~\n{SEEN_AND_AUTHOR}~~~",
        f"  ````\n```\n{SEEN_AND_AUTHOR}```\n  ````",
        SEEN_AND_AUTHOR.replace("## Pantalla", "## Otra cosa"),
        SEEN_AND_AUTHOR.replace("## Pantalla", "## Pantalla\n\n## Otra cosa"),
    ],
    ids=["comment", "open comment", "fence", "tildes", "nested", "heading", "next heading"],
)
def test_a_quoted_or_misplaced_section_does_not_count(
    screen: ModuleType, monkeypatch: pytest.MonkeyPatch, body: str
) -> None:
    assert _check(screen, monkeypatch, body) == 1


@pytest.mark.parametrize(
    ("line", "value"),
    [
        ("Vista a 360 px", "sí — <estados vistos>"),
        ("Vista a 360 px", "sí"),
        ("Vista a 360 px", "sí —"),
        ("Vista a 360 px", "sin probar — no dio tiempo"),
        ("Vista a 360 px", "quizá — algo"),
        ("Escrito por", "<agente o persona>"),
        ("Escrito por", ""),
        ("Origen", "<#PR que metió el error, m-<id>, o «no se sabe»>"),
        ("Origen", "un cambio anterior"),
        ("Lo encontró", "<cliente | fundador | equipo | agente | prueba automática>"),
        ("Lo encontró", "un usuario"),
        ("Lo encontró", "equipos"),
        ("Lo habría atrapado", "más cuidado"),
    ],
)
def test_a_line_that_does_not_answer_is_rejected(screen: ModuleType, line: str, value: str) -> None:
    body = re.sub(rf"(?m)^- {line}:.*$", f"- {line}: {value}", FIX_BODY)
    assert body != FIX_BODY
    assert [p for p in screen.problems(body, True) if f"«{line}»" in p]
    assert len(screen.problems(body, True)) == 1


@pytest.mark.parametrize(
    ("line", "value"),
    [
        ("Origen", "m-25434918"),
        ("Origen", "«no se sabe»"),
        ("Origen", "No se sabe, es de antes"),
        ("Lo encontró", "Prueba automatica del navegador"),
        ("Lo habría atrapado", "nada de eso: fue el proveedor"),
    ],
)
def test_other_ways_to_answer(screen: ModuleType, line: str, value: str) -> None:
    body = re.sub(rf"(?m)^- {line}:.*$", f"- {line}: {value}", FIX_BODY)
    assert not screen.problems(body, True)


@pytest.mark.parametrize("title", ["fix(a): x", "fix: x", "fix!: x"])
def test_which_titles_are_a_fix(screen: ModuleType, title: str) -> None:
    assert screen.kind(title) == "fix"
    assert screen.kind(title.replace("fix", "feat")) == "feat"
    assert screen.kind(title.replace("fix", "fixup")) is None


def test_the_printed_block_passes_once_it_is_filled(screen: ModuleType) -> None:
    heading, *lines = screen.block(True).splitlines()
    assert len(screen.problems(screen.block(True), True)) == 5
    said = ("sí — vacío", "programador", "#1, m-2", "cliente", "nada de eso")
    filled = [f"{line.split(':')[0]}: {a}" for line, a in zip(lines, said, strict=True)]
    assert not screen.problems("\n".join([heading, *filled]), True)


@pytest.mark.skipif(sys.platform == "win32", reason="a shebang stub")
def test_gh_failing_is_not_an_incomplete_section(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The script as `just` runs it, with a `gh` that fails."""
    gh = tmp_path / "gh"
    gh.write_text("#!/bin/sh\necho 'HTTP 502' >&2\nexit 1\n")
    gh.chmod(0o755)
    done = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "check", "7", "--repo", "o/r"],
        env={"PATH": str(tmp_path)},
    )
    assert done.returncode == 2 and "HTTP 502" in capfd.readouterr().err


# --- report ---------------------------------------------------------------------------


def _node(number: int, title: str, days_ago: float, body: str = "", *paths: str) -> dict:
    merged = (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "number": number,
        "title": title,
        "body": body,
        "mergedAt": merged,
        "files": {
            "pageInfo": {"hasNextPage": False},
            "nodes": [{"path": p} for p in paths or ("Qualify/menu.py",)],
        },
    }


def _fake_github(
    screen: ModuleType, monkeypatch: pytest.MonkeyPatch, nodes: list[dict], limit: int = 1000
) -> list[str]:
    """`gh api` over `nodes`: the search, by date or by ticket, two to a page."""
    asked: list[str] = []

    def gh(*args: str) -> str:
        if args[0] != "graphql":
            number = re.search(r"/pulls/(\d+)", args[0])
            assert number
            if "/files" in args[0]:
                return "docs/a.md\nQualify/last.py\n"
            found = [n for n in nodes if n["number"] == int(number[1])]
            if not found:
                raise screen.GhError("gh: Not Found (HTTP 404)")
            return json.dumps(found[0])
        options = dict(a.split("=", 1) for a in args if "=" in a)
        asked.append(options["q"])
        if dates := re.search(r"merged:(\S+)\.\.(\S+)", options["q"]):
            hits = [n for n in nodes if dates[1] <= n["mergedAt"] <= dates[2]]
        else:
            ticket = re.search(r'"(m-\d+)" in:title', options["q"])
            assert ticket
            hits = [n for n in nodes if ticket[1] in n["title"]]
        start = int(options.get("cursor", 0))
        page = {
            "issueCount": len(hits),
            "pageInfo": {"hasNextPage": start + 2 < len(hits), "endCursor": str(start + 2)},
            "nodes": hits[start : start + 2],
        }
        return json.dumps({"data": {"search": page}})

    monkeypatch.setattr(screen, "gh", gh)
    monkeypatch.setattr(screen, "SEARCH_LIMIT", limit)
    return asked


def _body(author: str = "", origin: str = "", found: str = "agente") -> str:
    lines = ["## Pantalla", "- Vista a 360 px: sí — vacío", f"- Escrito por: {author}"]
    if origin:
        lines += [f"- Origen: {origin}", f"- Lo encontró: {found}"]
        lines += ["- Lo habría atrapado: dibujarla antes"]
    return "\n".join(lines)


def test_a_feature_counts_when_a_fix_names_it_within_seven_days(
    screen: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    nodes = [
        # Features of the current window (7 to 14 days ago).
        _node(1, "feat(a): named by number (m-100)", 13, _body("programador")),
        _node(2, "feat(a): named by ticket (m-200)", 10, _body("Programador.")),
        _node(3, "feat(a): named too late (m-300)", 12),
        _node(4, "feat(a): never named (m-400)", 8),
        _node(5, "feat(a): no screen (m-500)", 9, "", "packages/api/x.py"),
        _node(6, "feat(a): too new for this window (m-600)", 6),
        # One of the previous window (14 to 21 days ago).
        _node(7, "feat(a): old (m-700)", 20),
        # The fixes. #15 is not a screen PR: what it names still counts.
        _node(11, "fix(a): one", 6.5, _body("x", "#1", "cliente")),
        _node(12, "fix(a): two", 5, _body("x", "m-200")),
        _node(13, "fix(a): late", 4, _body("x", "#3")),
        _node(14, "fix(a): guess", 3, _body("x", "no se sabe, quizá #4")),
        _node(15, "fix(a): server", 15, _body("x", "#7"), "packages/api/x.py"),
        _node(16, "fix(a): unsaid", 2),
    ]
    _fake_github(screen, monkeypatch, nodes)
    result = screen.report("o/r", 7, NOW)

    current, previous = result["current"], result["previous"]
    assert current["features_fixed_within_7_days"]["of"] == 4
    assert current["features_fixed_within_7_days"]["fixed"] == 2
    assert current["features_fixed_within_7_days"]["fixes_naming_origin"] == 3
    assert current["features_fixed_within_7_days"]["pct"] == 50.0
    # Its only fix in time is not a screen PR: what it names counts, but there is no rate.
    assert previous["features_fixed_within_7_days"] == {
        "merged_from": "2026-12-10T12:00:00Z",
        "merged_before": "2026-12-17T12:00:00Z",
        "fixed": 1,
        "of": 1,
        "fixes_naming_origin": 0,
        "pct": None,
    }
    # The last seven days: #6, #11, #12, #13, #14, #16.
    assert current["screen_prs"] == 6
    assert current["complete_section"] == {"count": 4, "pct": 66.7}
    assert current["seen_360px"] == {"sí": 4, "no aplica": 0, "no": 0, "sin dato": 2}
    assert current["fix_prs"] == {
        "count": 5,
        "pct_of_screen_prs": 83.3,
        "with_known_origin_pct": 60.0,
    }
    assert current["found_by"]["cliente"] == 1 and current["found_by"]["agente"] == 3
    assert current["found_by"]["sin dato"] == 1
    assert current["would_have_caught"]["dibujarla antes"] == 4
    assert current["origin_pr_written_by"] == {"programador": 2, "sin dato": 3}


def test_without_a_screen_fix_naming_an_origin_there_is_no_percentage(
    screen: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    nodes = [
        _node(1, "feat(a): x", 13),
        _node(2, "fix(a): origin unknown", 10, _body("x", "no se sabe")),
        _node(3, "fix(a): says nothing", 9),
    ]
    _fake_github(screen, monkeypatch, nodes)
    found = screen.report("o/r", 7, NOW)["current"]["features_fixed_within_7_days"]
    assert (found["of"], found["fixes_naming_origin"], found["pct"]) == (1, 0, None)

    nodes.append(_node(4, "fix(a): names another PR", 8, _body("x", "#999")))
    found = screen.report("o/r", 7, NOW)["current"]["features_fixed_within_7_days"]
    assert (found["fixed"], found["fixes_naming_origin"], found["pct"]) == (0, 1, 0.0)


def test_an_origin_older_than_the_windows_is_looked_up(
    screen: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    nodes = [
        _node(1, "feat(a): long ago (m-100)", 90, _body("Ana")),
        _node(2, "feat(a): long ago (m-200)", 80, _body("Beto")),
        _node(3, "fix(a): later on the same ticket (m-200)", 9, _body("Caro", "no se sabe")),
        _node(11, "fix(a): by number", 1, _body("x", "#1")),
        _node(12, "fix(a): by ticket", 1, _body("x", "m-200")),
        _node(13, "fix(a): not a PR", 1, _body("x", "#999")),
    ]
    asked = _fake_github(screen, monkeypatch, nodes)
    written = screen.report("o/r", 7, NOW)["current"]["origin_pr_written_by"]
    assert written == {"ana": 1, "beto": 1, "sin dato": 1}
    assert [q for q in asked if "in:title" in q] == ['repo:o/r is:pr is:merged "m-200" in:title']


def test_more_results_than_a_search_gives_are_split_by_date(
    screen: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    nodes = [_node(n, "feat(a): x", n / 2) for n in range(1, 13)]
    asked = _fake_github(screen, monkeypatch, nodes, limit=3)
    found = screen.merged_between("o/r", NOW - timedelta(days=7), NOW)
    assert sorted(pr.number for pr in found) == list(range(1, 13))
    assert len(set(asked)) > 4


def test_a_pr_with_more_than_100_files_is_read_whole(
    screen: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    node = _node(1, "feat(a): big", 1, "", "docs/a.md")
    node["files"]["pageInfo"]["hasNextPage"] = True
    _fake_github(screen, monkeypatch, [node])
    [found] = screen.merged_between("o/r", NOW - timedelta(days=7), NOW)
    assert found.screen
