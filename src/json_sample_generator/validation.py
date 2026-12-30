"""Validate samples the way OpenAPI reads a ``oneOf``.

JSON Schema requires an instance to match exactly one ``oneOf`` branch.
OpenAPI schemas often have branches that overlap (an open ``Thing`` accepts
every ``ThingRef``) and tell them apart with a ``discriminator``.
:class:`DiscriminatorValidator` applies the discriminator first.
"""

from __future__ import annotations

from typing import Any, Dict, Iterator, List, Optional

import jsonschema
from jsonschema.protocols import Validator

from .helpers.discriminator import discriminator_name, mapped_branches
from .helpers.utils import format_checker
from .models.models import Schema

_plain_one_of = jsonschema.Draft202012Validator.VALIDATORS["oneOf"]
_plain_unevaluated_properties = jsonschema.Draft202012Validator.VALIDATORS[
    "unevaluatedProperties"
]


def _named_branches(
    schema: Any, one_of: List[Any], instance: Any
) -> List[tuple[int, Any]]:
    """The branches of *one_of*, with their indexes, that the
    discriminator of *schema* names by the value *instance* carries."""
    disc = schema.get("discriminator")
    if not isinstance(disc, dict) or not isinstance(instance, dict):
        return []
    prop = disc.get("propertyName")
    if not isinstance(prop, str):
        return []
    value = instance.get(prop)
    if not isinstance(value, str):
        return []
    mapping = disc.get("mapping")
    if isinstance(mapping, dict) and value in mapping:
        # a mapping key means its target only, even when it is also the
        # name of another branch's schema
        targets = mapped_branches(mapping[value], one_of)
        return [
            (index, branch)
            for index, branch in enumerate(one_of)
            if any(branch is target for target in targets)
        ]
    return [
        (index, branch)
        for index, branch in enumerate(one_of)
        if discriminator_name(schema, branch) == (prop, value)
    ]


def _inherited_all_of(
    validator: Any, all_of: List[Any], instance: Any, schema: Any
) -> Iterator[jsonschema.ValidationError]:
    """Inherit the parent's constraints without selecting the child again."""
    for index, parent in enumerate(all_of):
        if isinstance(parent, dict) and isinstance(
            parent.get("discriminator"), dict
        ):
            # A resolved recursive root may be a shallow copy. Its allOf
            # list is shared with the branch, even in that case. Compare by
            # identity, never by equality on a circular schema.
            if any(
                isinstance(branch, dict) and branch.get("allOf") is all_of
                for branch in parent.get("oneOf", ())
            ):
                parent = {k: v for k, v in parent.items() if k != "oneOf"}
        yield from validator.descend(instance, parent, schema_path=index)


def _discriminated_one_of(
    validator: Any, one_of: List[Any], instance: Any, schema: Any
) -> Iterator[jsonschema.ValidationError]:
    named = _named_branches(schema, one_of, instance)
    if not named:
        yield from _plain_one_of(validator, one_of, instance, schema)
    elif len(named) == 1:
        index, branch = named[0]
        yield from validator.descend(instance, branch, schema_path=index)
    else:
        branches = [branch for _, branch in named]
        yield from _plain_one_of(validator, branches, instance, schema)


def _discriminated_unevaluated_properties(
    validator: Any, unevaluated: Any, instance: Any, schema: Any
) -> Iterator[jsonschema.ValidationError]:
    # jsonschema collects evaluated properties from every oneOf branch that
    # is valid: leave only the branches the discriminator selects.
    one_of = schema.get("oneOf")
    if isinstance(one_of, list):
        named = _named_branches(schema, one_of, instance)
        if named:
            schema = {**schema, "oneOf": [branch for _, branch in named]}
    yield from _plain_unevaluated_properties(
        validator, unevaluated, instance, schema
    )


DiscriminatorValidator = jsonschema.validators.extend(
    jsonschema.Draft202012Validator,
    {
        "allOf": _inherited_all_of,
        "oneOf": _discriminated_one_of,
        "unevaluatedProperties": _discriminated_unevaluated_properties,
    },
)


# extend() names the class after jsonschema's factory
DiscriminatorValidator.__name__ = "DiscriminatorValidator"
DiscriminatorValidator.__qualname__ = "DiscriminatorValidator"
DiscriminatorValidator.__module__ = __name__

_stock_evolve = DiscriminatorValidator.evolve


def _evolve(self: Any, **changes: Any) -> Any:
    # For a subschema that names its dialect in $schema, jsonschema picks
    # the class registered for that dialect, which for 2020-12 is the stock
    # one. Without the keyword it keeps this class.
    schema = changes.get("schema", self.schema)
    stock = jsonschema.Draft202012Validator
    if (
        isinstance(schema, dict)
        and "$schema" in schema
        and jsonschema.validators.validator_for(schema, default=None) is stock
    ):
        changes["schema"] = {k: v for k, v in schema.items() if k != "$schema"}
    return _stock_evolve(self, **changes)


DiscriminatorValidator.evolve = _evolve


def discriminator_validator(
    schema: Schema | Dict[str, Any],
    *,
    format_checker: Optional[jsonschema.FormatChecker] = None,
) -> Validator:
    """A validator for *schema* that applies OpenAPI discriminators.

    Where a ``oneOf`` has a ``discriminator`` and the value of its
    ``propertyName`` in the instance names a branch (a ``mapping`` key, or
    the name of the referenced schema), only that branch is checked. In
    every other case ``oneOf`` is plain Draft 2020-12.

    Args:
        schema: A :class:`Schema` (from ``Schema.from_oas``, for example)
            or a JSON Schema dict that can resolve its own ``$ref``s.
        format_checker: Checker for ``format``. Defaults to the one
            :func:`~.validate_breaks` uses.
    """
    # A recursive Schema contains itself, which is fine here: jsonschema
    # descends only as deep as the instance goes.
    data = schema.data if isinstance(schema, Schema) else schema
    return DiscriminatorValidator(
        data, format_checker=format_checker or _default_checker()
    )


def _default_checker() -> jsonschema.FormatChecker:
    # the keyword argument of discriminator_validator shadows the helper
    return format_checker()
