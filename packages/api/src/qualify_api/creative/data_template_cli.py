"""Make one data template piece by hand (m-25042561), until «Plantillas» has its screen
(m-25042563):

    python -m qualify_api.creative.data_template_cli --tenant <uuid> --brand <uuid> \\
        --user <uuid> --template location --format 4:5 --yes

It WRITES: a publication in «Por aprobar» of that business and a picture in the configured
bucket (R2). Without `--yes` it only says so. `--tenant` is required; there is no «all».
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from uuid import UUID, uuid4

from qualify_api.creative.data_template_piece import TemplatePiece, make_template
from qualify_api.creative.data_templates import FORMATS, ContactChoice, Template


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Make one data template publication.")
    parser.add_argument("--tenant", required=True, type=UUID)
    parser.add_argument("--brand", required=True, type=UUID)
    parser.add_argument("--user", required=True, type=UUID, help="who asks for it")
    parser.add_argument("--template", required=True, choices=[t.value for t in Template])
    parser.add_argument("--format", required=True, choices=FORMATS)
    parser.add_argument(
        "--request-key", type=UUID, help="repeat it to get the same publication, not another"
    )
    parser.add_argument(
        "--category", action="append", default=[], help="menu only: keep it; repeat for more"
    )
    parser.add_argument("--whatsapp", type=UUID, help="contact only: the number's row to show")
    parser.add_argument("--instagram", type=UUID, help="contact only: the connection to show")
    parser.add_argument("--website", action="store_true", help="contact only: show the web page")
    parser.add_argument("--yes", action="store_true", help="write the draft and the file")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    bucket = os.environ.get("QUALIFY_R2_BUCKET") or "(not configured)"
    print(
        f"This writes a publication in «Por aprobar» of tenant {args.tenant} and a picture "
        f"in the bucket {bucket}."
    )
    if not args.yes:
        print("Nothing was written. Add --yes to do it.")
        return 2

    from qualify_creative.render.client import RemotionRenderClient  # noqa: PLC0415
    from qualify_shared.objects.config import R2Settings  # noqa: PLC0415
    from qualify_shared.objects.gate import ObjectGate  # noqa: PLC0415
    from qualify_shared.objects.s3 import R2ObjectStore  # noqa: PLC0415

    from qualify_api.creative.composition import (  # noqa: PLC0415
        DEFAULT_RENDER_URL,
        RENDER_URL_ENV,
    )

    request_key = args.request_key or uuid4()
    print(f"request key: {request_key}")
    result = make_template(
        tenant_id=args.tenant,
        brand_id=args.brand,
        user_id=args.user,
        template=Template(args.template),
        fmt=args.format,
        request_key=request_key,
        categories=args.category,
        contact=ContactChoice(args.whatsapp, args.instagram, args.website),
        gate=ObjectGate(R2ObjectStore(R2Settings.from_env())),
        render=RemotionRenderClient(os.environ.get(RENDER_URL_ENV) or DEFAULT_RENDER_URL),
    )
    if isinstance(result, TemplatePiece):
        ids = " ".join(str(i) for i in (result.draft_id, *result.more))
        print(f"{'made' if result.created else 'already there'}: {ids}")
        return 0
    # a text that quotes a saved name is for the owner's screen, not for this output
    print(f"not made ({result.code})" + ("" if result.name else f": {result.text}"))
    return 1


if __name__ == "__main__":
    sys.exit(main())
