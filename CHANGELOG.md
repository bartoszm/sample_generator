# Changelog

All notable changes to this project are documented in this file.

The format is based on Keep a Changelog.

## [Unreleased]

## [0.7.0] - 2026-12-17

### Added

- `discriminator_validator` and `DiscriminatorValidator`: a Draft 2020-12
  validator that, at a `oneOf` with an OpenAPI `discriminator`, checks only
  the branch the discriminator value names, so samples of overlapping
  branches (TMF v5 `...RefOrValue`) validate. `anyOf` is not covered, nor
  are subschemas in another dialect, and `unevaluatedProperties` on an
  outer schema still counts every matching branch (issue #30).
- `validate_breaks(..., discriminator=True)` validates with
  `DiscriminatorValidator`, so a break in one of several overlapping
  `oneOf` branches is seen. Off by default (issue #30).
- `ValidationFailure.unchecked_format` and `ValidationFailure.checked`: a
  `format_violation` of a format the validator cannot check (`url`, which
  JSON Schema does not define, or any other format it does not know, such
  as one whose checker package is missing) is reported as unchecked
  instead of as a break that had no effect (issue #18).
- A `UserWarning` when the schema of the discriminator property rejects
  the name of a branch (a `pattern`, a `format` such as `uuid`); the
  value is left as generated, as before, but no longer silently. The
  warning names the schema and is raised once per object, only for a
  property that is generated (issue #26).

### Fixed

- Circular polymorphism, where the parent lists its subtypes in a
  `oneOf`/`anyOf` and each subtype is `allOf` the parent, raised
  `RecursionError`. A subtype now inherits the parent without the list that
  names it: `Pet` generates a `Dog` or a `Cat`, and `Dog` generates a `Dog`
  (issue #31). A root `Dog` that the parent lists through an alias or as a
  file (`Dog.json`) is not recognised yet; see `docs/SCENARIOS.md`.
- A root schema that is not an object or an array (`string`, `integer`,
  a string `enum`, ...) generates a value, where it generated `{}`. A root
  of type `["null", "object"]` now generates `None` (issue #28).
- A schema without `type`, such as `{"description": "any value"}` or `{}`,
  generates a string, or a number if it has only numeric keywords, where
  it raised `ValueError`. When that does not fit (`not`, an empty range),
  another value that the schema accepts is generated (issue
  #29).
- `validate_breaks` sees a `format_violation` at `date-time`, `uri` and
  `hostname`: jsonschema checks those only with `rfc3339-validator`,
  `rfc3986-validator` and `fqdn` installed, which are now dependencies
  (`rfc3339-validator` moves from the dev group). It checks `time` as
  draft 2020-12 does: `jsonschema.FormatChecker()`, used before, checks
  it the draft 3 way and rejected a valid RFC 3339 time such as
  `12:00:00Z`, so a rule near one could match an error that was not its
  own. Formats registered with `FormatChecker` are still checked (issue
  #18).

- `JSONSchemaGenerator` generates from a recursive schema loaded by
  `Schema.from_oas` or `Schema.from_raw_data`, where it raised
  `RecursionError`. Both loaders resolve every `$ref` up front, so a
  recursive one arrives as a structure that contains itself. Both loaders
  now keep the document with its `$ref`s unresolved (a private attribute of
  `Schema`), and the generator resolves a schema that contains itself from
  that document, as it resolves any schema written with `$ref`. A component
  from `Schema.from_oas` generates the same samples as the unresolved
  document with that component as its root, and a schema from
  `Schema.from_raw_data` the same as the schema it was loaded from. A
  `Schema` built by hand that contains itself raises a `ValueError` that
  names the loaders, instead of a `RecursionError`. The loaders keep the
  document, not a copy: it must not be changed while the schemas are in
  use.
  Any other schema is resolved as before (issue #16).

- `SampleBreaker` resolves a property inside a `oneOf`/`anyOf` branch
  that is itself an `allOf`, the way strict OpenAPI variants write a
  polymorphic reference; it found no schema there, so a `wrong_type`
  break replaced a string with another string. At every level of the
  path it now merges `allOf`, picks the branch whose types, `const` and
  `enum` values (and, for an array, `items`) agree with the sample, and
  merges it with the keywords next to the `oneOf` as the generator does;
  the kinds that read the schema read that fragment. A `wrong_type` value
  is of a type that no branch, `type` list or `nullable` accepts (an
  integer counts as a `number`); a schema that does not restrict the type
  gets a string, as before (issue #17).

- With an OpenAPI `discriminator` next to `oneOf`/`anyOf`, the property it
  names gets the value that names the generated branch: its key in
  `discriminator.mapping`, or, for a branch the mapping does not list, the
  name of the schema it stands for. It was a random string that matched
  neither unless the branches pinned it with `const` or `enum`, which
  still wins (so does `default`), as does a polymorphic branch's own
  level. The value is written as soon as the property is generated, so
  overrides and selectors that read it see the name; no property is added
  and every other value stays the same. A mapping value may be a
  reference, a file or a bare schema name. `Schema.from_oas` and
  `Schema.from_raw_data` keep the names of `components/schemas`,
  `definitions` and `$defs` as `x-schema-name`, and
  `collect_variant_sites` labels the branches with the same names. With
  `uniqueItems`, the discriminator values are drawn freely again once half
  of the redraws are spent (issue #15).
- A `str` selector finds a branch through `discriminator.mapping`,
  comparing the reference the branch was written with (resolved, so two
  documents' `#/definitions/Pet` differ) before it falls back to a title,
  and with a discriminator also by the name of the schema it stands for;
  it raised "no candidate matched" unless the schema had a `title`
  (issue #15).
- A `oneOf`/`anyOf` branch that only wraps a reference, `allOf: [{$ref}]`
  with at most annotations such as `description` or `nullable`, is named
  and selected like the reference, unless it is a named schema itself, in
  which case it is named after itself (issue #15).
- A discriminator on an `allOf` parent, the OpenAPI 3.0 inheritance
  pattern with no `oneOf` (`Dog = allOf: [$ref Pet, ...]` with the
  discriminator on `Pet`, or on the child next to its own `allOf`), names
  the schema being generated: its `discriminator.mapping` key, else its
  name, also when the child has a `oneOf`/`anyOf` of inline branches of
  its own. It was a random string (issue #26).
- A bare-filename `discriminator.mapping` value (`Dog.yaml`, `.yml`,
  `.json`) refers to the schema named by its stem (issue #26).

### Changed

- `collect_variant_sites` labels a branch with the name a discriminator
  gives it before its `title` (it was the `title` first), so the labels
  are the values the generator writes.
- `Schema.from_raw_data` resolves references against the document it is
  given, with the fragment of the base URI removed, instead of reading the
  file the URI names; a base URI with a fragment that points at a file
  that does not exist no longer raises `JsonRefError`.
- With `uniqueItems`, the discriminator values of the items, nested
  discriminated `oneOf`s included, are drawn freely once half of the
  redraws are spent.
- An object whose schema carries a `discriminator` without `oneOf`/`anyOf`,
  a parent generated on its own included, gets its schema name for the
  discriminator property where it used to get a random value; a name a
  `oneOf`/`anyOf` above gives wins (issue #26).
- A discriminated `oneOf`/`anyOf` whose branches are inline and untitled
  writes the union's own name (`Pet`) where it used to write a random
  value (issue #26).
- An outer discriminated union names a branch that is polymorphic in turn
  whenever the inner level does not name the inner branch: an inner union
  of inline branches, or a `oneOf` that declares the property only in its
  branches, now gets the outer mapping key (`dg`) where it used to get a
  random value. An inner branch the inner discriminator names, or one
  that fixes the property itself (`const`, `enum`, `default`), still
  decides (issue #26).
- The title fallback of a `discriminator.mapping` value, for naming and
  for `str` selectors, reads a bare filename by its stem (`Dog.yaml`
  matches a branch titled `Dog`).

## [0.6.0] - 2026-10-21

Addresses the nine issues reported against 0.5.0, referenced below as
`issue #N`. The dependency and CI entries come from pull request #10, the
rest from pull requests #11, #12 and #13.

### Added

- `multipleOf` is honoured for integers and numbers. A one-sided bound is
  widened to reach the first multiple; `ValueError` is raised when no
  multiple fits (issue #7).
- `uniqueItems` is honoured: items are compared as JSON values (`1` and
  `true` differ), and an item schema with a closed domain (`enum`,
  `const`, boolean, or an integer with both bounds) is sampled without
  replacement with the array length capped at the number of distinct
  values; other domains end the array when no distinct value can be drawn
  (`null` is a value). `ValueError` is raised only when `minItems` cannot
  be met (issue #7).
- Property paths support arrays of arrays (`points[0][1]`), root arrays
  (`[0]`) and property names containing characters such as `.` or `[`,
  written as a quoted segment (`["a.b"].c`), both in the output and in
  scenario override keys.
  `helpers.utils.join_path` renders a path the way the generator does;
  the scenario and break enumerators use it too (issue #2).
- The draft-4 / OpenAPI 3.0 boolean form of `exclusiveMinimum` and
  `exclusiveMaximum` is understood (issue #5).
- CI runs the test suite on Python 3.12, 3.13 and 3.14 (issue #9).
- README sections "Scalar constraints", "Property paths" and "Recursion,
  nesting depth and `uniqueItems`"; `docs/SCENARIOS.md` section "How the
  chosen branch is generated".

### Changed

- **Breaking:** `helpers.utils.parse_path` returns a flat list of keys and
  indices (`["items", 0, "name"]`) instead of `(key, index)` pairs.
- Objects and arrays are written to the result as soon as the generator
  enters them, so required empty objects, arrays that draw zero items and
  minimal-mode objects with only optional properties are present, and a
  root array schema produces a list. `scenario_only` mode is unchanged
  (issue #3).
- `Context.data` is a live view of the result being built, not a snapshot:
  override callables can observe partly generated data, and reading a
  value that does not exist yet (`KeyError` or `IndexError`) defers the
  override to the second pass. `Context.data` is typed `Any` and `Context`
  uses `ConfigDict` instead of the deprecated class-based config.
- Recursive schemas end through a cycle rule (a schema node that recurs on
  the current path is generated with only its required members, and a
  `oneOf`/`anyOf` on a cycle prefers a branch that does not re-enter the
  path) and a re-entry limit (the third occurrence of a node on a path is
  cut, with a `UserWarning` when the schema requires it) instead of a
  depth limit;
  plain deep nesting is generated in full. `max_depth` is a hard cap, now
  50 by default, that warns the same way. The scenario and break
  enumerators mirror the rule, the limit and the cap (issue #8).
- `oneOf`/`anyOf` branches are generated together with the keywords next
  to them (`type`, `properties`, `required`, `format`, ...), so branches
  that only add `required` or `format` work. For `oneOf`, properties that
  only the other branches require are left out, whether or not the parent
  carries keywords of its own; a property is kept when the merged schema
  requires it or an override, `default_data` or a selector names it.
  Exclusivity is guaranteed only for branches that differ in `required`;
  branches that differ otherwise (`number` next to `integer`, overlapping
  ranges) are not checked, since the generator does not validate
  (issue #1).
- `allOf`: parts that define the same property are merged as a nested
  `allOf`, so a part can refine another's property (a `pattern` or
  `maximum` on top of a `type`) instead of replacing it; this changes
  plain `allOf` output too, not only `oneOf`/`anyOf`. A property
  re-declared with the same `$ref` stays a single reference, which keeps
  its `schema_path` and the recursion rule intact.
- Numeric bounds: with a single bound the default span is kept
  (`minimum: 500` draws 500..600) instead of the pair being swapped onto
  the wrong side; when a plain and a numeric exclusive bound are both
  given the tighter wins; exclusive bounds are exact (`floor(x) + 1`,
  `ceil(x) - 1` for integers, the open interval for numbers); integer
  bounds stay exact above 2**53; an empty or inverted range raises
  `ValueError` instead of being swapped (issue #5).
- `minLength`/`maxLength` apply together with `pattern` and `format`:
  `email`, `hostname`, `uri`, `url`, `phone` and `ipv4` are built to a
  fitting length, fixed-shape formats (`uuid`, `ipv6`, `date`, `time`,
  `date-time`) must fit as they are, and pattern repeats are capped at
  `maxLength` and floored at `minLength` (so `{200,}` works). An
  unsatisfiable combination, including `minLength > maxLength`, raises
  `ValueError`; unknown formats are annotations and take the plain string
  path; `maxLength` below 5 without `minLength` no longer crashes (issue #4).
- `format: date-time` and `format: time` values carry a UTC offset, as
  RFC 3339 requires (issue #6).
- Dependency pins relaxed to `pydantic>=2.11,<3`, `Faker>=37.1` and
  `rstr>=3.2,<4`, so the package installs on Python 3.14 (issue #9). The ruff
  rule set is pinned in `pyproject.toml` (`E4`, `E7`, `E9`, `F`).
- Break scenarios resolve `items[0].name` to the item's schema instead of
  stopping at the array.
- `oneOf`/`anyOf` branches are generated together with the keywords next
  to them (`type`, `properties`, `required`, `format`, ...), so branches
  that only add `required` or `format` work. For `oneOf`, properties that
  only the other branches require are left out, whether or not the parent
  carries keywords of its own. `allOf` (and the parent/branch merge) keeps
  both definitions of a property defined in several parts, so a part can
  refine another's property; a property re-declared with the same `$ref`
  stays a single reference, which keeps its `schema_path` and the
  recursion rule intact.

## [0.5.0] - 2026-05-07

### Added

- Added `generator_max_items` to `JSONSchemaGenerator` to cap generated
  array sizes globally.
- Added `Schema.from_oas` factory support for OpenAPI schema loading.
- Added dedicated OpenAPI and generator cap documentation in `README.md`
  and `docs/OPENAPI.md`.
- Added tests covering global array size caps and OpenAPI loading behavior.

### Fixed

- Added warning/handling around `jsonref` caching edge cases in OpenAPI
  schema resolution.

## [0.4.0] - 2026-04-26

### Added

- Added break scenario APIs for generating invalid samples for negative tests.

## [0.3.0] - 2026-04-23

### Added

- Added `minimal_mode` to `Scenario` for required-only sample generation.

## [0.2.0] - 2026-04-21

### Added

- Added scenario enumeration and selection strategies.

## [0.1.0] - 2026-04-20

### Added

- Initial alpha release.
