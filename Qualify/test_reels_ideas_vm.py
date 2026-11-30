"""«Ideas para tus reels» (ADR 42 R7, m-24854854): what the screen says about the stored
ideas — every state, its words verbatim, and every date in the business's own zone.
Pure: no database, no network, a fixed clock."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from qualify_api.referentes.reel_runs import RunView
from qualify_api.referentes.reel_store import (
    STATUS_BUDGET_STOPPED,
    STATUS_CHECK_FAILED,
    STATUS_ERROR,
    STATUS_OK,
    STATUS_QUEUED,
    STATUS_RUNNING,
    TRIGGER_MANUAL,
    TRIGGER_WEEKLY,
    Idea,
    PublicReel,
    RunRecord,
    StoredVerdict,
)
from qualify_api.referentes.reviewed_reels import NO_FILTERS, ReviewedReel, ReviewedReels

from . import reels_ideas_vm as vm

TENANT = UUID("a0000000-0000-4000-8000-000000000001")
BRAND = UUID("b0000000-0000-4000-8000-000000000002")
BOGOTA = "America/Bogota"  # UTC-5, no daylight saving
#: Wednesday 4 November 2026, 10:00 in Bogotá.
NOW = datetime(2026, 11, 4, 15, 0, tzinfo=UTC)


def _run(
    finished: datetime | None,
    *,
    status: str = STATUS_OK,
    trigger: str = TRIGGER_MANUAL,
    days: int = 30,
    queued: datetime | None = None,
) -> RunRecord:
    queued = queued or (finished or NOW) - timedelta(minutes=5)
    return RunRecord(
        id=uuid4(),
        tenant_id=TENANT,
        brand_id=BRAND,
        trigger=trigger,
        run_date=queued.date(),
        status=status,
        days=days,
        accounts_total=3,
        accounts_done=3,
        credits=0,
        cost_usd=Decimal("0"),
        brief_hash=None,
        pipeline_version="reels-run-1",
        queued_at=queued,
        started_at=queued if status != STATUS_QUEUED else None,
        finished_at=finished,
    )


def _reel(
    reel_id: str,
    *,
    handle: str = "heladosdonde",
    network: str = "instagram",
    views: int | None = 9_000,
    taken: datetime = NOW - timedelta(days=3),
    measured: datetime = NOW - timedelta(days=1),
    transcript: str | None = None,
    transcript_at: datetime | None = None,
) -> PublicReel:
    return PublicReel(
        network=network,
        reel_id=reel_id,
        handle=handle,
        taken_at=taken,
        metrics_at=measured,
        parser_version=1,
        caption="Probamos el nuevo helado de yogur con frutos rojos",
        duration_s=14.6,
        sound="Sonido original",
        views=views,
        likes=900,
        comments=40,
        video_url="https://scontent.cdninstagram.com/v.mp4",
        transcript=transcript,
        transcript_at=transcript_at,
    )


def _idea(rank: int, reel: PublicReel, *, affinity: str = "producto") -> Idea:
    verdict = StoredVerdict(
        network=reel.network,
        reel_id=reel.reel_id,
        brief_hash="b",
        input_hash=f"i{rank}",
        fits=affinity in ("producto", "categoria"),
        model_id="claude",
        prompt_version="p1",
        affinity=affinity,
        format="receta",
        hook="pregunta",
        reason="Es un helado de yogur como el tuyo.",
    )
    return Idea(rank=rank, window_days=7, reel=reel, verdict=verdict)


def _stored(
    *,
    latest: RunRecord | None = None,
    shown: RunRecord | None = None,
    ideas: list[Idea] | None = None,
    accounts: int = 4,
    has_brief: bool = True,
    timezone: str = BOGOTA,
    account_reels: tuple[PublicReel, ...] = (),
    next_retry_at: datetime | None = None,
) -> vm.StoredIdeas:
    view = RunView(
        latest=latest or shown, shown=shown, ideas=ideas or [], next_retry_at=next_retry_at
    )
    return vm.StoredIdeas(
        view=view,
        accounts=accounts,
        has_brief=has_brief,
        timezone=timezone,
        account_reels=account_reels,
    )


def _with_ideas(run: RunRecord, **kwargs: object) -> vm.StoredIdeas:
    return _stored(shown=run, ideas=[_idea(1, _reel("A")), _idea(2, _reel("B"))], **kwargs)


# --------------------------------------------------------------------------------------
# the empty states
# --------------------------------------------------------------------------------------


def test_an_empty_database_without_accounts_asks_to_choose_them() -> None:
    screen = vm.ideas_screen(_stored(accounts=0), now=NOW)
    assert screen.screen == vm.SCREEN_NO_ACCOUNTS
    assert screen.title == "Aún no hay cuentas que te inspiren"
    assert screen.body == (
        "Elige 3 o más negocios como el tuyo que te gusten y aquí verás sus reels que más "
        "funcionan."
    )
    assert (screen.action, screen.action_to) == ("Elegir cuentas", vm.ACTION_ACCOUNTS)
    assert screen.cards == [] and not screen.waiting and screen.data_iso == ""


def test_without_a_brief_it_asks_what_the_business_sells() -> None:
    screen = vm.ideas_screen(_stored(has_brief=False), now=NOW)
    assert (screen.screen, screen.title, screen.action) == (
        vm.SCREEN_NO_BRIEF,
        "Cuéntanos qué vendes",
        "Completar tu marca",
    )
    assert screen.body == "Así te mostramos solo reels de tu producto y no de otros negocios."


def test_a_failed_check_with_nothing_stored_says_when_it_is_tried_again() -> None:
    """Founder, 2026-11-04: a failed check retries by itself — the owner is told when,
    never asked to try: in a few minutes while a retry is scheduled, else on Monday."""
    failed = _run(NOW - timedelta(hours=1), status=STATUS_CHECK_FAILED)
    retrying = vm.ideas_screen(
        _stored(latest=failed, next_retry_at=NOW + timedelta(minutes=10)), now=NOW
    )
    assert retrying.screen == vm.SCREEN_CHECK_FAILED
    assert retrying.title == "No pudimos revisar las ideas ahora"
    assert retrying.body == (
        "Para no mostrarte reels de otros productos, esperamos a poder revisarlos. "
        "Lo intentamos de nuevo en unos minutos."
    )
    assert "Mientras tanto" not in retrying.body
    # UX re-check 1: while the worker will try again, the browser keeps reading and the
    # owner may look again; once it waits for Monday, a way to go on
    assert (retrying.action, retrying.action_to) == ("Ver si ya están", vm.ACTION_REREAD)
    assert retrying.waiting
    overdue = vm.ideas_screen(
        _stored(latest=failed, next_retry_at=NOW - timedelta(minutes=11)), now=NOW
    )
    assert overdue.action == "Ver si ya están" and not overdue.waiting  # stops reading
    spent = vm.ideas_screen(_stored(latest=failed), now=NOW)  # retries spent: Monday
    assert spent.body == (
        "Para no mostrarte reels de otros productos, esperamos a poder revisarlos. "
        "Lo intentamos de nuevo el lunes 9."
    )
    assert (spent.action, spent.action_to) == ("Crear una publicación", vm.ACTION_CREATE)
    assert not spent.waiting


def test_a_run_that_kept_no_reel_of_the_product_says_so() -> None:
    run = _run(NOW - timedelta(days=2))
    screen = vm.ideas_screen(_stored(shown=run, ideas=[]), now=NOW)
    assert screen.screen == vm.SCREEN_NO_IDEAS
    assert screen.title == "Esta vez no encontramos reels de tu producto"
    assert screen.body == (
        "Las cuentas que te inspiran no publicaron reels de lo que vendes este mes. Suma "
        "otras cuentas para tener más ideas. Las próximas llegan el lunes 9."
    )
    assert (screen.action, screen.action_to) == ("Sumar cuentas", vm.ACTION_ACCOUNTS)


def test_a_run_whose_ideas_are_all_another_product_shows_none() -> None:
    run = _run(NOW - timedelta(days=2))
    stored = _stored(shown=run, ideas=[_idea(1, _reel("A"), affinity="otro")])
    assert vm.ideas_screen(stored, now=NOW).screen == vm.SCREEN_NO_IDEAS


# --------------------------------------------------------------------------------------
# decision 2(a): the first run
# --------------------------------------------------------------------------------------


def test_a_brand_that_never_had_a_run_wants_its_first_one() -> None:
    stored = _stored()
    assert vm.wants_first_run(stored)
    # the screen sees «no run» only when the first one could not be queued: no spinner,
    # and a button that looks again (it queues it again)
    screen = vm.ideas_screen(stored, now=NOW)
    assert screen.screen == vm.SCREEN_SLOW and not screen.waiting
    assert (screen.title, screen.action) == (vm.SLOW_TITLE, "Ver si ya están")
    # never without accounts or a brief: that run would read nothing or pay for nothing
    assert not vm.wants_first_run(_stored(accounts=0))
    assert not vm.wants_first_run(_stored(has_brief=False))


@pytest.mark.parametrize("status", [STATUS_QUEUED, STATUS_RUNNING])
def test_while_the_first_run_is_in_flight_the_screen_waits_for_it(status: str) -> None:
    stored = _stored(latest=_run(None, status=status))
    assert not vm.wants_first_run(stored)  # one is already there: never a second
    screen = vm.ideas_screen(stored, now=NOW)
    assert screen.screen == vm.SCREEN_PREPARING and screen.waiting
    assert screen.title == "Estamos preparando tus primeras ideas"
    assert screen.body == (
        "Tardan unos minutos. Puedes seguir con otra cosa: quedan guardadas aquí."
    )
    assert screen.action == ""


def test_a_run_in_line_too_long_stops_the_spinner_and_offers_to_look_again() -> None:
    """UX review 3: past `PREPARING_LIMIT` — counted from the run's own `queued_at`, so a
    reload or a deploy never restarts it — the spinner stops."""
    late = _run(None, status=STATUS_QUEUED, queued=NOW - timedelta(minutes=11))
    screen = vm.ideas_screen(_stored(latest=late), now=NOW)
    assert screen.screen == vm.SCREEN_SLOW and not screen.waiting
    assert screen.title == "Están tardando más de lo normal"
    assert screen.body == "Vuelve en un rato: quedan guardadas aquí."
    assert screen.action == "Ver si ya están"
    just_in = _run(None, status=STATUS_RUNNING, queued=NOW - timedelta(minutes=9))
    assert vm.ideas_screen(_stored(latest=just_in), now=NOW).waiting


def test_a_retried_first_run_counts_its_wait_from_when_it_went_back_in_line() -> None:
    """UI-1: a retry keeps the run's first `queued_at`; the screen counts its 10 min from
    `RunView.waiting_since` (when the run went back in line), so a retried first run says
    «Estamos preparando…» again instead of «Están tardando…» at once."""
    first_queued = NOW - timedelta(minutes=40)
    retried = _run(None, status=STATUS_QUEUED, queued=first_queued)
    back_in_line = NOW - timedelta(minutes=2)
    view = RunView(latest=retried, shown=None, ideas=[], waiting_since=back_in_line)
    stored = vm.StoredIdeas(view=view, accounts=4, has_brief=True, timezone=BOGOTA)
    screen = vm.ideas_screen(stored, now=NOW)
    assert screen.screen == vm.SCREEN_PREPARING and screen.waiting
    later = back_in_line + vm.PREPARING_LIMIT + timedelta(minutes=1)
    assert vm.ideas_screen(stored, now=later).screen == vm.SCREEN_SLOW


@pytest.mark.parametrize("status", [STATUS_BUDGET_STOPPED, STATUS_ERROR])
def test_a_first_run_that_stopped_says_when_it_tries_again(status: str) -> None:
    stored = _stored(latest=_run(NOW - timedelta(hours=2), status=status))
    screen = vm.ideas_screen(stored, now=NOW)
    assert screen.screen == vm.SCREEN_UNAVAILABLE and not screen.waiting
    assert screen.title == "Aún no pudimos preparar tus ideas"
    assert screen.body == "Lo intentamos de nuevo el lunes 9."  # Wednesday 4 → Monday 9
    assert (screen.action, screen.action_to) == ("Crear una publicación", vm.ACTION_CREATE)
    retrying = _stored(latest=stored.view.latest, next_retry_at=NOW + timedelta(minutes=5))
    again = vm.ideas_screen(retrying, now=NOW)
    assert again.body == "Lo intentamos de nuevo en unos minutos."
    assert (again.action, again.action_to, again.waiting) == (
        "Ver si ya están",
        vm.ACTION_REREAD,
        True,
    )


def test_the_next_weekly_run_is_today_before_six_on_a_monday() -> None:
    zone = vm.business_zone(BOGOTA)
    monday_early = datetime(2026, 11, 9, 10, 30, tzinfo=UTC)  # 5:30 in Bogotá
    monday_late = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)  # 7:00 in Bogotá
    assert vm.next_monday(monday_early, zone).day == 9
    assert vm.next_monday(monday_late, zone).day == 16
    assert vm.next_monday(NOW, zone).day == 9


# --------------------------------------------------------------------------------------
# the header: the date of the data, in the business's zone
# --------------------------------------------------------------------------------------


def test_todays_ideas_say_at_what_time_they_were_found() -> None:
    run = _run(datetime(2026, 11, 4, 14, 5, tzinfo=UTC))  # 9:05 in Bogotá
    screen = vm.ideas_screen(_with_ideas(run), now=NOW)
    assert screen.screen == vm.SCREEN_IDEAS
    assert (screen.title, screen.body) == ("Ideas de hoy", "Buscadas hoy a las 9:05 a. m.")
    assert screen.data_iso == "2026-11-04T14:05:00+00:00"
    assert screen.notice_title == screen.notice_body == ""


def test_this_weeks_ideas_say_since_when_and_when_the_next_come() -> None:
    monday = _run(datetime(2026, 11, 2, 11, 5, tzinfo=UTC), trigger=TRIGGER_WEEKLY)
    screen = vm.ideas_screen(_with_ideas(monday), now=NOW)
    assert screen.title == "Ideas de esta semana"
    assert screen.body == "Listas desde el lunes 2. Las próximas llegan el lunes 9."
    # the weekly run of today is still «de esta semana»: it says when the next come
    today = vm.ideas_screen(_with_ideas(monday), now=datetime(2026, 11, 2, 12, tzinfo=UTC))
    assert today.title == "Ideas de esta semana"
    # UX re-check 3: under a notice that names Monday, the header leaves it out
    failed = _run(
        datetime(2026, 11, 3, 15, 0, tzinfo=UTC), status=STATUS_CHECK_FAILED, trigger=TRIGGER_WEEKLY
    )
    noticed = vm.ideas_screen(
        _stored(latest=failed, shown=monday, ideas=[_idea(1, _reel("A"))]), now=NOW
    )
    assert noticed.notice_body.startswith("Para no mostrarte")
    assert noticed.body == "Listas desde el lunes 2."


def test_a_weekly_run_that_ran_late_names_its_own_day() -> None:
    tuesday = _run(datetime(2026, 11, 3, 13, 0, tzinfo=UTC), trigger=TRIGGER_WEEKLY)
    screen = vm.ideas_screen(_with_ideas(tuesday), now=NOW)
    assert screen.body == "Listas desde el martes 3. Las próximas llegan el lunes 9."


def test_older_ideas_say_how_old_they_are() -> None:
    last_week = _run(datetime(2026, 10, 26, 11, 5, tzinfo=UTC), trigger=TRIGGER_WEEKLY)
    screen = vm.ideas_screen(_with_ideas(last_week), now=NOW)
    assert (screen.title, screen.body) == (
        "Ideas de hace 9 días",
        "Pueden haber salido reels nuevos desde entonces. Las próximas llegan el lunes 9.",
    )
    yesterday = _run(datetime(2026, 11, 3, 20, 0, tzinfo=UTC))
    assert vm.ideas_screen(_with_ideas(yesterday), now=NOW).title == "Ideas de ayer"


def test_the_day_is_the_businesss_not_the_servers() -> None:
    """23:30 of the 3rd in Bogotá is already the 4th in UTC: for the business it was
    yesterday."""
    late = _run(datetime(2026, 11, 4, 4, 30, tzinfo=UTC))
    assert vm.ideas_screen(_with_ideas(late), now=NOW).title == "Ideas de ayer"
    in_utc = vm.ideas_screen(_with_ideas(late, timezone="UTC"), now=NOW)
    assert (in_utc.title, in_utc.body) == ("Ideas de hoy", "Buscadas hoy a las 4:30 a. m.")
    # an unknown or empty zone falls back to UTC, never to the server's
    assert vm.business_zone("Marte/Olympus") is UTC and vm.business_zone("") is UTC


def test_the_clock_is_the_planners() -> None:
    def at(hour: int, minute: int) -> str:
        return vm.clock_12h(datetime(2026, 11, 4, hour, minute))

    assert at(0, 5) == "12:05 a. m."
    assert at(12, 0) == "12:00 p. m."
    assert at(15, 40) == "3:40 p. m."


def test_a_newer_failed_check_keeps_the_stored_ideas_with_a_calm_notice() -> None:
    """Founder, 2026-11-04: «No pudimos traer ideas nuevas» (info, nothing to fix), and
    when the run is tried again."""
    shown = _run(datetime(2026, 10, 26, 11, 5, tzinfo=UTC), trigger=TRIGGER_WEEKLY)
    failed = _run(
        datetime(2026, 11, 2, 11, 9, tzinfo=UTC), status=STATUS_CHECK_FAILED, trigger=TRIGGER_WEEKLY
    )
    stored = _stored(latest=failed, shown=shown, ideas=[_idea(1, _reel("A"))])
    screen = vm.ideas_screen(stored, now=NOW)
    assert screen.screen == vm.SCREEN_IDEAS and len(screen.cards) == 1
    assert screen.title == "Ideas de hace 9 días"
    # UX re-check 3: the notice names Monday already — the header does not say it again
    assert screen.body == "Pueden haber salido reels nuevos desde entonces."
    assert screen.notice_title == "No pudimos traer ideas nuevas"
    assert screen.notice_body == (
        "Para no mostrarte reels de otros productos, esperamos a poder revisarlos. "
        "Lo intentamos de nuevo el lunes 9. Mientras tanto, tienes las de hace 9 días."
    )
    retrying = _stored(
        latest=failed,
        shown=shown,
        ideas=[_idea(1, _reel("A"))],
        next_retry_at=NOW + timedelta(minutes=10),
    )
    assert vm.ideas_screen(retrying, now=NOW).notice_body == (
        "Para no mostrarte reels de otros productos, esperamos a poder revisarlos. "
        "Lo intentamos de nuevo en unos minutos. Mientras tanto, tienes las de hace 9 días."
    )
    same_day = _stored(
        latest=failed,
        shown=_run(datetime(2026, 11, 4, 12, tzinfo=UTC)),
        ideas=[_idea(1, _reel("A"))],
    )
    assert vm.ideas_screen(same_day, now=NOW).notice_body.endswith("tienes las de hoy.")
    # RF-13: the notice names the day already — the end of the list does not say it again
    assert screen.end_note == ""


def test_the_end_of_the_list_names_the_next_monday() -> None:
    """RF-13 (ux-designer, Deivid 2026-11-26): with no notice above, «Eso es todo por
    ahora. Las próximas ideas llegan el lunes {d}.», in the business's zone."""
    shown = _run(datetime(2026, 10, 26, 11, 5, tzinfo=UTC), trigger=TRIGGER_WEEKLY)
    screen = vm.ideas_screen(_stored(shown=shown, ideas=[_idea(1, _reel("A"))]), now=NOW)
    assert screen.notice_title == ""
    # NOW is Wednesday 4 Nov 2026 in Bogotá: the next weekly run is Monday the 9th
    assert screen.end_note == "Eso es todo por ahora. Las próximas ideas llegan el lunes 9."
    assert vm.END_OF_LIST == "Eso es todo por ahora. Las próximas ideas llegan el lunes {d}."


@pytest.mark.parametrize("status", [STATUS_BUDGET_STOPPED, STATUS_ERROR])
def test_a_newer_stopped_run_keeps_the_stored_ideas_with_the_same_notice(status: str) -> None:
    shown = _run(datetime(2026, 10, 26, 11, 5, tzinfo=UTC), trigger=TRIGGER_WEEKLY)
    stopped = _run(datetime(2026, 11, 2, 11, 9, tzinfo=UTC), status=status, trigger=TRIGGER_WEEKLY)
    screen = vm.ideas_screen(
        _stored(latest=stopped, shown=shown, ideas=[_idea(1, _reel("A"))]), now=NOW
    )
    assert screen.notice_title == "No pudimos traer ideas nuevas"
    assert screen.notice_body == (
        "Lo intentamos de nuevo el lunes 9. Mientras tanto, tienes las de hace 9 días."
    )
    in_flight = _run(None, status=STATUS_QUEUED)  # a newer run on its way: no notice
    calm = _stored(latest=in_flight, shown=shown, ideas=[_idea(1, _reel("A"))])
    assert vm.ideas_screen(calm, now=NOW).notice_title == ""


@pytest.mark.parametrize("status", [STATUS_BUDGET_STOPPED, STATUS_ERROR, STATUS_CHECK_FAILED])
def test_the_owners_search_that_ended_badly_leaves_the_list_quiet(status: str) -> None:
    """RF-14 (Deivid, 2026-11-26): «Buscar reels nuevos» that the cap stopped or that found
    nothing new is no error — the stored ideas stay with no notice over them (the button's
    own toast, once, says the cap's sentence)."""
    shown = _run(datetime(2026, 11, 2, 11, 5, tzinfo=UTC), trigger=TRIGGER_WEEKLY)
    search = _run(NOW - timedelta(minutes=3), status=status, trigger=TRIGGER_MANUAL)
    screen = vm.ideas_screen(
        _stored(latest=search, shown=shown, ideas=[_idea(1, _reel("A"))]), now=NOW
    )
    assert screen.screen == vm.SCREEN_IDEAS and len(screen.cards) == 1
    assert screen.notice_title == screen.notice_body == ""


# --------------------------------------------------------------------------------------
# the cards
# --------------------------------------------------------------------------------------


def test_an_idea_becomes_the_card_the_view_renders() -> None:
    reel = _reel(
        "DecE2c8x7c_",
        views=12_000,
        taken=NOW - timedelta(days=5),
        measured=NOW - timedelta(days=1),
        transcript="Hoy probamos el helado de yogur",
        transcript_at=NOW - timedelta(days=1),
    )
    card = vm.idea_card(_idea(1, reel), now=NOW, lift=3.2)
    assert card["key"] == "instagram:DecE2c8x7c_" and card["handle"] == "@heladosdonde"
    assert card["url"] == "https://www.instagram.com/reel/DecE2c8x7c_/"
    assert card["embed"] == "https://www.instagram.com/reel/DecE2c8x7c_/embed/"
    assert card["views"] == "12K"
    assert card["per_day"] == "3K/día"  # 12 000 views over the 4 days it had when counted
    assert card["age"] == "hace 5 días"  # published, as of now
    assert (card["lift"], card["lift_tone"]) == ("x3.2 sobre su media", "ok")
    assert (card["affinity"], card["format"], card["hook"]) == ("producto", "receta", "pregunta")
    assert card["reason"] == "Es un helado de yogur como el tuyo."
    assert card["transcript"] == "Hoy probamos el helado de yogur"
    assert card["transcript_state"] == "said" and card["seconds"] == "15 s"
    assert card["cover"] == ""  # no copy in R2 and no cover link: the card's placeholder
    tiktok = vm.idea_card(_idea(2, _reel("7681", network="tiktok", handle="polette")), now=NOW)
    assert tiktok["url"] == "https://www.tiktok.com/@polette/video/7681"


def test_replicate_is_offered_only_for_an_idea_whose_video_is_kept() -> None:
    """Founder, 2026-11-04: the run keeps each idea's video (R2); the card offers
    «Replicar con mi marca» only when it did (`Idea.can_replicate`)."""
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class KeptIdea(Idea):  # `can_replicate` as the backend adds it to `Idea`
        can_replicate: bool = False

    reel = _reel("A")
    kept = KeptIdea(
        rank=1, window_days=7, reel=reel, verdict=_idea(1, reel).verdict, can_replicate=True
    )
    gone = KeptIdea(rank=1, window_days=7, reel=reel, verdict=_idea(1, reel).verdict)
    assert vm.idea_card(kept, now=NOW)["can_replicate"] == "1"
    # UI-1 (m-24921075): no «replicar» in anything the owner reads
    assert vm.CANNOT_REPLICATE == (
        "Este video ya no está disponible para hacer uno parecido. Puedes verlo para "
        "inspirarte o elegir otra idea."
    )
    assert vm.idea_card(gone, now=NOW)["can_replicate"] == ""
    assert vm.idea_card(_idea(1, reel), now=NOW)["can_replicate"] == ""  # field not there


def test_the_analysis_pill_names_only_what_was_seen_and_hides_no_idea() -> None:
    """UI-1 (design §13.7): «Aparece una persona» / «Aún no lo revisamos» / «Lo estamos revisando»;
    nothing for `none` (not seen or unclear) nor for a card the analyses do not know —
    and every card stays."""
    cards = [
        {"network": "instagram", "id": pid, "key": f"instagram:{pid}"}
        for pid in ("PER", "CLR", "BAD", "Q", "NEW")
    ]
    badges = {
        ("instagram", "PER"): "person",
        ("instagram", "CLR"): "none",
        ("instagram", "BAD"): "not_analyzed",
        ("instagram", "Q"): "looking",
    }
    shown = vm.with_analysis_badges(cards, badges)
    assert [c["analysis"] for c in shown] == ["person", "", "not_analyzed", "looking", ""]
    assert [c["key"] for c in shown] == [c["key"] for c in cards]
    assert "analysis" not in cards[0]  # the input is not changed in place
    assert vm.BADGE_PERSON_TEXT == "Aparece una persona"
    assert vm.BADGE_NOT_ANALYZED_TEXT == "Aún no lo revisamos"
    assert vm.BADGE_LOOKING_TEXT == "Lo estamos revisando"
    for text in (vm.BADGE_PERSON_TEXT, vm.BADGE_NOT_ANALYZED_TEXT, vm.BADGE_LOOKING_TEXT):
        assert "sin personas" not in text.lower() and "rostro" not in text.lower()


def test_a_card_carries_when_its_video_link_was_read() -> None:
    from dataclasses import replace

    read = NOW - timedelta(hours=3)
    card = vm.idea_card(_idea(1, replace(_reel("A"), video_url_at=read)), now=NOW)
    assert vm.card_video_read_at(card) == read and card["analysis"] == ""
    assert vm.card_video_read_at(vm.idea_card(_idea(1, _reel("B")), now=NOW)) is None
    assert vm.card_video_read_at({"video_at": "ayer"}) is None


def test_the_similar_copy_is_the_ux_documents() -> None:
    """`docs/ux-video-por-planos.md` §3a; no «replicar», no «referencia», no «planos»."""
    assert vm.SIMILAR_LABEL == "Hacer uno parecido"
    assert vm.SIMILAR_HELP == (
        "Lo hacemos con tu producto y tu marca. Lo revisas antes de crear nada."
    )
    assert vm.IDEAS_BACK_LABEL == "Ideas para tus reels"
    for text in (vm.SIMILAR_LABEL, vm.SIMILAR_BUSY, vm.SIMILAR_HELP, vm.CANNOT_REPLICATE):
        for banned in ("replic", "referencia", "plano", "base"):
            assert banned not in text.lower(), (banned, text)


def test_the_transcript_is_the_stored_one_never_fetched() -> None:
    silent = _reel("S", transcript="", transcript_at=NOW - timedelta(days=1))
    never = _reel("N")  # never transcribed: the card says nothing about it
    assert vm.idea_card(_idea(1, silent), now=NOW)["transcript_state"] == "none"
    unknown = vm.idea_card(_idea(1, never), now=NOW)
    assert (unknown["transcript"], unknown["transcript_state"]) == ("", "")


def test_the_lift_is_measured_on_the_stored_reels_of_the_account() -> None:
    peers = tuple(_reel(f"P{n}", views=v) for n, v in enumerate((1_000, 1_000, 1_200)))
    star = _reel("A", views=4_400)
    run = _run(NOW - timedelta(hours=3))
    stored = _stored(shown=run, ideas=[_idea(1, star)], account_reels=(*peers, star))
    (card,) = vm.ideas_screen(stored, now=NOW).cards
    assert card["lift"] == "x4 sobre su media"  # 4 400 over the median of 1 000-4 400


def test_only_the_product_and_its_category_reach_the_cards() -> None:
    run = _run(NOW - timedelta(hours=3))
    ideas = [
        _idea(1, _reel("A")),
        _idea(2, _reel("B"), affinity="categoria"),
        _idea(3, _reel("C"), affinity="rubro"),
        Idea(rank=4, window_days=7, reel=_reel("D"), verdict=None),
    ]
    cards = vm.ideas_screen(_stored(shown=run, ideas=ideas), now=NOW).cards
    assert [c["key"] for c in cards] == ["instagram:A", "instagram:B"]


# --------------------------------------------------------------------------------------
# the words
# --------------------------------------------------------------------------------------

_SCREEN_COPY = (
    vm.TODAY_TITLE,
    vm.TODAY_BODY,
    vm.WEEK_TITLE,
    vm.WEEK_BODY,
    vm.OLD_TITLE,
    vm.YESTERDAY_TITLE,
    vm.OLD_BODY,
    vm.NO_ACCOUNTS_TITLE,
    vm.NO_ACCOUNTS_BODY,
    vm.NO_ACCOUNTS_ACTION,
    vm.NO_BRIEF_TITLE,
    vm.NO_BRIEF_BODY,
    vm.NO_BRIEF_ACTION,
    vm.CHECK_FAILED_TITLE,
    vm.CHECK_FAILED_BODY,
    vm.MEANWHILE,
    vm.NO_IDEAS_TITLE,
    vm.NO_IDEAS_BODY,
    vm.NO_IDEAS_ACTION,
    vm.NEWS_FAILED_TITLE,
    vm.RETRY_SOON,
    vm.RETRY_MONDAY,
    vm.PREPARING_TITLE,
    vm.PREPARING_BODY,
    vm.SLOW_TITLE,
    vm.SLOW_BODY,
    vm.SLOW_ACTION,
    vm.CREATE_ACTION,
    vm.NEXT_ONES,
    vm.UNAVAILABLE_TITLE,
    vm.LOAD_ERROR,
    vm.RETRY,
    vm.CANNOT_REPLICATE,
)


@pytest.mark.parametrize("text", _SCREEN_COPY)
def test_the_screen_never_names_credits_vendors_reads_or_errors(text: str) -> None:
    lowered = text.lower()
    for banned in ("crédito", "credito", "proveedor", "lectura", "scrapecreators", "error"):
        assert banned not in lowered
    for english in ("post", "feed", "insight", "brand kit", "refresh"):
        assert english not in lowered
    assert not set("()[]?¿") & set(text)


# --------------------------------------------------------------------------------------
# RF-02 (m-25119460): the filtered read of RF-01
# --------------------------------------------------------------------------------------


def _filtered(
    stored: vm.StoredIdeas,
    *,
    ideas: list[Idea],
    more: tuple[Idea, ...] = (),
    has_more: bool = False,
) -> vm.StoredIdeas:
    reviewed = ReviewedReels(
        view=stored.view,
        ideas=ideas,
        more=[
            ReviewedReel(reel=i.reel, verdict=i.verdict, account_kind="referente")
            for i in more
            if i.verdict is not None
        ],
        filters=NO_FILTERS,
        offset=0,
        limit=12,
        has_more=has_more,
        accounts={("instagram", "heladosdonde"): "referente"},
    )
    return replace(stored, reviewed=reviewed)


def test_the_cards_are_the_filtered_ideas_and_the_screen_stays_on_ideas() -> None:
    """RF-02: the ideas shown are RF-01's `ideas` (filtered), never `view.ideas`; a filter
    that leaves none keeps the screen on the ideas (with its bar), not «no encontramos»."""
    stored = _with_ideas(_run(NOW - timedelta(hours=2)))
    screen = vm.ideas_screen(_filtered(stored, ideas=[stored.view.ideas[1]]), now=NOW)
    assert screen.screen == vm.SCREEN_IDEAS and [c["id"] for c in screen.cards] == ["B"]
    assert screen.accounts == {"instagram:heladosdonde": "referente"}
    none_left = vm.ideas_screen(_filtered(stored, ideas=[]), now=NOW)
    assert none_left.screen == vm.SCREEN_IDEAS and none_left.cards == []


def test_a_run_without_ideas_but_more_reviewed_reels_shows_them() -> None:
    run = _run(NOW - timedelta(hours=2))
    stored = _filtered(
        _stored(shown=run, ideas=[]), ideas=[], more=(_idea(0, _reel("M")),), has_more=True
    )
    screen = vm.ideas_screen(stored, now=NOW)
    assert screen.screen == vm.SCREEN_IDEAS and screen.cards == []
    assert [c["id"] for c in screen.more_cards] == ["M"] and screen.has_more
    card = screen.more_cards[0]
    assert card["can_replicate"] == "" and card["lift"] == "" and card["rank"] == ""
    # without a second list either, the run found nothing: as before RF-02
    empty = vm.ideas_screen(_filtered(_stored(shown=run, ideas=[]), ideas=[]), now=NOW)
    assert empty.screen == vm.SCREEN_NO_IDEAS


def test_a_one_account_reads_ideas_show_before_any_weekly_run() -> None:
    """RF-07a: the account just followed was read alone and its reels fit — the screen
    shows those ideas even when no weekly run is `ok` yet."""
    stored = _stored(ideas=[_idea(1, _reel("A")), _idea(2, _reel("B"))])
    screen = vm.ideas_screen(stored, now=NOW)
    assert screen.screen == vm.SCREEN_IDEAS
    assert [c["id"] for c in screen.cards] == ["A", "B"]
    # nothing to show without them: the old screens stay
    assert vm.ideas_screen(_stored(), now=NOW).screen != vm.SCREEN_IDEAS
