"""A scalar root schema generates a value (issue #28), and so does a
schema without ``type``, which accepts any value (issue #29)."""

from __future__ import annotations

import random

import pytest
from faker import Faker
from jsonschema import Draft202012Validator

from json_sample_generator import DefaultValueGenerator, JSONSchemaGenerator
from json_sample_generator.models import Scenario, Schema

ENUM = {"type": "string", "enum": ["a", "b"]}


def _assert_valid(schema, loaded=None, n=30):
    """Every sample validates against *schema*; returns the samples."""
    gen = JSONSchemaGenerator(loaded or Schema(data=schema))
    validator = Draft202012Validator(schema)
    samples = []
    for seed in range(n):
        random.seed(seed)
        Faker.seed(seed)
        out = gen.generate()
        errors = [e.message for e in validator.iter_errors(out)]
        assert not errors, (seed, out, errors)
        samples.append(out)
    return samples


def _object_with(prop, required=True):
    return {
        "type": "object",
        "required": ["x"] if required else [],
        "properties": {"x": prop},
    }


class TestScalarRoot:
    @pytest.mark.parametrize(
        "schema",
        [
            {"type": "string"},
            {"type": "string", "minLength": 3},
            ENUM,
            {"enum": ["a", "b"]},
            {"const": "fixed"},
            {"type": "integer"},
            {"type": "integer", "minimum": 5, "maximum": 5},
            {"type": "number"},
            {"type": "boolean"},
            {"type": "null"},
            {"type": ["string", "null"]},
        ],
        ids=str,
    )
    def test_generates_a_valid_value(self, schema):
        _assert_valid(schema)

    @pytest.mark.parametrize(
        "schema",
        [
            {"allOf": [{"type": "string"}, {"enum": ["a", "b"]}]},
            {"oneOf": [{"type": "string"}, {"type": "integer"}]},
            {"anyOf": [{"type": "boolean"}, {"const": 7}]},
        ],
        ids=["allOf", "oneOf", "anyOf"],
    )
    def test_behind_a_composition(self, schema):
        _assert_valid(schema)

    def test_enum_component_loaded_from_an_oas(self):
        oas = {"components": {"schemas": {"State": ENUM}}}
        samples = _assert_valid(ENUM, Schema.from_oas(oas, "State"))
        assert set(samples) == {"a", "b"}

    def test_override_at_the_root_still_wins(self):
        gen = JSONSchemaGenerator(Schema(data={"type": "string"}))
        scenario = Scenario(name="s", overrides={"": "mine"})
        assert gen.generate(scenario) == "mine"

    def test_scenario_only_generates_nothing(self):
        gen = JSONSchemaGenerator(Schema(data={"type": "string"}))
        assert gen.generate(Scenario(name="s", scenario_only=True)) == {}


class TestTypeless:
    @pytest.mark.parametrize(
        "prop",
        [
            {},
            {"description": "any value"},
            {"title": "Value", "nullable": True},
            {"minLength": 3, "maxLength": 6},
            {"pattern": "^[A-Z]{4}$"},
            {"format": "uuid"},
            {"required": ["a"]},
        ],
        ids=str,
    )
    def test_generates_a_valid_string(self, prop):
        samples = _assert_valid(_object_with(prop))
        assert all(isinstance(s["x"], str) for s in samples)

    @pytest.mark.parametrize(
        "prop",
        [
            {"minimum": 10},
            {"maximum": -10},
            {"minimum": 3, "maximum": 4},
            {"exclusiveMinimum": 100},
            {"multipleOf": 5},
        ],
        ids=str,
    )
    def test_numeric_keywords_generate_a_number(self, prop):
        samples = _assert_valid(_object_with(prop))
        assert all(type(s["x"]) in (int, float) for s in samples)

    def test_optional_property(self):
        _assert_valid(_object_with({"description": "any"}, required=False))

    def test_array_items(self):
        _assert_valid({"type": "array", "minItems": 2, "items": {}})

    @pytest.mark.parametrize(
        "schema", [{}, {"description": "any value"}], ids=str
    )
    def test_at_the_root(self, schema):
        samples = _assert_valid(schema)
        assert all(isinstance(s, str) for s in samples)

    @pytest.mark.parametrize(
        "schema",
        [
            {"not": {"type": "null"}},
            {"not": {"type": "string"}},
            {"allOf": [{"description": "x"}, {"not": {"const": "a"}}]},
            {"minimum": 5, "maximum": 1},
            {"minLength": 5, "maxLength": 1},
        ],
        ids=str,
    )
    def test_at_the_root_when_the_first_choice_does_not_fit(self, schema):
        _assert_valid(schema)

    def test_property_that_excludes_strings(self):
        _assert_valid(_object_with({"not": {"type": "string"}}))

    def test_a_schema_that_accepts_nothing_is_refused(self):
        gen = JSONSchemaGenerator(Schema(data=_object_with({"not": {}})))
        with pytest.raises(ValueError, match="no value could be found"):
            gen.generate()

    @pytest.mark.parametrize(
        "prop",
        [{"not": {"pattern": "e"}}, {"not": {"minLength": 5}}],
        ids=str,
    )
    def test_not_that_only_some_strings_satisfy(self, prop):
        _assert_valid(_object_with(prop), n=100)

    def test_unique_items_that_exclude_strings(self):
        _assert_valid(
            {
                "type": "array",
                "minItems": 3,
                "maxItems": 3,
                "uniqueItems": True,
                "items": {"not": {"type": "string"}},
            }
        )

    @pytest.mark.parametrize(
        "prop",
        [{"not": {"pattern": "\\p{L}"}}, {"not": {"type": "int64"}}],
        ids=["unsupported-regex", "unknown-type"],
    )
    def test_not_that_cannot_be_checked_is_refused(self, prop):
        gen = JSONSchemaGenerator(Schema(data=_object_with(prop)))
        with pytest.raises(ValueError, match="cannot be checked"):
            gen.generate()

    def test_a_type_that_cannot_be_drawn_is_tried_once(self, monkeypatch):
        calls = []

        def failing(self, schema):
            def generate():
                calls.append(schema)
                raise ValueError("no such string")

            return generate

        monkeypatch.setattr(
            DefaultValueGenerator, "_string_generator", failing
        )
        with pytest.raises(ValueError, match="no value could be found"):
            DefaultValueGenerator()({"not": {}})()
        assert len(calls) == 1

    def test_pattern_python_cannot_compile_leaves_other_types(self):
        _assert_valid(
            _object_with({"pattern": "\\p{L}", "not": {"type": "string"}})
        )

    def test_pattern_python_cannot_compile_is_refused(self):
        gen = JSONSchemaGenerator(
            Schema(data=_object_with({"pattern": "\\p{L}"}))
        )
        with pytest.raises(ValueError, match="cannot be checked"):
            gen.generate()
