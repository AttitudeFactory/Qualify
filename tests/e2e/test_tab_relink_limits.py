"""m-25384399: what keeping the session must NOT do.

A session the server does not have goes to the login, signed out stays signed out, and two
connections are never linked to one code. Duplicated and other tabs:
`test_tab_relink_tabs.py`.
"""

from __future__ import annotations

import uuid

from .tab_relink_fixtures import TOKEN_KEY_JS, bad_network  # noqa: F401 — pytest fixture


def test_a_tab_gone_mute_and_a_session_that_is_not_there(bad_network) -> None:  # noqa: ANN001, F811
    proxy, tab, another = bad_network
    tab.open("/planner")
    tab.expect_in("/planner")
    tab.wait_connected(0)
    token = tab.token()

    # a copy of a mute tab takes over (accepted limit), and on waking the original does
    # not share the code with it: it gets another one and no session
    proxy.stall()
    copy = another(token)
    copy.open("/planner")
    copy.wait_connected(0)  # only after the server asked the original and got silence
    copy.expect_in("/planner")
    proxy.thaw()
    tab.expect_out()
    assert copy.token() == token
    assert tab.token() != token
    copy.walk_to("/responder")

    # a code the server has nothing under (expired, restarted without its states)
    copy.page.evaluate(f"t => sessionStorage.setItem({TOKEN_KEY_JS}, t)", str(uuid.uuid4()))
    copy.page.reload()
    copy.expect_out()


def test_signed_out_stays_signed_out(bad_network) -> None:  # noqa: ANN001, F811
    proxy, tab, _another = bad_network
    tab.open("/planner")
    tab.expect_in("/planner")
    tab.wait_connected(0)
    tab.page.locator(".q-bottom-more").click()
    tab.page.locator("#q-sidebar").get_by_role("button", name="Salir", exact=True).click()
    tab.expect_out()

    before = tab.accepted
    proxy.cut()
    tab.wait_connected(before)
    tab.expect_out()
    proxy.lag(0.6)
    tab.open("/planner")
    tab.expect_out()
    tab.page.go_back(wait_until="commit")
    tab.page.wait_for_timeout(3_000)
    tab.expect_out()
    tab.open("/planner")
    tab.expect_out()
