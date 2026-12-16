# Discriminator on an `allOf` parent (#26) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** an object whose schema has a `discriminator` (after `allOf`
merging) gets the discriminator property set to the name of the schema
being generated. Two smaller fixes come with it: bare-filename mapping
values match, and a rejected name now raises a warning.

**Architecture:** `Context` gains `entered_schema`, the schema node as it
was entered (a `JsonRef`, a tagged dict or an inline dict). It is set where
a new node is entered (root, property, array item, `oneOf`/`anyOf`
branch) and inherited through `$ref` resolution and `allOf` merging.
`_handle_object` asks `discriminator_name(ctx.schema_data,
ctx.entered_schema)` for the name and pins it through #25's
`pinned_properties` and `_pin_value`. The skip checks that `_branch_name`
shares are moved into one helper, which also issues the new warning.

**Tech Stack:** Python 3.12+, pydantic, jsonref, pytest, uv. Line length
is 79, and ruff, black and isort must pass (`uvx ruff check .`,
`uvx black --check .`, `uvx isort --check-only .`).

**Spec:** `docs/superpowers/specs/2026-12-16-discriminator-inheritance-design.md`

## Global Constraints

- Branch `fix/discriminator-inheritance`; do not change #25 `oneOf`/`anyOf`
  selection or naming.
- Name source: the `discriminator.mapping` key that refers to the schema,
  else its own name. Never an inherited `schema_path`.
- A name a `oneOf`/`anyOf` above already pinned wins (outer name wins).
- A bare filename has no `#` and no `/` and ends in `.yaml`, `.yml` or
  `.json`. It matches the schema named by its stem.
- Warning text, exactly:
  `f"discriminator value {value!r} for {prop!r} does not match the property's schema; left as generated"`,
  category `UserWarning`.
- Enumerators (`scenario_enum`, `break_enum`) and the breaker are not
  touched.
- `from __future__ import annotations` in new modules.

## Review Focus

1. A `$ref` to a union with no discriminator (`pet: $ref PetUnion`,
   `PetUnion = oneOf [Dog, Cat]`). The branch must be named `Dog` or
   `Cat`, never `PetUnion`. Test in Task 3
   (`test_union_ref_names_concrete_branch`).
2. A recursive parent (`Pet.friends: array of $ref Pet`). Generation must
   terminate, and each friend is named `Pet`. Test in Task 3
   (`test_recursive_parent_named`).
3. An inline anonymous child as a property (`{allOf: [$ref Pet, {...}]}`).
   It has no name of its own, so it is not named `Pet` from the merged
   parent's tag. Test in Task 3 (`test_inline_child_not_named`).
4. Valid names must not warn. Some existing tests turn warnings into
   errors (`tests/test_oas_from_oas.py`, `tests/test_variant_merge.py`).
   Test in Task 2 (`test_valid_name_does_not_warn`).
5. An optional discriminator property in `minimal_mode` stays absent: no
   property is added. Test in Task 3
   (`test_optional_property_not_added_in_minimal_mode`).

---

### Task 1: Bare-filename mapping values

**Files:**
- Modify: `src/json_sample_generator/helpers/discriminator.py`
  (`refers_to`, new `_target_name`)
- Create: `tests/test_discriminator_inheritance.py`

**Interfaces:**
- Produces: `_target_name(target: str) -> Optional[str]` (private), the
  schema name a mapping value names. A bare name gives itself. A bare
  filename (see Global Constraints) gives its stem. Otherwise it is
  `schema_name(target)`. `refers_to` uses it in both of its comparisons by
  name: the tagged-dict branch, and the final bare-name fallback after
  `urljoin`.
- Produces, for the later tasks, these test-module helpers (put them at
  the top of the new test file):

```python
def _doc(**schemas):
    return {"openapi": "3.0.3", "info": {"title": "t", "version": "1"},
            "paths": {}, "components": {"schemas": schemas}}

def _pet(**disc):  # disc: extra discriminator keys, e.g. mapping=
    return {"type": "object", "required": ["petType"],
            "properties": {"petType": {"type": "string"},
                           "name": {"type": "string"}},
            "discriminator": {"propertyName": "petType", **disc}}

def _child(parent, flag):
    return {"allOf": [{"$ref": f"#/components/schemas/{parent}"},
                      {"type": "object", "required": [flag],
                       "properties": {flag: {"type": "boolean"}}}]}

def _samples(schema, n=10, scenario=None):
    # seeds random and Faker per sample, like
    # tests/test_discriminator_wrapped_branch.py::_generate
```

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("target,branch,expected", [
    ("Dog.yaml", {"x-schema-name": "Dog"}, True),
    ("Dog.yml", {"$ref": "#/components/schemas/Dog"}, True),
    ("Dog.json", {"x-schema-name": "Dog"}, True),
    ("Cat.yaml", {"x-schema-name": "Dog"}, False),
    ("Dog.txt", {"x-schema-name": "Dog"}, False),
    ("dir/Dog.yaml", {"x-schema-name": "Dog"}, False),
    ("Dog", {"x-schema-name": "Dog"}, True),  # unchanged
])
def test_refers_to_bare_filename(target, branch, expected):
    assert refers_to(target, branch) is expected

def test_oneof_mapping_bare_filename():
    # Dog/Cat: objects with petType + bark/meow (required)
    # Root: oneOf [$ref Dog, $ref Cat],
    #   discriminator {propertyName: petType, mapping: {dg: Dog.yaml}}
    # from_oas(doc, "Root"): bark samples -> "dg", meow samples -> "Cat"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_discriminator_inheritance.py -q`
Expected: the `.yaml`, `.yml` and `.json` true cases and
`test_oneof_mapping_bare_filename` FAIL. The others pass.

- [ ] **Step 3: Implement `_target_name` and use it in `refers_to`**

Update `refers_to`'s docstring: a mapping value is a reference, a bare
filename or a bare schema name.

- [ ] **Step 4: Run the new tests and the discriminator suites**

Run: `uv run pytest tests/test_discriminator_inheritance.py tests/test_discriminator_value.py tests/test_discriminator_review_fixes.py tests/test_discriminator_wrapped_branch.py -q`
Expected: all pass.

- [ ] **Step 5: Commit** with `fix: match a bare-filename discriminator mapping value by its stem (#26)`.

---

### Task 2: Shared naming checks and the rejection warning

**Files:**
- Modify: `src/json_sample_generator/JSONSchemaGenerator.py`
  (`_branch_name`, new `_name_accepted`)
- Test: `tests/test_discriminator_inheritance.py`

**Interfaces:**
- Produces:
  `_name_accepted(self, ctx: Context, flat: Dict[str, Any], prop: str, value: str, scenario: Scenario, builder: SchemaGeneratorBuilder) -> bool`.
  It runs these checks in this order, and the order matters: a property
  set by the scenario must not warn.
  1. `prop` is in `flat["properties"]`;
  2. `not self._scenario_defined(join_path(ctx.prop_path, prop), scenario)`;
  3. `not builder.has_value_at_path(...)` for the same path;
  4. `_accepts(props[prop], value)`. On failure it issues the Global
     Constraints warning and returns False.

  `_branch_name` keeps its pin checks (`_pins_property` on `own`, and the
  other-level check), then returns `(prop, value)` if `_name_accepted`,
  else `None`.

- [ ] **Step 1: Write the failing tests**

```python
def test_rejected_name_warns_oneof():
    # Root oneOf [$ref Dog, $ref Cat] + discriminator petType;
    # Dog.properties.petType = {"type": "string", "format": "uuid"}
    with pytest.warns(UserWarning,
                      match="does not match the property's schema"):
        out = _samples(Schema.from_oas(doc, "Root"))
    assert all(s["petType"] != "Dog" for s in out if "bark" in s)

def test_valid_name_does_not_warn():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        _samples(Schema.from_oas(doc_with_plain_string_petType, "Root"))

def test_scenario_set_property_does_not_warn():
    # format: uuid as above, overrides={"petType": "x"}: no warning, "x"
```

- [ ] **Step 2: Run them to verify** that the first FAILS (no warning)
  and the other two pass.

- [ ] **Step 3: Implement `_name_accepted`; refactor `_branch_name` to
  use it.** Update the `_branch_name` docstring to mention the warning.

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest -q`
Expected: all pass. If a pre-existing test now sees the warning, check
whether the name really was rejected there. If it was, wrap that test in
`pytest.warns` instead of weakening the check.

- [ ] **Step 5: Commit** with `feat: warn when the property's schema rejects a discriminator name (#26)`.

---

### Task 3: Name the generated schema in `_handle_object`

**Files:**
- Modify: `src/json_sample_generator/models/models.py` (`Context`: new field)
- Modify: `src/json_sample_generator/SchemaGeneratorBuilder.py`
  (`build_context`)
- Modify: `src/json_sample_generator/JSONSchemaGenerator.py`
  (`_handle_object`, `_handle_array`, `_generate_variant`, new `_own_name`)
- Test: `tests/test_discriminator_inheritance.py`

**Interfaces:**
- Consumes: `_name_accepted` (Task 2); `discriminator_name`,
  `refers_to` (Task 1); `_pins_property`, `_pin_value` (existing).
- Produces: `Context.entered_schema: Any = None`. Its comment says: the
  schema node as it was entered, a `JsonRef`, a tagged dict or an inline
  dict. It names the schema a discriminator on this object refers to.
  `$ref` resolution and `allOf` merging inherit it; a new property, item
  or branch replaces it.
  - Set in: `build_context` (`schema.data`); `_handle_object`'s
    `child_ctx` (`v`); `_handle_array`'s `child_ctx` (`items`); both
    `ctx.copy` calls in `_generate_variant` (`selected`).
  - Nowhere else. `_generate_node`'s `JsonRef` branch and
    `_generate_all_of` keep it, which makes the outermost reference of an
    alias chain count.
- Produces:
  `_own_name(self, ctx: Context, scenario: Scenario, builder: SchemaGeneratorBuilder) -> Optional[Tuple[str, str]]`.
  It returns `None` in each of these cases, in order:
  1. `ctx.discriminator_naming` is off;
  2. `ctx.schema_data` has no dict `discriminator`;
  3. `discriminator_name(ctx.schema_data, ctx.entered_schema)` is `None`;
  4. the property is already in `ctx.pinned_properties`;
  5. `self._pins_property(ctx.schema_data, prop)`;
  6. `_name_accepted` fails.

  Otherwise it returns `(prop, value)`. `_handle_object` adds it to its
  `pinned` dict only when the property is not already there; the existing
  loop then writes it.

- [ ] **Step 1: Write the failing tests.** Unless a test says otherwise,
  `doc = _doc(Pet=_pet(), Dog=_child("Pet", "bark"), Cat=_child("Pet", "meow"))`
  and the loader is `Schema.from_oas(doc, name)`. "→ X" means every
  sample's `petType == X`.

```python
test_child_named_after_itself           # "Dog" -> "Dog"
test_child_named_by_mapping_key         # Pet=_pet(mapping={"dg": "#/components/schemas/Dog"}); "Dog" -> "dg"
test_child_bare_filename_mapping        # mapping={"dg": "Dog.yaml"}; "Dog" -> "dg"
test_parent_alone_named_after_itself    # "Pet" -> "Pet"
test_multi_level_named_after_generated  # Puppy=_child("Dog", "small"); "Puppy" -> "Puppy"
test_tmf_layout_own_discriminator
    # Entity={type: object, properties: {"@type": {type: string}}}
    # Product={allOf: [$ref Entity, {properties: {name: string}}],
    #   discriminator: {propertyName: "@type", mapping: {
    #     Product: "#/components/schemas/Product",
    #     ProductBundle: "#/components/schemas/ProductBundle"}}}
    # ProductBundle={allOf: [$ref Product, {...}], same discriminator}
    # "Product" -> "@type" == "Product"; "ProductBundle" -> "ProductBundle"
test_from_raw_data_fragment             # from_raw_data(doc, "file:///oas.json#/components/schemas/Dog") -> "Dog"
test_hand_built_refs_property_and_items
    # Schema(data={**doc, type: object, required: [pet, pets], properties:
    #   {pet: $ref Dog, pets: {type: array, minItems: 2, items: $ref Dog}}},
    #   base_uri="file:///oas.json")
    # sample["pet"]["petType"] == "Dog"; every pets[i]["petType"] == "Dog"
test_hand_built_root_not_named          # Schema(data=_pet(), base_uri=...): no sample has petType "Pet"
test_outer_oneof_name_wins
    # Root={oneOf: [$ref Dog, $ref Cat], discriminator: {propertyName: petType,
    #   mapping: {dg: Dog, ct: Cat}}}: bark -> "dg", meow -> "ct"
test_oneof_without_discriminator_names_branch  # Root={oneOf: [$ref Dog, $ref Cat]}: bark -> "Dog", meow -> "Cat"
test_union_ref_names_concrete_branch
    # PetUnion={oneOf: [Dog, Cat]}; hand-built {properties: {pet: $ref PetUnion}}:
    # pet.petType in {"Dog", "Cat"} matching bark/meow, never "PetUnion"
test_recursive_parent_named
    # Pet.properties.friends={type: array, minItems: 1, items: $ref Pet}, required;
    # "Dog" -> top "Dog", friends[0]["petType"] == "Pet"
test_inline_child_not_named
    # hand-built {properties: {pet: {allOf: [$ref Pet, {properties: {bark}}]}}}:
    # pet.petType never "Pet"
test_branch_const_kept                  # Dog=allOf [Pet, {properties: {petType: {const: "doggo"}}}] -> "doggo"
test_parent_enum_kept                   # Pet petType enum ["dog", "cat"]: values in the enum, never "Dog"
test_override_kept                      # Scenario(overrides={"petType": "x"}) -> "x"
test_default_data_kept                  # Scenario(default_data={"petType": "y"}) -> "y"
test_override_reads_name                # overrides={"name": lambda ctx: ctx["petType"] + "-1"}: name == "Dog-1"
test_scenario_only_not_added            # scenario_only=True, overrides={"bark": True}: "petType" not in sample
test_minimal_mode_required_named        # minimal_mode=True -> "Dog"
test_optional_property_not_added_in_minimal_mode  # Pet without required: minimal_mode -> "petType" absent
test_rejected_name_warns_inheritance    # Pet petType format uuid: pytest.warns(match=...), never "Dog"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_discriminator_inheritance.py -q`
Expected: the naming tests FAIL with random `petType` values. The
"kept", "not named" and "not added" tests may already pass.

- [ ] **Step 3: Add `Context.entered_schema` and set it at the four entry
  points listed above**

- [ ] **Step 4: Implement `_own_name` and use it in `_handle_object`**

- [ ] **Step 5: Run the new tests, then the full suite**

Run: `uv run pytest tests/test_discriminator_inheritance.py -q && uv run pytest -q`
Expected: all pass. A pre-existing test that asserted a random value on a
discriminated object without `oneOf` is a real behaviour change: update
its expectation and name it in the commit message.

- [ ] **Step 6: Commit** with `feat: name the discriminator of an allOf parent after the generated schema (#26)`.

---

### Task 4: Docs, CHANGELOG, final checks

**Files:**
- Modify: `docs/SCENARIOS.md` (discriminator section, after the paragraph
  that ends "A mapping value is a reference, a file or a bare schema name.")
- Modify: `CHANGELOG.md` (`[Unreleased]`)

- [ ] **Step 1: `docs/SCENARIOS.md`.** Add a paragraph on inheritance:
  - an object whose schema has a discriminator with no `oneOf`/`anyOf`
    (`Dog = allOf: [$ref Pet, …]`, a discriminator next to the child's
    own `allOf`, or `Pet` on its own) is named after the schema being
    generated: the mapping key that refers to it, else its name;
  - the name comes from the schema's `x-schema-name` or the `$ref` it was
    reached through, so an inline schema or a hand-built root is not
    named;
  - a name a `oneOf`/`anyOf` above set wins;
  - the same skip rules apply.

  Change "a file" to "a file (`Dog.yaml` matches the schema `Dog`)", and
  add a sentence on the warning to the skip-rules paragraph.

- [ ] **Step 2: `CHANGELOG.md`.**
  - Under `### Fixed`: the inheritance naming (issue #26) and the
    bare-filename mapping value.
  - Under `### Added`: the rejection warning.
  - Under `### Changed`: an object whose schema carries a `discriminator`
    without `oneOf`/`anyOf`, a parent generated on its own included, now
    gets its schema name where it used to get a random value.

- [ ] **Step 3: Verify**

Run: `uv run pytest -q && uvx ruff check . && uvx black --check . && uvx isort --check-only .`
Expected: all tests pass; the three linters report no issues.

- [ ] **Step 4: Commit** with `docs: discriminator naming for allOf inheritance (#26)`.
