"""m-25042561: the planner names a publication drawn from saved data by its template."""

from types import SimpleNamespace

import pytest
from qualify_api.planner.draft_post_reader import data_template_of

from Qualify.creative_vm import build_draft_vm, draft_kind_label
from Qualify.planner_provider import _about
from Qualify.planner_vm import content_type_label


@pytest.mark.parametrize(
    ("template", "label"),
    [
        ("location", "Ubicación"),
        ("hours", "Horarios"),
        ("payments", "Formas de pago"),
        ("contact", "Contacto"),
        ("menu", "Menú"),
    ],
)
def test_the_label_is_the_template_the_file_records(template: str, label: str) -> None:
    images = [SimpleNamespace(params={"data_template": {"template": template}})]
    post = SimpleNamespace(data_template=data_template_of(images), content_type="hours_location")
    assert content_type_label(_about(post)) == label


def test_a_piece_that_records_no_template_keeps_its_label() -> None:
    images = [SimpleNamespace(params=None), SimpleNamespace(params={})]
    post = SimpleNamespace(data_template=data_template_of(images), content_type="hours_location")
    assert content_type_label(_about(post)) == "Horarios y ubicación"


def test_the_menu_of_a_business_without_food_is_named_by_its_title() -> None:
    images = [
        SimpleNamespace(
            params={"data_template": {"template": "menu", "title": "Nuestros productos"}}
        )
    ]
    post = SimpleNamespace(data_template=data_template_of(images), content_type="menu")
    assert content_type_label(_about(post)) == "Productos"


@pytest.mark.parametrize(
    "template", ["location", "hours", "payments", "contact", "menu", "products"]
)
def test_revisar_publicacion_gives_the_name_tu_semana_gives(template: str) -> None:
    week = content_type_label(f"data_template.{template}")
    review = build_draft_vm(
        draft_id="d",
        status="generated",
        failure_reason=None,
        variants=[],
        image_url=None,
        total_cost_usd=None,
        voice_profile_version=None,
        model_ids=(),
        requires_ai_disclosure=False,
        created_label="",
        data_template=True,
        data_template_name=template,
    )
    assert week and review.kind_label == week


def test_any_other_piece_keeps_the_name_of_its_kind() -> None:
    assert draft_kind_label("static_flyer", has_video=False) == "Imagen publicitaria"
