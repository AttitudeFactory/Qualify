"""Static ratchet on hand-made UI debt (CONS-6, m-25418604): each page's count only goes down.

Sibling of `test_design_system_guard.py` (same page modules, pure AST, no Reflex import). That
one forbids; this one freezes what the app already has, per file, in `design_debt_caps.py`:

* **size** — `width`, `height` and their `min_`/`max_` forms given a hand-written measure (a
  number, or a string holding a length such as `"44px"` or `"min(100%, 20rem)"`), as a keyword
  of any call or inside its `style={...}` / `_hover={...}`, also through responsive values
  (list, dict, `rx.breakpoints`), `rx.cond`, `rx.match` and either branch of a conditional.
  Bare percentages, `"auto"`, zero and tokens (`T.TAP`) do not count. Each property counts once.
* **title** — `title_size=` in a call.
* **link** — `rx.link(...)` / `rx.el.a(...)` with a button as a direct positional child.
* **indirect** — a size property that **size** does not count and that still ends in a
  hand-written measure: through a name (module or local assignment, parameter default, argument
  given to a function of a page, import from another page module), a style dict held in a
  variable or joined with `|`, a `**` spread, a subscript, `.get` or class attribute, what a
  function returns, arithmetic on numbers, or a unit written next to an interpolated or
  concatenated value (`f"{n}px"`, whatever `n` is). Each place where a measure is written counts
  once in the whole app, in its own file (in the first page that uses it, when that file is not
  a page), however many properties and pages use it. Names from `Qualify/ui` are not debt.

A count must equal its cap, and a cap may not rise compared with `main`.

Not detected: copies of a shared piece, a link built by another function or with the button
nested deeper, sizes in `assets/*.css`, percentages; and measures that arrive through lambdas,
methods, loops, dicts filled later, class instances or
other calls (`%`, `.format`, `join`).

`just architecture-guard` also runs this file on a PR combined with today's `main`, from an
exported tree with no git and only pytest: keep its imports to the standard library.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
from collections.abc import Iterator, Mapping
from functools import cache
from pathlib import Path

import pytest

from .test_design_system_guard import _SANCTIONED_FILES, _page_modules

_APP_ROOT = Path(__file__).resolve().parent
_REPO_ROOT = _APP_ROOT.parent
_CAPS_PATH = "Qualify/design_debt_caps.py"
_GIT_TIMEOUT = 30

Caps = dict[str, tuple[int, ...]]  # `main` may have fewer columns than `_RULES`
# Per rule, the `file.py:line` of each offence.
Offences = tuple[list[str], list[str], list[str], list[str]]
Site = tuple[str, int, int]  # file, line, column of a written measure

_RULES = ("size", "title", "link", "indirect")
_SIZE_FIX = (
    "use a token of Qualify/ui/tokens.py or a piece of Qualify/ui (a measure really needed "
    "goes there, not in the page)"
)
_FIXES = (
    _SIZE_FIX,
    "use ui.page_header without title_size",
    "use ui.button_link (Qualify/ui/primitives.py)",
    f"{_SIZE_FIX}; written at",
)

_SIZE_KEYS = frozenset({"width", "height", "min_width", "min_height", "max_width", "max_height"})
_UNITS = "px|pt|rem|em|ch|vh|vw|dvh|dvw|svh|vmin|vmax"
# A number with a length unit. The look-behind keeps out the digits inside names (`--q-2px`)
# and the tail of a decimal.
_LENGTH = re.compile(rf"(?<![\w.#-])-?(\d*\.?\d+)(?:{_UNITS})(?!\w)")
_UNIT_FIRST = re.compile(rf"(?:{_UNITS})(?!\w)")  # a unit glued to what comes before it
_ARITHMETIC = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv)


def _branches(node: ast.expr) -> list[ast.expr]:
    """The values an expression may carry through: conditionals, containers and responsive
    helpers. Arithmetic and other calls are not followed (`f"{100 * x}%"` is not read)."""
    match node:
        case ast.IfExp(body=body, orelse=orelse):
            return [body, orelse]
        case ast.BoolOp(values=values) | ast.List(elts=values) | ast.Tuple(elts=values):
            return values
        case ast.Dict(values=values):
            return values
        case ast.Call(func=ast.Attribute(value=ast.Name(id="rx"), attr="cond")):
            return node.args[1:]  # the first argument is the condition
        case ast.Call(func=ast.Attribute(value=ast.Name(id="rx"), attr="match")):
            # Subject, then (key, ..., value) cases and the default.
            return [
                case.elts[-1] if isinstance(case, ast.Tuple) else case for case in node.args[1:]
            ]
        case ast.Call(func=ast.Attribute(value=ast.Name(id="rx"), attr="breakpoints")):
            return [*node.args, *(keyword.value for keyword in node.keywords)]
    return []


def _is_measure(node: ast.expr) -> bool:
    """Whether a size value is written by hand."""
    match node:
        case ast.Constant(value=bool()):
            return False
        case ast.Constant(value=int() | float() as number):
            return number != 0
        case ast.Constant(value=str() as text):
            return any(float(found) != 0 for found in _LENGTH.findall(text))
        case ast.JoinedStr(values=parts):
            text = "".join(p.value if isinstance(p, ast.Constant) else "_" for p in parts)
            return _is_measure(ast.Constant(text))
    return any(map(_is_measure, _branches(node)))


def _property_name(key: ast.expr | None) -> str:
    """A style key as a prop name: `minHeight` and `min-height` are `min_height`."""
    name = key.value if isinstance(key, ast.Constant) else None
    if not isinstance(name, str):
        return ""
    return re.sub(r"(?<=[a-z])(?=[A-Z])|-", "_", name).lower()


def _style_measures(node: ast.expr) -> list[ast.expr]:
    """The hand-written sizes in a style dict, nested selectors included."""
    if not isinstance(node, ast.Dict):
        return [found for branch in _branches(node) for found in _style_measures(branch)]
    measures: list[ast.expr] = []
    for key, value in zip(node.keys, node.values):
        if _property_name(key) in _SIZE_KEYS:
            if _is_measure(value):
                measures.append(value)
        else:
            measures += _style_measures(value)
    return measures


def _returns(node: ast.AST) -> Iterator[ast.expr]:
    """What a function returns, leaving out the functions defined inside it."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.Return) and child.value:
            yield child.value
        elif not isinstance(child, ast.FunctionDef | ast.Lambda | ast.ClassDef):
            yield from _returns(child)


def _dotted(node: ast.expr) -> str:
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return node.id if isinstance(node, ast.Name) else ""


def _is_button(node: ast.expr) -> bool:
    if not isinstance(node, ast.Call):
        return False
    name = _dotted(node.func)
    return name in {"rx.button", "rx.icon_button", "rx.el.button", "button_link", "ui.button_link"}


class _Scope:
    """A module, function or class body: what each name in it may hold."""

    def __init__(self, file: str, parent: _Scope | None, is_class: bool = False) -> None:
        self.file = file
        self.parent = parent
        self.is_class = is_class
        # An expression, a `def`, a `class` or an imported `(module, name)`. A name bound in
        # a way that is not followed (parameter, loop variable) holds nothing and still hides
        # the outer one.
        self.names: dict[str, list[object]] = {}

    def bind(self, name: str, *values: object) -> None:
        self.names.setdefault(name, []).extend(values)


class _Pages:
    """The page modules, parsed and indexed on demand, to follow a name to its measure."""

    def __init__(self, sources: Mapping[str, str], outside: frozenset[str] = frozenset()) -> None:
        self.sources = sources  # module name -> source
        self.outside = outside  # followed, but not pages: their measures go to who imports them
        self.bodies: dict[int, _Scope] = {}  # id of a function -> its scope
        self.scopes: dict[int, _Scope] = {}  # id of a node -> the scope it is read in
        self.modules: dict[str, tuple[ast.Module, _Scope]] = {}

    def module(self, name: str) -> tuple[ast.Module, _Scope]:
        if name not in self.modules:
            tree = ast.parse(self.sources[name])
            scope = _Scope(f"{name}.py", None)
            self.modules[name] = tree, scope
            self._index(tree, scope)
        return self.modules[name]

    def _bind_arguments(self, tree: ast.Module) -> None:
        """What each call gives to a page's function, added to its parameters."""
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name | ast.Attribute)):
                continue
            for held, _ in self._expand(node.func):
                if not isinstance(held, ast.FunctionDef):
                    continue
                args, body = held.args, self.bodies[id(held)]
                for arg, value in zip([*args.posonlyargs, *args.args], node.args):
                    if isinstance(value, ast.Starred):
                        break
                    body.bind(arg.arg, value)
                named = {arg.arg for arg in [*args.args, *args.kwonlyargs]}
                for keyword in node.keywords:
                    if keyword.arg in named:
                        body.bind(keyword.arg, keyword.value)

    def _held(self, node: ast.Name) -> list[object]:
        """What the name may hold where it is read."""
        scope = self.scopes.get(id(node))
        while scope and node.id not in scope.names:
            scope = scope.parent
        return scope.names[node.id] if scope else []

    def _index(self, node: ast.AST, scope: _Scope) -> None:
        self.scopes[id(node)] = scope
        inner = scope
        match node:
            case ast.FunctionDef() | ast.AsyncFunctionDef() | ast.Lambda():
                outer = scope.parent if scope.is_class and scope.parent else scope
                inner = self.bodies[id(node)] = _Scope(scope.file, outer)
                if not isinstance(node, ast.Lambda):
                    scope.bind(node.name, node)
                args = node.args
                positional = [*args.posonlyargs, *args.args]
                defaults = [None] * (len(positional) - len(args.defaults)) + args.defaults
                for arg, default in [
                    *zip(positional, defaults),
                    *zip(args.kwonlyargs, args.kw_defaults),
                    (args.vararg, None),
                    (args.kwarg, None),
                ]:
                    if arg:
                        inner.bind(arg.arg, *([default] if default else []))
                body = node.body if isinstance(node.body, list) else [node.body]
                for child in ast.iter_child_nodes(node):
                    self._index(child, inner if child in body else scope)
                return
            case ast.ClassDef():
                scope.bind(node.name, node)
                inner = _Scope(scope.file, scope, is_class=True)
                self.scopes[id(node)] = inner  # where its attributes are looked up
            case ast.ListComp() | ast.SetComp() | ast.DictComp() | ast.GeneratorExp():
                inner = _Scope(scope.file, scope)  # its variables hide the outer names
            case ast.Assign(targets=targets, value=value):
                for target in targets:
                    self._assign(scope, target, value)
            case ast.AnnAssign(target=target, value=ast.expr() as value):
                self._assign(scope, target, value)
            case ast.NamedExpr(target=target, value=value):
                self._assign(scope, target, value)
            case ast.Name(id=name, ctx=ast.Store()):
                scope.bind(name)
            case ast.ImportFrom(module=module, level=level, names=aliases):
                source = f"Qualify.{module or ''}" if level == 1 else module or ""
                package, _, stem = source.strip(".").partition(".")
                for alias in aliases:
                    imported = (stem, alias.name) if package == "Qualify" else None
                    scope.bind(alias.asname or alias.name, *([imported] if imported else []))
        for child in ast.iter_child_nodes(node):
            self._index(child, inner)

    def _assign(self, scope: _Scope, target: ast.expr, value: ast.expr) -> None:
        match target, value:
            case ast.Name(id=name), _:
                scope.bind(name, value)
            case ast.Tuple(elts=targets), ast.Tuple(elts=values) if len(targets) == len(values):
                for one, its in zip(targets, values):
                    self._assign(scope, one, its)

    def _follow(self, held: object, seen: frozenset[int]) -> Iterator[tuple[object, frozenset]]:
        """What a binding ends up being."""
        if isinstance(held, tuple):  # an import: of a name, or of a whole page module
            module, name = held
            if not module and name in self.sources:
                yield self.module(name)[1], seen
            elif module in self.sources:
                for found in self.module(module)[1].names.get(name, []):
                    # `_expand` stops the cycles of expressions, this one those of imports.
                    if id(found) not in seen:
                        step = seen | {id(found)} if isinstance(found, tuple) else seen
                        yield from self._follow(found, step)
        elif isinstance(held, ast.expr):
            yield from self._expand(held, seen)
        else:
            yield held, seen

    def _expand(
        self, node: ast.expr, seen: frozenset[int] = frozenset()
    ) -> Iterator[tuple[object, frozenset[int]]]:
        """The expressions (or `def`, `class`, module scope) a value may be, following names,
        items, attributes and helpers. `seen` is the path so far: it stops cycles."""
        if id(node) in seen:
            return
        seen |= {id(node)}
        match node:
            case ast.Name():
                for held in self._held(node):
                    yield from self._follow(held, seen)
            case ast.NamedExpr(value=value):
                yield from self._expand(value, seen)
            case ast.Subscript(value=value, slice=key):
                for held, path in self._expand(value, seen):
                    for item in self._items(held, key):
                        yield from self._expand(item, path)
            case ast.Attribute(value=value, attr=attr):
                for held, path in self._expand(value, seen):
                    if isinstance(held, ast.ClassDef) and not held.bases:
                        held = self.scopes[id(held)]
                    if isinstance(held, _Scope):
                        for found in held.names.get(attr, []):
                            yield from self._follow(found, path)
            case ast.Call(func=func, args=args):
                if isinstance(func, ast.Attribute) and func.attr == "get" and args:
                    for held, path in self._expand(func.value, seen):
                        for item in [*self._items(held, args[0]), *args[1:]]:
                            yield from self._expand(item, path)
                for held, path in self._expand(func, seen):
                    if isinstance(held, ast.FunctionDef):
                        for returned in _returns(held):
                            yield from self._expand(returned, path)
                yield node, seen  # `rx.cond`, `dict(...)` and the like
            case _:
                yield node, seen

    def _items(self, held: object, key: ast.expr) -> list[ast.expr]:
        """`held[key]`; every value when the key is not written out."""
        wanted = key.value if isinstance(key, ast.Constant) else None
        match held:
            case ast.Dict(keys=keys, values=values):
                if wanted is None:
                    return values
                return [
                    value
                    for k, value in zip(keys, values)
                    if k is None or (isinstance(k, ast.Constant) and k.value == wanted)
                ]
            case ast.List(elts=items) | ast.Tuple(elts=items):
                return items[wanted:][:1] if isinstance(wanted, int) else items
        return []

    def _site(self, node: ast.expr) -> Site:
        return self.scopes[id(node)].file, node.lineno, node.col_offset

    def measures(
        self, node: ast.expr, seen: frozenset[int] = frozenset(), strings_only: bool = False
    ) -> set[Site]:
        """Where the hand-written measures a size value may take are written. `strings_only`
        is for text being assembled, where a bare number is not a length."""
        sites: set[Site] = set()
        for held, path in self._expand(node, seen):
            match held:
                case ast.Constant(value=value):
                    if _is_measure(held) and (isinstance(value, str) or not strings_only):
                        sites.add(self._site(held))
                case ast.JoinedStr(values=parts):
                    after = [p.value if isinstance(p, ast.Constant) else "" for p in parts[1:]] + [
                        ""
                    ]
                    pairs = [
                        (p, text)
                        for p, text in zip(parts, after)
                        if isinstance(p, ast.FormattedValue)
                    ]
                    if _is_measure(held) or any(_UNIT_FIRST.match(text) for _, text in pairs):
                        sites.add(self._site(held))
                    for part, text in pairs:
                        if not text.startswith("%"):
                            sites |= self.measures(part.value, path, strings_only=True)
                case ast.BinOp(left=left, op=op, right=right):
                    match right:
                        case ast.Constant(value=str() as text) if isinstance(op, ast.Add):
                            if _UNIT_FIRST.match(text):
                                sites.add(self._site(held))
                    if isinstance(op, ast.Add):
                        sites |= self.measures(left, path, strings_only=True)
                        sites |= self.measures(right, path, strings_only=True)
                    if not strings_only:
                        numbers = self._numbers(held, path - {id(held)})
                        if any(value for value, _ in numbers):
                            # The numbers typed into the sum are one measure with it.
                            own = {
                                self._site(n) for n in ast.walk(held) if isinstance(n, ast.Constant)
                            }
                            sites |= {site for _, site in numbers} - own or {self._site(held)}
                case ast.UnaryOp(operand=operand):
                    sites |= self.measures(operand, path, strings_only)
                case ast.expr():
                    for branch in _branches(held):
                        sites |= self.measures(branch, path, strings_only)
        return sites

    def _numbers(self, node: ast.expr, seen: frozenset[int]) -> list[tuple[float, Site]]:
        """The written numbers behind a value; arithmetic needs them on both sides."""
        numbers: list[tuple[float, Site]] = []
        for held, path in self._expand(node, seen):
            match held:
                case ast.Constant(value=bool()):
                    pass
                case ast.Constant(value=int() | float() as value):
                    numbers.append((value, self._site(held)))
                case ast.UnaryOp(operand=operand):
                    numbers += self._numbers(operand, path)
                case ast.BinOp(left=left, op=op, right=right) if isinstance(op, _ARITHMETIC):
                    first, second = self._numbers(left, path), self._numbers(right, path)
                    if first and second:
                        numbers += first + second
                case ast.IfExp(body=body, orelse=orelse):
                    numbers += self._numbers(body, path) + self._numbers(orelse, path)
        return numbers

    def props(
        self, node: ast.expr, seen: frozenset[int] = frozenset()
    ) -> Iterator[tuple[str, ast.expr, frozenset[int]]]:
        """The `(name, value)` pairs of a props or style dict, however it was put together."""
        for held, path in self._expand(node, seen):
            match held:
                case ast.Dict(keys=keys, values=values):
                    for key, value in zip(keys, values):
                        if key is None:
                            yield from self.props(value, path)
                        else:
                            yield _property_name(key), value, path
                case ast.Call(func=ast.Name(id="dict"), args=args, keywords=keywords):
                    for arg in args:
                        yield from self.props(arg, path)
                    for keyword in keywords:
                        if keyword.arg is None:
                            yield from self.props(keyword.value, path)
                        else:
                            yield keyword.arg, keyword.value, path
                case ast.BinOp(left=left, op=ast.BitOr(), right=right):
                    yield from self.props(left, path)
                    yield from self.props(right, path)
                case ast.expr():
                    for branch in _branches(held):
                        yield from self.props(branch, path)

    def style(
        self, node: ast.expr, seen: frozenset[int] = frozenset()
    ) -> Iterator[tuple[ast.expr, frozenset[int]]]:
        """The size values of a style dict, nested selectors included."""
        for name, value, path in self.props(node, seen):
            if name in _SIZE_KEYS:
                yield value, path
            else:
                yield from self.style(value, path)

    def _scan(self, name: str) -> tuple[list[ast.expr], list[int], list[int], set[Site]]:
        """One module's hand-written sizes, title and link lines, and the places where the
        measures its other size values reach are written."""
        sizes: list[ast.expr] = []
        titles: list[int] = []
        links: list[int] = []
        reached: list[tuple[ast.expr, frozenset[int]]] = []  # size values `size` may miss
        for node in ast.walk(self.module(name)[0]):
            if not isinstance(node, ast.Call):
                continue
            for keyword in node.keywords:
                if keyword.arg is None:
                    for prop, value, path in self.props(keyword.value):
                        if prop in _SIZE_KEYS:
                            reached.append((value, path))
                        elif prop == "style" or prop.startswith("_"):
                            reached += self.style(value, path)
                elif keyword.arg in _SIZE_KEYS:
                    if _is_measure(keyword.value):
                        sizes.append(keyword.value)
                    else:
                        reached.append((keyword.value, frozenset()))
                elif keyword.arg == "style" or keyword.arg.startswith("_"):
                    # `_hover={...}` and the other pseudo-props are style dicts too.
                    sizes += _style_measures(keyword.value)
                    reached += self.style(keyword.value)
                elif keyword.arg == "title_size":
                    titles.append(keyword.value.lineno)
            if _dotted(node.func) in {"rx.link", "rx.el.a"} and any(map(_is_button, node.args)):
                links.append(node.lineno)
        # A property `size` took is not looked into again.
        counted = {id(child) for value in sizes for child in ast.walk(value)}
        sites: set[Site] = set()
        for value, path in reached:
            if id(value) not in counted:
                sites |= self.measures(value, path)
        return sizes, titles, links, sites

    def offences(self) -> dict[str, Offences]:
        """Each page's offences, in `_RULES` order."""
        pages = sorted(set(self.sources) - self.outside)
        # Every call is bound before any value is followed: it may be in another file.
        trees = [self.module(name)[0] for name in pages]
        for tree in trees:
            self._bind_arguments(tree)
        found = {name: self._scan(name) for name in pages}
        # A written measure is charged once: not again if `size` has it, in whatever file.
        charged = {
            self._site(child)
            for sizes, *_ in found.values()
            for value in sizes
            for child in ast.walk(value)
            if isinstance(child, ast.expr)
        }
        indirect: dict[str, list[Site]] = {name: [] for name in pages}
        for name in pages:
            for site in sorted(found[name][3] - charged):
                home = site[0].removesuffix(".py")
                indirect[home if home in indirect else name].append(site)
                charged.add(site)

        def where(name: str, lines: list[int]) -> list[str]:
            return [f"{name}.py:{line}" for line in sorted(lines)]

        return {
            f"{name}.py": (
                where(name, [value.lineno for value in sizes]),
                where(name, titles),
                where(name, links),
                [f"{file}:{line}" for file, line, _ in sorted(indirect[name])],
            )
            for name, (sizes, titles, links, _) in found.items()
        }


def _offences(source: str) -> Offences:
    """The offences of `source`, as a page module on its own."""
    return _Pages({"page": source}).offences()["page.py"]


@cache
def _app_offences() -> dict[str, Offences]:
    outside = [_APP_ROOT / name for name in _SANCTIONED_FILES]
    sources = {p.stem: p.read_text(encoding="utf-8") for p in [*_page_modules(), *outside]}
    return _Pages(sources, frozenset(p.stem for p in outside)).offences()


def _parse_caps(source: str) -> Caps:
    """The `CAPS` literal of the caps file, read without importing it (also `main`'s copy)."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.AnnAssign) and _dotted(node.target) == "CAPS" and node.value:
            return ast.literal_eval(node.value)
    raise ValueError(f"{_CAPS_PATH} has no `CAPS: ... = {{...}}`")


def _head_caps() -> Caps:
    return _parse_caps((_REPO_ROOT / _CAPS_PATH).read_text(encoding="utf-8"))


def _cap_problems(caps: Caps, offences: Mapping[str, Offences]) -> list[str]:
    """What is wrong between the caps and the pages as they are now."""
    problems: list[str] = []
    for name in sorted(set(caps) | set(offences)):
        if name not in offences:
            problems.append(f"{name}: no such page module, remove its line from {_CAPS_PATH}")
            continue
        found = offences[name]
        cap = caps.get(name, (0,) * len(_RULES))
        if name in caps and not any(map(len, found)):
            problems.append(f"{name}: already clean, remove its line from {_CAPS_PATH}")
            continue
        for rule, fix, lines, limit in zip(_RULES, _FIXES, found, cap, strict=True):
            if len(lines) > limit:
                where = ", ".join(f"Qualify/{line}" for line in lines)
                problems.append(f"{name}: {rule} {len(lines)} > cap {limit} -> {fix}: {where}")
            elif len(lines) < limit:
                problems.append(f"{name}: {rule} — lower the cap to {len(lines)}")
    return problems


def _rises(base: Caps, base_files: set[str], head: Caps) -> list[str]:
    """Caps that grew against `main`. A file `main` does not have (split, renamed) may bring
    debt with it, as long as that rule's total over all files does not grow. A rule `main`'s
    caps do not have yet is not compared."""
    problems: list[str] = []
    known = min(map(len, base.values()), default=len(_RULES))
    for index, rule in enumerate(_RULES[:known]):
        brought = []
        for name, cap in sorted(head.items()):
            if name not in base_files:
                if cap[index]:
                    brought.append(name)
                continue
            before = base[name][index] if name in base else 0
            if cap[index] > before:
                problems.append(f"{name}: {rule} cap rose from {before} to {cap[index]}")
        before = sum(cap[index] for cap in base.values())
        after = sum(cap[index] for cap in head.values())
        if brought and after > before:
            problems.append(
                f"new {', '.join(brought)}: total {rule} debt rose from {before} to {after}"
            )
    return problems


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=_GIT_TIMEOUT,
    ).stdout


def _main_caps() -> tuple[Caps, set[str]] | None:
    """`main`'s caps and page files, or None while `main` has no caps file."""
    if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        # HEAD is the merge commit: its first parent is the `main` it was merged with.
        ref = "HEAD^1"
    else:
        ref = _git("merge-base", "origin/main", "HEAD").strip()
    if not _git("ls-tree", "--name-only", ref, "--", _CAPS_PATH).strip():
        return None
    listed = _git("ls-tree", "--name-only", ref, "--", "Qualify/").splitlines()
    return _parse_caps(_git("show", f"{ref}:{_CAPS_PATH}")), {Path(p).name for p in listed}


def test_every_page_is_exactly_at_its_cap() -> None:
    problems = _cap_problems(_head_caps(), _app_offences())
    assert not problems, "Hand-made UI debt:\n" + "\n".join(problems)


def test_caps_are_sorted_one_line_per_file() -> None:
    source = (_REPO_ROOT / _CAPS_PATH).read_text(encoding="utf-8")
    names = re.findall(r'^    "([^"]+)": \(\d+, \d+, \d+, \d+\),$', source, re.MULTILINE)
    assert names == sorted(set(names)), "keep the lines sorted and without repeats"
    assert set(names) == set(_parse_caps(source)), 'write one `"file.py": (a, b, c, d),` per line'


def test_caps_do_not_rise_against_main() -> None:
    try:
        main = _main_caps()
    except (OSError, subprocess.SubprocessError) as error:
        detail = getattr(error, "stderr", None) or error
        if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
            pytest.fail(f"cannot read main's caps (is the checkout's fetch-depth 2?): {detail}")
        pytest.skip(f"no git or no origin/main to compare with: {detail}")
    if main is None:
        return
    problems = _rises(*main, _head_caps())
    assert not problems, "Caps only go down:\n" + "\n".join(problems)


@pytest.mark.parametrize(
    "call",
    [
        'rx.box(width="44px")',
        "rx.image(height=200)",
        'ui.drawer(max_width="34rem")',
        'helper(min_height="2.75rem")',
        'rx.box(width="calc(100% - 2rem)")',
        'rx.box(width="min(15rem, 60vw)")',
        'rx.box(height="var(--q-thumb, 9.5rem)")',
        'rx.box(width=["100%", "20rem"])',
        'rx.box(width={"base": "100%", "md": "20rem"})',
        'rx.box(width=rx.breakpoints(initial="100%", sm="20rem"))',
        'rx.box(width=rx.cond(open, "20rem", "100%"))',
        'rx.box(width="100%" if wide else "3ch")',
        'rx.box(width=rx.match(kind, ("a", "1rem"), "auto"))',
        'rx.box(width=f"calc({x} - 2rem)")',
        'rx.box(style={"min-height": "44px"})',
        'rx.box(style={"minHeight": "44px"})',
        'rx.box(style={"& img": {"width": "56px"}})',
        'rx.box(style=rx.cond(open, {"width": "20rem"}, {}))',
        'rx.box(style=rx.match(kind, ("a", {"width": "1rem"}), {}))',
        'rx.box(style={"width": "1rem"} if wide else {})',
        'rx.box(style=extra or {"width": "1rem"})',
        'rx.box(_hover={"width": "20rem"})',
        'rx.box(width="50dvw")',
        'rx.box(width="10vmin")',
        'rx.box(height="10vmax")',
        'rx.box(height="12pt")',
    ],
)
def test_size_detector_sees(call: str) -> None:
    assert len(_offences(call)[0]) == 1


@pytest.mark.parametrize(
    "call",
    [
        'rx.box(width="100%")',
        'rx.box(width="auto", height="fit-content")',
        'rx.box(min_width="0", min_height=0, max_width="0px")',
        "rx.box(min_height=T.TAP, width=size)",
        'rx.box(width=f"{100 * part / total:.3f}%")',
        'rx.box(width=rx.cond(x == "2px", "100%", "auto"))',
        'rx.box(width=rx.match(kind, ("1rem", "auto"), "100%"))',
        'rx.box(padding="2rem", style={"gap": "8px"})',
        'trim(width=trim["width"])',
    ],
)
def test_size_detector_ignores(call: str) -> None:
    assert _offences(call) == ([], [], [], [])


def test_each_size_property_counts_once() -> None:
    source = 'rx.box(width=["1rem", "2rem"], style={"height": "3px", "max_width": "4px"})'
    assert len(_offences(source)[0]) == 3


def test_title_detector() -> None:
    assert _offences('ui.page_header("Hola", title_size="8")')[1] == ["page.py:1"]
    assert _offences('ui.page_header("Hola", size="8")')[1] == []
    assert _offences('def page_header(title_size: str = "6"): ...')[1] == []


@pytest.mark.parametrize(
    "call",
    [
        'rx.link(rx.button("a"), href="/")',
        'rx.link(rx.icon_button("x"), href="/")',
        'rx.link(rx.el.button("a"), href="/")',
        'rx.el.a(rx.button("a"), href="/")',
        'rx.link(ui.button_link("a", href="/"), href="/")',
        'rx.link(button_link("a", href="/"), href="/")',
    ],
)
def test_link_detector_sees(call: str) -> None:
    assert _offences(call)[2] == ["page.py:1"]


@pytest.mark.parametrize(
    "call",
    [
        'rx.link("a", href="/")',
        'ui.button_link("a", href="/")',
        'rx.link(rx.box(rx.button("a")), href="/")',
        'rx.link(my_button("a"), href="/")',
        'rx.box(rx.button("a"))',
    ],
)
def test_link_detector_ignores(call: str) -> None:
    assert _offences(call)[2] == []


# In each source the measure is written on line 1.
@pytest.mark.parametrize(
    "source",
    [
        '_W = "37px"\nrx.box(width=_W)',
        '_W: str = "37px"\nrx.box(width=_W)',
        "_N = 40\nrx.box(width=_N)",
        '_A = "1px"\n_B = _A\nrx.box(width=_B)',
        '_A, _B = "1px", "auto"\nrx.box(width=_A)',
        'def f():\n    w = "1px"\n    return rx.box(width=w)\n',
        'def f():\n    if (w := "1px"):\n        return rx.box(width=w)\n',
        'def f():\n    w = "1px"\n    return lambda: rx.box(width=w)\n',
        'def f(w="1px"):\n    return rx.box(width=w)\n',
        'def f(*, w: str = "1px"):\n    return rx.box(width=w)\n',
        '_W = "1px"\ndef f():\n    return rx.box(width=rx.cond(x, _W, "auto"))\n',
        '_C = {"width": "1px"}\nrx.box(style=_C)',
        '_C = {"minHeight": "1px"}\nrx.box(style={**_C, "gap": "2"})',
        '_C = {"& img": {"width": "1px"}}\nrx.box(style=_C)',
        '_C = {"width": "1px"}\nrx.box(_hover=_C)',
        '_C = {"width": "1px"}\nrx.box(style={"gap": "2"} | _C)',
        '_C = {"width": "1px"}\nrx.box(style=rx.cond(x, _C, {}))',
        '_W = "1px"\nrx.box(style={"width": _W})',
        'rx.box(**{"width": "37px"})',
        'rx.box(**{"style": {"width": "1px"}})',
        '_P = {"height": "1px"}\nrx.box(**_P)',
        '_P = {"height": "1px"}\n_Q = dict(_P, gap="2")\nrx.box(**_Q)',
        '_S = {"sm": "1px"}\nrx.box(width=_S["sm"])',
        '_S = {"sm": "1px", "lg": "auto"}\nrx.box(width=_S[size])',
        '_S = {"sm": "1px"}\nrx.box(width=_S.get(size, "auto"))',
        '_S = ("1px", "auto")\nrx.box(width=_S[0])',
        'class S:\n    W = "1px"\nrx.box(width=S.W)',
        'rx.box(width=f"{n}px")',
        'rx.box(width=f"{T.ICON_MD}px")',
        'rx.box(width=str(n) + "px")',
        'rx.box(width="calc(100% - " + str(n) + "rem)")',
        '_W = "1px"\nrx.box(width=f"calc(100% - {_W})")',
        '_W = "1px"\nrx.box(width="calc(100% - " + _W + ")")',
        "rx.box(width=8 * 4)",
        "_N = 8\nrx.box(width=_N * 4 + 2)",
        "_N = 8\nrx.box(width=-_N)",
        'def _w():\n    return "1px"\nrx.box(width=_w())',
        'def _p():\n    """Doc."""\n    return {"width": "1px"}\nrx.box(**_p())',
        'def _w(x):\n    if x:\n        return "1px"\n    return "auto"\nrx.box(width=_w(a))',
        '_t("1px")\ndef _t(w):\n    return rx.box(width=w)\n',
        '_t(x, size="1px")\ndef _t(a, *, size):\n    return rx.box(width=size)\n',
        '_a("1px")\ndef _a(s):\n    return _b(s)\ndef _b(w):\n    return rx.box(width=w)\n',
        '_t("1px")\ndef _t(w):\n    _t(w)\n    return rx.box(width=w)\n',
        'def _r(most):\n    def h():\n        return f"max({most}, 0)"\n    return h()\n'
        'rx.box(height=_r("1px"))',
    ],
)
def test_indirect_detector_sees(source: str) -> None:
    size, _, _, indirect = _offences(source)
    assert size == [] and len(indirect) == 1, indirect


@pytest.mark.parametrize(
    "source",
    [
        "rx.box(min_height=T.TAP, width=State.width)",
        "from .ui.tokens import TAP\nrx.box(width=TAP)",
        "from .ui import tokens as T, TAP\nrx.box(width=TAP, height=T.TAP)",
        "def f(width):\n    return rx.box(width=width)\n",
        '_W = "1px"\ndef f(_W):\n    return rx.box(width=_W)\n',
        '_W = "1px"\nrx.box(*[rx.box(width=_W) for _W in widths])',
        "def f(**props):\n    return rx.box(**props)\n",
        'def _t(w):\n    return rx.box(width=w)\n_t(State.w)\n_t(*["1px"])\n_t(T.TAP)',
        'def _t(label, w=T.TAP):\n    return rx.box(label, width=w)\n_t("1px")',
        "def _t(w):\n    return rx.box(width=w)\ndef _u(w):\n    _t(w)\n    _u(w)\n",
        '_W = "100%"\nrx.box(width=_W)',
        "_N = 0\nrx.box(width=_N, height=_N * _N)",
        '_W = "auto"\nrx.box(width=_W, **{"height": "0px"})',
        '_N = 50\nrx.box(width=f"{_N}%", height=str(_N) + "%")',
        'rx.box(width=f"{100 * part / total}%", height=n * 4)',
        '_P = "2rem"\nrx.box(padding=_P, style={"gap": _P}, **{"margin": _P})',
        'class State(rx.State):\n    w: str = "1px"\nrx.box(width=State.w)',
        "_A = _B\n_B = _A\nrx.box(width=_A, style=_A, **_B)",
        "_A = _A + 1\nrx.box(width=_A)",
        "def _w():\n    return _w()\nrx.box(width=_w())",
        '_C = {"& a": _C}\nrx.box(style=_C)',
    ],
)
def test_indirect_detector_ignores(source: str) -> None:
    assert _offences(source) == ([], [], [], [])


@pytest.mark.parametrize(
    "source",
    [
        'rx.box(width="1px")',
        '_P = dict(width="1px")\nrx.box(**_P)',
        '_P = dict(width=rx.cond(x, "1px", "auto"))\nrx.box(**_P)',
        '_W = "2px"\nrx.box(width=rx.cond(x, "1px", _W))',
        'rx.box(style={"width": "1px"})',
        'rx.box(width=f"calc({T.X} - 2rem)")',
        'def _t(min_height):\n    return rx.box(min_height=min_height)\n_t(min_height="2.75rem")',
    ],
)
def test_a_property_counted_by_size_is_not_counted_twice(source: str) -> None:
    size, _, _, indirect = _offences(source)
    assert len(size) == 1 and indirect == []


def test_indirect_counts_each_written_measure_once() -> None:
    source = """_W = "1px"
_CARD = {"width": "2px",
         "height": "3px"}
rx.box(width=_W, height=_W, style=_CARD)
rx.box(min_width=_W, style={**_CARD, "max_width": _W}, **_CARD)
"""
    assert _offences(source)[3] == ["page.py:1", "page.py:2", "page.py:3"]


def test_indirect_counts_every_measure_of_a_property_in_any_order() -> None:
    use = "rx.box(width=rx.cond(x, _A, _B))\nrx.box(height=_B)"
    assert len(_offences(f'_A = "1px"\n_B = "2px"\n{use}')[3]) == 2
    assert len(_offences(f'_B = "2px"\n_A = "1px"\n{use}')[3]) == 2


def _indirect(outside: frozenset[str] = frozenset(), **sources: str) -> dict[str, list[str]]:
    found = _Pages(sources, outside).offences()
    return {name: offences[3] for name, offences in found.items() if offences[3]}


@pytest.mark.parametrize(
    "source",
    [
        "from .other import _W\nrx.box(width=_W)",
        "from Qualify.other import _W as W\nrx.box(width=W)",
        "from . import other\nrx.box(width=other._W)",
        "from .other import _CARD\nrx.box(style=_CARD)",
        "from .other import _w\nrx.box(width=_w())",
        "from .again import _W\nrx.box(width=_W)",
    ],
)
def test_indirect_charges_an_imported_measure_to_its_file(source: str) -> None:
    other = '_W = "1px"\n_CARD = {"width": _W}\ndef _w():\n    return _W\n'
    found = _indirect(page=source, other=other, again="from .other import _W\n")
    assert found == {"other.py": ["other.py:1"]}


def test_splitting_a_page_does_not_raise_the_total() -> None:
    one = '_T = "44px"\nrx.box(width=_T)\nrx.box(height=_T)'
    assert _indirect(a=one) == {"a.py": ["a.py:1"]}
    split = _indirect(a='_T = "44px"\nrx.box(width=_T)', b="from .a import _T\nrx.box(height=_T)")
    assert split == {"a.py": ["a.py:1"]}


def test_a_measure_size_counts_in_its_file_is_not_charged_to_an_importer() -> None:
    a = '_P = dict(width="1px")'
    assert _indirect(a=a, b="from .a import _P\nrx.box(**_P)") == {}


def test_a_measure_outside_the_pages_goes_to_the_first_page_that_uses_it() -> None:
    use = "from .guide import _W\nrx.box(width=_W)"
    found = _indirect(frozenset({"guide"}), c=use, b=use, guide='_W = "1px"')
    assert found == {"b.py": ["guide.py:1"]}


@pytest.mark.parametrize(
    "source",
    [
        'from .other import card\ncard(size="9rem")',
        'from .other import card as c\nc("9rem")',
        'from . import other\nother.card(size="9rem")',
    ],
)
def test_indirect_follows_arguments_to_another_file(source: str) -> None:
    other = "def card(size):\n    return rx.box(width=size)\n"
    assert _indirect(page=source, other=other) == {"page.py": ["page.py:2"]}


def test_indirect_reads_a_measure_interpolated_next_to_a_written_one() -> None:
    source = '_W = "1px"\n_C = f"calc({_W} - 2rem)"\nrx.box(width=_C)'
    assert _offences(source)[3] == ["page.py:1", "page.py:2"]


def test_indirect_stops_at_a_cycle_of_imports() -> None:
    other = "from .page import _W\n"
    assert _indirect(page="from .other import _W\nrx.box(width=_W)", other=other) == {}


def test_cap_problems() -> None:
    offences: dict[str, Offences] = {
        "a.py": (["a.py:3", "a.py:9"], [], [], []),
        "b.py": ([], [], [], []),
        "c.py": ([], [], ["c.py:5"], []),
        "d.py": ([], [], [], ["e.py:7"]),
    }
    exact: Caps = {"a.py": (2, 0, 0, 0), "c.py": (0, 0, 1, 0), "d.py": (0, 0, 0, 1)}
    assert _cap_problems(exact, offences) == []
    (above,) = _cap_problems({**exact, "a.py": (1, 0, 0, 0)}, offences)
    assert "Qualify/a.py:3, Qualify/a.py:9" in above and "tokens.py" in above
    (unlisted,) = _cap_problems({k: v for k, v in exact.items() if k != "c.py"}, offences)
    assert "Qualify/c.py:5" in unlisted and "button_link" in unlisted
    (indirect,) = _cap_problems({**exact, "d.py": (0, 0, 0, 0)}, offences)
    assert "indirect 1 > cap 0" in indirect and "Qualify/e.py:7" in indirect
    assert "tokens.py" in indirect
    (below,) = _cap_problems({**exact, "a.py": (3, 0, 0, 0)}, offences)
    assert "lower the cap to 2" in below
    (clean,) = _cap_problems({**exact, "b.py": (1, 0, 0, 0)}, offences)
    assert "already clean" in clean
    (gone,) = _cap_problems({**exact, "z.py": (1, 0, 0, 0)}, offences)
    assert "no such page module" in gone


def test_caps_rise_and_fall() -> None:
    base: Caps = {"a.py": (3, 1, 0, 0)}
    files = {"a.py", "clean.py"}
    assert _rises(base, files, base) == []
    assert _rises(base, files, {"a.py": (2, 0, 0, 0)}) == []
    assert len(_rises(base, files, {"a.py": (4, 1, 0, 0)})) == 1
    # A page `main` already has, clean until now, may not take debt, even moved there.
    assert len(_rises(base, files, {"a.py": (2, 1, 0, 0), "clean.py": (1, 0, 0, 0)})) == 1


def test_caps_of_new_files_and_moved_debt() -> None:
    base: Caps = {"a.py": (3, 1, 0, 0)}
    files = {"a.py"}
    assert _rises(base, files, {"a.py": (1, 1, 0, 0), "new.py": (2, 0, 0, 0)}) == []  # split
    assert _rises(base, files, {"renamed.py": (3, 1, 0, 0)}) == []
    assert len(_rises(base, files, {"a.py": (3, 1, 0, 0), "new.py": (1, 0, 0, 0)})) == 1
    assert len(_rises(base, files, {"a.py": (1, 1, 0, 0), "new.py": (2, 0, 1, 0)})) == 1


def test_a_rule_main_does_not_have_is_not_compared() -> None:
    old: Caps = {"a.py": (3, 1, 0)}
    files = {"a.py"}
    assert _rises(old, files, {"a.py": (3, 1, 0, 9), "new.py": (0, 0, 0, 2)}) == []
    assert len(_rises(old, files, {"a.py": (4, 1, 0, 9)})) == 1
    assert len(_rises(old, files, {"a.py": (3, 2, 1, 0)})) == 2


def test_indirect_is_compared_once_main_has_it() -> None:
    base: Caps = {"a.py": (0, 0, 0, 2)}
    files = {"a.py"}
    assert _rises(base, files, {"a.py": (0, 0, 0, 1)}) == []
    assert len(_rises(base, files, {"a.py": (0, 0, 0, 3)})) == 1
    assert len(_rises(base, files, {**base, "new.py": (0, 0, 0, 1)})) == 1
