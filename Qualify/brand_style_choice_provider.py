"""The database side of «¿Cómo se vería tu marca?» (m-25042557). Blocking calls: the state runs
them off-thread. The rounds, favourites and activations are the ones of
`qualify_api.creative.brand_style_rounds` and `brand_style`; nothing here is decided twice."""

from __future__ import annotations

from uuid import UUID, uuid4

from qualify_api.auth.business import open_business
from qualify_api.creative import brand_style
from qualify_api.creative import brand_style_samples as samples
from qualify_api.creative.brand_style_rounds import BrandStyleRounds

from . import brand_style_choice_vm as vm
from .brand_style_provider import is_own_style
from .creative_provider import default_brand_id
from .r2_media import issue_view_path


class StyleChanged(Exception):
    """The brand's style is not the one the screen shows (another tab): ask before replacing."""


def _brand(tenant_id: UUID) -> UUID:
    brand_id = default_brand_id(tenant_id)
    if brand_id is None:
        raise LookupError("the business has no brand")
    return brand_id


def _user(tenant_id: UUID, auth_user_id: str) -> UUID | None:
    """The local user (`users.id`) of the login, as in `brand_style_provider.go_back`."""
    return open_business(UUID(auth_user_id), tenant_id).user_id if auth_user_id else None


def load_screen(tenant_id: UUID) -> vm.Screen:
    brand_id = _brand(tenant_id)
    active = brand_style.active_style(tenant_id=tenant_id, brand_id=brand_id)
    active_id = str(active.version_id) if active is not None else ""
    if active is not None and is_own_style(active):
        return vm.Screen(vm.OWN, active_id=active_id)
    options = BrandStyleRounds().options(tenant_id, brand_id)
    missing: tuple[str, ...] = ()
    if not (options.proposals or options.preparing or options.failed or options.paused):
        # what `request_more` would refuse for, not the automatic round's larger photo
        material = samples.read_material(tenant_id, brand_id)
        missing = samples.missing_in(material, automatic=False)
    return vm.screen(
        options,
        active_id=active_id,
        missing=missing,
        link=lambda key: issue_view_path(tenant_id, key, "image"),
    )


def fresh_link(tenant_id: UUID, version_id: UUID, piece: str) -> str:
    """A new address for a drawing the browser could not load; "" when it is not there."""
    proposals = BrandStyleRounds().options(tenant_id, _brand(tenant_id)).proposals
    key = next((p.samples.get(piece, "") for p in proposals if p.version_id == version_id), "")
    return issue_view_path(tenant_id, key, "image", renew=True)


class RoundsMoved(Exception):
    """There is a round the screen did not know when it was tapped: nothing was asked for."""


def ask_round(tenant_id: UUID, *, seen: str, auth_user_id: str) -> None:
    """«Preparar otras» and the first round: raises what `request_more` raises. A round is
    paid, so `seen` is the newest one the owner's screen knew (`vm.newest_round`): with another
    one since, `RoundsMoved`. One opened between this reading and the request is joined by
    `request_more`, never doubled. Never for a brand with its own style."""
    brand_id = _brand(tenant_id)
    active = brand_style.active_style(tenant_id=tenant_id, brand_id=brand_id)
    if active is not None and is_own_style(active):
        raise StyleChanged()
    service = BrandStyleRounds()
    if vm.newest_round(service.options(tenant_id, brand_id)) != seen:
        raise RoundsMoved()
    service.request_more(
        tenant_id, brand_id, request_key=uuid4().hex, user_id=_user(tenant_id, auth_user_id)
    )


def set_favorite(tenant_id: UUID, version_id: UUID, *, favorite: bool, auth_user_id: str) -> None:
    brand_style.set_favorite(
        tenant_id=tenant_id,
        brand_id=_brand(tenant_id),
        version_id=version_id,
        favorite=favorite,
        user_id=_user(tenant_id, auth_user_id),
    )


def choose(tenant_id: UUID, version_id: UUID, *, known_active: str, auth_user_id: str) -> None:
    """Makes a proposal the brand's style: returning says it is in use. One that already was
    records nothing, so a retry is safe; `StyleChanged` when the brand uses another one than
    `known_active`, the one the owner was told about."""
    brand_id = _brand(tenant_id)
    proposals = BrandStyleRounds().options(tenant_id, brand_id).proposals
    if version_id not in {p.version_id for p in proposals}:
        raise brand_style.StyleVersionNotFound(str(version_id))
    active = brand_style.active_style(tenant_id=tenant_id, brand_id=brand_id)
    if active is not None and active.version_id != version_id:
        if str(active.version_id) != known_active:
            raise StyleChanged()
    brand_style.activate(
        tenant_id=tenant_id,
        brand_id=brand_id,
        version_id=version_id,
        kind="choose",
        request_key=uuid4().hex,
        actor_user_id=_user(tenant_id, auth_user_id),
        skip_if_active=True,
    )
