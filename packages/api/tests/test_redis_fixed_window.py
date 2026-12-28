"""The Redis fixed-window counters: INCR and EXPIRE NX travel in one transaction, so a
client timeout between the two cannot leave a count that never expires."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from qualify_api.leads.rate_limit import RedisFixedWindowLimiter
from qualify_api.stock.state import RedisKeyValue


class FakePipeline:
    def __init__(self, redis: FakeRedis) -> None:
        self._redis = redis
        self._ops: list[Callable[[], object]] = []

    def incr(self, key: str) -> None:
        self._ops.append(lambda: self._redis._incr(key))

    def expire(self, key: str, seconds: int, *, nx: bool = False) -> None:
        self._ops.append(lambda: self._redis._expire(key, seconds, nx))

    def execute(self) -> list[object]:
        return [op() for op in self._ops]


class FakeRedis:
    """Only offers pipeline(): a bare INCR or EXPIRE on the client fails the test."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.ttls: dict[str, int] = {}
        self.transactions: list[bool] = []

    def pipeline(self, *, transaction: bool) -> FakePipeline:
        self.transactions.append(transaction)
        return FakePipeline(self)

    def _incr(self, key: str) -> int:
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    def _expire(self, key: str, seconds: int, nx: bool) -> bool:
        if nx and key in self.ttls:
            return False
        self.ttls[key] = seconds
        return True


def test_limiter_counts_in_one_transaction_and_keeps_the_window() -> None:
    redis = FakeRedis()
    limiter = RedisFixedWindowLimiter(redis, limit=2, window_seconds=60)

    assert limiter.allow("ip") is True
    redis.ttls["leads:intake:ip"] = 10  # part of the window has passed
    assert [limiter.allow("ip"), limiter.allow("ip")] == [True, False]

    assert redis.transactions == [True, True, True]
    assert redis.ttls == {"leads:intake:ip": 10}


def test_limiter_gives_an_expiry_to_a_count_that_has_none() -> None:
    redis = FakeRedis()
    redis.counts["leads:intake:ip"] = 7

    assert RedisFixedWindowLimiter(redis, limit=2, window_seconds=60).allow("ip") is False
    assert redis.ttls == {"leads:intake:ip": 60}


def test_stock_counter_counts_in_one_transaction_and_keeps_the_window() -> None:
    redis = FakeRedis()
    state = RedisKeyValue(redis)

    assert state.incr("quota", 60) == 1
    redis.ttls["quota"] = 10
    assert state.incr("quota", 60) == 2

    assert redis.transactions == [True, True]
    assert redis.ttls == {"quota": 10}


@pytest.mark.parametrize("count", [1, 7])
def test_stock_counter_gives_an_expiry_to_a_count_that_has_none(count: int) -> None:
    redis = FakeRedis()
    redis.counts["quota"] = count

    assert RedisKeyValue(redis).incr("quota", 60) == count + 1
    assert redis.ttls == {"quota": 60}
