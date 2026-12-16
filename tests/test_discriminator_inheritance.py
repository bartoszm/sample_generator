"""A discriminator on an ``allOf`` parent (OpenAPI 3.0 inheritance, no
``oneOf``) names the schema being generated (issue #26), and the smaller
naming fixes that come with it."""

from __future__ import annotations

import random
import warnings

import pytest
from faker import Faker

from json_sample_generator import JSONSchemaGenerator
from json_sample_generator.helpers.discriminator import refers_to
from json_sample_generator.models import Scenario, Schema


def _doc(**schemas):
    return {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {},
        "components": {"schemas": schemas},
    }


def _pet(**disc):
    return {
        "type": "object",
        "required": ["petType"],
        "properties": {
            "petType": {"type": "string"},
            "name": {"type": "string"},
        },
        "discriminator": {"propertyName": "petType", **disc},
    }


def _child(parent, flag):
    return {
        "allOf": [
            {"$ref": f"#/components/schemas/{parent}"},
            {
                "type": "object",
                "required": [flag],
                "properties": {flag: {"type": "boolean"}},
            },
        ]
    }


def _samples(schema, n=10, scenario=None):
    gen = JSONSchemaGenerator(schema)
    out = []
    for seed in range(n):
        random.seed(seed)
        Faker.seed(seed)
        out.append(gen.generate(scenario))
    return out


def _flagged(flag):
    """A plain object with ``petType`` and a required boolean *flag*."""
    return {
        "type": "object",
        "required": ["petType", flag],
        "properties": {
            "petType": {"type": "string"},
            flag: {"type": "boolean"},
        },
    }


def _union(**disc):
    return {
        "oneOf": [
            {"$ref": "#/components/schemas/Dog"},
            {"$ref": "#/components/schemas/Cat"},
        ],
        "discriminator": {"propertyName": "petType", **disc},
    }


# --- bare-filename mapping values ------------------------------------------


@pytest.mark.parametrize(
    "target,branch,expected",
    [
        ("Dog.yaml", {"x-schema-name": "Dog"}, True),
        ("Dog.yml", {"$ref": "#/components/schemas/Dog"}, True),
        ("Dog.json", {"x-schema-name": "Dog"}, True),
        ("Cat.yaml", {"x-schema-name": "Dog"}, False),
        ("Dog.txt", {"x-schema-name": "Dog"}, False),
        ("dir/Dog.yaml", {"x-schema-name": "Dog"}, False),
        ("Dog", {"x-schema-name": "Dog"}, True),
    ],
)
def test_refers_to_bare_filename(target, branch, expected):
    assert refers_to(target, branch) is expected


def test_oneof_mapping_bare_filename():
    doc = _doc(
        Dog=_flagged("bark"),
        Cat=_flagged("meow"),
        Root=_union(mapping={"dg": "Dog.yaml"}),
    )
    out = _samples(Schema.from_oas(doc, "Root"))
    assert {s["petType"] for s in out if "bark" in s} == {"dg"}
    assert {s["petType"] for s in out if "meow" in s} == {"Cat"}


# --- a name the property's schema rejects ----------------------------------

UUID = {"type": "string", "format": "uuid"}
REJECTED = "does not match the property's schema"


def _uuid_dog_union():
    dog = _flagged("bark")
    dog["properties"]["petType"] = UUID
    return _doc(Dog=dog, Cat=_flagged("meow"), Root=_union())


def test_rejected_name_warns_oneof():
    doc = _uuid_dog_union()
    with pytest.warns(UserWarning, match=REJECTED):
        out = _samples(Schema.from_oas(doc, "Root"))
    assert all(s["petType"] != "Dog" for s in out if "bark" in s)


def test_valid_name_does_not_warn():
    doc = _doc(Dog=_flagged("bark"), Cat=_flagged("meow"), Root=_union())
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = _samples(Schema.from_oas(doc, "Root"))
    assert {s["petType"] for s in out if "bark" in s} == {"Dog"}


def test_scenario_set_property_does_not_warn():
    doc = _uuid_dog_union()
    scenario = Scenario(name="t", overrides={"petType": "x"})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = _samples(Schema.from_oas(doc, "Root"), scenario=scenario)
    assert {s["petType"] for s in out} == {"x"}
