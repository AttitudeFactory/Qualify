"""m-25042561: the planner names a publication drawn from saved data by its template."""

from types import SimpleNamespace

import pytest
from qualify_api.planner.draft_post_reader import _data_template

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
    post = SimpleNamespace(data_template=_data_template(images), content_type="hours_location")
    assert content_type_label(_about(post)) == label


def test_a_piece_that_records_no_template_keeps_its_label() -> None:
    images = [SimpleNamespace(params=None), SimpleNamespace(params={})]
    post = SimpleNamespace(data_template=_data_template(images), content_type="hours_location")
    assert content_type_label(_about(post)) == "Horarios y ubicación"


def test_the_menu_of_a_business_without_food_is_named_by_its_title() -> None:
    images = [
        SimpleNamespace(
            params={"data_template": {"template": "menu", "title": "Nuestros productos"}}
        )
    ]
    post = SimpleNamespace(data_template=_data_template(images), content_type="menu")
    assert content_type_label(_about(post)) == "Productos"
