from __future__ import annotations

import pytest

from snowmaking.labels import SEMANTIC_LABELS
from snowmaking.modelcard import ModelCard, ModelCardError, check_runtime, major_minor, read_card, write_card


def make_card(**overrides) -> ModelCard:
    values = dict(
        model_id="model_v1_abc", created_at="2026-12-07T12:00:00Z", dataset_manifest_sha256="a" * 64,
        label_schema_version="semantic-labels-v1", tensorflow_version="2.20.0", keras_version="3.16.0",
        input_size=(224, 224), classes=tuple(SEMANTIC_LABELS), metrics={"validation": {"accuracy": 0.9}},
        roi_names=("a", "b"), camera_view_ids=("view1",), image_dimensions=(200, 100),
    )
    values.update(overrides)
    return ModelCard(**values)


def test_card_round_trips_with_every_required_field(tmp_path):
    card = make_card()
    write_card(tmp_path, card)
    assert read_card(tmp_path) == card
    stored = (tmp_path / "model_card.json").read_text()
    for field in ("model_id", "created_at", "dataset_manifest_sha256", "label_schema_version",
                  "tensorflow_version", "keras_version", "input_size", "classes", "metrics"):
        assert f'"{field}"' in stored


def test_same_major_minor_is_accepted_even_if_patch_differs():
    check_runtime(make_card(), "2.20.3", "3.16.9")


@pytest.mark.parametrize("tf_version,keras_version,expected", [
    ("2.19.0", "3.16.0", "TensorFlow 2.20.0"),
    ("2.20.0", "3.15.0", "Keras 3.16.0"),
    ("3.0.0", "3.16.0", "TensorFlow"),
])
def test_other_major_minor_is_refused_with_a_clear_error(tf_version, keras_version, expected):
    with pytest.raises(ModelCardError) as error:
        check_runtime(make_card(), tf_version, keras_version)
    assert expected in str(error.value) and "retrain" in str(error.value)


def test_class_list_must_match_the_label_schema(tmp_path):
    data = make_card().to_dict()
    data["classes"] = ["snowmaking", "no_snowmaking"]
    with pytest.raises(ModelCardError, match="label schema"):
        ModelCard.from_dict(data)


def test_missing_fields_are_named():
    data = make_card().to_dict()
    del data["keras_version"]
    with pytest.raises(ModelCardError, match="keras_version"):
        ModelCard.from_dict(data)


def test_major_minor_parsing():
    assert major_minor("2.20.0") == (2, 20)
    with pytest.raises(ModelCardError):
        major_minor("weird")
