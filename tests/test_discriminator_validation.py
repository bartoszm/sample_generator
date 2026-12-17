"""Validating samples of a ``oneOf`` whose branches overlap, the way
OpenAPI reads it: the ``discriminator`` picks the branch (issue #30)."""

from __future__ import annotations

import random

import pytest
from faker import Faker
from jsonschema import Draft202012Validator

from json_sample_generator import (
    BreakKind,
    BreakRule,
    BreakScenario,
    DiscriminatorValidator,
    JSONSchemaGenerator,
    discriminator_validator,
    validate_breaks,
)
from json_sample_generator.models import Schema

REF = "#/components/schemas/"
STRING = {"type": "string"}


def _oas(**schemas):
    return {
        "openapi": "3.1.0",
        "info": {"title": "t", "version": "1"},
        "paths": {},
        "components": {"schemas": schemas},
    }


def _ref_or_value(mapping=True):
    """The TMF v5 shape: the Value branch is an open object that also
    accepts every Ref sample."""
    props = {"id": STRING, "name": STRING, "@type": STRING}
    discriminator = {"propertyName": "@type"}
    if mapping:
        discriminator["mapping"] = {
            "ThingRef": REF + "ThingRef",
            "Thing": REF + "Thing",
        }
    return _oas(
        ThingRef={"type": "object", "required": ["id"], "properties": props},
        Thing={"type": "object", "properties": {**props, "extra": STRING}},
        ThingRefOrValue={
            "oneOf": [{"$ref": REF + "ThingRef"}, {"$ref": REF + "Thing"}],
            "discriminator": discriminator,
        },
    )


def _raw(oas, name="ThingRefOrValue"):
    return {"$ref": REF + name, "components": oas["components"]}


def _samples(schema, n=20):
    gen = JSONSchemaGenerator(schema)
    out = []
    for seed in range(n):
        random.seed(seed)
        Faker.seed(seed)
        out.append(gen.generate())
    return out


AMBIGUOUS = {"id": "1", "@type": "ThingRef"}


@pytest.mark.parametrize("form", ["from_oas", "from_raw_data", "raw_dict"])
def test_generated_samples_of_overlapping_branches_validate(form):
    oas = _ref_or_value()
    schema = Schema.from_oas(oas, "ThingRefOrValue")
    target = {
        "from_oas": schema,
        "from_raw_data": Schema.from_raw_data(
            oas, "file:///oas.yaml#/components/schemas/ThingRefOrValue"
        ),
        "raw_dict": _raw(oas),
    }[form]
    samples = _samples(schema)

    plain = Draft202012Validator(_raw(oas))
    assert not all(plain.is_valid(s) for s in samples)

    validator = discriminator_validator(target)
    for sample in samples:
        assert not list(validator.iter_errors(sample)), sample


def test_the_named_branch_is_enforced():
    validator = discriminator_validator(_raw(_ref_or_value()))
    errors = list(validator.iter_errors({"@type": "ThingRef"}))
    assert [e.message for e in errors] == ["'id' is a required property"]
    assert list(errors[0].absolute_schema_path)[-3:] == [
        "oneOf",
        0,
        "required",
    ]


def test_implicit_mapping_uses_the_schema_name():
    validator = discriminator_validator(_raw(_ref_or_value(mapping=False)))
    assert validator.is_valid(AMBIGUOUS)
    assert not validator.is_valid({"@type": "ThingRef"})


def test_one_value_naming_several_branches_keeps_the_oneof_rule():
    branch = {"$ref": REF + "ThingRef"}
    oas = _ref_or_value()
    oas["components"]["schemas"]["ThingRefOrValue"]["oneOf"] = [branch, branch]
    validator = discriminator_validator(_raw(oas))
    errors = list(validator.iter_errors(AMBIGUOUS))
    assert len(errors) == 1
    assert "is valid under each of" in errors[0].message


@pytest.mark.parametrize(
    "sample",
    [
        {"id": "1", "@type": "Unknown"},
        {"id": "1"},
        {"id": "1", "@type": 7},
        "not an object",
    ],
    ids=["unknown-value", "missing-property", "non-string", "non-object"],
)
def test_falls_back_to_plain_oneof(sample):
    raw = _raw(_ref_or_value())
    expected = [
        e.message for e in Draft202012Validator(raw).iter_errors(sample)
    ]
    assert expected
    actual = discriminator_validator(raw).iter_errors(sample)
    assert [e.message for e in actual] == expected


def test_oneof_without_a_discriminator_is_unchanged():
    oas = _ref_or_value()
    del oas["components"]["schemas"]["ThingRefOrValue"]["discriminator"]
    errors = list(discriminator_validator(_raw(oas)).iter_errors(AMBIGUOUS))
    assert len(errors) == 1
    assert "is valid under each of" in errors[0].message


def test_nested_union_in_array_items():
    oas = _ref_or_value()
    oas["components"]["schemas"]["Order"] = {
        "type": "object",
        "properties": {
            "things": {
                "type": "array",
                "items": {"$ref": REF + "ThingRefOrValue"},
            }
        },
    }
    validator = discriminator_validator(Schema.from_oas(oas, "Order"))
    assert validator.is_valid({"things": [AMBIGUOUS]})
    assert not validator.is_valid({"things": [{"@type": "ThingRef"}]})


def _recursive():
    oas = _ref_or_value()
    schemas = oas["components"]["schemas"]
    schemas["Node"] = {
        "type": "object",
        "properties": {
            "thing": {"$ref": REF + "ThingRefOrValue"},
            "child": {"$ref": REF + "Node"},
        },
    }
    return oas


def test_recursive_schema_is_validated_from_its_document():
    validator = discriminator_validator(Schema.from_oas(_recursive(), "Node"))
    assert validator.is_valid({"child": {"thing": AMBIGUOUS}})
    assert not validator.is_valid({"child": {"thing": {"@type": "ThingRef"}}})


def _recursive_defs():
    """A recursive JSON Schema document with keywords of its own at the
    top level, so it cannot be re-rooted at the recursive definition."""
    ref = "#/$defs/"
    schemas = _ref_or_value()["components"]["schemas"]
    defs = {name: schemas[name] for name in ("ThingRef", "Thing")}
    defs["Node"] = {
        "type": "object",
        "properties": {
            "thing": {
                "oneOf": [{"$ref": ref + "ThingRef"}, {"$ref": ref + "Thing"}],
                "discriminator": {"propertyName": "@type"},
            },
            "child": {"$ref": ref + "Node"},
        },
    }
    document = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "things",
        "$defs": defs,
    }
    return Schema.from_raw_data(document, "file:///things.json#/$defs/Node")


def test_recursive_schema_with_a_document_that_cannot_be_the_root():
    validator = discriminator_validator(_recursive_defs())
    assert validator.is_valid({"child": {"thing": AMBIGUOUS}})
    assert not validator.is_valid({"child": {"thing": {"@type": "ThingRef"}}})


def test_self_containing_schema_without_a_document():
    data = {"type": "object", "properties": {"n": {"type": "integer"}}}
    data["properties"]["self"] = data
    validator = discriminator_validator(Schema.model_construct(data=data))
    assert validator.is_valid({"self": {"n": 1}})
    assert not validator.is_valid({"self": {"n": "x"}})


@pytest.mark.parametrize("extra, valid", [({}, True), ({"extra": "x"}, False)])
def test_unevaluated_properties_count_only_the_named_branch(extra, valid):
    oas = _ref_or_value()
    union = oas["components"]["schemas"]["ThingRefOrValue"]
    union["unevaluatedProperties"] = False
    validator = discriminator_validator(_raw(oas))
    assert validator.is_valid({**AMBIGUOUS, **extra}) is valid


@pytest.mark.parametrize("form", ["raw_dict", "from_oas"])
def test_a_mapping_key_beats_another_branchs_schema_name(form):
    oas = _oas(
        Dog={"type": "object", "properties": {"bark": STRING}},
        DogV2={"type": "object", "required": ["volume"]},
        Pet={
            "oneOf": [{"$ref": REF + "Dog"}, {"$ref": REF + "DogV2"}],
            "discriminator": {
                "propertyName": "kind",
                "mapping": {"Dog": REF + "DogV2"},
            },
        },
    )
    target = (
        _raw(oas, "Pet") if form == "raw_dict" else Schema.from_oas(oas, "Pet")
    )
    validator = discriminator_validator(target)
    assert validator.is_valid({"kind": "Dog", "volume": 3, "bark": 1})
    errors = list(validator.iter_errors({"kind": "Dog", "bark": "x"}))
    assert [e.message for e in errors] == ["'volume' is a required property"]


def test_custom_format_checker_is_used():
    checker = Draft202012Validator.FORMAT_CHECKER
    validator = discriminator_validator(
        {"type": "string"}, format_checker=checker
    )
    assert isinstance(validator, DiscriminatorValidator)
    assert validator.format_checker is checker


def test_formats_are_checked_by_default():
    validator = discriminator_validator({"type": "string", "format": "ipv4"})
    assert not validator.is_valid("nope")


class TestValidateBreaks:
    scenario = BreakScenario(
        name="no-id",
        rules=[BreakRule(path="id", kind=BreakKind.REMOVE_REQUIRED)],
    )
    broken = {"@type": "ThingRef"}

    def schema(self):
        return Schema.from_oas(_ref_or_value(), "ThingRefOrValue")

    def test_default_stays_plain_oneof(self):
        [result] = validate_breaks(self.schema(), self.broken, self.scenario)
        assert not result.matched

    def test_opt_in_sees_the_break_in_the_named_branch(self):
        [result] = validate_breaks(
            self.schema(), self.broken, self.scenario, discriminator=True
        )
        assert result.matched
        assert [e.validator for e in result.matched_errors] == ["required"]


DIALECT = "https://json-schema.org/draft/2020-12/schema"


class TestDialectInSubschema:
    """jsonschema picks the validator class again for a subschema that
    names its dialect: the discriminator must survive that."""

    good = AMBIGUOUS
    broken = {"@type": "ThingRef"}

    def test_on_a_component(self):
        oas = _ref_or_value()
        schemas = oas["components"]["schemas"]
        schemas["ThingRefOrValue"]["$schema"] = DIALECT
        schemas["Order"] = {
            "type": "object",
            "properties": {"thing": {"$ref": REF + "ThingRefOrValue"}},
        }
        validator = discriminator_validator(Schema.from_oas(oas, "Order"))
        assert validator.is_valid({"thing": self.good})
        assert not validator.is_valid({"thing": self.broken})

    def test_on_a_root_that_refers_to_itself(self):
        schemas = _ref_or_value()["components"]["schemas"]
        ref = "#/$defs/"
        validator = discriminator_validator(
            {
                "$schema": DIALECT,
                "$defs": {n: schemas[n] for n in ("ThingRef", "Thing")},
                "properties": {
                    "thing": {
                        "oneOf": [
                            {"$ref": ref + "ThingRef"},
                            {"$ref": ref + "Thing"},
                        ],
                        "discriminator": {"propertyName": "@type"},
                    },
                    "child": {"$ref": "#"},
                },
            }
        )
        assert validator.is_valid({"child": {"thing": self.good}})
        assert not validator.is_valid({"child": {"thing": self.broken}})

    def test_another_dialect_is_left_to_jsonschema(self):
        validator = discriminator_validator({})
        draft7 = {"$schema": "http://json-schema.org/draft-07/schema#"}
        evolved = validator.evolve(schema=draft7)
        assert not isinstance(evolved, DiscriminatorValidator)


@pytest.mark.parametrize(
    "extra, valid", [({"id": "1"}, True), ({}, False)], ids=["ok", "no-id"]
)
def test_inline_branch_named_by_title(extra, valid):
    schemas = _ref_or_value()["components"]["schemas"]
    validator = discriminator_validator(
        {
            "oneOf": [
                {"title": "ThingRef", **schemas["ThingRef"]},
                {"title": "Thing", **schemas["Thing"]},
            ],
            "discriminator": {
                "propertyName": "@type",
                "mapping": {
                    "ThingRef": REF + "ThingRef",
                    "Thing": REF + "Thing",
                },
            },
        }
    )
    assert validator.is_valid({"@type": "ThingRef", **extra}) is valid


@pytest.mark.parametrize("key", ["ref", "reference"])
def test_several_mapping_keys_for_one_branch(key):
    oas = _ref_or_value()
    union = oas["components"]["schemas"]["ThingRefOrValue"]
    union["discriminator"]["mapping"] = {
        "ref": REF + "ThingRef",
        "reference": REF + "ThingRef",
    }
    validator = discriminator_validator(_raw(oas))
    assert validator.is_valid({"id": "1", "@type": key})
    assert not validator.is_valid({"@type": key})


def test_a_referenced_branch_beats_a_branch_titled_like_it():
    oas = _oas(
        DogV2={"type": "object", "required": ["volume"]},
        Pet={
            "oneOf": [
                {"$ref": REF + "DogV2"},
                {"title": "DogV2", "type": "object"},
            ],
            "discriminator": {
                "propertyName": "kind",
                "mapping": {"dog": REF + "DogV2"},
            },
        },
    )
    validator = discriminator_validator(_raw(oas, "Pet"))
    assert validator.is_valid({"kind": "dog", "volume": 3})
    assert not validator.is_valid({"kind": "dog"})


def test_the_validator_class_has_its_own_name():
    assert DiscriminatorValidator.__name__ == "DiscriminatorValidator"
    assert DiscriminatorValidator.__qualname__ == "DiscriminatorValidator"
    assert (
        DiscriminatorValidator.__module__ == "json_sample_generator.validation"
    )
