"""Tu voz — the voice block (§ request 2026-09-30). Since 2026-10-05 it lives only in the
Brand Kit editor (/brand/kit, view Voz y tono): the wizards no longer ask for it, so it is
configured after the kit is made ("que se pueda configurar después").

One recording of the brand's voice (microphone or file) and, manual and with consent,
**Clonar**: clone it in BytePlus Seed Speech (§ request 2026-10-16, HeyGen retired —
`qualify_creative.adapters.byteplus_speech`), recorded per brand in `brand_voice_clones`
with the sample kept in R2. The finished clone is offered first among the voices of the
avatar videos on /create, and OmniHuman lip-syncs the presenter to it.

The vendor calls are synchronous (`httpx`), so every one runs in a thread."""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import reflex as rx
from qualify_api.creative.voice_clone import (
    COMPLETE,
    FAILED,
    PROCESSING,
    SEED_SPEECH,
    VoiceClone,
    VoiceCloneService,
)
from qualify_creative.adapters.byteplus_speech import (
    API_KEY_ENV as SPEECH_KEY_ENV,
)
from qualify_creative.adapters.byteplus_speech import (
    SeedSpeechClient,
    SeedSpeechError,
    SeedSpeechNotConfigured,
    language_code,
    new_speaker_id,
)
from sqlalchemy.exc import SQLAlchemyError

from .auth_state import AuthState, brand_tenant_id
from .connections_provider import acting_user_id
from .creative_provider import default_brand_id
from .creative_state import CreativeState
from .r2_media import BACKEND_BASE
from .tenant import tenant_uuid
from .ui import (
    callout,
    card,
    dropzone,
    loading_spinner,
    removable_pill,
    signal_pill,
    status_dot,
)
from .ui import tokens as T
from .upload_names import safe_upload_name
from .upload_store import UploadNotKept, refusal_text, save_upload, upload_path

logger = logging.getLogger(__name__)

VOICE_UPLOAD_ID = "brand_voice_sample"
_AUDIO_ACCEPT = {"audio/*": [".mp3", ".wav", ".m4a", ".ogg", ".webm", ".aac", ".flac"]}
#: How long the clone is polled after it is requested (Seed Speech trains in seconds to
#: a few minutes).
_CLONE_POLL_SECONDS = 4.0
_CLONE_POLL_TIMEOUT_SECONDS = 300.0

_NO_SESSION = "No hay ninguna sesión de negocio activa. Vuelve a iniciar sesión."
_NO_SAMPLE = "Sube primero una grabación de tu voz."
_NO_CONSENT = "Confirma que es tu voz, o que tienes permiso de su dueño, antes de clonarla."
# § request 2026-10-08: no vendor names in what the operator reads
_CLONE_OFF = "La clonación de voz no está disponible ahora mismo."
_CLONE_FAILED = "No pudimos clonar la voz. Prueba con una grabación más limpia."
_CLONE_DOWN = "No pudimos pedir la clonación. Inténtalo de nuevo en un momento."
_CLONE_PROTECTED = "Esa voz se parece demasiado a una voz protegida. Usa tu propia voz."
_CLONE_REJECTED = "La grabación no pasó la revisión. Prueba con otra, hablando tú."
#: Seed Speech's clone error codes (voicereplication-v3-error-code-reference), by meaning.
_CLONE_ERRORS = {45001104: _CLONE_PROTECTED, 45001127: _CLONE_REJECTED}
_DB_ERROR = "No pudimos cargar tus datos. Recarga la página en un momento."
#: The microphone recorder, shipped INSIDE the `rx.call_script` that starts it: the
#: app's `head_components` scripts go through react-helmet, which on Reflex < 0.9.9
#: could drop them around hydration (measured 2026-10-01 on a 0.9.7 venv; fixed
#: upstream in 0.9.9, see the note on `head_components` in Qualify.py), while
#: `call_script` is a plain `eval`. The file is idempotent
#: (`if (window.qualifyVoice) return;`), so sending it with every Grabar is safe.
_RECORDER_JS = (Path(__file__).resolve().parent.parent / "assets" / "voice-recorder.js").read_text(
    encoding="utf-8"
)
#: What `assets/voice-recorder.js` answers when it cannot record, in the operator's words.
_RECORDER_PROBLEMS = {
    "denied": "El navegador no dio permiso al micrófono. Actívalo en el candado de la "
    "barra de direcciones y vuelve a intentarlo.",
    "nomic": "No encontramos ningún micrófono conectado.",
    "unsupported": "Este navegador no puede grabar audio. Sube un archivo en su lugar.",
    "empty": "No se grabó nada. Vuelve a intentarlo.",
    "noinput": "No pudimos guardar la grabación. Vuelve a intentarlo.",
}


# ---------------------------------------------------------------------------------------
# The work, off the event loop


def _seed_speech() -> tuple[SeedSpeechClient, str]:
    key = os.environ.get(SPEECH_KEY_ENV, "").strip()
    if not key:
        raise SeedSpeechNotConfigured(f"{SPEECH_KEY_ENV} is not set")
    return SeedSpeechClient(), key


def _on_sample(tenant_id: UUID, key: str, use: Any) -> Any:
    """Blocking: `use(path)` on the voice sample — the file on the volume, or a temporary
    copy of its R2 object (CM-9, m-24957283), removed afterwards."""
    with upload_path(tenant_id, key) as path:
        return use(path)


#: The sample Seed Speech is sent (§ 2026-10-16): WAV, mono, 24 kHz, 16-bit — what its
#: clone API takes under 10 MB; it suggests 10-15 s, the recording is cut at 30 s.
_CLONE_RATE = 24_000
_CLONE_MAX_SECONDS = 30.0
_CONSENT_TEXT = "Es mi voz, o tengo permiso de su dueño para clonarla."


def clone_audio(path: Path) -> bytes:
    """The recording as the WAV Seed Speech is sent: decoded and resampled with PyAV (the
    `media` extra — no `ffmpeg` binary, which neither Windows nor the image has), mono
    16-bit at `_CLONE_RATE`, at most `_CLONE_MAX_SECONDS`."""
    import io
    import wave

    import av  # noqa: PLC0415

    pcm = bytearray()
    limit = int(_CLONE_RATE * _CLONE_MAX_SECONDS) * 2  # 16-bit mono
    with av.open(str(path)) as container:
        if not container.streams.audio:
            raise ValueError("the recording has no audio")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=_CLONE_RATE)
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                pcm.extend(bytes(out.planes[0])[: out.samples * 2])
            if len(pcm) >= limit:
                break
        for out in resampler.resample(None):
            pcm.extend(bytes(out.planes[0])[: out.samples * 2])
    if not pcm:
        raise ValueError("the recording decoded to silence")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(_CLONE_RATE)
        wav.writeframes(bytes(pcm[:limit]))
    return buffer.getvalue()


def _voice_prefix(tenant_id: UUID, brand_id: UUID) -> str:
    return f"t/{tenant_id}/brand/{brand_id}/voice/"


def _keep_in_r2(tenant_id: UUID, key: str, data: bytes, content_type: str) -> None:
    import io

    from .r2_media import _gate  # the app's one ObjectGate over R2

    _gate().put_media(tenant_id, key, io.BytesIO(data), content_type)


def start_voice_clone(
    tenant_id: UUID,
    brand_id: UUID,
    user_id: UUID,
    path: Path,
    name: str,
    regional_variant: str = "es-CO",
) -> VoiceClone | None:
    """Clone the recording in Seed Speech and record it for the brand (consent: `user_id`
    and `_CONSENT_TEXT`, now). The sample is kept in R2 first (provenance: Seed Speech
    exports nothing). A voice that was cloned but NEVER used is retrained under the same
    id (the vendor allows 15 trainings and charges only on the first real synthesis); an
    activated one cannot be retrained, so the new clone gets a new id — and the old one
    stays in the account: Seed Speech has no delete API."""
    client, key = _seed_speech()
    service = VoiceCloneService()
    current = service.current(tenant_id=tenant_id, brand_id=brand_id)
    reuse = current is not None and current.provider == SEED_SPEECH and not current.activated_at
    voice_id = current.voice_id if reuse and current else new_speaker_id()
    audio = clone_audio(path)
    sample_key = f"{_voice_prefix(tenant_id, brand_id)}sample-{voice_id}-{uuid4().hex[:8]}.wav"
    _keep_in_r2(tenant_id, sample_key, audio, "audio/wav")
    client.clone_voice(
        api_key=key,
        speaker_id=voice_id,
        audio=audio,
        language=language_code(regional_variant),
        audio_format="wav",
    )
    replaced = service.record(
        tenant_id=tenant_id,
        brand_id=brand_id,
        voice_id=voice_id,
        name=name,
        consent_by=user_id,
        consent_text=_CONSENT_TEXT,
        provider=SEED_SPEECH,
        language=regional_variant,
        sample_object_key=sample_key,
    )
    if replaced:
        # no delete API: an unused voice is deleted by BytePlus after 7 days
        logger.info("brand voice replaced; the old voice stays in Seed Speech: %s", replaced)
    return service.current(tenant_id=tenant_id, brand_id=brand_id)


def refresh_voice_clone(tenant_id: UUID, brand_id: UUID) -> VoiceClone | None:
    """The brand's clone, asking Seed Speech for news while it is still processing. A
    ready voice's demo clip is copied to R2 (its URL lives one hour)."""
    service = VoiceCloneService()
    clone = service.current(tenant_id=tenant_id, brand_id=brand_id)
    if clone is None or clone.status != PROCESSING or clone.provider != SEED_SPEECH:
        return clone
    client, key = _seed_speech()
    status = client.get_voice(api_key=key, speaker_id=clone.voice_id)
    if status.failed:
        updated = service.update_status(
            tenant_id=tenant_id,
            brand_id=brand_id,
            voice_id=clone.voice_id,
            status=FAILED,
            failure_message=_CLONE_FAILED,
        )
        return updated or clone
    if not status.ready:
        return clone
    preview_key = None
    if status.demo_audio_url.startswith("https://"):
        try:
            demo = _download_demo(status.demo_audio_url)
            preview_key = f"{_voice_prefix(tenant_id, brand_id)}demo-{clone.voice_id}.mp3"
            _keep_in_r2(tenant_id, preview_key, demo, "audio/mpeg")
        except Exception as exc:  # the voice is ready either way; only the demo is missing
            logger.warning("voice demo not kept: %s", type(exc).__name__)
            preview_key = None
    updated = service.update_status(
        tenant_id=tenant_id,
        brand_id=brand_id,
        voice_id=clone.voice_id,
        status=COMPLETE,
        preview_object_key=preview_key,
    )
    return updated or clone


def _download_demo(url: str) -> bytes:
    """The vendor's demo clip (≤ 5 MB): https only, no redirects to elsewhere trusted."""
    import httpx  # noqa: PLC0415

    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        response = client.get(url)
        response.raise_for_status()
        if len(response.content) > 5 * 1024 * 1024:
            raise ValueError("demo clip too large")
        return response.content


def brand_voice_clone(tenant_id: UUID, brand_id: UUID) -> VoiceClone | None:
    return VoiceCloneService().current(tenant_id=tenant_id, brand_id=brand_id)


def preview_view(tenant_id: UUID, clone: VoiceClone | None) -> str:
    """`/r2media/<token>` for the voice's demo clip ("" without one)."""
    if clone is None or not clone.preview_object_key:
        return ""
    from .r2_media import issue_view_path

    try:
        return issue_view_path(tenant_id, clone.preview_object_key, "audio", "audio/mpeg")
    except Exception:  # noqa: BLE001 — Redis down: no preview, the voice still works
        return ""


# ---------------------------------------------------------------------------------------
# State


class VoiceLabState(rx.State):
    sample_key: str = ""
    sample_name: str = ""
    sample_error: str = ""
    #: The microphone is recording (`assets/voice-recorder.js`).
    recording: bool = False

    consent: bool = False
    cloning: bool = False
    clone_error: str = ""
    clone_status: str = ""  # "" (no clone) | processing | complete | failed
    clone_name: str = ""
    clone_preview: str = ""
    clone_failure: str = ""

    async def _ids(self) -> tuple[UUID, UUID, UUID] | None:
        """(tenant, brand, acting user) for the session, or None. Not under the lock."""
        async with self:
            auth = await self.get_state(AuthState)
            session_tenant_id = brand_tenant_id(auth)
        tenant_id = tenant_uuid(session_tenant_id) if session_tenant_id else None
        if tenant_id is None:
            return None
        try:
            brand_id = await asyncio.to_thread(default_brand_id, tenant_id)
            user_id = await asyncio.to_thread(acting_user_id, tenant_id)
        except SQLAlchemyError:
            return None
        if brand_id is None or user_id is None:
            return None
        return tenant_id, brand_id, user_id

    def _show_clone(self, clone: VoiceClone | None, preview: str = "") -> None:
        # a voice cloned in HeyGen before 2026-10-16 no longer reads anywhere: shown as
        # nothing, so the operator clones it again
        if clone is not None and clone.provider != SEED_SPEECH:
            clone = None
        self.clone_status = clone.status if clone else ""
        self.clone_name = clone.name if clone else ""
        self.clone_preview = preview if clone else ""
        self.clone_failure = clone.failure_message if clone else ""

    # -- the recording ----------------------------------------------------------------

    @rx.event
    async def handle_sample_upload(self, files: list[rx.UploadFile]) -> None:
        auth = await self.get_state(AuthState)
        tenant_id = tenant_uuid(brand_tenant_id(auth))
        if tenant_id is None:
            self.sample_error = _NO_SESSION
            return
        if not files:
            return
        upload = files[0]
        name = upload.name or "voz.mp3"
        try:
            # CM-9 (m-24957283): to R2, `t/<tenant>/uploads/…`, streamed, once
            key = await save_upload(tenant_id, upload, safe_upload_name(name))
        except UploadNotKept as exc:
            self.sample_error = refusal_text(exc, name)
            return
        except Exception:
            self.sample_error = "No se pudo leer el archivo. Inténtalo con otro."
            return
        self.sample_key, self.sample_name = key, name
        self.recording = False
        self.sample_error = ""

    # -- recording from the microphone (§ request 2026-09-30) ----------------------------

    @rx.event
    def start_recording(self) -> rx.event.EventSpec:
        """Opens the microphone and starts recording; the browser asks for permission
        the first time."""
        self.sample_error = ""
        return rx.call_script(
            _RECORDER_JS + "\nwindow.qualifyVoice.start()",
            callback=VoiceLabState.recorder_started,
        )

    @rx.event
    def recorder_started(self, result: str) -> None:
        if result == "recording":
            self.recording = True
            return
        self.recording = False
        self.sample_error = _RECORDER_PROBLEMS.get(str(result), _RECORDER_PROBLEMS["nomic"])

    @rx.event
    def stop_recording(self) -> rx.event.EventSpec:
        """Detener: the recording goes to the block's dropzone, so it is stored exactly
        like an uploaded file (`handle_sample_upload`)."""
        return rx.call_script(
            "window.qualifyVoice ? window.qualifyVoice.stop() : 'idle'",
            callback=VoiceLabState.recorder_stopped,
        )

    @rx.event
    def recorder_stopped(self, result: str) -> None:
        if result == "saved":
            return  # `handle_sample_upload` ends the recording state when the file lands
        self.recording = False
        if result in _RECORDER_PROBLEMS:
            self.sample_error = _RECORDER_PROBLEMS[result]

    @rx.event
    def clear_sample(self) -> None:
        self.sample_key = ""
        self.sample_name = ""

    # -- Clonar (manual, with consent) -------------------------------------------------

    @rx.event
    def set_consent(self, value: bool) -> None:
        self.consent = bool(value)

    @rx.event(background=True)
    async def load_clone(self) -> None:
        """On load: the brand's clone, refreshed if Seed Speech was still training it."""
        ids = await self._ids()
        if ids is None:
            return
        try:
            clone = await asyncio.to_thread(refresh_voice_clone, ids[0], ids[1])
        except SeedSpeechNotConfigured:
            clone = await asyncio.to_thread(brand_voice_clone, ids[0], ids[1])
        except SQLAlchemyError:
            async with self:
                self.clone_error = _DB_ERROR
            return
        except Exception as exc:
            logger.warning("voice clone refresh failed: %s", exc)
            clone = await asyncio.to_thread(brand_voice_clone, ids[0], ids[1])
        preview = await asyncio.to_thread(preview_view, ids[0], clone)
        async with self:
            self._show_clone(clone, preview)
        if clone is not None and clone.status == PROCESSING and clone.provider == SEED_SPEECH:
            await self._poll_clone(ids)

    @rx.event(background=True)
    async def clone_voice(self) -> None:
        async with self:
            if self.cloning:
                return
            if not self.sample_key:
                self.clone_error = _NO_SAMPLE
                return
            if not self.consent:
                self.clone_error = _NO_CONSENT
                return
            self.cloning = True
            self.clone_error = ""
            sample_key = self.sample_key
            creative = await self.get_state(CreativeState)
            brand_name = creative.kit_positioning.split(".")[0][:40].strip()
            variant = creative.kit_regional_variant or "es-CO"
        ids = await self._ids()
        if ids is None:
            async with self:
                self.cloning = False
                self.clone_error = _NO_SESSION
            return
        name = f"Voz de {brand_name}" if brand_name else "Voz de la marca"
        error = ""
        clone: VoiceClone | None = None
        try:
            clone = await asyncio.to_thread(
                _on_sample,
                ids[0],
                sample_key,
                lambda path: start_voice_clone(*ids, path, name, variant),
            )
        except SeedSpeechNotConfigured:
            error = _CLONE_OFF
        except SQLAlchemyError:
            error = _DB_ERROR
        except SeedSpeechError as exc:
            error = _CLONE_ERRORS.get(exc.code or 0, _CLONE_DOWN)
            logger.warning("voice clone request failed: %s", exc)
        except Exception as exc:  # R2, the decoder
            logger.warning("voice clone request failed: %s", type(exc).__name__)
            error = _CLONE_DOWN
        async with self:
            self.cloning = False
            if clone is None:
                self.clone_error = error
                return
            self.consent = False
            self._show_clone(clone)
        await self._poll_clone(ids)

    async def _poll_clone(self, ids: tuple[UUID, UUID, UUID]) -> None:
        waited = 0.0
        while waited < _CLONE_POLL_TIMEOUT_SECONDS:
            await asyncio.sleep(_CLONE_POLL_SECONDS)
            waited += _CLONE_POLL_SECONDS
            try:
                clone = await asyncio.to_thread(refresh_voice_clone, ids[0], ids[1])
                preview = await asyncio.to_thread(preview_view, ids[0], clone)
            except Exception as exc:
                logger.warning("voice clone poll failed: %s", exc)
                continue
            async with self:
                self._show_clone(clone, preview)
                if clone is not None and clone.status == FAILED and not self.clone_failure:
                    self.clone_failure = _CLONE_FAILED
            if clone is None or clone.status != PROCESSING:
                return


# ---------------------------------------------------------------------------------------
# UI


def _clone_block() -> rx.Component:
    status = VoiceLabState.clone_status
    can_clone = (VoiceLabState.sample_key != "") & VoiceLabState.consent
    return rx.vstack(
        rx.text("Clonar tu voz", size="2", weight="medium"),
        rx.text(
            "Solo la clonamos cuando tú lo pides.",
            size="1",
            color=T.TEXT_MUTED,
        ),
        rx.match(
            status,
            (
                PROCESSING,
                rx.hstack(
                    loading_spinner("sm"),
                    rx.text("Clonando tu voz…", size="2", color=T.TEXT_MUTED),
                    spacing="2",
                    align="center",
                ),
            ),
            (
                COMPLETE,
                rx.vstack(
                    signal_pill(VoiceLabState.clone_name, "ok"),
                    rx.cond(
                        VoiceLabState.clone_preview != "",
                        rx.el.audio(
                            src=BACKEND_BASE + VoiceLabState.clone_preview,
                            controls=True,
                            width="100%",
                        ),
                    ),
                    spacing="2",
                    width="100%",
                    align_items="start",
                ),
            ),
            (
                FAILED,
                callout(
                    rx.cond(
                        VoiceLabState.clone_failure != "",
                        VoiceLabState.clone_failure,
                        _CLONE_FAILED,
                    ),
                    "error",
                ),
            ),
            rx.fragment(),
        ),
        rx.cond(
            status != PROCESSING,
            rx.vstack(
                rx.checkbox(
                    "Es mi voz, o tengo permiso de su dueño para clonarla.",
                    checked=VoiceLabState.consent,
                    on_change=VoiceLabState.set_consent,
                    size="2",
                ),
                rx.button(
                    rx.icon("audio-lines", size=T.ICON_SM),
                    rx.cond(status == COMPLETE, "Volver a clonar", "Clonar mi voz"),
                    variant="soft",
                    size="2",
                    on_click=VoiceLabState.clone_voice,
                    loading=VoiceLabState.cloning,
                    disabled=~can_clone,
                ),
                spacing="2",
                align_items="start",
            ),
        ),
        rx.cond(VoiceLabState.clone_error != "", callout(VoiceLabState.clone_error, "error")),
        spacing="2",
        width="100%",
        align_items="start",
    )


def _recorder() -> rx.Component:
    """Grabar / Detener, with a running clock the script keeps (`#q-voice-clock`)."""
    return rx.cond(
        VoiceLabState.recording,
        rx.hstack(
            # the system's dot (error tone), next to its word (P1)
            status_dot("error", "0.6rem"),
            rx.text("Grabando", size="2", weight="medium"),
            rx.el.span("0:00", id="q-voice-clock", class_name="q-nums"),
            rx.spacer(),
            rx.button(
                rx.icon("square", size=T.ICON_SM),
                "Detener",
                color_scheme="red",
                variant="soft",
                size="2",
                on_click=VoiceLabState.stop_recording,
            ),
            width="100%",
            align="center",
            spacing="2",
        ),
        rx.button(
            rx.icon("mic", size=T.ICON_SM),
            "Grabar con el micrófono",
            variant="soft",
            size="2",
            on_click=VoiceLabState.start_recording,
            width="100%",
        ),
    )


def voice_lab_panel() -> rx.Component:
    """Tu voz: one recording and, separately, Clonar (manual, with consent)."""
    return card(
        rx.vstack(
            rx.text("Tu voz", size="3", weight="bold"),
            rx.text(
                "¿Quieres que tus videos con presentador hablen con tu voz? Graba o sube "
                "unos 30 segundos hablando de tu marca y toca «Clonar mi voz». Es opcional.",
                size="1",
                color=T.TEXT_MUTED,
            ),
            rx.cond(
                VoiceLabState.sample_key != "",
                removable_pill(
                    VoiceLabState.sample_name,
                    VoiceLabState.clear_sample,
                    icon="audio-lines",
                    remove_label="Quitar grabación",
                ),
                rx.vstack(
                    _recorder(),
                    # Always mounted while there is no recording yet: a finished
                    # recording is handed to THIS dropzone (`assets/voice-recorder.js`).
                    dropzone(
                        rx.vstack(
                            rx.icon("upload", size=T.ICON_MD, color=T.TEXT_FAINT),
                            rx.text(
                                "O arrastra un archivo de audio (mp3, wav, m4a…) o haz clic",
                                size="1",
                                color=T.TEXT_MUTED,
                                text_align="center",
                            ),
                            spacing="1",
                            align="center",
                            width="100%",
                        ),
                        upload_id=VOICE_UPLOAD_ID,
                        accept=_AUDIO_ACCEPT,
                        max_files=1,
                        on_drop=VoiceLabState.handle_sample_upload(
                            rx.upload_files(upload_id=VOICE_UPLOAD_ID)
                        ),
                        variant="compact",
                        width="100%",
                        display=rx.cond(VoiceLabState.recording, "none", "flex"),
                    ),
                    spacing="2",
                    width="100%",
                ),
            ),
            rx.cond(VoiceLabState.sample_error != "", callout(VoiceLabState.sample_error, "error")),
            rx.divider(),
            _clone_block(),
            spacing="3",
            width="100%",
            align_items="start",
        ),
        padding="1.25rem 1.5rem",
        width="100%",
    )
