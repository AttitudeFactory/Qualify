"""Configuration of the Lark ticket bot. Off until every variable is set (no dev default:
a forgotten value must fail loudly, never make the bot answer unverified events).

    QUALIFY_LARK_BOT_APP_ID              the Lark app's App ID (cli_…)
    QUALIFY_LARK_BOT_APP_SECRET          its App Secret (SECRET)
    QUALIFY_LARK_BOT_VERIFICATION_TOKEN  Events & Callbacks → Encryption strategy
    QUALIFY_LARK_BOT_ENCRYPT_KEY         same page (SECRET); every event arrives encrypted
    QUALIFY_LARK_BOT_REPORTER_USER_KEY   Meegle user_key of the Reporter of every ticket —
                                         Herwin Rey, `7697105028321938981` (founder, 2026-12-20)
    QUALIFY_LARK_BOT_BASE_URL            optional, https://open.larksuite.com by default

Creating the Issue also needs the Meegle engine (`QUALIFY_MEEGLE_*`) and drafting it
`QUALIFY_ANTHROPIC_API_KEY`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_BASE_URL = "https://open.larksuite.com"

_REQUIRED = {
    "app_id": "QUALIFY_LARK_BOT_APP_ID",
    "app_secret": "QUALIFY_LARK_BOT_APP_SECRET",
    "verification_token": "QUALIFY_LARK_BOT_VERIFICATION_TOKEN",
    "encrypt_key": "QUALIFY_LARK_BOT_ENCRYPT_KEY",
    "reporter_user_key": "QUALIFY_LARK_BOT_REPORTER_USER_KEY",
}


class LarkBotNotConfigured(RuntimeError):
    """At least one `QUALIFY_LARK_BOT_*` variable is missing: the bot is off."""


@dataclass(frozen=True)
class LarkBotSettings:
    app_id: str
    app_secret: str
    verification_token: str
    encrypt_key: str
    reporter_user_key: str
    base_url: str = DEFAULT_BASE_URL

    def __repr__(self) -> str:  # the secrets never reach a log line
        return f"LarkBotSettings(app_id={self.app_id!r}, base_url={self.base_url!r})"

    @classmethod
    def from_env(cls) -> LarkBotSettings:
        values = {field: os.environ.get(env, "").strip() for field, env in _REQUIRED.items()}
        missing = [_REQUIRED[field] for field, value in values.items() if not value]
        if missing:
            raise LarkBotNotConfigured(f"Lark ticket bot is off: {', '.join(missing)} not set")
        base_url = os.environ.get("QUALIFY_LARK_BOT_BASE_URL", "").strip() or DEFAULT_BASE_URL
        return cls(**values, base_url=base_url.rstrip("/"))
