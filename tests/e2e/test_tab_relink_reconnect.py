"""m-25384399: the same tab coming back keeps its session, on a phone-sized screen.

«Atrás» right after a page load with the close arriving late, and a connection lost
without the server hearing of it (wifi → mobile data). The network is simulated
(`tab_relink_fixtures`); the server-side decisions are in `Qualify/test_tab_relink.py`.
"""

from __future__ import annotations

from .tab_relink_fixtures import bad_network  # noqa: F401 — pytest fixture

#: Seconds the goodbye takes: within the wait for it (1 s), and past it, into the probe.
_LATE = (0.2, 0.6, 1.8)


def test_back_while_the_old_connection_is_still_closing(bad_network) -> None:  # noqa: ANN001, F811
    proxy, tab, _another = bad_network
    tab.open("/planner")
    tab.expect_in("/planner")
    tab.wait_connected(0)
    token = tab.token()
    for delay in _LATE:
        before = tab.accepted
        tab.open("/brand/kit")
        tab.wait_connected(before)
        tab.expect_in("/brand/kit")
        before = tab.accepted
        proxy.lag(delay)
        tab.page.go_back(wait_until="commit")
        tab.wait_connected(before)
        tab.expect_in("/planner")
        assert tab.token() == token, f"a new code after a close {delay} s late"


def test_a_connection_lost_without_a_word(bad_network) -> None:  # noqa: ANN001, F811
    proxy, tab, _another = bad_network
    tab.open("/planner")
    tab.expect_in("/planner")
    tab.wait_connected(0)
    token = tab.token()
    for route in ("/responder", "/planner"):
        before = tab.accepted
        proxy.cut()
        tab.wait_connected(before)
        assert tab.token() == token, "a new code after a silent cut"
        tab.walk_to(route)
