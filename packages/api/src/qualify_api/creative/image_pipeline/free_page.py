"""The HTML of a free design («Diseño libre»): read, checked and written again.

The model's document is untrusted. It is parsed, checked against an allow-list, and only what was
checked is written, in the form the `free_still` template takes (packages/render/CONTRACT.md): at
most one <style>, files by name (`asset:NAME`), nothing else. The render service checks it again.

Facts belong to the system. The model writes `{{key}}`; here it becomes the saved value, escaped.
A digit the model typed, a key that does not exist, two facts that touch («$22.000» and «50» read
«$22.00050»), a letter that only looks Latin and any text made by CSS are violations. Characters
that draw nothing are dropped before anything is read, so they never split a word or join two facts.

What this cannot see, and a person approving the piece still has to: a number or a word drawn as a
shape (SVG paths), or already printed in a photo; words hidden or covered by the layout, or facts
that only the CSS puts together (only the price is measured, `free_run`). Numbers in words and
promises are not judged here but in `free_checks`.
"""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from html.parser import HTMLParser

APPROVED = "approved"
#: the render service refuses more
MAX_HTML_CHARS = 200_000

PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")
_VOID = frozenset({"br", "hr", "img"})
#: the same list as `packages/render/templates/free_still/manifest.json` (a test compares them)
TAGS = _VOID | frozenset(
    "div span p h1 h2 h3 h4 h5 h6 strong em b i u s sup sub small ul li section article header "
    "footer main aside figure figcaption blockquote table thead tbody tr td th svg g path "
    "rect circle ellipse line polyline polygon defs lineargradient radialgradient stop clippath "
    "mask text tspan textpath pattern marker symbol use image filter fegaussianblur feoffset "
    "feblend fecolormatrix fecomposite feflood femerge femergenode feturbulence fedisplacementmap "
    "femorphology fedropshadow fecomponenttransfer fefunca fefuncr fefuncg fefuncb".split()
)
#: two words may be glued by one of these, or a word cut by it: only the CSS says which
_INLINE = frozenset("span strong em b i u s sup sub small tspan".split())
#: they draw nothing
_DROPPED = frozenset({"meta", "title", "desc"})
#: a lazy photo is never loaded in a still, a photo that fails stops it (its alt is never drawn),
#: and the namespaces are implied in HTML
_DROPPED_ATTRS = frozenset({"loading", "decoding", "alt", "xmlns", "xmlns:xlink"})
_LINKS = frozenset({"src", "href", "xlink:href"})
_BANNED_ATTRS = frozenset(
    "srcset imagesrcset action formaction data poster background ping manifest srcdoc http-equiv "
    "attributionsrc".split()
)
_ATTR_NAME = re.compile(r"[a-z_][a-z0-9_:.-]*")
_ASSET = re.compile(r"asset:([A-Za-z0-9_-]+)")
_ID = re.compile(r"#[\w-]+", re.ASCII)
#: tab and new line are the only ones allowed. A form feed or a carriage return ends a CSS string
#: for Chrome, so it could hide a url() from the checks below
_CONTROL = re.compile(r"[\0-\x08\x0b-\x1f\x7f]")
#: they turn the order of the characters around: «$05» reads «$50»
_BIDI = re.compile("[\u202a-\u202e\u2066-\u2069]")
#: like the ones of the category Cf (soft hyphen, zero-width space, joiners), they draw nothing
_INVISIBLE = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0\U000e0000-\U000e0fff]"
)
#: letters of a Latin word that no accent explains; «ı» is not here, it passes for an «i»
_LATIN = frozenset("ªºæÆœŒøØßłŁðÐþÞđĐ")

_URL = re.compile(
    r"url\(\s*(['\"]?)(?:asset:([A-Za-z0-9_-]+)|#[\w-]+)\1\s*\)", re.IGNORECASE | re.ASCII
)
_LOADERS = re.compile(
    r"url\(|image-set|cross-fade|(?<![\w-])(?:src|image|element|paint)\(|expression\(",
    re.IGNORECASE,
)
_EXTERNAL = re.compile(
    r"//|(?:^|[\s'\"(])(?:https?|wss?|ftp|file|data|blob|javascript|vbscript):", re.IGNORECASE
)
_AT_RULE = re.compile(r"@([\w-]*)")
_AT_RULES = frozenset({"media", "supports", "keyframes", "-webkit-keyframes", "layer", "container"})

#: the properties whose value Chrome draws as text, with what each may say
_SYMBOLS = "•·●○■□◆◇▲▼►▶★☆✦✧✓✔→←↑↓«»“”‘’‹›…—–|/+~*♥❤ -"
_WRITES = re.compile(
    r"(?<![\w.#-])(?:-webkit-)?(content|list-style(?:-type)?|text-overflow|hyphenate-character|"
    r"text-emphasis(?:-style)?|unicode-bidi|text-security)\s*:([^;}]*)",
    re.IGNORECASE,
)
_CONTENT = re.compile(
    rf"none|normal|\"[{re.escape(_SYMBOLS)}]{{0,3}}\"|'[{re.escape(_SYMBOLS)}]{{0,3}}'"
)
_LIST_WORDS = frozenset({"none", "disc", "inside", "outside", "inherit", "initial", "unset"})


#: an inline tag, in the visible text. No document has it: control characters are refused
_CUT = "\x1f"
#: a fact, in the text that tells which ones touch: one with a figure, and any other
_FIGURE, _FACT = "\x1d", "\x1e"
#: two facts with only this between them read as one: a thin space is not seen as a space. Between
#: tags only the CSS says whether they touch, so there only two figures are refused («Cedritos» and
#: «frente al parque», each in its own <span>, may be two lines)
_THIN = ".,'’\u2006\u2008-\u200a\u202f"
#: the ones that look like the point or the comma of a figure, and only between two of them
_POINTS = "\u00b7\u02d9\u066b\u066c\u201a\u2024\u2027\u2219\u22c5\uff0c\uff0e"
_JOINED = re.compile(f"[\x1d\x1e][{_THIN}]*(?=[\x1d\x1e])|\x1d[{_THIN}{_POINTS}\x1f]*(?=\x1d)")


@dataclass
class Page:
    """The document as it was written again. `unsafe` keeps it from being drawn; `invented` only
    keeps the drawing from being the final piece, so that the model can see it and fix it."""

    html: str = ""
    css: str = ""
    unsafe: list[str] = field(default_factory=list)
    invented: list[str] = field(default_factory=list)
    #: all the visible text, a line for each block, with the facts in it. Read twice: with the
    #: inline tags as spaces («Estamos aquí», two spans in two lines) and as nothing («Pizza», its
    #: first letter apart), because only the CSS says which one is seen
    text: str = ""
    glued: str = ""
    #: the same two without the facts: only what the model wrote
    written: tuple[str, str] = ("", "")
    #: the same two with each fact as its `{{key}}`, and what each key says
    keyed: tuple[str, str] = ("", "")
    facts: dict[str, str] = field(default_factory=dict)
    #: the keys it shows, in order
    keys: list[str] = field(default_factory=list)
    #: the keys of each block where the model wrote no word at all
    alone: list[tuple[str, ...]] = field(default_factory=list)

    @property
    def problems(self) -> list[str]:
        return list(dict.fromkeys(self.unsafe + self.invented))


def _numeric(text: str) -> bool:
    return any(char.isnumeric() for char in text)


def _drawn(text: str) -> str:
    """Without the characters that draw nothing."""
    return _INVISIBLE.sub("", "".join(c for c in text if unicodedata.category(c) != "Cf"))


def _foreign(char: str) -> bool:
    """A letter that is not of a Latin word: Cyrillic, Greek, mathematical, circled…"""
    if not char.isalpha() and " LETTER " not in unicodedata.name(char, ""):
        return False
    return not unicodedata.normalize("NFD", char)[0].isascii() and char not in _LATIN


class _Rewriter(HTMLParser):
    def __init__(self, facts: Mapping[str, str], assets: Collection[str]) -> None:
        super().__init__(convert_charrefs=True)
        self.facts, self.assets, self.page = facts, assets, Page()
        self.styles: list[str] = []
        self.body: list[str] = []
        self.root: dict[str, str] = {"html": "", "body": ""}
        self.shown: list[str] = []
        self.wrote: list[str] = []
        self.bare: list[str] = []  # what the model wrote, with nothing between its pieces
        self.joint: list[str] = []  # the facts only as their marks
        self._inside = ""  # "style", "title" or "desc"

    def _unsafe(self, why: str) -> None:
        self.page.unsafe.append(why)

    def _known(self, name: str) -> None:
        if name not in self.assets:
            self._unsafe(f"no existe el recurso asset:{name}")

    def css(self, css: str, *, declares: bool = True) -> None:
        """What a stylesheet or an attribute may say. Without escapes and comments there is only
        one way to write `url(`, so the text is searched as it is and written as it is.
        `declares`: it has declarations, and not only the value of an SVG attribute."""
        if "<" in css and declares:
            self._unsafe("el CSS no puede llevar «<»")
        if "\\" in css or "/*" in css:
            self._unsafe("el CSS va sin barras invertidas ni comentarios")
        for match in _URL.finditer(css):
            if match[2]:
                self._known(match[2])
        rest = _URL.sub(" ", css)
        if _LOADERS.search(rest):
            self._unsafe("url() solo admite asset:NOMBRE o #id, sin image-set() ni src()")
        if _EXTERNAL.search(rest):
            self._unsafe("sin direcciones externas ni rutas de archivo")
        if "{{" in css:
            self._unsafe("los {{datos}} van solo en texto visible, no en CSS ni en atributos")
        if not declares:
            return
        for rule in _AT_RULE.findall(css):
            if rule.lower() not in _AT_RULES:
                self._unsafe(f"CSS no permitido: @{rule[:40]}")
        for name, value in _WRITES.findall(css):
            self._writes(name.lower(), value.replace("!important", "").strip())

    def _writes(self, name: str, value: str) -> None:
        low = value.lower()
        if name == "content":
            fine = _CONTENT.fullmatch(low)
        elif name.startswith("list-style"):
            fine = _LIST_WORDS.issuperset(low.split())
        elif name == "text-security":  # dots instead of the letters
            fine = low == "none"
        elif name == "unicode-bidi":
            fine = "override" not in low and "var(" not in low
        else:
            fine = not re.search(r"[\"']|var\(|attr\(", low)
        if not fine:
            self.page.invented.append(
                f"el CSS no escribe texto: «{name}: {value[:40]}». En content, solo vacío o un "
                "símbolo; en las listas, solo none o disc"
            )

    def _attrs(self, tag: str, attrs: list[tuple[str, str | None]]) -> str:
        out = []
        for name, given in attrs:
            value = given or ""
            if name in _DROPPED_ATTRS:
                continue
            banned = name in _BANNED_ATTRS or name.startswith("on")
            # on a list it is a numbering («1», «i»)
            if banned or not _ATTR_NAME.fullmatch(name) or (name == "type" and tag in ("ul", "li")):
                self._unsafe(f"atributo no permitido: {name[:40]}")
                continue
            if name in _LINKS:
                asset = _ASSET.fullmatch(value)
                if asset and tag in ("img", "image"):
                    self._known(asset[1])
                elif tag == "img" or not _ID.fullmatch(value):
                    self._unsafe(f"{name} solo admite asset:NOMBRE en una imagen, o #id")
                    continue
            else:
                self.css(value, declares=name == "style")
            out.append(f' {name}="{html.escape(value)}"')
        if tag == "img" and not any(name == "src" for name, _ in attrs):
            self._unsafe("cada <img> lleva src con asset:NOMBRE")
        return "".join(out)

    def _break(self, tag: str) -> None:
        for parts in (self.shown, self.wrote, self.joint):
            parts.append(_CUT if tag in _INLINE else "\n")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("html", "body"):
            self.root[tag] += self._attrs(tag, attrs)
        elif tag in _DROPPED:
            self._inside = tag if tag != "meta" else self._inside
        elif tag == "head":
            return
        elif tag == "style":
            self._inside = tag
            self.styles.append("")
        elif tag not in TAGS:
            self._unsafe(f"etiqueta no permitida: <{tag[:40]}>")
        else:
            self._break(tag)
            self.body.append(f"<{tag}{self._attrs(tag, attrs)}>")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag == self._inside:
            self._inside = ""
        elif tag in TAGS and tag not in _VOID:
            self._break(tag)
            self.body.append(f"</{tag}>")

    def _mark(self, match: re.Match[str]) -> str:
        return _FIGURE if _numeric(self.facts.get(match[1], "")) else _FACT

    def handle_data(self, data: str) -> None:
        if self._inside == "style":
            self.styles[-1] += data
            return
        if self._inside:
            return
        if _BIDI.search(data):
            self._unsafe("sin caracteres que cambien la dirección del texto")
        data = _drawn(data)
        if odd := next((word for word in data.split() if any(map(_foreign, word))), None):
            self.page.invented.append(f"letras que no son del alfabeto español: «{odd[:40]}»")
        if _numeric(PLACEHOLDER.sub("", data)):
            found = " ".join(data.split())[:80]
            self.page.invented.append(f"cifra escrita a mano, usa un {{{{dato}}}}: «{found}»")

        def fact(match: re.Match[str]) -> str:
            if match[1] not in self.facts:
                self._unsafe(f"no existe el dato {match[0]}")
                return ""
            self.page.keys.append(match[1])
            self.page.facts[match[1]] = self.facts[match[1]]
            return self.facts[match[1]]

        shown = PLACEHOLDER.sub(fact, data)
        self.shown.append(" ".join(re.split(r"\s", shown)))
        self.wrote.append(" ".join(re.split(r"\s", PLACEHOLDER.sub(r" {{\1}} ", data))))
        self.bare.append(PLACEHOLDER.sub(" ", data))
        self.joint.append(re.sub(r"[ \t\n\r]+", " ", PLACEHOLDER.sub(self._mark, data)))
        self.body.append(html.escape(shown, quote=False))


def _lines(parts: list[str], cut: str) -> str:
    lines = (" ".join(line.split()) for line in "".join(parts).replace(_CUT, cut).split("\n"))
    return "\n".join(line for line in lines if line)


def _alone(joint: str, keys: list[str]) -> list[tuple[str, ...]]:
    """The keys of each block with facts and not a letter of the model."""
    left, found = iter(keys), []
    for line in joint.split("\n"):
        count = line.count(_FACT) + line.count(_FIGURE)
        mine = tuple(key for _, key in zip(range(count), left, strict=False))
        if mine and not any(char.isalpha() for char in line):
            found.append(mine)
    return found


def build_page(document: str, facts: Mapping[str, str], assets: Collection[str]) -> Page:
    """`facts`: key -> the saved value. `assets`: the names a photo may be called by."""
    rewriter = _Rewriter(facts, assets)
    page = rewriter.page
    if found := _CONTROL.search(document):
        page.unsafe.append(f"carácter de control no permitido (U+{ord(found[0]):04X})")
    rewriter.feed(document)
    rewriter.close()
    # one text, checked whole and written whole: a rule cannot be split between two <style>
    page.css = "\n".join(rewriter.styles)
    rewriter.css(page.css)
    bare = "".join(rewriter.bare)
    if "{" in bare or "}" in bare:
        at = min(i for i in (bare.find("{"), bare.find("}")) if i >= 0)
        around = " ".join(bare[max(0, at - 20) : at + 40].split())
        page.unsafe.append(
            f"quedó una clave mal escrita en el texto: «{around}». Escribe {{{{clave}}}} tal como "
            "la recibiste, sin etiquetas adentro"
        )
    # an entity (`&#12;`, `&#8238;`) is a character only once it is read
    body = "".join([*rewriter.root.values(), *rewriter.body])
    if _CONTROL.search(body) and not _CONTROL.search(document):
        page.unsafe.append("carácter de control no permitido")
    if _BIDI.search(body + page.css):
        page.unsafe.append("sin caracteres que cambien la dirección del texto")
    page.text, page.glued = _lines(rewriter.shown, " "), _lines(rewriter.shown, "")
    page.keyed = _lines(rewriter.wrote, " "), _lines(rewriter.wrote, "")
    # a mark, so that «dos {{x}} por uno» does not read as «dos por uno»
    page.written = PLACEHOLDER.sub("…", page.keyed[0]), PLACEHOLDER.sub("…", page.keyed[1])
    joint = "".join(rewriter.joint)
    if _JOINED.search(joint):
        page.invented.append(
            "dos {{datos}} pegados se leen como uno solo: sepáralos con palabras o ponlos en "
            "bloques distintos"
        )
    page.alone = _alone(joint, page.keys)
    style = f"<style>{page.css}</style>" if page.css else ""
    page.html = (
        f"<!doctype html><html{rewriter.root['html']}><head>{style}</head>"
        f"<body{rewriter.root['body']}>{''.join(rewriter.body)}</body></html>"
    )
    if len(page.html) > MAX_HTML_CHARS:
        page.unsafe.append(f"el documento pasa de {MAX_HTML_CHARS} caracteres")
    return page


def read_answer(text: str) -> tuple[str | None, bool]:
    """(the document, approved). Neither: an answer the loop cannot use. Whether the approval
    counts is for the caller: only of a page with no problems."""
    blocks = re.findall(r"```html\s*\n(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    if blocks:
        return blocks[-1].strip(), False
    lines = [line.strip(" .`*«»\"'").lower() for line in text.splitlines() if line.strip()]
    return None, bool(lines) and lines[-1] == APPROVED


__all__ = ["MAX_HTML_CHARS", "PLACEHOLDER", "TAGS", "Page", "build_page", "read_answer"]
