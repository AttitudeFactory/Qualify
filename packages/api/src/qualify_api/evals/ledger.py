"""The money of the paid evals: one ledger per eval, outside every checkout.

A ledger inside the repo starts again from zero in another worktree or after a `git checkout`. This
one is `~/.qualify-evals/<eval>.jsonl`. Only `create()` makes it, behind an explicit flag of each
eval that spends nothing. A ledger that is missing, cannot be read or lost lines never counts as
zero: `LedgerError` stops the run, also in the middle of it.

    purse = Purse("capa_estilo", Decimal("1.50"))
    with purse.alone():                       # one run at a time
        meter = purse_meter(purse, limit, "P01 estilo")   # or purse.write(key, usd, what)
        create_turn(..., budget=meter)
        purse.note("veredicto", {...})        # what a run must remember, at no cost

Deleting the file by hand and creating it again still loses the count: nothing local prevents that.
"""

from __future__ import annotations

import fcntl
import json
import os
import secrets
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from qualify_api import claude_tools
from qualify_api.claude_tools import DollarMeter

LEDGERS = Path.home() / ".qualify-evals"


class LedgerError(SystemExit):
    """Not an `Exception` on purpose: an eval turns a failed piece into a row and goes on, and
    without its ledger it must not go on."""


class Purse:
    """What every run of one eval has spent. A request's worst cost is written down BEFORE it is
    sent and replaced by the real one after, so a run that dies still counts for all it held.
    Several threads of one run may write in it: a line at a time."""

    def __init__(self, name: str, total: Decimal) -> None:
        self.path, self.total = LEDGERS / f"{name}.jsonl", total
        self._name, self._seen = name, 0
        self._held: int | None = None
        self._turn = threading.RLock()

    def create(self) -> None:
        """An empty ledger. One that exists keeps what it says."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            handle = self.path.open("x", encoding="utf-8")
        except FileExistsError:
            return
        with handle:
            handle.write(json.dumps({"libro": self._name, "dia": f"{datetime.now(UTC):%F}"}) + "\n")

    def _entries(self) -> list[dict[str, Any]]:
        with self._turn:
            return self._read()

    def _read(self) -> list[dict[str, Any]]:
        try:
            first, *lines = self.path.read_text("utf-8").splitlines()
            if json.loads(first)["libro"] != self._name:
                raise ValueError("it is the ledger of another eval")
            entries = [json.loads(line) for line in lines]
            for entry in entries:
                usd = Decimal(entry["usd"])
                if not usd.is_finite() or usd < 0:
                    raise ValueError(f"an entry of US${usd}")
        except FileNotFoundError:
            raise LedgerError(f"{self.path} is missing: what was spent is unknown") from None
        except (OSError, ValueError, KeyError, TypeError, InvalidOperation) as exc:
            raise LedgerError(f"{self.path} cannot be read ({exc}): nothing is spent") from None
        if len(entries) < self._seen:
            raise LedgerError(f"{self.path} lost lines during the run: nothing more is spent")
        self._seen = len(entries)
        return entries

    @property
    def spent(self) -> Decimal:
        held = {entry["id"]: Decimal(entry["usd"]) for entry in self._entries()}
        return sum(held.values(), Decimal(0))

    def booked(self, what: str) -> list[Decimal]:
        """What each key written as `what`… holds or has cost."""
        mine = [e for e in self._entries() if str(e["que"]).startswith(what)]
        return list({e["id"]: Decimal(e["usd"]) for e in mine}.values())

    @property
    def left(self) -> Decimal:
        return self.total - self.spent

    def _append(self, entry: Mapping[str, Any]) -> None:
        with self._turn:
            self._add(entry)

    def _add(self, entry: Mapping[str, Any]) -> None:
        self._entries()
        line = json.dumps({**entry, "dia": f"{datetime.now(UTC):%F}"}, ensure_ascii=False) + "\n"
        try:
            handle = os.open(self.path, os.O_WRONLY | os.O_APPEND)  # never creates it
        except OSError as exc:
            raise LedgerError(f"{self.path} cannot be written ({exc})") from None
        try:
            if self._held is not None and not os.path.samestat(
                os.fstat(handle), os.fstat(self._held)
            ):
                raise LedgerError(f"{self.path} was replaced during the run")
            os.write(handle, line.encode())
            os.fsync(handle)
        finally:
            os.close(handle)

    def write(self, key: str, usd: Decimal, what: str) -> None:
        """What `key` holds or has cost; the last line of a key is the one that counts."""
        self._append({"id": key, "usd": str(usd), "que": what})

    def note(self, what: str, data: Mapping[str, Any]) -> None:
        """Something the next runs must know, such as a verdict."""
        self._append({"id": secrets.token_hex(6), "usd": "0", "que": what, "datos": dict(data)})

    def notes(self, what: str) -> list[dict[str, Any]]:
        return [e["datos"] for e in self._entries() if e["que"] == what and "datos" in e]

    @contextmanager
    def alone(self) -> Iterator[None]:
        """One run at a time: two would each see the same money left."""
        self._entries()
        handle = os.open(self.path, os.O_RDONLY)
        try:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise LedgerError("another run is spending: wait for it") from None
            self._held = handle
            yield
        finally:
            self._held = None
            os.close(handle)


@dataclass
class PurseMeter(DollarMeter):
    """The meter of one piece, over the purse: every request is written down before it goes."""

    purse: Purse | None = None
    key: str = ""
    what: str = ""
    _line: Any = field(default_factory=threading.Lock, init=False, repr=False, compare=False)

    def _write(self) -> None:
        # only the line, so that the last one is the newest: the sums are guarded by the meter, and
        # a fault of its own must show
        with self._line:
            if self.purse:
                self.purse.write(self.key, self.spent_usd + self.reserved_usd, self.what)

    def fit_turn(self, *args: Any, **kwargs: Any) -> tuple[int, Decimal]:
        out = super().fit_turn(*args, **kwargs)
        self._write()
        return out

    def settle_turn(self, *args: Any, **kwargs: Any) -> Decimal:
        out = super().settle_turn(*args, **kwargs)
        self._write()
        return out


def purse_meter(purse: Purse, limit: Decimal, what: str) -> PurseMeter:
    key = secrets.token_hex(6)
    return PurseMeter(min(limit, purse.left), purse=purse, key=key, what=what)


@contextmanager
def one_try() -> Iterator[None]:
    """`Deadline` repeats a call on its own under ONE reservation, up to three requests that may
    all be billed. While an eval pays, each call is one request, and one that never answers keeps
    its whole reservation in the ledger."""
    kind = claude_tools.Deadline
    before = kind.MAX_RETRIES
    # a newer `Deadline` takes them as an argument, whose default was read when it was defined
    defaults = getattr(kind.__init__, "__kwdefaults__", None) or {}
    given = defaults.get("retries")
    kind.MAX_RETRIES = 0
    if given is not None:
        defaults["retries"] = 0
    try:
        yield
    finally:
        kind.MAX_RETRIES = before
        if given is not None:
            defaults["retries"] = given


def one_try_client(api_key: str) -> Any:
    """The SDK repeats a timeout on its own and each try may be billed: here, never."""
    return claude_tools.default_client(api_key).with_options(max_retries=0)


__all__ = [
    "LEDGERS",
    "LedgerError",
    "Purse",
    "PurseMeter",
    "one_try",
    "one_try_client",
    "purse_meter",
]
