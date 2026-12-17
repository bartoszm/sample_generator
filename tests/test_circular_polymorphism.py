"""Circular OpenAPI polymorphism (issue #31): the parent lists its
subtypes in a ``oneOf``/``anyOf`` and each subtype is ``allOf`` the parent.
A subtype inherits the parent without the list that names it."""

from __future__ import annotations

import random

import pytest
from faker import Faker

from json_sample_generator import JSONSchemaGenerator
from json_sample_generator.helpers.allof_handler import allof_merge
from json_sample_generator.models import Schema
from json_sample_generator.scenario_enum import collect_variant_sites


def _ref(name):
    return {"$ref": f"#/components/schemas/{name}"}


def _child(parent, flag):
    return {
        "allOf": [
            _ref(parent),
            {
                "type": "object",
                "required": [flag],
                "properties": {flag: {"type": "boolean"}},
            },
        ]
    }


def _parent(kind="oneOf"):
    return {
        "type": "object",
        "required": ["petType"],
        "properties": {"petType": {"type": "string"}},
        "discriminator": {"propertyName": "petType"},
        kind: [_ref("Dog"), _ref("Cat")],
    }


def _doc(kind="oneOf", **schemas):
    return {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {},
        "components": {
            "schemas": {
                "Pet": _parent(kind),
                "Dog": _child("Pet", "bark"),
                "Cat": _child("Pet", "meow"),
                **schemas,
            }
        },
    }


def _three_levels():
    return _doc(
        Animal={
            "type": "object",
            "required": ["petType"],
            "properties": {"petType": {"type": "string"}},
            "discriminator": {"propertyName": "petType"},
            "oneOf": [_ref("Pet")],
        },
        Pet={"allOf": [_ref("Animal")], "oneOf": [_ref("Dog"), _ref("Cat")]},
    )


def _from_oas(doc, name):
    return Schema.from_oas(doc, name)


def _from_raw_data(doc, name):
    return Schema.from_raw_data(
        doc, f"file:///doc.json#/components/schemas/{name}"
    )


def _shapes(schema, n=40):
    """The distinct ``(petType, property names)`` of *n* seeded samples."""
    gen = JSONSchemaGenerator(schema)
    shapes = set()
    for seed in range(n):
        random.seed(seed)
        Faker.seed(seed)
        sample = gen.generate()
        shapes.add((sample["petType"], frozenset(sample)))
    return shapes


DOG = ("Dog", frozenset({"petType", "bark"}))
CAT = ("Cat", frozenset({"petType", "meow"}))


@pytest.mark.parametrize("load", [_from_oas, _from_raw_data])
@pytest.mark.parametrize(
    "name, expected", [("Pet", {DOG, CAT}), ("Dog", {DOG}), ("Cat", {CAT})]
)
def test_parent_and_subtypes(load, name, expected):
    assert _shapes(load(_doc(), name)) == expected


@pytest.mark.parametrize(
    "name, expected", [("Pet", {DOG, CAT}), ("Dog", {DOG})]
)
def test_any_of_parent(name, expected):
    assert _shapes(_from_oas(_doc("anyOf"), name)) == expected


def test_parent_as_a_property():
    holder = {
        "type": "object",
        "required": ["pet"],
        "properties": {"pet": _ref("Pet")},
    }
    gen = JSONSchemaGenerator(_from_oas(_doc(Holder=holder), "Holder"))
    shapes = set()
    for seed in range(40):
        random.seed(seed)
        pet = gen.generate()["pet"]
        shapes.add((pet["petType"], frozenset(pet)))
    assert shapes == {DOG, CAT}


def test_grandchild():
    doc = _doc(Puppy=_child("Dog", "cute"))
    assert _shapes(_from_oas(doc, "Puppy")) == {
        ("Puppy", frozenset({"petType", "bark", "cute"}))
    }


def test_diamond():
    doc = _doc(Puppy={"allOf": [_ref("Pet"), _ref("Dog")]})
    assert _shapes(_from_oas(doc, "Puppy")) == {
        ("Puppy", frozenset({"petType", "bark"}))
    }


@pytest.mark.parametrize(
    "name, expected",
    [("Animal", {DOG, CAT}), ("Pet", {DOG, CAT}), ("Dog", {DOG})],
)
def test_three_levels(name, expected):
    assert _shapes(_from_oas(_three_levels(), name)) == expected


def test_variant_sites_of_the_parent():
    sites = collect_variant_sites(_from_oas(_doc(), "Pet"))
    assert [(s.path, s.kind, s.names) for s in sites] == [
        ("", "oneOf", ("Dog", "Cat"))
    ]


def test_a_subtype_has_no_variant_sites():
    assert collect_variant_sites(_from_oas(_doc(), "Dog")) == []


def test_inherited_one_of_that_does_not_point_back_is_kept():
    branches = [{"required": ["a"]}, {"required": ["b"]}]
    parent = {"type": "object", "oneOf": branches}
    merged = allof_merge({"allOf": [parent, {"required": ["c"]}]})
    assert merged["oneOf"] == branches
