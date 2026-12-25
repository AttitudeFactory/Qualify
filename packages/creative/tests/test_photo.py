"""photo_recipe contract tests. The segmentation model itself never runs here (that is
`integration` work); everything else is pure and runs against synthetic images."""

from __future__ import annotations

import io

import pytest
from PIL import Image, ImageCms

from qualify_creative.photo import (
    SEGMENTATION_MODEL,
    FoodPreset,
    LocalBiRefNetSegmenter,
    cutout,
    enhance_subject,
    export_for_instagram,
    ground_shadow,
    load_normalized,
)
from qualify_creative.photo.normalize import to_reference_jpeg


def _jpeg(image: Image.Image, exif: Image.Exif | None = None) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif or Image.Exif())
    return buffer.getvalue()


def _encoded(image: Image.Image, format: str = "PNG", **params: object) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=format, **params)
    return buffer.getvalue()


def _half_clear(mode: str, hidden: object, solid: object) -> Image.Image:
    """Left half `hidden`, right half `solid`."""
    image = Image.new(mode, (40, 20), hidden)
    image.paste(solid, (20, 0, 40, 20))
    return image


def _mask(size: tuple[int, int], box: tuple[int, int, int, int]) -> Image.Image:
    from PIL import ImageDraw

    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rectangle(box, fill=255)
    return mask


class TestNormalize:
    def test_catalog_typical_phone_jpeg_is_decoded_at_half_size(self) -> None:
        data = _jpeg(Image.new("RGB", (6000, 4000), "red"))
        with load_normalized(data, max_pixels=50_000_000, decode_width=1080) as result:
            assert result.size == (3000, 2000)

    def test_catalog_jpeg_decodes_smaller_and_keeps_exif_orientation(self) -> None:
        exif = Image.Exif()
        exif[274] = 6
        data = _jpeg(Image.new("RGB", (4000, 3000), "red"), exif)
        result = load_normalized(data, max_pixels=50_000_000, decode_width=1500)
        assert result.size == (1500, 2000)

    def test_catalog_rejects_large_dimensions_before_decoding(self) -> None:
        from qualify_creative.photo.normalize import PhotoDimensionsExceeded

        data = _jpeg(Image.new("RGB", (100, 100), "red"))
        with pytest.raises(PhotoDimensionsExceeded):
            load_normalized(data, max_pixels=9999)
        with pytest.raises(PhotoDimensionsExceeded):
            load_normalized(data, max_aspect_ratio=0.5)

    def test_exif_orientation_is_baked_into_pixels(self) -> None:
        """Silent failure #1: a portrait iPhone shot carries orientation=6 and viewers
        rotate it on the fly; pixel pipelines do not. After normalization the pixels
        themselves must be upright."""
        landscape = Image.new("RGB", (120, 80), "white")
        exif = Image.Exif()
        exif[274] = 6  # rotate 90 CW to display
        upright = load_normalized(_jpeg(landscape, exif))
        assert (upright.width, upright.height) == (80, 120)

    def test_output_is_always_rgb(self) -> None:
        grey = Image.new("L", (50, 50), 128)
        assert load_normalized(_jpeg(grey)).mode == "RGB"

    @pytest.mark.parametrize("format", ["PNG", "WEBP"])
    def test_hidden_black_under_alpha_lands_on_white(self, format: str) -> None:
        image = _half_clear("RGBA", (0, 0, 0, 0), (200, 40, 40, 255))
        result = load_normalized(_encoded(image, format, lossless=True))
        assert result.mode == "RGB"
        assert result.getpixel((5, 5)) == (255, 255, 255)
        assert result.getpixel((30, 5)) == (200, 40, 40)

    def test_half_transparent_pixel_blends_with_white(self) -> None:
        image = Image.new("RGBA", (8, 8), (0, 0, 0, 128))
        assert load_normalized(_encoded(image)).getpixel((4, 4)) == (127, 127, 127)

    def test_transparent_palette_entry_lands_on_white(self) -> None:
        image = _half_clear("P", 0, 1)
        image.putpalette([0, 0, 0, 200, 40, 40])
        result = load_normalized(_encoded(image, transparency=0))
        assert result.getpixel((5, 5)) == (255, 255, 255)
        assert result.getpixel((30, 5)) == (200, 40, 40)

    def test_transparent_grey_lands_on_white(self) -> None:
        image = _half_clear("LA", (0, 0), (60, 255))
        result = load_normalized(_encoded(image))
        assert result.getpixel((5, 5)) == (255, 255, 255)
        assert result.getpixel((30, 5)) == (60, 60, 60)

    @pytest.mark.parametrize(
        ("mode", "key", "solid", "expected"),
        [("RGB", (0, 0, 0), (200, 40, 40), (200, 40, 40)), ("L", 0, 60, (60, 60, 60))],
    )
    def test_transparent_colour_key_lands_on_white(
        self, mode: str, key: object, solid: object, expected: tuple[int, int, int]
    ) -> None:
        data = _encoded(_half_clear(mode, key, solid), transparency=key)
        result = load_normalized(data)
        assert result.getpixel((5, 5)) == (255, 255, 255)
        assert result.getpixel((30, 5)) == expected

    def test_icc_profile_is_still_applied_after_flattening(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        image = _half_clear("RGBA", (0, 0, 0, 0), (200, 40, 40, 255))
        data = _encoded(image, icc_profile=profile)
        applied: list[str] = []
        transform = ImageCms.profileToProfile

        def spy(im: Image.Image, *args: object, **kwargs: object) -> Image.Image:
            applied.append(im.mode)
            return transform(im, *args, **kwargs)

        monkeypatch.setattr(ImageCms, "profileToProfile", spy)
        result = load_normalized(data)
        assert applied == ["RGB"]
        assert result.getpixel((5, 5)) == (255, 255, 255)

    def test_transparent_photo_keeps_exif_orientation(self) -> None:
        exif = Image.Exif()
        exif[274] = 6
        image = _half_clear("RGBA", (0, 0, 0, 0), (200, 40, 40, 255))
        result = load_normalized(_encoded(image, exif=exif))
        assert result.size == (20, 40)
        assert result.getpixel((10, 5)) == (255, 255, 255)
        assert result.getpixel((10, 35)) == (200, 40, 40)

    def test_opaque_photo_is_unchanged_pixel_for_pixel(self) -> None:
        image = Image.effect_noise((64, 48), 80).convert("RGB")
        assert load_normalized(_encoded(image)).tobytes() == image.tobytes()

    def test_export_of_a_transparent_photo_has_a_white_corner(self) -> None:
        image = _half_clear("RGBA", (0, 0, 0, 0), (200, 40, 40, 255))
        jpeg = export_for_instagram(load_normalized(_encoded(image)))
        with Image.open(io.BytesIO(jpeg)) as out:
            assert min(out.getpixel((0, 0))) > 245

    @pytest.mark.parametrize("with_icc", [False, True])
    def test_reference_of_a_white_logo_keeps_its_contrast(self, with_icc: bool) -> None:
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        logo = _half_clear("RGBA", (0, 0, 0, 0), (255, 255, 255, 255))
        data = _encoded(logo, icc_profile=profile if with_icc else None)
        with Image.open(io.BytesIO(to_reference_jpeg(data))) as out:
            low, high = out.convert("L").getextrema()
        assert low < 10 and high > 245

    def test_export_resizes_and_is_deterministic(self) -> None:
        big = Image.new("RGB", (2160, 2700), "#66499A")
        a = export_for_instagram(big)
        b = export_for_instagram(big)
        assert a == b
        assert Image.open(io.BytesIO(a)).width == 1080


class TestSegmentSeam:
    def test_bria_model_is_rejected(self) -> None:
        """The license foot-gun: rembg's current default works perfectly and its weights
        require a paid commercial agreement. Constructing it must fail loudly."""
        with pytest.raises(ValueError, match="paid agreement"):
            LocalBiRefNetSegmenter("bria-rmbg")

    def test_default_model_is_the_mit_one(self) -> None:
        assert SEGMENTATION_MODEL == "birefnet-general-lite"

    def test_source_never_names_bria_as_default(self) -> None:
        """Static guard: nobody flips the pinned constant to rembg's default in a
        refactor without tripping this."""
        from pathlib import Path

        import qualify_creative.photo.segment as seg

        source = Path(seg.__file__).read_text()
        assert 'SEGMENTATION_MODEL = "birefnet-general-lite"' in source


class TestDerive:
    def test_cutout_crops_to_subject_and_is_transparent_outside(self) -> None:
        photo = Image.new("RGB", (200, 200), "#A98BD6")
        cut = cutout(photo, _mask((200, 200), (50, 40, 150, 180)))
        assert (cut.width, cut.height) == (101, 141)
        assert cut.mode == "RGBA"

    def test_shadow_matches_subject_width_band(self) -> None:
        cut = Image.new("RGBA", (100, 300), (255, 0, 0, 255))
        shadow = ground_shadow(cut)
        assert shadow.width == cut.width
        assert shadow.getbbox() is not None

    def test_enhancement_only_touches_the_subject(self) -> None:
        """The point of masking the preset: the plate pops, the table does not move."""
        photo = Image.new("RGB", (100, 100), (120, 100, 90))
        mask = _mask((100, 100), (0, 0, 49, 99))
        result = enhance_subject(photo, mask)
        assert result.getpixel((75, 50)) == (120, 100, 90)  # fondo intacto
        assert result.getpixel((25, 50)) != (120, 100, 90)  # sujeto tratado

    def test_saturation_cap_is_enforced(self) -> None:
        """Research §3: past +10% food reads as fake. The type refuses to exist."""
        with pytest.raises(ValueError, match="fake"):
            FoodPreset(saturation=1.2)


# -- to_meta_jpeg (§ request 2026-10-05: every generated image is stored as JPEG) ----------


def test_a_generated_png_becomes_a_real_jpeg_of_the_same_size() -> None:
    from qualify_creative.photo.normalize import to_meta_jpeg

    buffer = io.BytesIO()
    Image.new("RGB", (1080, 1350), (196, 98, 45)).save(buffer, format="PNG")
    jpeg = to_meta_jpeg(buffer.getvalue())
    assert jpeg[:3] == b"\xff\xd8\xff"  # the bytes the publisher sniffs, not just a label
    with Image.open(io.BytesIO(jpeg)) as out:
        assert out.format == "JPEG" and out.size == (1080, 1350) and out.mode == "RGB"


def test_transparency_is_flattened_onto_white_not_black() -> None:
    from qualify_creative.photo.normalize import to_meta_jpeg

    buffer = io.BytesIO()
    Image.new("RGBA", (64, 64), (0, 0, 0, 0)).save(buffer, format="PNG")
    with Image.open(io.BytesIO(to_meta_jpeg(buffer.getvalue()))) as out:
        r, g, b = out.getpixel((32, 32))
        assert min(r, g, b) > 245


def test_a_file_that_cannot_fit_metas_cap_is_refused() -> None:
    from qualify_creative.photo.normalize import ImageTooLargeForMeta, to_meta_jpeg

    buffer = io.BytesIO()
    Image.effect_noise((256, 256), 100).convert("RGB").save(buffer, format="PNG")
    with pytest.raises(ImageTooLargeForMeta):
        to_meta_jpeg(buffer.getvalue(), max_bytes=1024)
