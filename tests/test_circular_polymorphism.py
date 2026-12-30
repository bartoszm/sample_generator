"""Circular OpenAPI polymorphism (issue #31): the parent lists its
subtypes in a ``oneOf``/``anyOf`` and each subtype is ``allOf`` the parent.
A subtype inherits the parent without the list that names it."""

from __future__ import annotations

import random

import pytest
from faker import Faker

from json_sample_generator import (
    BreakKind,
    BreakRule,
    BreakScenario,
    JSONSchemaGenerator,
    apply_break_scenario,
    collect_break_sites,
    discriminator_validator,
    enumerate_break_scenarios,
    validate_breaks,
)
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


@pytest.mark.parametrize(
    "name, paths",
    [
        ("Pet", {"", "petType", "bark", "meow"}),
        ("Dog", {"", "petType", "bark"}),
    ],
)
def test_break_sites(name, paths):
    sites = collect_break_sites(_from_oas(_doc(), name))
    assert {s.path for s in sites} == paths


@pytest.mark.parametrize("name", ["Pet", "Dog"])
def test_breaker_smoke(name):
    # Not a regression test: it is generating these samples that
    # recursed, the breaker did not.
    schema = _from_oas(_doc(), name)
    sample = {"petType": "Dog", "bark": True}
    broken = [
        apply_break_scenario(schema, sample, scenario)
        for scenario in enumerate_break_scenarios(schema)
    ]
    assert any(b != sample for b in broken)


def _flag(name):
    return {
        "type": "object",
        "required": [name],
        "properties": {name: {"type": "boolean"}},
    }


def _key_sets(schema, n=40):
    """The distinct sets of property names of *n* seeded samples."""
    gen = JSONSchemaGenerator(schema)
    out = set()
    for seed in range(n):
        random.seed(seed)
        Faker.seed(seed)
        out.add(frozenset(gen.generate()))
    return out


def test_one_of_with_a_merged_branch_that_is_not_a_subtype_is_kept():
    # A property re-declared as a refinement of one branch: Product is
    # merged, but it does not extend RefOrValue, so there is no cycle.
    doc = _doc(
        RefOrValue={"type": "object", "oneOf": [_ref("Product"), _ref("Ref")]},
        Product=_flag("name"),
        Ref=_flag("id"),
        OrderProduct=_child("Product", "config"),
        Item={
            "type": "object",
            "required": ["product"],
            "properties": {"product": _ref("RefOrValue")},
        },
        OrderItem={
            "allOf": [
                _ref("Item"),
                {"properties": {"product": _ref("OrderProduct")}},
            ]
        },
    )
    sites = collect_variant_sites(_from_oas(doc, "OrderItem"))
    assert [(s.path, s.kind, s.count) for s in sites] == [
        ("product", "oneOf", 2)
    ]


def test_a_branch_that_only_shares_its_name_is_not_a_subtype():
    doc = {
        "$defs": {
            "Base": {
                "type": "object",
                "oneOf": [
                    {"$ref": "#/definitions/Dog"},
                    {"$ref": "#/definitions/Cat"},
                ],
            },
            "Dog": {"allOf": [{"$ref": "#/$defs/Base"}, _flag("x")]},
        },
        "definitions": {"Dog": _flag("d"), "Cat": _flag("c")},
    }
    schema = Schema.from_raw_data(doc, "file:///a.json#/$defs/Dog")
    assert _key_sets(schema) == {frozenset("dx"), frozenset("cx")}


def test_own_one_of_is_kept_when_reached_as_a_branch():
    doc = _doc(
        A=_flag("a"),
        B=_flag("b"),
        X={"allOf": [_ref("A")], "oneOf": [_ref("A"), _ref("B")]},
        Holder={"type": "object", "oneOf": [_ref("X")]},
    )
    expected = {frozenset("a"), frozenset("ab")}
    assert _key_sets(_from_oas(doc, "X")) == expected
    assert _key_sets(_from_oas(doc, "Holder")) == expected


@pytest.mark.parametrize("as_property", [False, True])
def test_parent_lists_its_subtypes_in_inline_wrappers(as_property):
    def wrapped(name, flag):
        return {"allOf": [_ref(name), {"required": [flag]}]}

    doc = _doc(
        Holder={
            "type": "object",
            "required": ["dog"],
            "properties": {"dog": _ref("Dog")},
        },
    )
    doc["components"]["schemas"]["Pet"]["oneOf"] = [
        wrapped("Dog", "bark"),
        wrapped("Cat", "meow"),
    ]
    gen = JSONSchemaGenerator(
        _from_oas(doc, "Holder" if as_property else "Dog")
    )
    for seed in range(40):
        random.seed(seed)
        sample = gen.generate()
        dog = sample["dog"] if as_property else sample
        assert set(dog) == {"petType", "bark"}


@pytest.mark.parametrize("as_property", [False, True])
def test_an_inline_wrapper_keeps_the_constraint_it_adds(as_property):
    size = {"properties": {"size": {"enum": ["S"]}}}
    doc = _doc(
        Pet={
            "type": "object",
            "oneOf": [{"allOf": [_ref("Dog"), size]}],
        },
        Dog={
            "allOf": [
                _ref("Pet"),
                {
                    "type": "object",
                    "required": ["size"],
                    "properties": {"size": {"type": "string"}},
                },
            ]
        },
        Holder={
            "type": "object",
            "required": ["dog"],
            "properties": {"dog": _ref("Dog")},
        },
    )
    gen = JSONSchemaGenerator(
        _from_oas(doc, "Holder" if as_property else "Dog")
    )
    for seed in range(20):
        random.seed(seed)
        Faker.seed(seed)
        sample = gen.generate()
        dog = sample["dog"] if as_property else sample
        assert dog == {"size": "S"}


@pytest.mark.parametrize("load", [_from_oas, _from_raw_data])
@pytest.mark.parametrize("root", ["Pet", "Dog"])
def test_validate_circular_polymorphism(load, root):
    schema = load(_doc(), root)
    validator = discriminator_validator(schema)
    assert validator.is_valid({"petType": "Dog", "bark": True})
    errors = list(validator.iter_errors({"petType": "Dog", "bark": "no"}))
    assert [list(e.path) for e in errors] == [["bark"]]
    assert not validator.is_valid({"bark": True})
    assert not validator.is_valid({"petType": "Dog", "meow": True})


def test_validate_breaks_circular_polymorphism():
    scenario = BreakScenario(
        name="no-bark",
        rules=[BreakRule(path="bark", kind=BreakKind.REMOVE_REQUIRED)],
    )
    failures = validate_breaks(
        _from_oas(_doc(), "Pet"),
        {"petType": "Dog"},
        scenario,
        discriminator=True,
    )
    assert failures[0].matched


def test_nested_pet_still_selects_its_own_branch():
    doc = _doc()
    doc["components"]["schemas"]["Pet"]["properties"]["friend"] = _ref("Pet")
    validator = discriminator_validator(_from_oas(doc, "Dog"))
    dog = {"petType": "Dog", "bark": True}
    assert validator.is_valid(
        {**dog, "friend": {"petType": "Cat", "meow": True}}
    )
    assert not validator.is_valid(
        {**dog, "friend": {"petType": "Cat", "bark": True}}
    )
