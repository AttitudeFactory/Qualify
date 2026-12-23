"""m-25389269: the email of a round of brand styles that is ready. Offline: the real executor
over the world of `test_brand_style_rounds`, with a fake sender."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from functools import partial
from uuid import UUID, uuid4

import pytest
from packages.api.tests import test_brand_style_rounds as offline

from qualify_api.creative import brand_style_mail as sender
from qualify_api.creative import brand_style_round_ai as ai
from qualify_api.creative import brand_style_rounds as br
from qualify_api.mail import FakeMailer, MailError, OutgoingMail
from qualify_api.mail.brand_style import options_ready_mail

OWNER = (uuid4(), "duena@example.com")
BASE = "https://app.example.com"


class Reads:
    def __init__(self) -> None:
        self.picked = False
        self.styled: bool | Exception = False
        self.people = [OWNER]

    def chosen(self, tenant_id: UUID, brand_id: UUID, version_ids: Sequence[UUID]) -> bool:
        return self.picked

    def business(self, tenant_id: UUID, brand_id: UUID) -> str:
        return "Panadería El Trigal"

    def owners(self, tenant_id: UUID) -> list[tuple[UUID, str]]:
        return self.people

    def has_style(self, tenant_id: UUID, brand_id: UUID) -> bool:
        if isinstance(self.styled, Exception):
            raise self.styled
        return self.styled


class Mail:
    """An executor that emails through fakes."""

    def __init__(self, world: offline.World) -> None:
        self.world, self.reads, self.mailer, self.on = world, Reads(), FakeMailer(), True
        world.executor._notify = partial(
            sender.send_ready_mail,
            reads=self.reads,
            mailer=lambda: self.mailer,
            verify=lambda _user, email: email,
            base_url=lambda: BASE,
            enabled=lambda _t: self.on,
        )

    @property
    def sent(self) -> list[OutgoingMail]:
        return self.mailer.sent


@pytest.fixture
def world() -> offline.World:
    return offline.World()


@pytest.fixture
def mail(world: offline.World) -> Mail:
    return Mail(world)


@pytest.mark.parametrize("automatic", [True, False])
def test_a_ready_round_sends_one_email(world: offline.World, mail: Mail, automatic: bool) -> None:
    if automatic:
        world.service.request_automatic(
            offline.TENANT,
            offline.BRAND,
            reviewed_photos=[UUID(p.media_id) for p in world.material.photos],
        )
    else:
        world.ask()
    done = world.work()
    assert done.status == br.READY
    (one,) = mail.sent
    assert one.to == OWNER[1]
    assert one.idempotency_key == f"brand-style-ready/{done.id}"
    assert f'href="{BASE}/brand/kit/estilo"' in one.html


def test_a_repeated_job_sends_nothing_more(world: offline.World, mail: Mail) -> None:
    job = world.job(world.ask().id)
    task = world.executor.submit(job)
    world.draw(job, task)
    world.executor.finish(job, task, "succeeded")
    world.executor.give_up(job)
    assert len(mail.sent) == 1


def test_the_worker_that_loses_the_settle_sends_nothing(
    world: offline.World, mail: Mail, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = world.repo.settle

    def beaten(*args: object, **kwargs: object) -> bool:
        real(*args, **kwargs)
        return False  # the other worker's update is the one that changed the row

    monkeypatch.setattr(world.repo, "settle", beaten)
    world.ask()
    assert world.work().status == br.READY
    assert not mail.sent


@pytest.mark.parametrize("why", ["chosen", "switched_off", "no_owner"])
def test_no_email(world: offline.World, mail: Mail, why: str) -> None:
    mail.reads.picked = why == "chosen"
    mail.on = why != "switched_off"
    if why == "no_owner":
        mail.reads.people = []
    world.ask()
    assert world.work().status == br.READY
    assert not mail.sent


def test_a_failed_round_sends_nothing(world: offline.World, mail: Mail) -> None:
    world.claude.answer = []
    world.ask()
    assert world.work().status == br.FAILED
    assert not mail.sent


@pytest.mark.parametrize("second_confirmed", [True, False])
def test_an_owner_who_cannot_be_checked_does_not_stop_the_next(
    world: offline.World,
    mail: Mail,
    caplog: pytest.LogCaptureFixture,
    second_confirmed: bool,
) -> None:
    second = (uuid4(), "socio@example.com")
    mail.reads.people = [OWNER, second]

    def verify(user: UUID, email: str) -> str | None:
        if user == OWNER[0]:
            raise OSError(f"identity down for {email}")
        return email if second_confirmed else None

    world.executor._notify = partial(world.executor._notify, verify=verify)
    world.ask()
    with caplog.at_level(logging.INFO):
        assert world.work().status == br.READY
    assert [m.to for m in mail.sent] == ([second[1]] if second_confirmed else [])
    assert "brand_style_mail.owner_unverified" in caplog.text and "OSError" in caplog.text
    assert OWNER[1] not in caplog.text


def test_the_production_executor_sends_the_email(monkeypatch: pytest.MonkeyPatch) -> None:
    from qualify_shared.objects import config, s3

    monkeypatch.setattr(config.R2Settings, "from_env", classmethod(lambda _cls: None))
    monkeypatch.setattr(s3, "R2ObjectStore", lambda _settings: None)
    assert ai.production_round_executor()._notify is sender.send_ready_mail


def test_a_sender_that_fails_leaves_the_round_ready_and_logs_no_address(
    world: offline.World,
    mail: Mail,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def down(one: OutgoingMail) -> None:
        raise MailError(f"refused {one.to}")

    monkeypatch.setattr(mail.mailer, "send", down)
    world.ask()
    with caplog.at_level(logging.INFO):
        assert world.work().status == br.READY
    assert "brand_style_mail.not_sent" in caplog.text and "error_type=MailError" in caplog.text
    assert OWNER[1] not in caplog.text and "El Trigal" not in caplog.text


KEEPS = "Mientras no elijas otra, tu estilo de ahora sigue en uso."


def build(count: int, business: str = "El Trigal", *, has_style: bool = False) -> OutgoingMail:
    return options_ready_mail(
        to=OWNER[1],
        business=business,
        count=count,
        base_url=BASE,
        idempotency_key="k",
        has_style=has_style,
    )


@pytest.mark.parametrize("has_style", [False, True])
def test_the_texts_for_one_option(has_style: bool) -> None:
    one = build(1, has_style=has_style)
    assert one.subject == "El Trigal: tu opción de estilo está lista"
    body = (
        "Preparamos una opción para mostrarte cómo se vería El Trigal. Si te gusta, elígela: "
        "tus imágenes nuevas saldrán con ese estilo. Puedes cambiarlo cuando quieras."
    )
    paragraph = f"{body} {KEEPS}" if has_style else body
    assert one.text == "\n\n".join(
        [
            "Tu opción de estilo está lista",
            paragraph,
            f"Ver mi opción: {BASE}/brand/kit/estilo",
            "Recibes este aviso porque hay una opción de estilo de El Trigal esperando en Qualify.",
        ]
    )
    assert "Mírala y decide si te gusta." in one.html and "Ver mi opción</a>" in one.html


@pytest.mark.parametrize("has_style", [False, True])
def test_the_texts_for_several(has_style: bool) -> None:
    three = build(3, has_style=has_style)
    assert three.subject == "El Trigal: tus opciones de estilo están listas"
    body = (
        "Preparamos 3 opciones para mostrarte cómo se vería El Trigal. Elige la que más te "
        "guste: tus imágenes nuevas saldrán con ese estilo. Puedes cambiarlo cuando quieras."
    )
    paragraph = f"{body} {KEEPS}" if has_style else body
    assert three.text == "\n\n".join(
        [
            "Tus opciones de estilo están listas",
            paragraph,
            f"Ver mis opciones: {BASE}/brand/kit/estilo",
            "Recibes este aviso porque hay opciones de estilo de El Trigal esperando en Qualify.",
        ]
    )
    assert "Míralas y elige la que más te guste." in three.html
    assert "Ver mis opciones</a>" in three.html


def test_the_business_name_is_escaped_and_never_breaks_the_subject() -> None:
    built = build(2, "Pan\r\n<b>Queso</b> & Co")
    assert built.subject == "Pan <b>Queso</b> & Co: tus opciones de estilo están listas"
    assert "<b>Queso" not in built.html and "&lt;b&gt;Queso&lt;/b&gt; &amp; Co" in built.html


@pytest.mark.parametrize("styled", [True, False, OSError("down")])
def test_the_style_in_use_is_mentioned_only_when_read(
    world: offline.World, mail: Mail, styled: bool | Exception
) -> None:
    mail.reads.styled = styled
    world.ask()
    world.work()
    (one,) = mail.sent
    assert (KEEPS in one.text) is (styled is True)
