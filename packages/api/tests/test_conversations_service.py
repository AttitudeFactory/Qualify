"""`ConversationService` + the outbox contract, offline (QUA-226, E1).

The property this file guards above all: there is no way to queue a private reply
without a `HumanApproval`. `reply` has no overload without it; passing something that is
not one raises `ApprovalRequired` before anything is written; the outbox repository
repeats the check on its own `enqueue`. Then the window, the text limits, the channel
resolution, the attention state and tenant isolation.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from qualify_api.conversations.contracts import (
    CHANNEL_DM,
    ChannelRegistry,
    RemoteConversation,
    RemoteMessage,
    SourceConnection,
    UnknownChannel,
)
from qualify_api.conversations.instagram_source import InstagramDirectSender
from qualify_api.conversations.memory_source import (
    SHAPE_VERSION_MEMORY,
    MemoryConversationSender,
    MemoryConversationSource,
)
from qualify_api.conversations.outbox import (
    ApprovalRequired,
    HumanApproval,
    MemoryConversationOutboxRepository,
)
from qualify_api.conversations.repository import MemoryConversationRepository, ThreadRecord
from qualify_api.conversations.service import (
    MAX_REPLY_BYTES,
    AttentionState,
    ConversationService,
    ThreadNotFound,
    WindowClosed,
    attention_state,
    split_reply,
)
from qualify_api.conversations.sync import ConversationSyncService

T0 = datetime(2026, 10, 16, 12, 0, tzinfo=UTC)
TENANT = uuid4()
USER = uuid4()
CONNECTION = SourceConnection(
    tenant_id=TENANT, connection_id=uuid4(), external_account_id="ig-1", linked_page_id="p1"
)
ALICE = RemoteConversation(counterpart_external_id="igsid-alice")


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def world():
    clock = Clock(T0 + timedelta(minutes=5))
    repo = MemoryConversationRepository()
    outbox = MemoryConversationOutboxRepository(clock=clock)
    sender = MemoryConversationSender()
    registry = ChannelRegistry()
    registry.register(source=MemoryConversationSource(), sender=sender)
    service = ConversationService(repository=repo, outbox=outbox, registry=registry, clock=clock)
    sync = ConversationSyncService(repository=repo, clock=clock)
    inbound = RemoteMessage(
        external_message_id="mid.1",
        direction="inbound",
        text="hola, ¿tienen talla M?",
        posted_at=T0,
        shape_version=SHAPE_VERSION_MEMORY,
        author_external_id="igsid-alice",
    )
    result = sync.ingest_message(
        CONNECTION, channel=CHANNEL_DM, conversation=ALICE, message=inbound
    )
    thread_id = repo.list_threads(tenant_id=TENANT, channels=[CHANNEL_DM])[0].id
    assert str(thread_id) == result.thread_id
    return clock, repo, outbox, sender, service, thread_id


def _approval(now: datetime) -> HumanApproval:
    return HumanApproval(user_id=USER, approved_at=now)


# --- approval -------------------------------------------------------------------------


def test_reply_without_approval_is_impossible(world) -> None:
    clock, repo, outbox, _sender, service, thread_id = world
    with pytest.raises(TypeError):
        service.reply(tenant_id=TENANT, thread_id=thread_id, text="hola")  # type: ignore[call-arg]
    with pytest.raises(ApprovalRequired):
        service.reply(
            tenant_id=TENANT,
            thread_id=thread_id,
            text="hola",
            approval=None,  # type: ignore[arg-type]
        )
    with pytest.raises(ApprovalRequired):
        service.reply(
            tenant_id=TENANT,
            thread_id=thread_id,
            text="hola",
            approval={"user_id": USER},  # type: ignore[arg-type]
        )
    assert outbox.rows == {}


def test_human_approval_needs_a_user_and_an_instant() -> None:
    with pytest.raises(ApprovalRequired):
        HumanApproval(user_id=None, approved_at=T0)  # type: ignore[arg-type]
    with pytest.raises(ApprovalRequired):
        HumanApproval(user_id="not-a-uuid", approved_at=T0)  # type: ignore[arg-type]
    with pytest.raises(ApprovalRequired):
        HumanApproval(user_id=USER, approved_at=None)  # type: ignore[arg-type]


def test_outbox_enqueue_repeats_the_check(world) -> None:
    clock, repo, outbox, _sender, _service, thread_id = world
    with pytest.raises(ApprovalRequired):
        outbox.enqueue(
            tenant_id=TENANT,
            connection_id=CONNECTION.connection_id,
            thread_id=thread_id,
            channel=CHANNEL_DM,
            payload={"recipient": {"id": "x"}, "message": {"text": "y"}},
            approval=None,  # type: ignore[arg-type]
        )
    assert outbox.rows == {}


def test_approved_reply_is_queued_with_the_approver(world) -> None:
    clock, repo, outbox, sender, service, thread_id = world
    approval = HumanApproval(user_id=USER, approved_at=clock.now, draft_id=uuid4())
    item_id = service.reply(
        tenant_id=TENANT, thread_id=thread_id, text="  Sí, tenemos M.  ", approval=approval
    )

    [row] = outbox.list_for_thread(tenant_id=TENANT, thread_id=thread_id)
    assert row.id == item_id and row.status == "pending" and row.channel == CHANNEL_DM
    assert row.approved_by_user_id == USER and row.approved_at == clock.now
    assert row.draft_id == approval.draft_id
    # The body is the channel's own shape, built by its sender, with the stripped text.
    assert row.payload == {
        "recipient": {"id": "igsid-alice"},
        "message": {"text": "Sí, tenemos M."},
    }
    # Nothing was sent: queued is not sent.
    assert sender.sent == []


# --- window & text ----------------------------------------------------------------------


def test_reply_outside_the_window_is_refused_before_writing(world) -> None:
    clock, repo, outbox, _sender, service, thread_id = world
    clock.now = T0 + timedelta(hours=24)  # the boundary itself is closed
    with pytest.raises(WindowClosed) as exc:
        service.reply(
            tenant_id=TENANT, thread_id=thread_id, text="hola", approval=_approval(clock.now)
        )
    assert not exc.value.window.is_open
    assert outbox.rows == {}
    assert service.get_thread(tenant_id=TENANT, thread_id=thread_id).window.is_open is False


def test_reply_text_limits(world) -> None:
    clock, repo, outbox, _sender, service, thread_id = world
    with pytest.raises(ValueError):
        service.reply(
            tenant_id=TENANT, thread_id=thread_id, text="   ", approval=_approval(clock.now)
        )
    with pytest.raises(ValueError):
        service.reply(
            tenant_id=TENANT,
            thread_id=thread_id,
            text="x" * (MAX_REPLY_BYTES + 1),
            approval=_approval(clock.now),
        )
    assert outbox.rows == {}


def test_reply_on_a_channel_without_sender(world) -> None:
    clock, repo, outbox, _sender, _service, thread_id = world
    registry = ChannelRegistry()
    registry.register(source=MemoryConversationSource())  # read-only channel
    service = ConversationService(repository=repo, outbox=outbox, registry=registry, clock=clock)
    with pytest.raises(UnknownChannel):
        service.reply(
            tenant_id=TENANT, thread_id=thread_id, text="hola", approval=_approval(clock.now)
        )
    assert outbox.rows == {}


# --- attention state ---------------------------------------------------------------------


def _thread(**overrides) -> ThreadRecord:
    base = dict(
        id=uuid4(),
        tenant_id=TENANT,
        connection_id=CONNECTION.connection_id,
        channel=CHANNEL_DM,
        counterpart_external_id="igsid-alice",
        external_conversation_id=None,
        status="open",
        assigned_agent_id=None,
        last_message_at=T0,
        last_inbound_at=T0,
        last_outbound_at=None,
        last_read_at=None,
        created_at=T0,
    )
    base.update(overrides)
    return ThreadRecord(**base)


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, AttentionState.PENDING),
        ({"last_read_at": T0 + timedelta(minutes=1)}, AttentionState.READ),
        ({"last_read_at": T0 - timedelta(minutes=1)}, AttentionState.PENDING),
        ({"last_outbound_at": T0 + timedelta(minutes=1)}, AttentionState.ANSWERED),
        # Answered, then the person wrote again: pending again, read marker or not.
        (
            {
                "last_outbound_at": T0 - timedelta(minutes=1),
                "last_read_at": T0 - timedelta(minutes=1),
            },
            AttentionState.PENDING,
        ),
        ({"last_inbound_at": None, "last_message_at": None}, AttentionState.NONE),
    ],
)
def test_attention_state(overrides, expected) -> None:
    assert attention_state(_thread(**overrides)) is expected


def test_mark_read_and_listing(world) -> None:
    clock, repo, outbox, _sender, service, thread_id = world
    [view] = service.list_threads(tenant_id=TENANT)
    assert view.attention is AttentionState.PENDING and view.window.is_open
    view = service.mark_read(tenant_id=TENANT, thread_id=thread_id)
    assert view.attention is AttentionState.READ
    assert view.thread.last_read_at == clock.now
    [message] = service.list_messages(tenant_id=TENANT, thread_id=thread_id)
    assert message.external_message_id == "mid.1" and message.direction == "inbound"


# --- tenancy ---------------------------------------------------------------------------


def test_another_tenant_cannot_see_or_answer(world) -> None:
    clock, repo, outbox, _sender, service, thread_id = world
    other = uuid4()
    assert service.list_threads(tenant_id=other) == []
    with pytest.raises(ThreadNotFound):
        service.get_thread(tenant_id=other, thread_id=thread_id)
    with pytest.raises(ThreadNotFound):
        service.mark_read(tenant_id=other, thread_id=thread_id)
    with pytest.raises(ThreadNotFound):
        service.reply(
            tenant_id=other, thread_id=thread_id, text="hola", approval=_approval(clock.now)
        )
    assert outbox.rows == {}


def test_registry_rejects_mismatched_channels() -> None:
    registry = ChannelRegistry()
    with pytest.raises(ValueError):
        registry.register()
    with pytest.raises(ValueError):
        registry.register(
            source=MemoryConversationSource(channel="a"),
            sender=MemoryConversationSender(channel="b"),
        )
    registry.register(source=MemoryConversationSource(channel="a"))
    registry.register(sender=MemoryConversationSender(channel="b"))
    assert list(registry.channels()) == ["a", "b"]
    with pytest.raises(UnknownChannel):
        registry.sender_for("a")
    with pytest.raises(UnknownChannel):
        registry.source_for("b")


# --- long texts and stickers (second pass) ---------------------------------------------------


def test_split_reply_prefers_paragraphs_sentences_then_words() -> None:
    assert split_reply("") == [] and split_reply("   ") == []
    assert split_reply("corto") == ["corto"]
    assert split_reply("a" * 1000) == ["a" * 1000]
    assert split_reply("a" * 1001) == ["a" * 1000, "a"]  # no boundary: a hard cut
    para = ("x" * 600) + "\n\n" + ("y" * 600)
    assert split_reply(para) == ["x" * 600, "y" * 600]
    sentence = ("Hola. " * 200).strip()  # 1199 chars of sentences
    parts = split_reply(sentence)
    assert len(parts) == 2 and all(len(p) <= 1000 for p in parts)
    assert parts[0].endswith("Hola.") and parts[1].startswith("Hola.")
    words = "palabra " * 200
    parts = split_reply(words)
    assert " ".join(parts) == words.strip() and all(len(p) <= 1000 for p in parts)
    assert split_reply("ab cd", limit=3) == ["ab", "cd"]


def test_reply_text_queues_one_row_per_part_in_order(world) -> None:
    clock, repo, outbox, _sender, service, thread_id = world
    ids = service.reply_text(
        tenant_id=TENANT, thread_id=thread_id, text="palabra " * 200, approval=_approval(clock())
    )
    assert len(ids) == 2
    rows = [outbox.rows[i] for i in ids]
    assert [r.payload["message"]["text"] for r in rows] == split_reply("palabra " * 200)
    assert rows[0].created_at <= rows[1].created_at
    with pytest.raises(ValueError):
        service.reply_text(
            tenant_id=TENANT, thread_id=thread_id, text="  ", approval=_approval(clock())
        )


def test_reply_text_is_refused_outside_the_window_before_any_row(world) -> None:
    clock, repo, outbox, _sender, service, thread_id = world
    clock.now = T0 + timedelta(hours=25)
    with pytest.raises(WindowClosed):
        service.reply_text(
            tenant_id=TENANT,
            thread_id=thread_id,
            text="palabra " * 200,
            approval=_approval(clock()),
        )
    assert outbox.rows == {}


def test_reply_sticker_is_a_queued_heart_with_approval(world) -> None:
    clock, repo, outbox, sender, service, thread_id = world
    with pytest.raises(ApprovalRequired):
        service.reply_sticker(
            tenant_id=TENANT,
            thread_id=thread_id,
            sticker="like_heart",
            approval=None,  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError):
        service.reply_sticker(
            tenant_id=TENANT, thread_id=thread_id, sticker="thumbs", approval=_approval(clock())
        )
    item_id = service.reply_sticker(
        tenant_id=TENANT, thread_id=thread_id, sticker="like_heart", approval=_approval(clock())
    )
    row = outbox.rows[item_id]
    assert row.payload == {
        "recipient": {"id": "igsid-alice"},
        "message": {"attachment": {"type": "like_heart"}},
    }
    assert row.media is not None and row.media.media_type == "sticker"
    assert row.media.needs_link is False and sender.sent == []
    clock.now = T0 + timedelta(hours=25)
    with pytest.raises(WindowClosed):
        service.reply_sticker(
            tenant_id=TENANT, thread_id=thread_id, sticker="like_heart", approval=_approval(clock())
        )


# --- Instagram counts UTF-8 bytes (m-25460582) -----------------------------------------------

FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467"  # ZWJ sequence, 18 bytes
CLUSTERS = [
    "á",
    "ñ",
    "a\u0301",  # combining accent
    "\U0001f600",
    FAMILY,
    "\U0001f1e8\U0001f1f4",  # flag: two regional indicators
    "\U0001f44d\U0001f3fd",  # skin tone
    "\u2764\ufe0f",  # variation selector
    "1\ufe0f\u20e3",  # keycap
    "\U0001f3f4\U000e0067\U000e0062\U000e007f",  # tag flag
]


@pytest.mark.parametrize("cluster", CLUSTERS)
@pytest.mark.parametrize("offset", range(4))
def test_a_hard_cut_never_splits_what_a_person_sees_as_one_character(
    cluster: str, offset: int
) -> None:
    text = "x" * offset + cluster * 400
    parts = split_reply(text)
    assert "".join(parts) == text
    assert all(len(p.encode()) <= 1000 for p in parts)
    assert parts[0] == "x" * offset + cluster * ((len(parts[0]) - offset) // len(cluster))
    assert all(p == cluster * (len(p) // len(cluster)) for p in parts[1:])


def test_split_reply_counts_bytes_and_loses_nothing() -> None:
    assert split_reply("á" * 500) == ["á" * 500]  # exactly 1000 bytes
    assert split_reply("á" * 500 + "a") == ["á" * 500, "a"]  # 1001
    words = ("mañana, café y piña \U0001f600. " * 100).strip()
    parts = split_reply(words)
    assert len(parts) > 1 and all(len(p.encode()) <= 1000 for p in parts)
    assert "".join("".join(parts).split()) == "".join(words.split())


def test_a_cluster_over_the_limit_still_makes_progress() -> None:
    parts = split_reply(FAMILY * 2, limit=10)
    assert "".join(parts) == FAMILY * 2 and all(len(p.encode()) <= 10 for p in parts)
    assert split_reply("ññ", limit=1) == ["ñ", "ñ"]


def test_the_instagram_sender_accepts_every_part() -> None:
    sender = InstagramDirectSender(client_factory=None, graph_url="https://graph.invalid")
    parts = split_reply(("Qué rico está el sándwich " + FAMILY + " ") * 90)
    assert len(parts) > 1
    for part in parts:
        sender.build_payload(recipient_external_id="igsid", text=part)


def test_reply_refuses_over_1000_bytes_before_writing(world) -> None:
    clock, _repo, outbox, _sender, service, thread_id = world
    with pytest.raises(ValueError, match="a reply is at most 1000 UTF-8 bytes"):
        service.reply(
            tenant_id=TENANT, thread_id=thread_id, text="á" * 500 + "a", approval=_approval(clock())
        )
    assert outbox.rows == {}
    service.reply(
        tenant_id=TENANT, thread_id=thread_id, text="á" * 500, approval=_approval(clock())
    )
    assert len(outbox.rows) == 1


def test_retrying_a_split_accented_reply_queues_nothing_twice(world) -> None:
    clock, _repo, outbox, _sender, service, thread_id = world
    send = {
        "tenant_id": TENANT,
        "thread_id": thread_id,
        "text": "canción " * 250,
        "approval": _approval(clock()),
        "request_key": "k1",
    }
    ids = service.reply_text(**send)
    assert len(ids) > 1 and service.reply_text(**send) == ids
    assert len(outbox.rows) == len(ids)
