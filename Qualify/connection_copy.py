"""Shared owner-facing connection vocabulary (m-24854866).

Display values only, never new server states. Revocation can also mean a manual
unlink; a revoked state alone does not prove that a Facebook permission was removed.
"""

CONNECTED = "Conectada"
DISCONNECTED = "Desconectada"
NO_ACCESS = "Sin acceso"
RECONNECT_ACTION = "Volver a conectar"
ACCESS_HELP = "¿No tienes acceso a ese Facebook? Pide ayuda"
WHATSAPP_SUPPORT_ACTION = "Avisar al equipo de Qualify"
WHATSAPP_RECONNECT_HINT = "Este arreglo lo hace el equipo de Qualify"
#: m-25418621: Resultados' WhatsApp notice when Meta's figures cannot be read.
WHATSAPP_ANALYTICS_DISCONNECTED = (
    "Tu WhatsApp está desconectado y no podemos leer cuántos de tus mensajes se entregaron "
    "cada día ni cuánto costaron. Lo que ya tenías guardado sigue aquí. "
    + WHATSAPP_RECONNECT_HINT
    + "."
)
#: m-25418621: an action or a read refused because the number is disconnected. The page's
#: top notice already explains the disconnection, so this one says only why it failed.
WHATSAPP_ACTION_DISCONNECTED = (
    "No se pudo completar porque tu WhatsApp está desconectado. " + WHATSAPP_RECONNECT_HINT + "."
)
#: m-25407368: the link under the chat's notice. It navigates, it does not notify.
WHATSAPP_SUPPORT_LINK = "Ir a Tus redes para avisar al equipo"
#: m-25407368: a queued bubble of a disconnected account, on both channels.
UNSENT_DISCONNECTED = "Sin enviar: la cuenta está desconectada"

STATUS_LABELS: dict[str, tuple[str, str, str]] = {
    "active": (CONNECTED, "ok", "circle-check"),
    "degraded": (DISCONNECTED, "warn", "triangle-alert"),
    "revoked": (DISCONNECTED, "warn", "circle-x"),
}

DISCONNECTED_NOTICE = (
    "Esta cuenta está desconectada. Para recibir comentarios y mensajes nuevos, "
    "pulsa «Volver a conectar»."
)
PERMISSION_MISSING_NOTICE = (
    "Esta cuenta no tiene el permiso necesario. Lo que ya tenías guardado sigue aquí. "
    "Pulsa «Volver a conectar» y acepta el permiso para continuar."
)


def connection_status_display(status: str) -> tuple[str, str]:
    """An unknown server status must never be shown as a raw internal value."""
    if status == "pending":
        return "Conectando…", "info"
    label, tone, _icon = STATUS_LABELS.get(status, ("Sin verificar", "neutral", "circle-help"))
    return label, tone
