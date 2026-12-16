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


# --- inheritance: the discriminator names the schema generated -------------


def _pets(**pet_disc):
    return _doc(
        Pet=_pet(**pet_disc),
        Dog=_child("Pet", "bark"),
        Cat=_child("Pet", "meow"),
    )


def _types(out):
    return {s["petType"] for s in out}


def _ref(name):
    return {"$ref": f"#/components/schemas/{name}"}


def _hand_built(doc, **root):
    """A ``Schema(data=...)`` whose root holds the components and *root*,
    so its ``$ref``s stay references."""
    return Schema(data={**doc, **root}, base_uri="file:///oas.json")


def test_child_named_after_itself():
    out = _samples(Schema.from_oas(_pets(), "Dog"))
    assert _types(out) == {"Dog"}


def test_child_named_by_mapping_key():
    doc = _pets(mapping={"dg": "#/components/schemas/Dog"})
    assert _types(_samples(Schema.from_oas(doc, "Dog"))) == {"dg"}


def test_child_bare_filename_mapping():
    doc = _pets(mapping={"dg": "Dog.yaml"})
    assert _types(_samples(Schema.from_oas(doc, "Dog"))) == {"dg"}


def test_parent_alone_named_after_itself():
    assert _types(_samples(Schema.from_oas(_pets(), "Pet"))) == {"Pet"}


def test_multi_level_named_after_generated():
    doc = _pets()
    doc["components"]["schemas"]["Puppy"] = _child("Dog", "small")
    out = _samples(Schema.from_oas(doc, "Puppy"))
    assert _types(out) == {"Puppy"}
    assert all(s["bark"] in (True, False) for s in out)


def test_tmf_layout_own_discriminator():
    disc = {
        "propertyName": "@type",
        "mapping": {
            "Product": "#/components/schemas/Product",
            "ProductBundle": "#/components/schemas/ProductBundle",
        },
    }
    doc = _doc(
        Entity={
            "type": "object",
            "required": ["@type"],
            "properties": {"@type": {"type": "string"}},
        },
        Product={
            "allOf": [
                _ref("Entity"),
                {"type": "object", "properties": {"name": {"type": "string"}}},
            ],
            "discriminator": disc,
        },
        ProductBundle={
            "allOf": [
                _ref("Product"),
                {
                    "type": "object",
                    "properties": {"size": {"type": "integer"}},
                },
            ],
            "discriminator": disc,
        },
    )
    for name in ("Product", "ProductBundle"):
        out = _samples(Schema.from_oas(doc, name))
        assert {s["@type"] for s in out} == {name}


def test_from_raw_data_fragment():
    schema = Schema.from_raw_data(
        _pets(), "file:///oas.json#/components/schemas/Dog"
    )
    assert _types(_samples(schema)) == {"Dog"}


def test_hand_built_refs_property_and_items():
    schema = _hand_built(
        _pets(),
        type="object",
        required=["pet", "pets"],
        properties={
            "pet": _ref("Dog"),
            "pets": {"type": "array", "minItems": 2, "items": _ref("Dog")},
        },
    )
    for s in _samples(schema):
        assert s["pet"]["petType"] == "Dog"
        assert {p["petType"] for p in s["pets"]} == {"Dog"}


def test_hand_built_root_not_named():
    schema = Schema(data=_pet(), base_uri="file:///pet.json")
    assert "Pet" not in _types(_samples(schema))


def test_outer_oneof_name_wins():
    doc = _pets()
    doc["components"]["schemas"]["Root"] = _union(
        mapping={
            "dg": "#/components/schemas/Dog",
            "ct": "#/components/schemas/Cat",
        }
    )
    out = _samples(Schema.from_oas(doc, "Root"), n=20)
    assert {s["petType"] for s in out if "bark" in s} == {"dg"}
    assert {s["petType"] for s in out if "meow" in s} == {"ct"}


def test_oneof_without_discriminator_names_branch():
    doc = _pets()
    doc["components"]["schemas"]["Root"] = {
        "oneOf": [_ref("Dog"), _ref("Cat")]
    }
    out = _samples(Schema.from_oas(doc, "Root"), n=20)
    assert {s["petType"] for s in out if "bark" in s} == {"Dog"}
    assert {s["petType"] for s in out if "meow" in s} == {"Cat"}


def test_union_ref_names_concrete_branch():
    doc = _pets()
    doc["components"]["schemas"]["PetUnion"] = {
        "oneOf": [_ref("Dog"), _ref("Cat")]
    }
    schema = _hand_built(
        doc,
        type="object",
        required=["pet"],
        properties={"pet": _ref("PetUnion")},
    )
    for s in _samples(schema, n=20):
        pet = s["pet"]
        assert pet["petType"] == ("Dog" if "bark" in pet else "Cat")


def test_recursive_parent_named():
    doc = _pets()
    pet = doc["components"]["schemas"]["Pet"]
    pet["properties"]["friends"] = {
        "type": "array",
        "minItems": 1,
        "items": _ref("Pet"),
    }
    out = _samples(Schema.from_oas(doc, "Dog"))
    assert _types(out) == {"Dog"}
    friends = [f for s in out for f in s.get("friends", [])]
    assert friends and {f["petType"] for f in friends} == {"Pet"}


def test_inline_child_not_named():
    inline = {
        "allOf": [
            _ref("Pet"),
            {"type": "object", "properties": {"bark": {"type": "boolean"}}},
        ]
    }
    schema = _hand_built(
        _pets(), type="object", required=["pet"], properties={"pet": inline}
    )
    assert "Pet" not in {s["pet"]["petType"] for s in _samples(schema)}


def test_branch_const_kept():
    doc = _pets()
    doc["components"]["schemas"]["Dog"]["allOf"][1]["properties"][
        "petType"
    ] = {"const": "doggo"}
    assert _types(_samples(Schema.from_oas(doc, "Dog"))) == {"doggo"}


def test_parent_enum_kept():
    doc = _pets()
    doc["components"]["schemas"]["Pet"]["properties"]["petType"] = {
        "type": "string",
        "enum": ["dog", "cat"],
    }
    assert _types(_samples(Schema.from_oas(doc, "Dog"))) <= {"dog", "cat"}


def test_override_kept():
    scenario = Scenario(name="o", overrides={"petType": "x"})
    out = _samples(Schema.from_oas(_pets(), "Dog"), scenario=scenario)
    assert _types(out) == {"x"}


def test_default_data_kept():
    # default_data reaches only a root with its own top-level properties
    # (an allOf root drops it, as before), so the parent is the root here.
    scenario = Scenario(name="d", default_data={"petType": "y"})
    out = _samples(Schema.from_oas(_pets(), "Pet"), scenario=scenario)
    assert _types(out) == {"y"}


def test_override_reads_name():
    scenario = Scenario(
        name="r", overrides={"name": lambda ctx: ctx["petType"] + "-1"}
    )
    out = _samples(Schema.from_oas(_pets(), "Dog"), scenario=scenario)
    assert {s["name"] for s in out} == {"Dog-1"}


def test_scenario_only_not_added():
    scenario = Scenario(name="s", scenario_only=True, overrides={"bark": True})
    for s in _samples(Schema.from_oas(_pets(), "Dog"), scenario=scenario):
        assert "petType" not in s


def test_minimal_mode_required_named():
    scenario = Scenario(name="m", minimal_mode=True)
    out = _samples(Schema.from_oas(_pets(), "Dog"), scenario=scenario)
    assert _types(out) == {"Dog"}


def test_optional_property_not_added_in_minimal_mode():
    doc = _pets()
    doc["components"]["schemas"]["Pet"]["required"] = []
    scenario = Scenario(name="m", minimal_mode=True)
    for s in _samples(Schema.from_oas(doc, "Dog"), scenario=scenario):
        assert "petType" not in s


def test_rejected_name_warns_inheritance():
    doc = _pets()
    doc["components"]["schemas"]["Pet"]["properties"]["petType"] = UUID
    with pytest.warns(UserWarning, match=REJECTED):
        out = _samples(Schema.from_oas(doc, "Dog"))
    assert "Dog" not in _types(out)


# --- review fixes -----------------------------------------------------------


def test_inheritance_valid_name_does_not_warn():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = _samples(Schema.from_oas(_pets(), "Dog"))
    assert _types(out) == {"Dog"}


def test_no_warning_for_a_property_not_generated():
    doc = _pets()
    pet = doc["components"]["schemas"]["Pet"]
    pet["required"] = []
    pet["properties"]["petType"] = UUID
    scenario = Scenario(name="m", minimal_mode=True)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = _samples(Schema.from_oas(doc, "Dog"), scenario=scenario)
    assert all("petType" not in s for s in out)


def test_rejected_name_warns_once_per_object():
    doc = _pets()
    doc["components"]["schemas"]["Pet"]["properties"]["petType"] = {
        "type": "string",
        "pattern": "^[a-z]+$",
    }
    doc["components"]["schemas"]["Root"] = _union()
    gen = JSONSchemaGenerator(Schema.from_oas(doc, "Root"))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        gen.generate()
    assert len([w for w in caught if REJECTED in str(w.message)]) == 1


@pytest.mark.parametrize("kind", ["oneOf", "anyOf"])
def test_child_with_inline_variants_named(kind):
    doc = _pets()
    doc["components"]["schemas"]["Dog"] = {
        "allOf": [
            _ref("Pet"),
            {
                "type": "object",
                "properties": {
                    "a": {"type": "string"},
                    "b": {"type": "string"},
                },
                kind: [{"required": ["a"]}, {"required": ["b"]}],
            },
        ]
    }
    assert _types(_samples(Schema.from_oas(doc, "Dog"), n=20)) == {"Dog"}


def test_discriminator_name_reads_the_branch_once(monkeypatch):
    # TMF-style mappings list every subtype: the branch is read once, not
    # once per mapping key.
    import json_sample_generator.helpers.discriminator as disc_mod

    calls = []
    unwrap = disc_mod._unwrap

    def counting(branch):
        calls.append(branch)
        return unwrap(branch)

    monkeypatch.setattr(disc_mod, "_unwrap", counting)
    mapping = {f"T{i}": f"#/components/schemas/T{i}" for i in range(150)}
    mapping["Dog"] = "#/components/schemas/Dog"
    parent = {"discriminator": {"propertyName": "@type", "mapping": mapping}}
    named = disc_mod.discriminator_name(parent, {"x-schema-name": "Dog"})
    assert named == ("@type", "Dog")
    assert len(calls) <= 2


# --- PR #27 review ----------------------------------------------------------


def _inline_variant_child(parent, kind="oneOf"):
    return {
        "allOf": [
            _ref(parent),
            {
                "type": "object",
                "properties": {
                    "a": {"type": "string"},
                    "b": {"type": "string"},
                },
                kind: [{"required": ["a"]}, {"required": ["b"]}],
            },
        ]
    }


def test_inline_variant_child_keeps_outer_mapping_key():
    doc = _pets()
    schemas = doc["components"]["schemas"]
    schemas["Dog"] = _inline_variant_child("Pet")
    schemas["Root"] = _union(
        mapping={
            "dg": "#/components/schemas/Dog",
            "ct": "#/components/schemas/Cat",
        }
    )
    out = _samples(Schema.from_oas(doc, "Root"), n=30)
    dogs = [s for s in out if "meow" not in s]
    assert dogs and {s["petType"] for s in dogs} == {"dg"}
    assert {s["petType"] for s in out if "meow" in s} == {"ct"}


def test_union_of_inline_branches_named_after_itself():
    branch = {
        "type": "object",
        "required": ["petType", "a"],
        "properties": {"petType": {"type": "string"}, "a": {"type": "string"}},
    }
    doc = _doc(
        Pet={
            "discriminator": {"propertyName": "petType"},
            "oneOf": [branch, {**branch, "required": ["petType"]}],
        }
    )
    assert _types(_samples(Schema.from_oas(doc, "Pet"))) == {"Pet"}


def test_hand_built_root_named_by_fragment():
    schema = Schema(
        data=_pet(), base_uri="file:///oas.json#/components/schemas/Pet"
    )
    assert _types(_samples(schema)) == {"Pet"}


def test_title_fallback_reads_bare_filename():
    from json_sample_generator.helpers.discriminator import (
        discriminator_name,
    )

    parent = {
        "discriminator": {
            "propertyName": "petType",
            "mapping": {"dg": "Dog.yaml"},
        }
    }
    assert discriminator_name(parent, {"title": "Dog"}) == ("petType", "dg")


def test_rejected_name_warning_names_the_schema():
    doc = _pets()
    doc["components"]["schemas"]["Pet"]["properties"]["petType"] = UUID
    gen = JSONSchemaGenerator(Schema.from_oas(doc, "Dog"))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        gen.generate()
    (w,) = [w for w in caught if REJECTED in str(w.message)]
    assert " in Dog " in str(w.message)
    assert "json_sample_generator" not in w.filename


# --- PR #27 re-review -------------------------------------------------------


def _outer_root(doc):
    doc["components"]["schemas"]["Root"] = _union(
        mapping={
            "dg": "#/components/schemas/Dog",
            "ct": "#/components/schemas/Cat",
        }
    )
    return _samples(Schema.from_oas(doc, "Root"), n=30)


def _branch_types(out):
    """Discriminator values by branch: ``cat`` or ``dog``."""
    seen = {}
    for s in out:
        seen.setdefault("cat" if "meow" in s else "dog", set()).add(
            s["petType"]
        )
    return seen


def test_outer_key_kept_for_mixed_inner_branches():
    doc = _doc(
        Pet=_pet(),
        Cat=_child("Pet", "meow"),
        Beagle=_flagged("beagle"),
        Dog={
            "allOf": [
                _ref("Pet"),
                {
                    "type": "object",
                    "properties": {"a": {"type": "string"}},
                    "oneOf": [_ref("Beagle"), {"required": ["a"]}],
                },
            ]
        },
    )
    out = _outer_root(doc)
    inline = [s for s in out if "meow" not in s and "beagle" not in s]
    assert inline and {s["petType"] for s in inline} == {"dg"}


@pytest.mark.parametrize("mapping", [None, {"bg": "Beagle"}])
def test_outer_key_kept_for_inner_union_of_inline_branches(mapping):
    disc = {"propertyName": "petType"}
    if mapping:
        disc["mapping"] = mapping
    beagle = {**_flagged("beagle"), "title": "Beagle"}
    doc = _doc(
        Cat=_flagged("meow"),
        Dog={"discriminator": disc, "oneOf": [beagle, _flagged("poodle")]},
    )
    out = _outer_root(doc)
    poodles = [s for s in out if "poodle" in s]
    assert poodles and {s["petType"] for s in poodles} == {"dg"}
    if mapping:
        beagles = [s for s in out if "beagle" in s]
        assert beagles and {s["petType"] for s in beagles} == {"bg"}
    assert {s["petType"] for s in out if "meow" in s} == {"ct"}


def test_inner_ref_union_still_names_concrete_type():
    doc = _doc(
        Cat=_flagged("meow"),
        Beagle=_flagged("beagle"),
        Poodle=_flagged("poodle"),
        Dog={
            "discriminator": {"propertyName": "petType"},
            "oneOf": [_ref("Beagle"), _ref("Poodle")],
        },
    )
    out = _outer_root(doc)
    for s in out:
        expected = (
            "ct" if "meow" in s else ("Beagle" if "beagle" in s else "Poodle")
        )
        assert s["petType"] == expected


def test_non_string_property_name_does_not_raise():
    pet = _pet()
    pet["discriminator"]["propertyName"] = ["petType"]
    out = _samples(Schema(data=pet, base_uri="file:///pet.json"))
    assert all(isinstance(s["petType"], str) for s in out)


def test_inline_branch_skips_the_mapping_scan(monkeypatch):
    import json_sample_generator.helpers.discriminator as disc_mod

    calls = []
    matches = disc_mod._matches

    def counting(target, identity):
        calls.append(target)
        return matches(target, identity)

    monkeypatch.setattr(disc_mod, "_matches", counting)
    mapping = {f"T{i}": f"#/components/schemas/T{i}" for i in range(150)}
    parent = {"discriminator": {"propertyName": "t", "mapping": mapping}}
    assert disc_mod.discriminator_name(parent, {"type": "object"}) is None
    assert calls == []


def test_package_dir_ends_with_separator():
    import importlib
    import os

    gen_mod = importlib.import_module(
        "json_sample_generator.JSONSchemaGenerator"
    )
    assert gen_mod._PACKAGE_DIR.endswith(os.sep)


def test_str_selector_reads_bare_filename_mapping():
    doc = _doc(
        Pet={
            "discriminator": {
                "propertyName": "petType",
                "mapping": {"dg": "Dog.yaml", "ct": "Cat.yaml"},
            },
            "oneOf": [
                {**_flagged("bark"), "title": "Dog"},
                {**_flagged("meow"), "title": "Cat"},
            ],
        }
    )
    scenario = Scenario(
        name="s", oneof_selectors={"": lambda ctx, candidates: "dg"}
    )
    out = _samples(Schema.from_oas(doc, "Pet"), scenario=scenario)
    assert all("bark" in s for s in out)


# --- PR #27 round-3 review --------------------------------------------------


def _pinned_inner(keyword):
    beagle = _flagged("beagle")
    value = ["beagle"] if keyword == "enum" else "beagle"
    beagle["properties"]["petType"] = {"type": "string", keyword: value}
    return _doc(
        Cat=_flagged("meow"),
        Beagle=beagle,
        Poodle=_flagged("poodle"),
        Dog={
            "discriminator": {"propertyName": "petType"},
            "oneOf": [_ref("Beagle"), _ref("Poodle")],
        },
    )


@pytest.mark.parametrize("keyword", ["const", "enum"])
def test_inner_branch_pin_wins_without_warning(keyword):
    doc = _pinned_inner(keyword)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = _outer_root(doc)
    beagles = [s for s in out if "beagle" in s]
    assert beagles and {s["petType"] for s in beagles} == {"beagle"}


def test_inner_branch_default_keeps_outer_name_off():
    out = _outer_root(_pinned_inner("default"))
    beagles = [s for s in out if "beagle" in s]
    assert beagles and not {s["petType"] for s in beagles} & {"dg", "Beagle"}


def test_anyof_next_to_oneof_does_not_name_its_mixin():
    mix_a = {
        "type": "object",
        "required": ["x"],
        "properties": {"x": {"type": "string"}},
    }
    mix_b = {
        "type": "object",
        "required": ["y"],
        "properties": {"y": {"type": "string"}},
    }
    doc = _doc(
        MixA=mix_a,
        MixB=mix_b,
        Cat=_flagged("meow"),
        Root={
            "type": "object",
            "properties": {"petType": {"type": "string"}},
            "discriminator": {
                "propertyName": "petType",
                "mapping": {"ct": "#/components/schemas/Cat"},
            },
            "anyOf": [_ref("MixA"), _ref("MixB")],
            "oneOf": [_ref("Cat"), _flagged("poodle")],
        },
    )
    out = _samples(Schema.from_oas(doc, "Root"), n=30)
    poodles = [s for s in out if "poodle" in s]
    assert poodles and {s["petType"] for s in poodles} == {"Root"}
    assert {s["petType"] for s in out if "meow" in s} == {"ct"}


def test_rejected_name_warning_names_the_branch_schema():
    dog = _flagged("bark")
    dog["properties"]["petType"] = UUID
    doc = _doc(
        Dog=dog,
        Cat=_flagged("meow"),
        Holder={
            "type": "object",
            "required": ["pet"],
            "properties": {"pet": _ref("Root")},
        },
        Root=_union(),
    )
    gen = JSONSchemaGenerator(Schema.from_oas(doc, "Holder"))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for seed in range(10):
            random.seed(seed)
            gen.generate()
    messages = {str(w.message) for w in caught if REJECTED in str(w.message)}
    assert messages and all(" in Dog " in m for m in messages)
