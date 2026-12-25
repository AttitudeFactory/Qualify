from __future__ import annotations

import base64
from pathlib import Path
from typing import Literal, Protocol


class VisionProvider(Protocol):
    model_id: str

    def describe(self, image_path: Path, prompt: str) -> str: ...


class TranscriptionProvider(Protocol):
    model_id: str

    def transcribe(self, audio_path: Path) -> tuple[str, str | None]: ...


class ReplyDraftProvider(Protocol):
    """Text generation for one assisted reply draft (QUA-22, comments tranche).
    Returns the drafted reply text; grounding (what comment it answers, what business
    it speaks for) is entirely the caller's prompt-construction job — this Protocol
    only names the seam, same reasoning `SentimentProvider` documents for why the
    stage should be exercisable without weights or network."""

    model_id: str

    #: `attribution` is who pays for the call (`qualify_api.claude_tools.Attribution`,
    #: m-24955649): required so a paid provider can never be called unbooked.
    def draft_reply(
        self, *, comment_text: str, attribution: object, business_name: str | None = None
    ) -> str: ...


class SentimentProvider(Protocol):
    """Text polarity classification. Returns (label, score).

    The sentiment stage has no default provider: callers inject one.
    """

    model_id: str

    def classify(self, text: str) -> tuple[str, float]: ...


def _image_to_data_uri(image_path: Path) -> str:
    encoded = base64.b64encode(image_path.read_bytes()).decode("utf-8")
    suffix = image_path.suffix.lstrip(".") or "jpeg"
    return f"data:image/{suffix};base64,{encoded}"


class HFInferenceVisionProvider:
    """Calls a hosted VLM via HF Inference Providers.

    provider="featherless-ai" is explicit, not "auto", and the distinction is the
    whole reason this class works. Re-measured 2026-08-06 for Qwen3-VL-4B on this
    account:

    * provider="featherless-ai" -> HTTP 200, correct answer, seconds. The Hub
      reports featherless-ai as `live` for both Qwen3-VL-4B and -8B.
    * provider="auto"           -> `400 model_not_supported` ("is not supported by
      any provider you have enabled").

    So the account is fine and the provider is fine; only "auto" resolution is
    broken for it. Do not read the 400 as an access problem — that misreading cost
    this repo a documented "hosted VLM is blocked" conclusion that was never true.
    Never drop the explicit provider argument here."""

    def __init__(
        self, model_id: str = "Qwen/Qwen3-VL-4B-Instruct", provider: str = "featherless-ai"
    ) -> None:
        # Lazy on purpose: `huggingface_hub` is not installed by the default `backend`
        # sync (CI included). Importing `qualify_models.providers` for an unrelated name
        # (e.g. `SentimentProvider`, from `qualify_api.sentiment`) must not require it.
        from huggingface_hub import InferenceClient  # noqa: PLC0415

        self.model_id = model_id
        self._client = InferenceClient(model=model_id, provider=provider)

    def describe(self, image_path: Path, prompt: str) -> str:
        completion = self._client.chat_completion(
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": _image_to_data_uri(image_path)}},
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
            model=self.model_id,
        )
        return completion.choices[0].message.content or ""


DEFAULT_REPLY_DRAFT_MODEL_ID = "Qwen/Qwen3-VL-4B-Instruct"
"""Module-level so `qualify_api.replies.composition` can stamp `generator_version`
provenance without constructing an `HFInferenceReplyDraftProvider` (and its
`InferenceClient`) just to read a default it never otherwise needs."""

REPLY_SYSTEM_PROMPT = (
    "Eres quien responde comentarios públicos de Instagram en nombre de un negocio. "
    "Te llega un comentario con sentimiento POSITIVO. Escribe una respuesta breve (1-2 "
    "frases), cálida y natural en español, agradeciendo o reaccionando al comentario. "
    "Básate ÚNICAMENTE en el texto del comentario — nunca inventes datos, promociones, "
    "precios ni hechos que el comentario no menciona. No uses hashtags ni emojis en "
    "exceso (máximo uno). Responde solo con el texto de la respuesta, sin comillas ni "
    "explicaciones."
)


class HFInferenceReplyDraftProvider:
    """Calls a hosted instruct LLM via HF Inference Providers for QUA-22's draft
    generator.

    Reuses the exact `(model_id, provider)` pairing `HFInferenceVisionProvider`
    already validated empirically on this account (2026-08-06, this module's own
    docstring above) — `Qwen/Qwen3-VL-4B-Instruct` via `provider="featherless-ai"`,
    explicit rather than `"auto"` for the same documented reason. Qwen3-VL is a
    chat-instruct model; calling it text-only (no `image_url` content block) is the
    same `chat_completion` request shape with one fewer content item, not a new
    integration. Deliberately does NOT introduce an unverified new model/provider pair
    for this first version — swap for a dedicated text model later via the same
    `ReplyDraftProvider` Protocol if generation quality warrants it, once real drafts
    exist to compare against.

    **Not yet exercised against a real Meta comment end-to-end** — same "corpus/design
    verified, live E2E pending" posture `replies/client.py` documents for the write
    side. The prompt in `REPLY_SYSTEM_PROMPT` is this class's whole grounding
    contract: no comment text ever reaches the model except via this one prompt, and
    no field except the model's own text response ever leaves it.
    """

    def __init__(
        self, model_id: str = DEFAULT_REPLY_DRAFT_MODEL_ID, provider: str = "featherless-ai"
    ) -> None:
        # Lazy on purpose — same reason as `HFInferenceVisionProvider.__init__`.
        from huggingface_hub import InferenceClient  # noqa: PLC0415

        self.model_id = model_id
        self._client = InferenceClient(model=model_id, provider=provider)

    def draft_reply(
        self, *, comment_text: str, attribution: object, business_name: str | None = None
    ) -> str:
        del attribution  # the HF endpoint is not in the Claude ledger
        business_line = f" El negocio se llama {business_name}." if business_name else ""
        completion = self._client.chat_completion(
            messages=[
                {"role": "system", "content": REPLY_SYSTEM_PROMPT + business_line},
                {"role": "user", "content": comment_text},
            ],
            model=self.model_id,
            max_tokens=120,
        )
        return (completion.choices[0].message.content or "").strip()


VisionBackend = Literal["hosted", "none"]
"""The vision backends a caller may ask for by name.

`"none"` is a first-class choice, not an error case: the deterministic and lexical
tiers of the hook extractor run without any model, so "no VLM" is a real, useful mode
and deserves a name instead of a negative flag."""

VisionBackendLabel = Literal["hosted", "injected"]
"""What actually ran, recorded in output rows. `"injected"` covers a caller-supplied
provider that is not the known hosted class (a fake in tests, another
endpoint) — labelling it honestly beats guessing it into one of the others."""


def build_vision_provider(
    backend: VisionBackend, model_id: str = "Qwen/Qwen3-VL-4B-Instruct"
) -> VisionProvider | None:
    """Resolve a backend name to a provider. `"none"` returns None.

    Construction does not touch the network: the hosted client is lazy about requests, so
    picking a backend is free and only using it costs anything.
    """
    if backend == "none":
        return None
    if backend == "hosted":
        return HFInferenceVisionProvider(model_id=model_id)
    raise ValueError(f"unknown vision backend: {backend!r}")


def label_vision_backend(provider: VisionProvider | None) -> VisionBackendLabel | None:
    """Which backend a provider instance represents, for provenance.

    Recorded per row because "the VLM said `urban_street`" means different things
    depending on which endpoint answered — and that difference is invisible from the
    model id alone.
    """
    if provider is None:
        return None
    if isinstance(provider, HFInferenceVisionProvider):
        return "hosted"
    return "injected"


class HFInferenceTranscriptionProvider:
    """Calls a hosted ASR model via HF Inference Providers."""

    def __init__(self, model_id: str = "openai/whisper-large-v3-turbo") -> None:
        # Lazy on purpose — same reason as `HFInferenceVisionProvider.__init__`.
        from huggingface_hub import InferenceClient  # noqa: PLC0415

        self.model_id = model_id
        self._client = InferenceClient(model=model_id, provider="auto")

    def transcribe(self, audio_path: Path) -> tuple[str, str | None]:
        output = self._client.automatic_speech_recognition(str(audio_path), model=self.model_id)
        return output.text, None
