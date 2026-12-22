"""The brand's style as data (ADR 52 §2.2-§2.5, m-25042544).

- ``model_v1`` — what an AI proposal may write (schema ``v1``): it only chooses.
- ``ported_v0`` — a whole drawable document, geometry included (schema ``ported_v0``); also the
  shape ``compile_to_v0`` produces and ``brand_still`` draws.
- ``library`` — the team-owned, versioned recipe library and closed font list.
- ``compile`` — ``v1`` + library version -> drawable document, deterministic.
- ``validator`` — nobody sees a style that did not pass it.
- ``render_gate`` — discards a candidate whose render lost a price or shrank a block.

Pure code: no database, no network, no model call.
"""
