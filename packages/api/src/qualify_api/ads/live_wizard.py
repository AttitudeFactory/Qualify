"""Finite production checks backed by real Graph reads and exact validate_only calls.

An accepted validation is not a promise of a future charge or delivery. Unknown
currency units or remote creative fields block execution rather than guessing.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from qualify_api.ads.audience import CITY_RADIUS_KM, InterestOption, interest_statuses
from qualify_api.ads.client import MarketingClient, Resource
from qualify_api.ads.enhancements import FEATURES
from qualify_api.ads.errors import MarketingError
from qualify_api.ads.health_models import minor_integer
from qualify_api.ads.money import CURRENCY_UNSUPPORTED, META_CURRENCY_OFFSETS, money_display
from qualify_api.ads.promotions import Promotion, step_payload
from qualify_api.ads.validation import payloads_for_validation, receipt, valid_receipt
from qualify_api.ads.wizard import (
    CHAT_OF_ANOTHER_ACCOUNT,
    PromotionSource,
    WizardForm,
    WizardUnavailable,
    goal_reason,
)
from qualify_api.ads.wizard_workflow import VerifiedChecks
from qualify_api.connections.ad_accounts import GraphAdAccountReader, _authenticated_client

LABELS = {
    "permissions": "Permisos de Meta",
    "account": "Cuenta publicitaria",
    "payment": "Información de pago",
    "media": "Publicación de Instagram",
    "currency": "Importe y moneda",
    "validation": "Configuración del anuncio",
    "remote": "Anuncio creado en pausa",
}


def production_currency_offset(currency: str) -> int | None:
    # Meta's offsets (`money.py`): COP 1, USD 100, UYU 100. Others remain unsupported.
    return META_CURRENCY_OFFSETS.get(currency)


def spend_cap_room(account: dict[str, Any]) -> int | None:
    """What the ad account's spending cap still allows, in Meta's money unit (the one budgets
    use: whole pesos for COP, cents for USD/UYU). None = no cap or no reading: nothing is blocked.

    AdAccount reference: `spend_cap` 0 (or absent) means no cap; `spend_cap` and
    `amount_spent` are in the currency's basic unit, the same unit as `lifetime_budget`.
    """
    cap = minor_integer(account.get("spend_cap"))
    spent = minor_integer(account.get("amount_spent"))
    if not cap or spent is None:
        return None
    return max(0, cap - spent)


def spend_cap_exceeded(room: int, offset: int, currency: str) -> str:
    amount = money_display(room * 100 // offset // 100 * 100, currency)
    return (
        "Este presupuesto supera lo que le queda al límite de gasto de tu cuenta publicitaria "
        f"(quedan {amount}). Bájalo o sube el límite en Meta."
    )


class LiveWizardGateway:
    def __init__(
        self,
        *,
        tenant_id: UUID,
        actor: UUID,
        sources: Any,
        authorize: Callable,
        currency_offset: int | None = None,
        client_factory: Callable | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        messaging_check: Callable | None = None,
        goal: str = "website",
    ) -> None:
        self.tenant_id, self.actor = tenant_id, actor
        self.sources, self.authorize, self.clock = sources, authorize, clock
        self.currency_offset = currency_offset
        self.client_factory = client_factory
        self.messaging_check = messaging_check
        # The goal being checked (website | lead | chat): a piece's chat button refuses
        # website and lead ads, never a chat ad. Set by preflight and the promotion reads.
        self.goal = goal
        self.diagnostics: list[dict[str, str]] = []
        self._validated: dict[str, tuple[str, datetime]] = {}

    def check(self, key: str, detail: str, *, status: str = "verified", **extra: str) -> None:
        self.diagnostics = [row for row in self.diagnostics if row["key"] != key]
        self.diagnostics.append(
            {"key": key, "label": LABELS[key], "status": status, "detail": detail, **extra}
        )

    def fail(self, key: str, detail: str, *, unavailable: bool = False, **extra: str) -> None:
        self.check(key, detail, status="unavailable" if unavailable else "blocked", **extra)
        raise WizardUnavailable(detail, diagnostics=tuple(self.diagnostics))

    @asynccontextmanager
    async def client(self, source: PromotionSource):
        if self.client_factory is not None:
            client = await self.client_factory(source)
        else:
            client = MarketingClient(
                client=await _authenticated_client(
                    self.tenant_id, source.connection_id, expected_version=source.credential_version
                ),
                account_id=source.meta_ad_account_id,
            )
        try:
            yield client
        finally:
            await client.aclose()

    def local_guard(self, source: PromotionSource) -> None:
        self.authorize(self.tenant_id, self.actor)
        credential_guard(self.tenant_id, source)
        current = self.sources.get(self.tenant_id, source.publish_attempt_id)
        reason = goal_reason(
            current.unavailable_reason, chat=self.goal == "chat", lead=self.goal == "lead"
        )
        if reason:
            self.fail("media", reason)
        keys = (
            "publish_attempt_id",
            "content_draft_id",
            "connection_id",
            "brand_id",
            "instagram_user_id",
            "source_media_id",
            "meta_ad_account_id",
            "ad_account_id",
            "currency",
            "timezone_name",
            "credential_version",
            "linked_page_id",
            "ad_destination_fingerprint",
        )
        if any(getattr(current, key) != getattr(source, key) for key in keys):
            self.fail("account", "La publicación o la cuenta cambió. Vuelve a comprobarla.")

    async def observations(
        self, source: PromotionSource, client: MarketingClient
    ) -> dict[str, Any]:
        self.local_guard(source)
        try:
            accounts = await GraphAdAccountReader(client._client).list_accounts(
                source.instagram_user_id
            )
        except ValueError:
            self.fail(
                "permissions",
                "Vuelve a conectar tu Instagram en Tus redes y compruébalo de nuevo.",
                unavailable=True,
            )
        self.check("permissions", "Meta confirmó el permiso para anunciar con esta conexión.")
        account = next((a for a in accounts if a.ad_account_id == source.meta_ad_account_id), None)
        if account is None or account.instagram_assigned is not True:
            self.fail("account", "Meta no confirmó el acceso a la cuenta y a este Instagram.")
        if account.currency != source.currency or account.timezone_name != source.timezone_name:
            self.fail("account", "La moneda o zona horaria cambió. Actualiza las cuentas.")
        try:
            ZoneInfo(account.timezone_name)
        except (ValueError, ZoneInfoNotFoundError):
            self.fail("account", "Falta comprobar la zona horaria de la cuenta.", unavailable=True)
        if account.account_status != 1 or account.disable_reason != 0:
            self.fail("account", "Revisa las restricciones de la cuenta publicitaria en Meta.")
        self.check("account", "La cuenta está activa y tiene asignado este Instagram.")
        if account.has_funding_source is not True:
            self.fail(
                "payment", "Meta no confirmó un método de pago. Revísalo en Meta.", unavailable=True
            )
        account_data = await client.read_account(
            fields="account_id,currency,failed_delivery_checks,spend_cap,amount_spent"
        )
        if (
            account_data.get("account_id") != source.meta_ad_account_id
            or account_data.get("currency") != source.currency
        ):
            self.fail(
                "payment", "No pudimos comprobar la información de esta cuenta.", unavailable=True
            )
        if account_data.get("failed_delivery_checks") != []:
            self.fail(
                "payment",
                "Meta informa comprobaciones pendientes de la cuenta. Revísala antes de continuar.",
                unavailable=True,
            )
        self.check(
            "payment", "No se observan bloqueos de pago. Meta decide la aprobación y entrega."
        )
        media = await client.read_object(
            source.source_media_id, fields="id,owner,media_type,media_product_type"
        )
        owner = media.get("owner")
        if (
            media.get("id") != source.source_media_id
            or not isinstance(owner, dict)
            or owner.get("id") != source.instagram_user_id
        ):
            self.fail("media", "Meta no confirmó que esta publicación pertenezca a tu Instagram.")
        if (
            media.get("media_type") not in {"IMAGE", "VIDEO"}
            or media.get("media_product_type") == "STORY"
        ):
            self.fail("media", "Esta comprobación admite fotos y vídeos publicados en Instagram.")
        self.check("media", "La publicación pertenece al Instagram de esta marca.")
        self.local_guard(source)
        return account_data

    def supported(self, source: PromotionSource, form: WizardForm) -> None:
        form.validate(for_execution=True)
        if production_currency_offset(source.currency) is None:
            self.fail("currency", CURRENCY_UNSUPPORTED)
        if form.currency != source.currency:
            self.fail("currency", "La moneda del presupuesto no es la de la cuenta. Actualízala.")
        if not source.linked_page_id.isdigit() or source.credential_version <= 0:
            self.fail("account", "Falta comprobar la página y la versión del acceso de Meta.")
        if form.lead_form is not None and not form.lead_form.matches(source):
            self.fail(
                "validation",
                "El formulario no corresponde a la cuenta de esta publicación. Elige otro.",
            )
        if form.messaging is not None and not form.messaging.matches(source):
            self.fail("validation", CHAT_OF_ANOTHER_ACCOUNT)
        if form.housing or form.advantage_audience:
            self.fail(
                "validation",
                "La comprobación de Vivienda y del público ampliado todavía no está disponible.",
            )
        if form.enhancements is None or form.enhancements.enabled:
            self.fail(
                "validation",
                "Revisa los permisos de la marca. Esta comprobación requiere "
                "los cuatro cambios desactivados.",
            )
        if form.audience is None:
            self.fail(
                "validation",
                "Vuelve a elegir el lugar del público antes de comprobar el anuncio.",
            )
        if form.audience is not None and form.audience.custom_audiences:
            self.fail(
                "validation",
                "Puedes preparar este público, pero falta comprobar su uso en anuncios reales. "
                "No se creará ni activará el anuncio.",
            )
        audience = form.audience
        if (
            audience is not None
            and audience.point is None
            and audience.radius_km is not None
            and audience.radius_km < CITY_RADIUS_KM[0]
        ):
            self.fail(
                "validation",
                "Alrededor de una ciudad, la distancia mínima es 17 km. Cámbiala a 17 km o "
                "más, o déjala vacía para mostrar el anuncio en toda la ciudad.",
            )
        retired = tuple(
            item
            for item in (audience.interests if audience is not None else ())
            if item.status in {"retiring", "unavailable"}
        )
        if retired:
            self.fail("validation", _blocked_interests(retired))

    async def interest_guard(self, client: MarketingClient, form: WizardForm) -> None:
        """Re-ask Meta right before validating or creating: an interest saved as active may
        have been retired since. Only valid + NORMAL passes; any other answer blocks."""
        interests = form.audience.interests if form.audience is not None else ()
        if not interests:
            return
        ids = tuple(item.id for item in interests)
        valid = await client.audience_validation(interest_ids=ids)
        current = await client.audience_search(
            params={"type": "targetingoptionstatus", "targeting_option_list": list(ids)}
        )
        statuses = interest_statuses(valid.data, current.data)
        blocked = tuple(item for item in interests if statuses.get(item.id) != "active")
        if blocked:
            self.fail("validation", _blocked_interests(blocked))
        self.check("validation", "Meta confirmó que los intereses elegidos siguen disponibles.")

    async def messaging_destination(self, source: PromotionSource, form: WizardForm) -> None:
        """Re-run the live Page↔number check; the approved chat must still be exactly it."""
        from qualify_api.connections.ad_accounts import AdAccountUnavailable

        check = self.messaging_check
        if check is None:
            from qualify_api.ads.messaging_destinations import resolve_messaging_target

            check = resolve_messaging_target
        key = "whatsapp" if form.messaging.destination_type == "WHATSAPP" else "instagram_direct"
        try:
            current = await check(tenant_id=self.tenant_id, source=source, destination=key)
        except (WizardUnavailable, AdAccountUnavailable) as error:
            self.fail("validation", str(error))
        if current != form.messaging:
            self.fail("validation", "El chat del anuncio cambió. Vuelve a elegirlo.")

    def spend_cap_guard(
        self, account: dict[str, Any], form: WizardForm, offset: int | None
    ) -> None:
        room = spend_cap_room(account)
        if offset and room is not None and form.budget_minor * offset // 100 > room:
            # A machine-readable reason + the account's billing page, so the screen can link
            # it without parsing the Spanish text (m-25078366).
            self.fail(
                "currency",
                spend_cap_exceeded(room, offset, form.currency),
                reason="spend_cap_exceeded",
                billing_url="https://business.facebook.com/billing_hub/accounts?asset_id="
                + str(account.get("account_id", "")),
            )

    async def preflight(self, source: PromotionSource, form: WizardForm) -> VerifiedChecks:
        self.diagnostics = []
        self.goal = "chat" if form.messaging else "lead" if form.lead_form else "website"
        self.supported(source, form)
        if form.messaging is not None:
            await self.messaging_destination(source, form)
        try:
            async with self.client(source) as client:
                account = await self.observations(source, client)
                await self.interest_guard(client, form)
                offset = self.currency_offset
                if offset is None:
                    offset = production_currency_offset(form.currency)
                if offset in {1, 100} and form.budget_minor * offset % 100:
                    self.fail(
                        "currency",
                        "Meta no admite ese importe exacto. Revisa los decimales del presupuesto.",
                    )
                # Read live with the account checks above: a typed extra zero stops here,
                # before any validate or create reaches Meta (m-25077975).
                self.spend_cap_guard(account, form, offset)
                requested = self.clock()
                payloads = payloads_for_validation(source, form, self.actor, requested, offset)
                for resource in ("campaigns", "adcreatives"):
                    await client.validate(resource, params=payloads[resource])
                self.check(
                    "validation",
                    "Meta aceptó la comprobación de campaña y creatividad, sin crear objetos.",
                )
                if offset != production_currency_offset(form.currency):
                    self.fail(
                        "currency",
                        "Falta comprobar cómo expresa Meta los importes en esta moneda. "
                        "No se creará ni activará el anuncio.",
                        unavailable=True,
                    )
                if form.budget_minor * offset % 100:
                    self.fail(
                        "currency",
                        "Meta no admite ese importe exacto. Revisa los decimales del presupuesto.",
                    )
                self.check(
                    "currency",
                    "El importe aprobado tiene una conversión exacta a la unidad de Meta.",
                )
                for resource in ("adsets", "ads"):
                    await client.validate(resource, params=payloads[resource])
                now = self.clock()
                proof = receipt(
                    source,
                    form,
                    self.actor,
                    now,
                    requested=requested,
                    offset=offset,
                    payloads=payloads,
                )
                self.local_guard(source)
                self.check(
                    "validation",
                    "Meta aceptó la validación de esta configuración sin crear objetos ni gastar.",
                )
                return VerifiedChecks(
                    None,
                    None,
                    True,
                    None,
                    form.city_key,
                    datetime.fromisoformat(proof["expires_at"]),
                    audience_fingerprint=form.audience.fingerprint if form.audience else "",
                    audience_policy_verified=True,
                    exact_validation=proof,
                    currency_offset=offset,
                    diagnostics=tuple(self.diagnostics),
                )
        except MarketingError:
            self.fail(
                "validation",
                "Meta no confirmó esta configuración. Revisa el presupuesto, las fechas, "
                "el enlace, el público y dónde aparece el anuncio.",
                unavailable=True,
            )

    async def validate_step(
        self, promotion: Promotion, resource: Resource, payload: dict[str, Any]
    ) -> None:
        self.goal = request_goal(promotion.request)
        source = self.sources.get(self.tenant_id, UUID(promotion.request["publish_attempt_id"]))
        self.local_guard(source)
        async with self.client(source) as client:
            for parent, identifier in promotion.ids.items():
                row = await client.read_object(identifier, fields="id,account_id,status")
                if (
                    row.get("id") != identifier
                    or row.get("account_id") != source.meta_ad_account_id
                    or (parent != "adcreatives" and row.get("status") != "PAUSED")
                ):
                    self.fail(
                        "remote", "Los objetos existentes cambiaron. No se crearán más anuncios."
                    )
            await client.validate(resource, params=payload)
        self._pending_step = (promotion, resource, payload, self.clock())

    async def before_creation(
        self, source: PromotionSource, form: WizardForm, checks: VerifiedChecks
    ) -> None:
        self.local_guard(source)
        if not valid_receipt(checks.exact_validation, source, form, self.clock(), self.actor):
            self.fail("validation", "La comprobación venció. Vuelve a revisar el anuncio.")
        async with self.client(source) as client:
            account = await self.observations(source, client)
            # Spend against the cap may have grown since preflight: check it right before
            # the real create, with the offset the receipt was validated at.
            self.spend_cap_guard(account, form, checks.currency_offset)
            await self.interest_guard(client, form)
        if not valid_receipt(checks.exact_validation, source, form, self.clock(), self.actor):
            self.fail(
                "validation",
                "La comprobación venció mientras se consultaba Meta. Vuelve a revisarla.",
            )
        pending = getattr(self, "_pending_step", None)
        if pending is None:
            self.fail("validation", "Falta validar el paso de creación con Meta.")
        promotion, resource, payload, checked_at = pending
        if (self.clock() - checked_at).total_seconds() > 300:
            self.fail("validation", "La validación del anuncio venció. Vuelve a comprobarla.")
        await self.validate_step(promotion, resource, payload)
        if not valid_receipt(checks.exact_validation, source, form, self.clock(), self.actor):
            self.fail("validation", "La comprobación venció. Vuelve a revisar el anuncio.")
        self.local_guard(source)

    async def remote_guard(
        self, promotion: Promotion, *, active_resources: tuple[str, ...] = ()
    ) -> None:
        self.goal = request_goal(promotion.request)
        source = self.sources.get(self.tenant_id, UUID(promotion.request["publish_attempt_id"]))
        self.local_guard(source)
        async with self.client(source) as client:
            await self.observations(source, client)
            records: dict[str, dict[str, Any]] = {}
            fields = {
                "campaigns": "id,account_id,status,objective,special_ad_categories,"
                "daily_budget,lifetime_budget",
                "adsets": "id,account_id,status,campaign_id,lifetime_budget,daily_budget,"
                "start_time,end_time,targeting,billing_event,optimization_goal,"
                "destination_type,promoted_object",
                "adcreatives": "id,account_id,object_id,source_instagram_media_id,"
                "instagram_user_id,call_to_action,link_url,degrees_of_freedom_spec",
                "ads": "id,account_id,status,campaign_id,adset_id,creative",
            }
            greeted = bool(promotion.request.get("greeting_snapshot"))
            if greeted:  # Website and lead promotions read back exactly what they did.
                fields["adcreatives"] += ",page_welcome_message"
            for resource in fields:
                identifier = promotion.ids[resource]
                records[resource] = await client.read_object(identifier, fields=fields[resource])
                row = records[resource]
                if (
                    row.get("id") != identifier
                    or row.get("account_id") != source.meta_ad_account_id
                ):
                    self.fail(
                        "remote",
                        "No pudimos verificar los objetos de esta cuenta. No se activó el anuncio.",
                    )
            campaign, adset, creative, ad = (
                records[k] for k in ("campaigns", "adsets", "adcreatives", "ads")
            )
            adsets = await client.children(promotion.ids["campaigns"], resource="adsets")
            ads = await client.children(promotion.ids["adsets"], resource="ads")
            if (
                len(adsets) != 1
                or adsets[0].get("id") != promotion.ids["adsets"]
                or len(ads) != 1
                or ads[0].get("id") != promotion.ids["ads"]
            ):
                self.fail(
                    "remote",
                    "Hay otros anuncios o conjuntos dentro de esta campaña. "
                    "No se activará contenido que no hayas aprobado aquí.",
                )
            expected = step_payload(promotion, "adsets")
            request = promotion.request
            statuses = all(
                records[resource].get("status")
                == ("ACTIVE" if resource in active_resources else "PAUSED")
                for resource in ("campaigns", "adsets", "ads")
            )
            chain = (
                ad.get("adset_id") == promotion.ids["adsets"]
                and ad.get("campaign_id") == promotion.ids["campaigns"]
                and adset.get("campaign_id") == promotion.ids["campaigns"]
                and isinstance(ad.get("creative"), dict)
                and ad["creative"].get("id") == promotion.ids["adcreatives"]
            )
            campaign_matches = (
                campaign.get("objective") == request["objective"]
                and campaign.get("special_ad_categories") == request["special_ad_categories"]
                and str(campaign.get("daily_budget", "0")) == "0"
                and str(campaign.get("lifetime_budget", "0")) == "0"
            )
            budget = (
                str(adset.get("lifetime_budget")) == str(expected["lifetime_budget"])
                and str(adset.get("daily_budget", "0")) == "0"
            )
            dates = all(_date_equal(adset.get(k), expected[k]) for k in ("start_time", "end_time"))
            targeting = same_targeting(adset.get("targeting"), request["targeting"])
            options = all(
                _same_option(k, adset.get(k), v) for k, v in request["adset_options"].items()
            )
            cta = creative.get("call_to_action")
            # A chat CTA carries Meta's fixed chat link instead of the (empty) approved link.
            approved_value = request["creative"]["call_to_action"].get("value") or {}
            allowed_links = {request["link_url"], approved_value.get("link", request["link_url"])}
            creative_matches = (
                creative.get("source_instagram_media_id") == source.source_media_id
                and creative.get("object_id") == source.linked_page_id
                and creative.get("instagram_user_id") == source.instagram_user_id
                and cta == request["creative"]["call_to_action"]
                and ("link_url" not in creative or creative["link_url"] in allowed_links)
                and creative.get("degrees_of_freedom_spec")
                == request["creative"]["degrees_of_freedom_spec"]
                and all(not value for value in request["enhancements_snapshot"]["values"].values())
                and set(request["enhancements_snapshot"]["values"]) == set(FEATURES)
            )
            welcome_matches = not greeted or _same_welcome(
                creative.get("page_welcome_message"),
                request["creative"]["page_welcome_message"],
            )
            reason = read_back_mismatch(
                all(
                    (
                        statuses,
                        chain,
                        campaign_matches,
                        budget,
                        dates,
                        targeting,
                        options,
                        creative_matches,
                    )
                ),
                welcome_matches,
            )
            if reason:
                self.fail("remote", reason)
            self.check(
                "remote",
                "Los objetos de Meta coinciden con la aprobación y el anuncio está en pausa."
                if not active_resources
                else "Los objetos de Meta siguen coincidiendo con la aprobación.",
            )
        self.local_guard(source)


class PersistedWizardSources:
    def get(self, tenant_id: UUID, source_id: UUID) -> PromotionSource:
        from qualify_shared.db.session import tenant_session
        from sqlalchemy import text

        from qualify_api.ads.wizard import list_promotion_sources

        with tenant_session(tenant_id) as session:
            drafts = session.scalars(
                text(
                    "SELECT DISTINCT post_id FROM calendar_events WHERE publish_attempt_id=:id "
                    "AND status='published'"
                ),
                {"id": source_id},
            ).all()
        if len(drafts) != 1:
            raise WizardUnavailable("Esta publicación de Instagram ya no está disponible.")
        rows = [
            source
            for source in list_promotion_sources(tenant_id=tenant_id, content_draft_id=drafts[0])
            if source.publish_attempt_id == source_id
        ]
        if len(rows) != 1:
            raise WizardUnavailable(
                "La publicación o sus cuentas cambiaron. Abre el anuncio de nuevo."
            )
        return rows[0]


def credential_guard(tenant_id: UUID, source: PromotionSource) -> None:
    """Final synchronous fence, including revocation without a credential-epoch change."""
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    from qualify_api.connections.ad_accounts import _connection, _permission_reason

    with tenant_session(tenant_id) as session:
        current = _connection(session, source.connection_id)
        selected = session.scalar(
            text(
                "SELECT EXISTS(SELECT 1 FROM ad_accounts WHERE id=:id "
                "AND connection_id=:connection "
                "AND brand_id=:brand AND ad_account_id=:account AND credential_version=:version "
                "AND selected AND available)"
            ),
            {
                "id": source.ad_account_id,
                "connection": source.connection_id,
                "brand": source.brand_id,
                "account": source.meta_ad_account_id,
                "version": source.credential_version,
            },
        )
    if (
        _permission_reason(current)
        or not selected
        or current.version != source.credential_version
        or current.brand_id != source.brand_id
        or current.external_account_id != source.instagram_user_id
    ):
        raise WizardUnavailable(
            "El acceso o la cuenta cambió. Vuelve a conectar tu Instagram en Tus redes."
        )


def authorize_actor(tenant_id: UUID, actor: UUID) -> None:
    from qualify_shared.db.session import tenant_session
    from sqlalchemy import text

    from qualify_api.tenancy.acting import current_acting_login, require_acting_member

    login = current_acting_login()
    if login is None:
        raise WizardUnavailable("Vuelve a entrar para comprobar y aprobar el anuncio.")
    require_acting_member(tenant_id)
    with tenant_session(tenant_id) as session:
        matches = session.scalar(
            text(
                "SELECT EXISTS(SELECT 1 FROM users u JOIN tenant_members m ON m.user_id=u.id "
                "WHERE u.id=:actor AND u.auth_user_id=:login AND m.tenant_id=:tenant)"
            ),
            {"actor": actor, "login": login, "tenant": tenant_id},
        )
    if not matches:
        raise WizardUnavailable("Tu aprobación no corresponde al acceso actual de este negocio.")


class ManagedAccountBinding:
    def __init__(self, delegate: Any) -> None:
        self.delegate = delegate
        self.clients: list[Any] = []

    async def resolve(self, *args: Any) -> Any:
        access = await self.delegate.resolve(*args)
        self.clients.append(access.client)
        return access

    async def aclose(self) -> None:
        for client in self.clients:
            await client.aclose()


@asynccontextmanager
async def production_wizard(tenant_id: UUID, actor: UUID):
    from qualify_api.ads.activation_repository import PostgresActivationRepository
    from qualify_api.ads.promotion_repository import PostgresPromotionRepository
    from qualify_api.ads.promotions import PromotionService
    from qualify_api.ads.wizard_workflow import PromotionWizard
    from qualify_api.connections.ad_accounts import PostgresAccountBinding

    authorize_actor(tenant_id, actor)
    sources = PersistedWizardSources()
    gateway = LiveWizardGateway(
        tenant_id=tenant_id, actor=actor, sources=sources, authorize=authorize_actor
    )
    binding = ManagedAccountBinding(PostgresAccountBinding())
    try:
        yield PromotionWizard(
            creation=PromotionService(PostgresPromotionRepository(), binding),
            activations=PostgresActivationRepository(),
            sources=sources,
            gateway=gateway,
            authorize=authorize_actor,
        )
    except MarketingError:
        gateway.fail(
            "remote",
            "No pudimos terminar las comprobaciones de Meta. Revisa el anuncio antes de repetirlo.",
            unavailable=True,
        )
    finally:
        await binding.aclose()


READ_BACK_MISMATCH = (
    "El anuncio de Meta no coincide con el presupuesto, el público, "
    "las fechas o el enlace aprobados. No se activó."
)
GREETING_READ_BACK_MISMATCH = (
    "Meta guardó el saludo del chat distinto al que aprobaste. No activamos el anuncio; "
    "queda en pausa. Pide ayuda y lo revisamos."
)


def read_back_mismatch(rest_matches: bool, welcome_matches: bool) -> str:
    """The owner's reason when Meta's objects differ from the approval ("" = they match).
    Only the greeting differing gets its own words; anything else is the general one."""
    if rest_matches and welcome_matches:
        return ""
    return GREETING_READ_BACK_MISMATCH if rest_matches else READ_BACK_MISMATCH


def request_goal(request: dict[str, Any]) -> str:
    if request.get("messaging_snapshot"):
        return "chat"
    return "lead" if request.get("lead_form_snapshot") else "website"


def _same_welcome(actual: Any, expected: str) -> bool:
    """The same JSON, however Meta serializes it (a string per the SDK, key order free).

    shortcut: the real read-back shape is unmeasured, so the screen's chat goal stays behind
    QUALIFY_ADS_CHAT_GOAL; enable in prod after m-24828971 measures the read-back. Any other
    difference fails closed.
    """
    import json

    try:
        observed = json.loads(actual) if isinstance(actual, str) else actual
        return isinstance(observed, dict) and observed == json.loads(expected)
    except (TypeError, ValueError):
        return False


def _same_option(key: str, actual: Any, approved: Any) -> bool:
    """Ad set options compare exactly, except the promoted WhatsApp number by its digits
    (Meta may echo it as «+57 300…»)."""
    if (
        key == "promoted_object"
        and isinstance(actual, dict)
        and isinstance(approved, dict)
        and "whatsapp_phone_number" in approved
    ):
        from qualify_api.ads.messaging_attribution import _digits

        return {**actual, "whatsapp_phone_number": None} == {
            **approved,
            "whatsapp_phone_number": None,
        } and _digits(actual.get("whatsapp_phone_number")) == approved["whatsapp_phone_number"]
    return actual == approved


def _date_equal(actual: Any, expected: str) -> bool:
    try:
        observed, approved = datetime.fromisoformat(actual), datetime.fromisoformat(expected)
        return observed.utcoffset() is not None and observed == approved
    except (TypeError, ValueError):
        return False


def _blocked_interests(interests: tuple[InterestOption, ...]) -> str:
    names = ", ".join(item.name for item in interests)
    return (
        f"Meta ya no permite usar estos intereses: {names}. "
        "Vuelve a «¿A quién quieres llegar?», quítalos y elige otros."
    )


# Ad set targeting read-back (m-24828977). Every approved key must come back equal and
# nothing else may appear, except these normalizations; any other extra key fails closed:
# - geo_locations.location_types == ["home", "recent"], the documented default when it is
#   omitted (basic-targeting reference, retrieved 2026-11-14);
# - descriptive labels beside an approved id or point (`_LABELS`; an interest may carry only
#   `name`, checked in `_same_node`).
# Interests compare as a set of ids (names and order are Meta's). Coordinates allow 5e-7
# degrees, half the 6-decimal step we approve at: Meta documents no rounding, so this only
# absorbs a float serialization and can never accept a different approved point. Another
# radius or another unit is another location.
_LABELS = {
    "cities": {"name", "region", "region_id", "country"},
    "regions": {"name", "country"},
    "custom_locations": {"name", "country", "primary_city_id", "region_id"},
}


def same_targeting(actual: Any, approved: dict[str, Any]) -> bool:
    return _same_node(actual, approved, "")


def _same_node(actual: Any, approved: Any, key: str) -> bool:
    if isinstance(approved, dict):
        if not isinstance(actual, dict) or any(
            not _allowed_extra(key, extra, actual[extra]) for extra in actual.keys() - approved
        ):
            return False
        return all(k in actual and _same_node(actual[k], v, k) for k, v in approved.items())
    if isinstance(approved, list):
        if not isinstance(actual, list) or len(actual) != len(approved):
            return False
        if key == "interests":
            return all(
                isinstance(row, dict) and "id" in row and row.keys() <= {"id", "name"}
                for row in actual
            ) and sorted(str(row["id"]) for row in actual) == sorted(row["id"] for row in approved)
        return all(_same_node(a, b, key) for a, b in zip(actual, approved, strict=True))
    if key in {"latitude", "longitude", "radius"}:
        observed = _number(actual)
        tolerance = 0 if key == "radius" else 5e-7
        return observed is not None and abs(observed - approved) <= tolerance
    return actual == approved


def _allowed_extra(parent: str, key: str, value: Any) -> bool:
    if parent == "geo_locations" and key == "location_types":
        return isinstance(value, list) and sorted(value) == ["home", "recent"]
    return key in _LABELS.get(parent, ())


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(value) if isinstance(value, int | float | str) else None
    except ValueError:
        return None
