"""Supervised width backfill, frozen opening checklist and wayfinding parity.

The module wires the reconciled centimetre widths into the existing passage
registry so that ``passages.reason`` -- the same eligibility rule used by the
public ``find-passage`` search -- drives both the opening checklist and the
wayfinding answers.

Guarantees implemented here:

* the crew/range backfill choice is an explicit admin (duty supervisor)
  decision persisted with an append-only decision history;
* every intake batch has a natural ``batch`` identity: rerunning or retrying
  the identical batch returns the stored receipt and inserts no observation
  or entrance rows; a reused batch id with a different body is a conflict;
* an opening checklist is a draft until signed; signing freezes the entrance
  set (with a digest and per-row width/revision snapshot).  Late inspection
  records update the live registry and wayfinding but never rewrite a signed
  checklist -- prepare refuses a signed key and a new checklist key is used
  for a revised opening list.
"""
from hashlib import sha256
import json
import re

from domain import passages, publishing, widths
from runtime.errors import BusinessError


CREW_KEY_RE = re.compile(r"^[\w一-鿿][\w一-鿿\-]{0,39}$", re.UNICODE)


def digest(value):
    return sha256(json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False).encode("utf-8")).hexdigest()


def optional_field(body, key, limit=250):
    value = body.get(key)
    if value is None or value == "":
        return ""
    return passages.field(body, key, limit)


# ---------------------------------------------------------------------------
# Supervisor policy and crew conventions
# ---------------------------------------------------------------------------

def current_policy_row(conn):
    return conn.execute("SELECT * FROM width_policy WHERE id = 1").fetchone()


def require_policy(conn):
    row = current_policy_row(conn)
    if row is None:
        raise BusinessError(
            "Width backfill policy has not been decided by the duty supervisor; "
            "call set-width-policy with 'crew' or 'range' first",
            409, code="policy_undecided")
    return row["policy"]


def set_policy(conn, body, role=None):
    """Record the duty supervisor's crew-vs-range backfill decision."""
    policy = passages.field(body, "policy", 20)
    if policy not in widths.POLICIES:
        raise BusinessError("policy must be 'crew' (班组口径) or 'range' (读数范围)", 400)
    at = passages.number(body, "at", 1)
    reason = optional_field(body, "reason", 250) or f"Supervisor chose {policy} width backfill"
    actor = role or "admin"
    conn.execute(
        "INSERT INTO width_policy(id,policy,decided_by,decided_at,reason) VALUES(1,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET policy=excluded.policy, decided_by=excluded.decided_by, "
        "decided_at=excluded.decided_at, reason=excluded.reason",
        (policy, actor, at, reason))
    cursor = conn.execute(
        "INSERT INTO width_policy_decisions(policy,decided_by,at,reason) VALUES(?,?,?,?)",
        (policy, actor, at, reason))
    return {"policy": policy, "decision_seq": cursor.lastrowid,
            "decided_by": actor, "at": at, "reason": reason}


def policy_status(conn, body=None, role=None):
    row = current_policy_row(conn)
    history = conn.execute(
        "SELECT policy,decided_by,at,reason FROM width_policy_decisions ORDER BY id").fetchall()
    crews = conn.execute(
        "SELECT crew,label,convention,factor_cm,updated_at FROM width_crews ORDER BY crew").fetchall()
    return {
        "decision": dict(row) if row is not None else None,
        "effective_policy": row["policy"] if row is not None else None,
        "history": [dict(item) for item in history],
        "crews": [dict(item) for item in crews],
    }


def register_crew(conn, body, role=None):
    """Declare the measurement convention of an inspection crew."""
    crew = passages.field(body, "crew", 40)
    if not CREW_KEY_RE.match(crew):
        raise BusinessError("crew id must start with a letter/digit and contain only word chars or hyphens", 400)
    label = passages.field(body, "label", 80)
    convention = widths.canonical_unit(passages.field(body, "convention", 40))
    if convention not in widths.CONVENTION_FACTOR:
        raise BusinessError("crew convention must be 'cm' or 'old_tape'", 400)
    at = passages.number(body, "at", 1)
    factor = widths.CONVENTION_FACTOR[convention]
    existed = conn.execute("SELECT 1 FROM width_crews WHERE crew=?", (crew,)).fetchone()
    conn.execute(
        "INSERT INTO width_crews(crew,label,convention,factor_cm,updated_at) VALUES(?,?,?,?,?) "
        "ON CONFLICT(crew) DO UPDATE SET label=excluded.label, convention=excluded.convention, "
        "factor_cm=excluded.factor_cm, updated_at=excluded.updated_at",
        (crew, label, convention, factor, at))
    return {"crew": crew, "label": label, "convention": convention,
            "factor_cm": factor, "at": at, "created": existed is None}


def list_crews(conn, body=None, role=None):
    rows = conn.execute("SELECT * FROM width_crews ORDER BY crew").fetchall()
    return {"crews": [dict(row) for row in rows]}


# ---------------------------------------------------------------------------
# Idempotent batch ingestion and canonical width application
# ---------------------------------------------------------------------------

def _crews_map(conn):
    return {row["crew"]: row["convention"]
            for row in conn.execute("SELECT crew,convention FROM width_crews")}


def ingest_batch(conn, body, role=None):
    """Normalise and apply one batch of raw inspection sheets.

    Replaying the same ``batch`` with the same records returns the original
    receipt without writing anything.  A reused batch id with different
    records is a 409 conflict.
    """
    batch = passages.field(body, "batch", 80)
    campus = passages.field(body, "campus")
    created_at = passages.number(body, "at", 1)
    records = body.get("records")
    if not isinstance(records, list):
        raise BusinessError("records must be a list of inspection sheets", 400)
    policy = require_policy(conn)
    checksum = digest({"campus": campus, "records": records})

    old = conn.execute("SELECT * FROM width_batches WHERE batch=?", (batch,)).fetchone()
    if old is not None:
        if old["digest"] != checksum:
            raise BusinessError("Batch id was already used with different records",
                                409, code="batch_conflict")
        observed = conn.execute(
            "SELECT count(*) AS c FROM width_observations WHERE batch=?", (batch,)).fetchone()["c"]
        return {"batch": batch, "campus": campus, "policy": old["policy"], "reused": True,
                "records": old["record_count"], "observations": observed,
                "passages_updated": 0}

    normalised = widths.reconcile_records(records, policy, _crews_map(conn))
    for item in normalised:
        row = passages.get(conn, item["passage"])
        if row["campus"] != campus:
            raise BusinessError(f"Passage {item['passage']} belongs to another campus", 400)

    conn.execute(
        "INSERT INTO width_batches(batch,campus,policy,digest,record_count,created_at) "
        "VALUES(?,?,?,?,?,?)",
        (batch, campus, policy, checksum, len(normalised), created_at))
    conn.executemany(
        "INSERT INTO width_observations(record_id,batch,campus,passage,crew,raw_width,raw_unit,"
        "scale_factor,width_cm,basis,at,note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        [(item["record_id"], batch, campus, item["passage"], item["crew"], item["raw_width"],
          item["unit"], item["scale_factor"], item["width_cm"], item["basis"], item["at"],
          item["note"]) for item in normalised])

    winners = widths.canonical_winners(normalised)
    updates = []
    unchanged = 0
    for key, winner in sorted(winners.items()):
        row = passages.get(conn, key)
        if row["width_cm"] == winner["width_cm"]:
            unchanged += 1
            continue
        new_revision = row["revision"] + 1
        note = (f"宽度批次 {batch} 按{policy}口径补齐：原始{winner['raw_width']}"
                f"×{winner['scale_factor']}={winner['width_cm']}cm（{winner['basis']}）")[:250]
        conn.execute("UPDATE passageways SET width_cm=?, revision=? WHERE passage=?",
                     (winner["width_cm"], new_revision, key))
        conn.execute(
            "INSERT INTO constraint_events(passage,revision,at,note) VALUES(?,?,?,?)",
            (key, new_revision, winner["at"], note))
        updates.append({"passage": key, "width_cm": winner["width_cm"],
                        "revision": new_revision, "basis": winner["basis"],
                        "record_id": winner["record_id"]})
    return {"batch": batch, "campus": campus, "policy": policy, "reused": False,
            "records": len(normalised), "observations": len(normalised),
            "passages": len(winners), "passages_updated": len(updates),
            "passages_unchanged": unchanged, "width_updates": updates}


def preview_batch(conn, body, role=None):
    """Dry-run normalisation under the persisted (or explicitly supplied) policy."""
    campus = passages.field(body, "campus")
    records = body.get("records")
    policy = body.get("policy") or require_policy(conn)
    if policy not in widths.POLICIES:
        raise BusinessError(f"Unknown width backfill policy: {policy!r}", 400)
    normalised = widths.reconcile_records(records, policy, _crews_map(conn))
    winners = widths.canonical_winners(normalised)
    canonical = []
    for key, winner in sorted(winners.items()):
        row = conn.execute("SELECT width_cm FROM passageways WHERE passage=?", (key,)).fetchone()
        current = row["width_cm"] if row is not None else None
        canonical.append({"passage": key, "current_width_cm": current,
                          "canonical_width_cm": winner["width_cm"], "basis": winner["basis"],
                          "record_id": winner["record_id"],
                          "would_change": current != winner["width_cm"]})
    return {"campus": campus, "policy": policy, "records": len(normalised),
            "normalized": [{k: item[k] for k in (
                "record_id", "passage", "crew", "raw_width", "raw_unit", "scale_factor",
                "width_cm", "basis", "at")} for item in normalised],
            "canonical": canonical}


# ---------------------------------------------------------------------------
# Shared eligibility projection -- one rule for checklist and wayfinding
# ---------------------------------------------------------------------------

def compute_entries(conn, campus, at):
    """Evaluate every campus passage for every access cohort via the single rule."""
    entries = []
    for row in passages.campus_passages(conn, campus):
        for access in passages.ACCESS:
            blocked = passages.reason(row, access, at)
            entries.append({
                "passage": row["passage"], "access": access,
                "eligible": blocked is None, "blocked_by": blocked,
                "width_cm": row["width_cm"], "revision": row["revision"],
            })
    return entries


def entrance_sets(conn, body, role=None):
    """Return the canonical passable entrance sets per access cohort."""
    campus = passages.field(body, "campus")
    at = passages.number(body, "at", 1)
    entries = compute_entries(conn, campus, at)
    sets = {access: [] for access in passages.ACCESS}
    blocked_counts = {}
    for entry in entries:
        if entry["eligible"]:
            sets[entry["access"]].append(entry["passage"])
        elif entry["blocked_by"]:
            blocked_counts[entry["blocked_by"]] = blocked_counts.get(entry["blocked_by"], 0) + 1
    for access in sets:
        sets[access].sort()
    return {"campus": campus, "at": at, "total_passages": len(entries) // len(passages.ACCESS),
            "entrance_sets": sets, "blocked_counts": blocked_counts, "entries": entries}


# ---------------------------------------------------------------------------
# Opening checklist with signing-time snapshot
# ---------------------------------------------------------------------------

def entries_digest(entries):
    rows = sorted(
        ([entry["passage"], entry["access"], int(entry["eligible"]),
          entry["blocked_by"], entry["width_cm"], entry["revision"]] for entry in entries),
        key=lambda row: (row[0], row[1]))
    return digest(rows)


def _cohort_view(entries):
    cohorts = {access: {"entrances": [], "entries": []} for access in passages.ACCESS}
    for entry in entries:
        view = {"passage": entry["passage"], "eligible": bool(entry["eligible"]),
                "blocked_by": entry["blocked_by"], "width_cm": entry["width_cm"],
                "revision": entry["revision"]}
        cohorts[entry["access"]]["entries"].append(view)
        if entry["eligible"]:
            cohorts[entry["access"]]["entrances"].append(entry["passage"])
    for access in cohorts:
        cohorts[access]["entrances"].sort()
        cohorts[access]["entries"].sort(key=lambda item: item["passage"])
    return cohorts


def _stored_entries(conn, checklist):
    return [dict(row) for row in conn.execute(
        "SELECT passage,access,eligible,blocked_by,width_cm,revision,at "
        "FROM opening_entries WHERE checklist=? ORDER BY passage,access", (checklist,))]


def _payload(conn, checklist):
    head = conn.execute(
        "SELECT * FROM opening_checklists WHERE checklist=?", (checklist,)).fetchone()
    if head is None:
        raise BusinessError("Opening checklist unavailable", 404)
    entries = _stored_entries(conn, checklist)
    return {
        "checklist": checklist, "campus": head["campus"], "batch": head["batch"],
        "policy": head["policy"], "status": head["status"], "created_at": head["created_at"],
        "signed_at": head["signed_at"], "signed_by": head["signed_by"], "digest": head["digest"],
        "eligible_rows": head["eligible_rows"], "cohorts": _cohort_view(entries),
    }


def prepare_checklist(conn, body, role=None):
    """(Re)build the draft entrance set from the reconciled live registry."""
    key = passages.field(body, "checklist", 80)
    campus = passages.field(body, "campus")
    at = passages.number(body, "at", 1)
    batch = body.get("batch")
    if batch is not None:
        if not isinstance(batch, str) or not batch.strip():
            raise BusinessError("batch must be text", 400)
        batch = batch.strip()
        if conn.execute("SELECT 1 FROM width_batches WHERE batch=?", (batch,)).fetchone() is None:
            raise BusinessError("Referenced width batch does not exist", 404)
    head = conn.execute(
        "SELECT * FROM opening_checklists WHERE checklist=?", (key,)).fetchone()
    if head is not None and head["status"] == "signed":
        raise BusinessError(
            "Opening checklist is signed and keeps its signing-time entrances; "
            "prepare a new checklist key for a revised opening list",
            409, code="checklist_frozen")
    policy_row = current_policy_row(conn)
    policy = policy_row["policy"] if policy_row is not None else (head["policy"] if head else "none")
    entries = compute_entries(conn, campus, at)

    if head is None:
        conn.execute(
            "INSERT INTO opening_checklists(checklist,campus,batch,policy,status,created_at,"
            "eligible_rows) VALUES(?,?,?,?,'draft',?,0)",
            (key, campus, batch, policy, at))
    else:
        conn.execute(
            "UPDATE opening_checklists SET campus=?, batch=COALESCE(?,batch), policy=? WHERE checklist=?",
            (campus, batch, policy, key))
    conn.executemany(
        "INSERT INTO opening_entries(checklist,passage,access,eligible,blocked_by,width_cm,revision,at) "
        "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(checklist,passage,access) DO UPDATE SET "
        "eligible=excluded.eligible, blocked_by=excluded.blocked_by, width_cm=excluded.width_cm, "
        "revision=excluded.revision, at=excluded.at",
        [(key, entry["passage"], entry["access"], int(entry["eligible"]), entry["blocked_by"],
          entry["width_cm"], entry["revision"], at) for entry in entries])
    eligible_rows = sum(1 for entry in entries if entry["eligible"])
    conn.execute("UPDATE opening_checklists SET eligible_rows=? WHERE checklist=?",
                 (eligible_rows, key))
    payload = _payload(conn, key)
    payload["prepared"] = True
    payload["draft_digest"] = entries_digest(entries)
    return payload


def sign_checklist(conn, body, role=None):
    """Freeze the draft's entrance set as the signed opening checklist."""
    key = passages.field(body, "checklist", 80)
    at = passages.number(body, "at", 1)
    reason = optional_field(body, "reason", 250)
    head = conn.execute(
        "SELECT * FROM opening_checklists WHERE checklist=?", (key,)).fetchone()
    if head is None:
        raise BusinessError("Opening checklist unavailable; prepare it first", 404)
    if head["status"] == "signed":
        raise BusinessError("Opening checklist is already signed; its entrance set is frozen",
                            409, code="already_signed")
    rows = _stored_entries(conn, key)
    if not rows:
        raise BusinessError("Cannot sign an empty opening checklist", 409)
    checksum = entries_digest(rows)
    actor = role or "admin"
    conn.execute(
        "UPDATE opening_checklists SET status='signed', signed_at=?, signed_by=?, digest=? "
        "WHERE checklist=?", (at, actor, checksum, key))
    payload = _payload(conn, key)
    payload["signed"] = True
    if reason:
        payload["sign_reason"] = reason
    return payload


def read_checklist(conn, body, role=None):
    """Read a checklist; signed checklists always return their frozen snapshot."""
    return _payload(conn, passages.field(body, "checklist", 80))


def consistency_report(conn, body, role=None):
    """Compare a checklist snapshot against the live reconciled registry at ``at``."""
    key = passages.field(body, "checklist", 80)
    at = passages.number(body, "at", 1)
    head = conn.execute(
        "SELECT * FROM opening_checklists WHERE checklist=?", (key,)).fetchone()
    if head is None:
        raise BusinessError("Opening checklist unavailable", 404)
    frozen_rows = _stored_entries(conn, key)
    frozen_digest_now = entries_digest(frozen_rows)
    digest_intact = head["digest"] is None or head["digest"] == frozen_digest_now

    live_rows = compute_entries(conn, head["campus"], at)
    frozen_map = {(row["passage"], row["access"]): row for row in frozen_rows}
    live_map = {(row["passage"], row["access"]): row for row in live_rows}
    changes = []
    for pair in sorted(set(frozen_map) | set(live_map)):
        frozen = frozen_map.get(pair)
        live = live_map.get(pair)
        if frozen is None or live is None:
            changes.append({"passage": pair[0], "access": pair[1], "kind": "missing_side"})
            continue
        if bool(frozen["eligible"]) != live["eligible"] or frozen["blocked_by"] != live["blocked_by"] \
                or frozen["width_cm"] != live["width_cm"] or frozen["revision"] != live["revision"]:
            changes.append({
                "passage": pair[0], "access": pair[1],
                "frozen": {"eligible": bool(frozen["eligible"]), "blocked_by": frozen["blocked_by"],
                           "width_cm": frozen["width_cm"], "revision": frozen["revision"]},
                "live": {"eligible": live["eligible"], "blocked_by": live["blocked_by"],
                         "width_cm": live["width_cm"], "revision": live["revision"]},
                "eligibility_flipped": bool(frozen["eligible"]) != live["eligible"],
            })
    frozen_sets = {access: sorted(row["passage"] for row in frozen_rows
                                  if row["access"] == access and row["eligible"])
                   for access in passages.ACCESS}
    live_sets = {access: sorted(row["passage"] for row in live_rows if row["access"] == access
                                and row["eligible"])
                 for access in passages.ACCESS}
    diffs = {}
    for access in passages.ACCESS:
        frozen_set, live_set = set(frozen_sets[access]), set(live_sets[access])
        diffs[access] = {"added_live": sorted(live_set - frozen_set),
                         "removed_live": sorted(frozen_set - live_set)}
    return {
        "checklist": key, "status": head["status"], "at": at,
        "signed_digest": head["digest"], "stored_digest": frozen_digest_now,
        "digest_intact": digest_intact,
        "frozen_sets": frozen_sets, "live_sets": live_sets,
        "entrance_changes": changes, "set_diffs": diffs,
        "matches_live": not changes,
    }


# ---------------------------------------------------------------------------
# Bulk public wayfinding: many queries on one connection / one width snapshot
# ---------------------------------------------------------------------------

def batch_search(conn, body, role=None):
    """Run many public ``find-passage`` queries through the same live rules.

    Each query is the real ``publishing.search`` path (same ranker, same guard
    and same ``passages.reason`` width rule); only the connection and the
    registry snapshot are shared so 5000 opening-preflight queries finish in
    the ten-second budget.
    """
    campus = passages.field(body, "campus")
    at = passages.number(body, "at", 1)
    queries = body.get("queries")
    if not isinstance(queries, list) or not queries:
        raise BusinessError("queries must be a non-empty list", 400)
    if len(queries) > 10_000:
        raise BusinessError("batch wayfinding limit is 10000 queries", 400)
    results = []
    for index, query in enumerate(queries):
        if not isinstance(query, dict):
            raise BusinessError(f"Query {index} must be an object", 400)
        answer = publishing.search(conn, {
            "campus": campus,
            "query": passages.field(query, "query", 360),
            "access": passages.mode(query),
            "at": at,
        })
        results.append({"index": index, "query": query["query"], "access": query["access"],
                        "available": answer["available"], "routes": answer["routes"]})
    return {"campus": campus, "at": at, "count": len(results), "results": results}
