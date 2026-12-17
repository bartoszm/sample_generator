"""Names of ``oneOf``/``anyOf`` branches, as an OpenAPI ``discriminator``
gives them.

A branch is named by its key in ``discriminator.mapping`` or, when the
mapping does not list it, by the name of the schema it refers to (OpenAPI's
implicit mapping). Two things identify the schema a branch stands for:

* the ``$ref`` it was written with, while the branch is still a
  :class:`jsonref.JsonRef`;
* the :data:`SCHEMA_NAME_KEY` annotation that :func:`tag_schema_names`
  puts on every named schema of a document, which survives a loader that
  inlines the references (``Schema.from_oas``) or a deep copy.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

from jsonref import JsonRef

from .variants import VARIANT_ANNOTATIONS

# A vendor extension, so the generators leave it out of merged schemas.
SCHEMA_NAME_KEY = "x-schema-name"


def schema_name(ref: Any) -> Optional[str]:
    """The name of the schema the ``$ref`` *ref* points at when it is a
    named one (``#/components/schemas/Dog``, ``#/definitions/Dog``,
    ``#/$defs/Dog``), else ``None``."""
    if not isinstance(ref, str) or "#" not in ref:
        return None
    segments = ref.rsplit("#", 1)[-1].strip("/").split("/")
    named = segments[-3:-1] == ["components", "schemas"] or (
        len(segments) >= 2 and segments[-2] in ("definitions", "$defs")
    )
    if not named or not segments[-1]:
        return None
    return segments[-1].replace("~1", "/").replace("~0", "~")


def tag_schema_names(document: Any) -> Any:
    """A copy of *document* in which every named schema (``components/
    schemas``, ``definitions``, ``$defs`` at the top level) carries its
    name as :data:`SCHEMA_NAME_KEY`. An existing annotation is kept. Only
    the containers on the way to those schemas and the schemas themselves
    are copied; everything below them is shared with *document*."""
    if not isinstance(document, dict):
        return document
    tagged = dict(document)
    components = tagged.get("components")
    if isinstance(components, dict):
        tagged["components"] = components = dict(components)
    for holder, key in (
        (components, "schemas"),
        (tagged, "definitions"),
        (tagged, "$defs"),
    ):
        schemas = holder.get(key) if isinstance(holder, dict) else None
        if not isinstance(schemas, dict):
            continue
        holder[key] = {
            name: (
                {SCHEMA_NAME_KEY: name, **schema}
                if isinstance(schema, dict)
                else schema
            )
            for name, schema in schemas.items()
        }
    return tagged


def pin_values(prop_schema: Any) -> Optional[List[Any]]:
    """The values a property schema fixes by itself: its ``const``, its
    ``default`` and the members of its ``enum``, in that order. ``None``
    when it has none of the three keywords (``allOf`` and references must
    be merged by the caller). A branch that pins the discriminator property
    is selected by one of these values, and is not renamed."""
    if not isinstance(prop_schema, dict):
        return None
    keys = [k for k in ("const", "default", "enum") if k in prop_schema]
    if not keys:
        return None
    values: List[Any] = []
    for key in keys:
        if key == "enum":
            options = prop_schema["enum"]
            if isinstance(options, list):
                values.extend(options)
        else:
            values.append(prop_schema[key])
    return values


def _is_bare_name(target: str) -> bool:
    return "/" not in target and "#" not in target


# Extensions of a file a bare-filename mapping value names (``Dog.yaml``).
_SCHEMA_FILE_SUFFIXES = (".yaml", ".yml", ".json")


@lru_cache(maxsize=4096)
def _target_name(target: str) -> Optional[str]:
    """The name of the schema a ``discriminator.mapping`` value names: a
    bare name itself, a bare filename (``Dog.yaml``) its stem, a reference
    the schema it points at."""
    if not _is_bare_name(target):
        return schema_name(target)
    for suffix in _SCHEMA_FILE_SUFFIXES:
        if target.endswith(suffix) and len(target) > len(suffix):
            return target[: -len(suffix)]
    return target


# Keys a wrapper around a single ``$ref`` may carry without becoming a
# schema of its own (OpenAPI 3.0 puts a ``description`` or ``nullable``
# next to a ``$ref`` by wrapping it in an ``allOf``).
_WRAPPER_KEYS = (VARIANT_ANNOTATIONS - {"discriminator"}) | {"allOf"}


def _unwrap(branch: Any) -> Any:
    """The schema *branch* stands for when it is nothing but
    ``allOf: [<one schema>]`` with annotations, else *branch* itself. A
    resolved :class:`JsonRef` is never unwrapped: it is its own reference,
    nor is a schema that carries a name of its own (:data:`SCHEMA_NAME_KEY`):
    a named wrapper is named after itself, not after what it wraps."""
    while isinstance(branch, dict) and not isinstance(branch, JsonRef):
        if _tag(branch) is not None:
            break
        parts = branch.get("allOf")
        if not (isinstance(parts, list) and len(parts) == 1):
            break
        if not all(k in _WRAPPER_KEYS or k.startswith("x-") for k in branch):
            break
        if not isinstance(parts[0], dict):
            break
        branch = parts[0]
    return branch


def _tag(branch: Any) -> Optional[str]:
    tag = branch.get(SCHEMA_NAME_KEY) if isinstance(branch, dict) else None
    return tag if isinstance(tag, str) and tag else None


def _ref(branch: Any) -> Optional[str]:
    """The ``$ref`` the branch was written with: that of a resolved
    :class:`JsonRef`, or of a plain ``{"$ref": ...}`` dict (a schema that
    was not resolved, as the enumerators walk it)."""
    if isinstance(branch, JsonRef):
        ref = branch.__reference__.get("$ref")
    elif isinstance(branch, dict):
        ref = branch.get("$ref")
    else:
        return None
    return ref if isinstance(ref, str) and ref else None


def mapping_target_tail(target: Any) -> str:
    """The name a ``discriminator.mapping`` value gives, compared with a
    branch's ``title``: the schema name it refers to (a bare name, the
    stem of a bare filename, the last segment of a named reference), else
    the last segment of the value."""
    text = str(target)
    return _target_name(text) or text.rsplit("/", 1)[-1]


def mapped_branches(target: Any, branches: List[Any]) -> List[Any]:
    """The branches a ``discriminator.mapping`` value selects: those that
    stand for the schema *target* names, or, when none does, those whose
    ``title`` is the name it gives."""
    candidates = [b for b in branches if isinstance(b, dict)]
    referred = [b for b in candidates if refers_to(target, b)]
    if referred:
        return referred
    tail = mapping_target_tail(target)
    return [b for b in candidates if b.get("title") == tail]


def root_schema(data: Any, base_uri: Optional[str]) -> Any:
    """The schema a generated root stands for, for naming: *data* itself,
    or, when it carries no name and the base URI's fragment names a schema
    (``…#/components/schemas/Dog``, as ``Schema.from_oas`` and
    ``Schema.from_raw_data`` set it), a copy tagged with that name. A
    recursive schema is generated from the document it was loaded from,
    whose schemas carry no tags."""
    if not isinstance(data, dict) or _tag(data) is not None:
        return data
    name = schema_name(base_uri)
    return data if name is None else {**data, SCHEMA_NAME_KEY: name}


def branch_schema_name(branch: Any) -> Optional[str]:
    """The name of the named schema *branch* stands for, else ``None``."""
    branch = _unwrap(branch)
    name = schema_name(_ref(branch))
    return name if name is not None else _tag(branch)


def refers_to(target: Any, branch: Any) -> bool:
    """True when *target*, a ``discriminator.mapping`` value (a reference,
    a bare filename or a bare schema name), names the schema *branch*
    stands for.

    A reference is resolved against the branch's base URI, so
    ``#/definitions/Pet`` of two documents are two schemas. A bare name is
    compared with the schema's name, a bare filename (``Dog.yaml``) by its
    stem."""
    return _matches(target, _identity(branch))


# What a mapping value is compared with: the branch's ``$ref``, its name
# tag and the base URI its reference resolves against.
_Identity = Tuple[Optional[str], Optional[str], str]


def _identity(branch: Any) -> _Identity:
    branch = _unwrap(branch)
    ref = _ref(branch)
    base = ""
    if ref is not None:
        try:
            # the proxy forwards attribute lookups to the schema it stands
            # for
            base = object.__getattribute__(branch, "base_uri") or ""
        except AttributeError:
            base = ""
    return ref, _tag(branch), base


def _matches(target: Any, identity: _Identity) -> bool:
    if not isinstance(target, str) or not target:
        return False
    ref, tag, base = identity
    if ref is None:
        return tag is not None and tag == _target_name(target)
    if target.startswith("#") and ref.startswith("#"):
        return target == ref
    if urljoin(base, target) == urljoin(base, ref):
        return True
    return _is_bare_name(target) and _target_name(target) == schema_name(ref)


def discriminator_name(
    parent: Any, selected: Any, preferred: Optional[str] = None
) -> Optional[Tuple[str, str]]:
    """The ``discriminator.propertyName`` of *parent* and the value that
    names the *selected* branch: its key in ``discriminator.mapping`` (the
    *preferred* key, the one a selector named it by, when several refer to
    it), else the name of the schema it stands for. A branch that is
    neither is named only by a mapping that refers to its ``title``.
    ``None`` when there is no discriminator or no name."""
    disc = parent.get("discriminator") if isinstance(parent, dict) else None
    if not isinstance(disc, dict):
        return None
    prop = disc.get("propertyName")
    if not isinstance(prop, str) or not prop:
        return None
    mapping: Dict[str, Any] = disc.get("mapping")
    if not isinstance(mapping, dict):
        mapping = {}
    keys = list(mapping)
    if preferred in mapping:
        keys.insert(0, preferred)
    identity = _identity(selected)
    ref, tag, _ = identity
    if ref is not None or tag is not None:
        # an inline branch has no reference a mapping value could name
        for key in keys:
            if _matches(mapping[key], identity):
                return prop, key
    name = branch_schema_name(selected)
    if name is not None:
        return prop, name
    title = selected.get("title") if isinstance(selected, dict) else None
    if isinstance(title, str):
        for key in keys:
            if mapping_target_tail(mapping[key]) == title:
                return prop, key
    return None
