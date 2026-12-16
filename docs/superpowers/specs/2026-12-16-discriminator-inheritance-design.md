# Discriminator on an `allOf` parent (issue #26): design

## Intent

#25 sets the discriminator property to the name of the generated branch,
but only for a `oneOf`/`anyOf` that carries the discriminator. The OAS 3.0
inheritance pattern has no `oneOf`: `Pet` carries
`discriminator: {propertyName: petType}` and `Dog = allOf: [$ref Pet,
{...}]`. Generating `Dog` leaves a random string in `petType`. This must be
fixed before the 0.7.0 release.

## Goals

- An object whose schema has a `discriminator` (after `allOf` merging) gets
  the discriminator property set to the name of the schema being generated:
  the `discriminator.mapping` key that refers to it, else the schema's own
  name.
  - Child: `Dog = allOf: [$ref Pet, …]` gives `petType: Dog`.
  - TMF v5 layout: a discriminator next to the child's own `allOf`, with a
    mapping that lists the child, gives the child's mapping key.
  - Parent on its own: generating `Pet` gives `petType: Pet` (or the
    mapping key that refers to `Pet`). This was decided as option A.
  - Multi-level inheritance (`Puppy = allOf: [Dog, …]`): named after the
    schema being generated (`Puppy`).
- A bare-filename mapping value (`mapping: {dg: Dog.yaml}`) refers to the
  schema `Dog` by its file stem (`.yaml`, `.yml`, `.json`), for both
  `oneOf`/`anyOf` naming and this new naming.
- A name that the property's schema rejects (`pattern`, `format: uuid`…)
  is still left as generated, but now with a `warnings.warn`, for both
  kinds of naming.

## Non-goals

- Generating a subtype when the parent is requested (option C, rejected:
  `Pet` would get properties it does not declare).
- Changing `oneOf`/`anyOf` selection or naming as #25 defines it.
- Enumerators (`scenario_enum`, `break_enum`) and the breaker: inheritance
  creates no variant sites.

## Approaches

1. **Name in `_handle_object` (picked).** Every object reaches it after
   `allOf` merging, so one hook covers the child, the TMF layout and the
   parent alone. The pin-and-write machinery of #25
   (`Context.pinned_properties`, `_pin_value`) does the writing.
2. Name in `_generate_all_of`: covers children only. `Pet` on its own
   never goes through `allOf`, so it would still need hook 1.
3. Rewrite at load time (`const` on each child's property in
   `tag_schema_names`): breaks #25's rule that a branch that pins the
   property is selected by that value and not renamed, so it would change
   `oneOf` selection. It also grows `Schema.data` and does nothing for
   hand-built schemas.

## Design

- **Which schema is generated.** Two sources identify it, in this order:
  1. its `x-schema-name` tag on the (merged) object schema. A merge keeps
     the outermost schema's tag, because `allOf` siblings come last.
  2. the `$ref` it was reached through. The generator records this when it
     resolves a `JsonRef` in `_generate_node`, and it is not inherited by
     child properties or items. For an alias chain, the outermost
     reference counts.
  An inherited `schema_path` is never used. A schema with neither source
  (a hand-built root dict) is not named, unless a mapping refers to its
  `title`.
- **The value.** `discriminator_name(object_schema, stand_in)`, where
  `stand_in` is `{"x-schema-name": tag}` or `{"$ref": ref}`. This reuses
  #25's mapping lookup, its implicit name and its `refers_to`.
- **Skip rules** (same as #25; the checks shared with `_branch_name` are
  factored out, not copied):
  - the property is already pinned (a `oneOf`/`anyOf` above named the
    branch: the outer name wins);
  - the object schema is not a plain object here: a merged schema that
    still has `oneOf`/`anyOf` is named at that level, as today;
  - the property is not in `properties`, or its schema fixes it (`const`,
    `enum`, `default`);
  - the value is rejected by the property's schema (`_accepts`): a warning
    is issued;
  - the scenario or `default_data` sets the property;
  - naming is off (`uniqueItems` redraws).
- **Bare filename.** In `refers_to`: a target with no `#` and no `/` that
  ends in `.yaml`, `.yml` or `.json` is compared, by its stem, with the
  schema's name.
- **Warning text.** Stable across array items (no index), for example
  ``discriminator value 'Dog' for 'petType' does not match the property's
  schema; left as generated``. Python's default filter then shows it once.

## Behaviour change (CHANGELOG)

Any object whose schema carries a `discriminator` without
`oneOf`/`anyOf` now gets its discriminator property set to its schema
name, where it used to get a random value. This includes parents
generated on their own.

## Tests and docs

- New `tests/test_discriminator_inheritance.py`:
  - child, TMF layout, parent alone and multi-level;
  - mapping key vs implicit name;
  - `from_oas`, `from_raw_data` and hand-built `Schema(data=...)` with
    `$ref`s;
  - property and array-item positions;
  - each skip rule, with outer `oneOf` precedence;
  - the warning, and the bare-filename case for both kinds of naming.
- `docs/SCENARIOS.md` discriminator section, and a CHANGELOG
  `[Unreleased]` entry.

## Left to the builder

- Where the reached-through `$ref` is kept (a new `Context` field or an
  argument), and how the shared skip checks are factored.

## As built

The implementation departs from the design above in these points; the
code and `docs/SCENARIOS.md` are authoritative.

- **Identity.** There is no stand-in and no `$ref` recorded in
  `_generate_node`: `Context.entered_schema` holds the schema node as it
  was entered (root, property, array item, `oneOf`/`anyOf` branch) and is
  kept through `$ref` resolution and `allOf` merging.
  `discriminator_name(object_schema, entered_schema)` reads the name from
  it. An untagged root (a recursive schema, generated from the untagged
  source document, or a hand-built `Schema` whose `base_uri` has a
  fragment) is named by the base URI's fragment (`root_schema`).
- **Inline branches.** "A merged schema that still has `oneOf`/`anyOf` is
  named at that level, as today" no longer holds for a branch the
  discriminator has no name for (an inline, untitled one):
  `_generate_variant` keeps the discriminator in the merged schema and the
  parent's `entered_schema`, so the object is named after the schema the
  inline branch refines. A child `Dog` with an inline `oneOf` writes `Dog`
  (or the outer mapping key), and a union of inline branches writes its
  own name. An inner discriminator no longer stops the outer level from
  pinning its name (`_pins_property`): the outer name is pinned, and an
  inner branch the inner discriminator names pins its own after it, which
  wins; an inner branch it cannot name keeps the outer name.
  `_property_free` accepts a property declared only in the branches of an
  inner `oneOf`/`anyOf`. `_pinned` drops an inherited name for a property
  the chosen branch fixes itself (`const`, `enum`, `default`), and an
  `anyOf` level next to a `oneOf` names nothing and keeps the parent's
  `entered_schema` for the `oneOf` level.
- **Non-goals.** #25 union naming changed for inline-branch unions (see
  above), and the rejection check moved (below), so a rejected outer name
  is dropped rather than replaced by an inner one.
- **Validation.** `_accepts` is not a skip rule at naming time: the name is
  checked when it is written (`_pin_value`), so the warning is raised once
  per object, only for a generated property, and names the schema
  (`schema_path`). The remaining skip checks are in `_property_free`.
