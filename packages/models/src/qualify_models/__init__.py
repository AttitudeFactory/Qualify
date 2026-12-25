"""Public surface of `qualify-models`.

The re-exports below are **lazy on purpose** (PEP 562): `permission_capability` (C-05) is a
pure scope->capability lookup table imported by the Reflex CRM, and importing it must not
pull anything else of this package.
"""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # import-time only for type checkers; never at runtime
    from qualify_models.schemas import SentimentResult
    from qualify_models.sentiment import run_sentiment

# name -> submodule that defines it.
_LAZY_EXPORTS = {
    "SentimentResult": "qualify_models.schemas",
    "run_sentiment": "qualify_models.sentiment",
}

# Kept as a literal (not `sorted(_LAZY_EXPORTS)`) so linters can see that the
# TYPE_CHECKING imports above are deliberate re-exports rather than dead ones.
__all__ = [
    "SentimentResult",
    "run_sentiment",
]


def __getattr__(name: str) -> Any:
    """Resolve a re-export on first access, importing its module only then."""
    module_path = _LAZY_EXPORTS.get(name)
    if module_path is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module

    value = getattr(import_module(module_path), name)
    globals()[name] = value  # cache: subsequent lookups skip __getattr__
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *_LAZY_EXPORTS])
