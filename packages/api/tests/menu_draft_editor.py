"""One menu and its editor's calls, for the two files that test a menu's draft."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from qualify_shared.db.admin import admin_session
from qualify_shared.db.session import tenant_session

from qualify_api.connections.models import PlatformApp, SocialConnection
from qualify_api.tenancy.models import Tenant, User
from qualify_api.whatsapp.menus import (
    MenuDraftRecord,
    MenuRecord,
    MenuRepository,
    MenuVersionRecord,
    PostgresMenuRepository,
)
from qualify_api.whatsapp.models import WhatsAppPhoneNumber

#: What must never show up in an error or a log.
SECRET = "lo que escribió la persona"
#: Half a menu, as the editor holds it: no start and an empty step. Not a `MenuDefinition`.
HALF = {"start": "", "nodes": [{"id": "hi", "body": ""}]}


def menu_body(body: str) -> dict[str, Any]:
    return {"nodes": {"hi": {"kind": "text", "body": body}}, "start_node": "hi"}


def new_number() -> tuple[UUID, UUID, UUID]:
    """Rows of a new business with one person and one WhatsApp number: their ids."""
    tenant = uuid4()
    with admin_session() as session:
        session.add(
            Tenant(id=tenant, name="t-dra", country="CO", timezone="America/Bogota", currency="COP")
        )
        session.flush()
        app = PlatformApp(app_id=f"app-{uuid4()}", secret_ref="ref", api_version="v21.0")
        user = User(tenant_id=tenant, email=f"u-{uuid4()}@example.test", display_name="U")
        session.add_all([app, user])
        session.flush()
        app_id, user_id = app.id, user.id
    with tenant_session(tenant) as session:
        connection = SocialConnection(
            tenant_id=tenant,
            platform_app_id=app_id,
            platform="whatsapp",
            account_type="waba_phone_number",
            external_account_id=f"wa-{uuid4()}",
            linked_page_id=None,
            granted_scopes=["whatsapp_business_messaging"],
            status="pending",
            access_posture="development",
            current_credential_version=0,
            connected_by_user_id=user_id,
        )
        session.add(connection)
        session.flush()
        phone = WhatsAppPhoneNumber(
            tenant_id=tenant,
            connection_id=connection.id,
            waba_id="waba-1",
            phone_number_id=f"pn-{uuid4()}",
            display_phone_number="+57 300 000 0000",
        )
        session.add(phone)
        session.flush()
        return tenant, user_id, phone.id


@dataclass
class Editor:
    """One menu and the calls of its editor, with the arguments a test does not care about."""

    repo: MenuRepository
    menu: MenuRecord
    user_id: UUID

    @property
    def here(self) -> dict[str, UUID]:
        return {"tenant_id": self.menu.tenant_id, "menu_id": self.menu.id}

    def draft(self) -> MenuDraftRecord:
        return self.repo.get_draft(**self.here)

    def save(self, form: Any, expected: int, **changes: Any) -> MenuDraftRecord:
        given = {
            "form_version": 1,
            "base_version": 0,
            "from_version_id": None,
            "user_id": self.user_id,
            **changes,
        }
        return self.repo.save_draft(**self.here, form=form, expected_revision=expected, **given)

    def clear(self, expected: int) -> MenuDraftRecord:
        return self.repo.clear_draft(**self.here, expected_revision=expected)

    def version(self, body: str, latest: int | None, **changes: Any) -> MenuVersionRecord:
        return self.repo.save_version(
            **self.here, definition=menu_body(body), expected_latest=latest, **changes
        )

    def versions(self) -> int:
        return len(self.repo.list_versions(**self.here))


def postgres_editor() -> Editor:
    tenant, user, phone = new_number()
    repo = PostgresMenuRepository()
    menu = repo.create_menu(tenant_id=tenant, phone_number_row_id=phone, name="Principal")
    return Editor(repo, menu, user)
