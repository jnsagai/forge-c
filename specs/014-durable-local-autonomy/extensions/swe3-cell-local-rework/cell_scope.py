"""Pure scope decision. Native ownership and dependency evidence are adapter inputs.

Returns a destination only. It never closes a finding, enqueues work, or admits a cell.
"""
import re

GENERAL_REASONS = {"INTERFACE_AGREEMENT", "SHARED_RESOURCE", "END_TO_END_TRACE",
                   "AGGREGATE_LIMIT", "CROSS_DOMAIN_SAFETY", "INTEGRATION_CONSISTENCY"}


def labels(seq):
    return (isinstance(seq, list) and bool(seq)
            and all(isinstance(s, str) and s.strip() for s in seq)
            and len(set(seq)) == len(seq))


def route_cell(scope, parent, target):
    """The owner may consume frozen upstream inputs without editing their producers."""
    if not isinstance(scope, dict):
        return "HOLD", "MISSING_CELL_EVIDENCE"
    if scope.get("parent") != parent or scope.get("scope_id") != target:
        return "HOLD", "STALE_CELL_BINDING"
    if scope.get("complete") is not True or scope.get("inputs_current") is not True:
        return "HOLD", "DEPENDENCIES_UNRESOLVED"
    if not re.fullmatch("[0-9a-f]{64}", str(scope.get("impact_sha256", ""))):
        return "HOLD", "INVALID_IMPACT_REFERENCE"
    current, owner = scope.get("current"), scope.get("owner")
    if not all(isinstance(s, str) and s.strip() for s in (current, owner)):
        return "HOLD", "MISSING_CELL_ID"
    writes, checks, domains = [scope.get(k) for k in ("write_cells", "check_cells", "domains")]
    if not all(labels(x) for x in (writes, checks, domains)) or owner not in writes:
        return "HOLD", "INCOMPLETE_SCOPE"
    general = scope.get("general_review")
    reason = scope.get("reason")
    if type(general) is not bool or not isinstance(reason, str):
        return "HOLD", "UNKNOWN_REVIEW_SCOPE"
    affected = set(writes) | set(checks)
    if general:
        if len(domains) >= 2 and reason in GENERAL_REASONS:
            return "CROSS_DOMAIN", reason
        return "HOLD", "GENERAL_REVIEW_BASIS_INCOMPLETE"
    if reason:
        return "HOLD", "INCONSISTENT_REVIEW_SCOPE"
    if len(affected) > 1 or len(domains) > 1:
        return "COORDINATE", "RESOLVE_AT_NEAREST_SHARED_SCOPE"
    if current != owner:
        return "RETURN_TO_OWNER", "LOCAL_DEFECT_FOUND_ELSEWHERE"
    return "LOCAL", "OWNER_HAS_COMPLETE_SCOPE"


def audit_exit(owner, revision, inventory, records):
    """Report reconciliation gaps only. All 'verified' facts come from native replay.

    inventory maps unique obligation-occurrence IDs to the current cell scope and
    target. Rebuild it on the frozen exit revision, including discoveries and
    previously transferred open issues. This audit cannot authorize a transition.
    """
    if not (isinstance(owner, str) and owner.strip() and isinstance(revision, str)
            and re.fullmatch("[0-9a-f]{64}", revision)
            and isinstance(inventory, dict) and isinstance(records, list)):
        raise ValueError("INVALID_EXIT_SNAPSHOT")
    unresolved, closed, transfers = [], [], []
    indexed = {}
    for row in records:
        if not isinstance(row, dict):
            raise ValueError("INVALID_RECORD")
        key = row.get("obligation")
        if not isinstance(key, str) or not key or key not in inventory or key in indexed:
            raise ValueError("DUPLICATE_OR_UNKNOWN_OBLIGATION")
        indexed[key] = row
    if inventory and not labels(list(inventory)):
        raise ValueError("INVALID_OBLIGATION_ID")
    for key in sorted(inventory):
        entry = inventory[key]
        scope = entry["cell"]
        destination, _ = route_cell(scope, revision, entry["target"])
        row = indexed.get(key, {})
        if (destination == "HOLD" or scope.get("owner") != owner
                or row.get("owner") != owner or row.get("revision") != revision
                or row.get("verified") is not True
                or not isinstance(row.get("receipt"), str)
                or not re.fullmatch("[0-9a-f]{64}", row["receipt"])):
            unresolved.append(key)
        elif row.get("kind") == "INDEPENDENTLY_CLOSED":
            closed.append(key)
        elif (destination == "CROSS_DOMAIN" and row.get("kind") == "TRANSFERRED_OPEN"
              and row.get("retained_in_final_inventory") is True
              and row.get("acknowledged") is True):
            transfers.append(key)
        else:
            unresolved.append(key)
    return dict(unresolved=unresolved, independently_closed=closed, cross_domain_open=transfers,
                approval_credit=False)
