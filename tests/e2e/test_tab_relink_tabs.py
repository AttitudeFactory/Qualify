"""m-25384399: a duplicated tab still gets its own code while the original is alive, and
another tab keeps its own session."""

from __future__ import annotations

from .conftest import expect
from .tab_relink_fixtures import SIGNED_OUT, Tab, bad_network  # noqa: F401 — pytest fixture


def _sign_in(tab: Tab, email: str) -> None:
    tab.open("/login")
    tab.page.locator("#login-email").fill(email)
    tab.page.locator("#login-password").fill("e2e-clave-segura")
    tab.page.get_by_role("button", name="Entrar", exact=True).click()
    expect(tab.page).not_to_have_url(SIGNED_OUT, timeout=30_000)


def test_duplicates_and_other_tabs(bad_network) -> None:  # noqa: ANN001, F811
    proxy, tab, another = bad_network
    tab.open("/planner")
    tab.expect_in("/planner")
    tab.wait_connected(0)
    token = tab.token()

    # a duplicated tab, the original alive: its own code, and no session
    copy = another(token)
    copy.open("/planner")
    copy.expect_out()
    assert copy.token() != token
    assert tab.token() == token
    tab.walk_to("/responder")
    copy.page.close()

    # another tab with its own session: both keep theirs through a lost connection
    other = another()
    _sign_in(other, tab.page._qualify_e2e_email)
    before = other.accepted
    other.open("/planner")
    other.wait_connected(before)
    other.expect_in("/planner")
    other_token = other.token()
    assert other_token != token
    before, other_before = tab.accepted, other.accepted
    proxy.cut()
    tab.wait_connected(before)
    other.wait_connected(other_before)
    assert (tab.token(), other.token()) == (token, other_token)
    tab.walk_to("/planner")
    other.walk_to("/responder")
