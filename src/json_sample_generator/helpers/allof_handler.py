from typing import Any, Dict, List, Optional, Set, Tuple

from jsonref import JsonRef

from .utils import unwrap_ref


def allof_merge(
    ctx: Dict[str, Any], visited: Optional[Set[str]] = None
) -> Dict[str, Any]:
    """
    Shallowly merge a schema with allOf by traversing and flattening parent
    chains (including nested allOf and $ref). Later entries override earlier
    ones at the top level. 'properties' is merged by key union; when two
    parts define the same property, both definitions are kept as an
    ``allOf`` so that a later part can refine an earlier one (a ``pattern``
    or ``maximum`` on top of a ``type``). 'required' lists are unioned
    while preserving order. JsonRef instances within property values are
    preserved (no deep copying).

    A ``oneOf``/``anyOf`` inherited from a parent is left out when one of
    its branches is, or is an inline ``allOf`` around, a schema being
    merged that extends that parent through ``allOf``: the parent lists
    its subtypes (``Pet: oneOf [Dog, Cat]``,
    ``Dog: allOf [Pet, ...]``), and a subtype stands for itself. The
    ``oneOf``/``anyOf`` of *ctx* itself is never left out. What an inline
    ``allOf`` branch adds to the subtype is merged in place of the list.

    Deduplication:
    - Repeated $ref parents are merged only once (by $ref string).
    - Direct dict instances are cycle-protected by object id.
    """
    # Unwrap if the ctx itself is a reference (to see allOf)
    root: Any = ctx.__subject__ if isinstance(ctx, JsonRef) else ctx

    if not isinstance(root, dict) or "allOf" not in root:
        # Nothing to merge; return as-is
        return root

    seen_refs: Set[str] = set(visited or set())
    seen_ids: Set[int] = set()
    # Every node flattened, as it was reached (a JsonRef keeps its name).
    flattened: List[Any] = []
    names: Optional[Set[Optional[str]]] = None

    def ref_key(node: Any) -> Optional[str]:
        if isinstance(node, JsonRef):
            try:
                ref = node.__reference__.get("$ref")
                return str(ref) if ref is not None else None
            except Exception:
                return None
        return None

    def flatten_allof(node: Any) -> List[Tuple[Any, Dict[str, Any]]]:
        """The parts of *node* to merge, each with the schema that owns
        it."""
        flattened.append(node)
        # Resolve references
        if isinstance(node, JsonRef):
            rk = ref_key(node)
            if rk is not None:
                if rk in seen_refs:
                    return []
                seen_refs.add(rk)
            node = node.__subject__

        if not isinstance(node, dict):
            return []

        # Cycle guard for inline dicts
        obj_id = id(node)
        if obj_id in seen_ids:
            return []
        seen_ids.add(obj_id)

        parts: List[Tuple[Any, Dict[str, Any]]] = []

        if "allOf" in node and isinstance(node["allOf"], list):
            for part in node["allOf"]:
                parts.extend(flatten_allof(part))

            # Siblings alongside allOf should be applied after its parents
            siblings = {k: v for k, v in node.items() if k != "allOf"}
            if siblings:
                parts.append(
                    (node, siblings)
                )  # shallow dict; values are preserved
        else:
            parts.append((node, node))

        return parts

    def is_merged(branch: Any, subject: Any) -> bool:
        # By identity, or by name: a recursive root is a copy of the schema
        # its $refs resolve to.
        from .discriminator import branch_schema_name

        nonlocal names
        if id(subject) in seen_ids:
            return True
        name = branch_schema_name(branch)
        if name is None:
            return False
        if names is None:
            names = {branch_schema_name(node) for node in flattened}
        return name in names

    def extends(node: Any, parent: Any, visited: Set[int]) -> bool:
        """True when *node* reaches *parent* through ``allOf``."""
        node = unwrap_ref(node)
        if node is parent:
            return True
        if not isinstance(node, dict) or id(node) in visited:
            return False
        visited.add(id(node))
        parts = node.get("allOf")
        return isinstance(parts, list) and any(
            extends(part, parent, visited) for part in parts
        )

    def candidates(branch: Any) -> List[Any]:
        """*branch* and, when it is an inline schema without a name, the
        parts of its ``allOf``: a subtype listed with a constraint on top,
        ``{"allOf": [$ref Dog, {"required": [...]}]}``."""
        from .discriminator import branch_schema_name

        if isinstance(branch, JsonRef) or not isinstance(branch, dict):
            return [branch]
        parts = branch.get("allOf")
        if not isinstance(parts, list) or branch_schema_name(branch):
            return [branch]
        return [branch, *parts]

    def subtype_constraints(owner: Any, branches: Any) -> Optional[List[Any]]:
        """None unless *branches* list a subtype of *owner* that is being
        merged. Otherwise what the branch listing it adds to the subtype:
        nothing for the subtype itself, the rest of an inline wrapper."""
        if not isinstance(branches, list):
            return None
        # Imported here: discriminator imports variants, which imports this
        # module.
        from .discriminator import _unwrap

        for branch in branches:
            for candidate in candidates(branch):
                subject = unwrap_ref(_unwrap(candidate))
                if subject is owner:
                    continue
                if not is_merged(candidate, subject):
                    continue
                if not extends(subject, owner, set()):
                    continue
                if candidate is branch:
                    return []
                rest = [p for p in branch["allOf"] if p is not candidate]
                rest.append({k: v for k, v in branch.items() if k != "allOf"})
                return rest
        return None

    def merge_required(dst: Dict[str, Any], incoming: Any) -> None:
        if incoming is None:
            return
        inc_list = list(incoming) if isinstance(incoming, list) else []
        cur = (
            list(dst.get("required", []))
            if isinstance(dst.get("required"), list)
            else []
        )
        # Deduplicate preserving order
        merged: List[Any] = []
        for x in cur + inc_list:
            if x not in merged:
                merged.append(x)
        if merged:
            dst["required"] = merged

    def merge_shallow(dst: Dict[str, Any], src: Dict[str, Any]) -> None:
        for k, v in src.items():
            if k == "properties":
                dst_props = dst.setdefault("properties", {})
                if isinstance(dst_props, dict) and isinstance(v, dict):
                    for pk, pv in v.items():
                        existing = dst_props.get(pk)
                        same_ref = ref_key(existing) is not None and ref_key(
                            existing
                        ) == ref_key(pv)
                        if existing is None or existing is pv or same_ref:
                            # preserve JsonRef wrappers; a property
                            # re-declared with the same $ref stays one ref
                            dst_props[pk] = pv
                        else:
                            # Both parts constrain this property: keep
                            # both, the way JSON Schema evaluates them.
                            dst_props[pk] = {"allOf": [existing, pv]}
                else:
                    # Replace if shapes differ
                    dst["properties"] = v
            elif k == "required":
                merge_required(dst, v)
            elif k == "allOf":
                # ignore here; handled by flatten_allof
                continue
            else:
                # Top-level override by last occurrence
                dst[k] = v

    # Flatten all parents across nested allOf/refs
    chain = flatten_allof(root)

    # Merge in order
    result: Dict[str, Any] = {}
    for owner, part in chain:
        added: List[Any] = []
        if owner is not root and ("oneOf" in part or "anyOf" in part):
            dropped = set()
            for kind in ("oneOf", "anyOf"):
                constraints = subtype_constraints(owner, part.get(kind))
                if constraints is not None:
                    dropped.add(kind)
                    added.extend(constraints)
            if dropped:
                part = {k: v for k, v in part.items() if k not in dropped}
        merge_shallow(result, part)
        for constraint in added:
            for _, extra in flatten_allof(constraint):
                merge_shallow(result, extra)

    return result
