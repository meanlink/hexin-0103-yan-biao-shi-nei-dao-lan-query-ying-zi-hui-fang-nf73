"""Deterministic opening acceptance: 500 inspections and 5000 wayfinding queries.

The scenario reproduces the ticket's situation end to end on a disposable
store (or a caller-owned connection):

1. new centimetre sheets and old-tape sheets (raw tens meaning 2.x metres);
2. the duty supervisor's persisted crew-vs-range decision;
3. one idempotent 500-record batch that normalises widths into the registry;
4. the opening checklist and the public wayfinding reading the same widths;
5. signing the checklist and proving its entrance set is frozen against late
   records and batch reruns;
6. timing the 500 inspections plus 5000 queries against the 10-second gate.

`run_acceptance` returns a JSON-safe report; `ok` is true only when every
acceptance invariant holds and the checked workload finishes within ten
seconds.
"""
import time

from domain import opening, passages, seed, widths

CAMPUS = seed.CAMPUS
OPEN_AT = seed.NOW + 1200
CHECKLIST = "CL-OPENING-2026-12-09"
BATCH = "BATCH-OPENING-500"
LATE_BATCH = "BATCH-LATE-AFTER-SIGN"
CREW_NEW = "CREW-NEW-CM"
CREW_OLD = "CREW-OLD-TAPE"
N_PASSAGES = 60
INSPECTIONS = 500
QUERIES = 5000
TIME_LIMIT_SECONDS = 10.0


def passage_specs(count=N_PASSAGES):
    """Deterministic corridor mix covering the story's ambiguous widths."""
    specs = []
    for i in range(count):
        key = f"OP{i:03d}"
        if i < 10:
            # Two-plus metre corridors whose old-tape reading is twenty-something.
            kind, width, stairs, lift, cn = "old_wide", 205 + i * 10, 0, 0, "旧尺宽厅"
        elif i < 22:
            # Genuinely narrow passages recorded in centimetres (tens of cm).
            kind, width, stairs, lift, cn = "narrow", 42 + (i - 10) * 4, 0, 0, "真窄道"
        elif i < 30:
            # Narrow stair corridors without a lift.
            kind, width, stairs, lift, cn = "step_narrow", 70 + (i - 22), 1, 0, "台阶窄道"
        else:
            kind = "wide"
            width = 95 + ((i - 30) * 13 % 300)
            stairs, lift, cn = 0, 1 if i % 3 == 0 else 0, "展廊入口"
        specs.append({
            "passage": key,
            "segment": f"开馆入口 {key} {cn} 展厅通道编号{i}",
            "width_cm": width,
            "stairs": stairs,
            "lift": lift,
            "kind": kind,
        })
    return specs


def build_records(specs, total=INSPECTIONS):
    """Build exactly ``total`` raw inspection sheets for the same corridors."""
    records = []
    for i, spec in enumerate(specs):
        width = spec["width_cm"]
        records.append({
            "record_id": f"NEW-{i:03d}-A", "passage": spec["passage"],
            "crew": CREW_NEW, "unit": "cm", "raw_width": width,
            "at": OPEN_AT - 300 + i, "note": "新班组厘米巡检单",
        })
        records.append({
            "record_id": f"OLD-{i:03d}-A", "passage": spec["passage"],
            "crew": CREW_OLD, "unit": None, "raw_width": width // 10,
            "at": OPEN_AT - 500 + i, "note": "旧班组旧量尺单未写量尺",
        })
    k = 0
    while len(records) < total:
        i = k % len(specs)
        spec = specs[i]
        width = spec["width_cm"]
        if k % 2 == 0:
            record = {
                "record_id": f"XNEW-{k:04d}", "passage": spec["passage"],
                "crew": CREW_NEW, "unit": "cm", "raw_width": width,
                "at": OPEN_AT - 1000 + (k % 700), "note": "新单复测宽度",
            }
        else:
            record = {
                "record_id": f"XOLD-{k:04d}", "passage": spec["passage"],
                "crew": CREW_OLD, "unit": None, "raw_width": width // 10,
                "at": OPEN_AT - 1000 + (k % 700), "note": "旧尺读数补录",
            }
        records.append(record)
        k += 1
    return records[:total]


def build_queries(specs, total=QUERIES):
    """Cycle one unique-token query per corridor/cohort so targets are exact."""
    pool = []
    for spec in specs:
        for access in passages.ACCESS:
            pool.append({"query": spec["passage"], "access": access,
                         "target": spec["passage"], "kind": spec["kind"]})
    queries = []
    for seq in range(total):
        item = dict(pool[seq % len(pool)])
        item["seq"] = seq
        queries.append(item)
    return queries


def naive_impact(conn, specs, at):
    """Quantify the defect if old raw tens were entered as centimetres."""
    registry = {row["passage"]: row for row in passages.campus_passages(conn, CAMPUS)}
    report = {}
    total_missing = 0
    for access in passages.ACCESS:
        cases = []
        true_eligible = naive_eligible = 0
        for spec in specs:
            row = registry[spec["passage"]]
            true_row = {**dict(row), "width_cm": spec["width_cm"]}
            naive_width = max(1, spec["width_cm"] // 10)
            naive_row = {**dict(row), "width_cm": naive_width}
            true_blocked = passages.reason(true_row, access, at)
            naive_blocked = passages.reason(naive_row, access, at)
            true_eligible += true_blocked is None
            naive_eligible += naive_blocked is None
            if true_blocked is None and naive_blocked is not None:
                cases.append({
                    "passage": spec["passage"], "kind": spec["kind"],
                    "physical_cm": spec["width_cm"], "naive_raw_as_cm": naive_width,
                    "naive_reason": naive_blocked,
                })
        report[access] = {"true_eligible": true_eligible, "naive_eligible": naive_eligible,
                          "missing_entrances": len(cases), "cases": cases}
        total_missing += len(cases)
    report["total_missing_cases"] = total_missing
    return report


def aggregate_queries(specs, results, sets):
    hidden = []
    served = 0
    for spec, result in zip(specs, results):
        route_ids = [route["passage"] for route in result["routes"]]
        served += int(result["available"])
        target = spec.get("target")
        if target is not None:
            eligible = target in sets["entrance_sets"][spec["access"]]
            if eligible and target not in route_ids:
                hidden.append({"seq": spec["seq"], "target": target, "access": spec["access"]})
    return {"total": len(results), "served": served, "empty": len(results) - served,
            "eligible_targets_hidden": len(hidden), "hidden_cases": hidden[:20]}


def policy_probe():
    return {
        "crew_old_21": widths.normalize_width(21, crew_convention="old_tape", policy="crew",
                                              record_id="probe"),
        "crew_new_75": widths.normalize_width(75, crew_convention="cm", policy="crew",
                                               record_id="probe"),
        "range_bare_21": widths.normalize_width(21, policy="range", record_id="probe"),
        "range_bare_75": widths.normalize_width(75, policy="range", record_id="probe"),
        "range_anchor_21_vs_210": widths.normalize_width(
            21, policy="range", anchor_widths=[210], record_id="probe"),
        "range_anchor_75_vs_75": widths.normalize_width(
            75, policy="range", anchor_widths=[75], record_id="probe"),
    }


def run_acceptance(conn, *, inspections=INSPECTIONS, queries=QUERIES, policy="crew"):
    """Run the full opening acceptance and return a JSON-safe report."""
    started = time.perf_counter()
    seed.seed(conn)
    specs = passage_specs(N_PASSAGES)
    for spec in specs:
        # Existing registry rows with a placeholder width and a valid opening window.
        passages.inspect(conn, {
            "passage": spec["passage"], "campus": CAMPUS, "segment": spec["segment"],
            "width_cm": 100, "stairs": bool(spec["stairs"]), "lift": bool(spec["lift"]),
            "at": OPEN_AT - 7200, "expires": OPEN_AT + 86400,
            "note": "开馆前既有巡检登记，宽度待跨班组归一", "expected": 0,
        })
    opening.register_crew(conn, {"crew": CREW_NEW, "label": "新班组（厘米单）",
                                 "convention": "cm", "at": OPEN_AT - 86400})
    opening.register_crew(conn, {"crew": CREW_OLD, "label": "老班组（旧量尺）",
                                 "convention": "old_tape", "at": OPEN_AT - 86400})
    decision = opening.set_policy(conn, {
        "policy": policy, "at": OPEN_AT - 3600,
        "reason": "值班主管裁定：旧单按" + ("班组口径" if policy == "crew" else "读数范围") + "补齐",
    }, role="admin")

    records = build_records(specs, inspections)
    query_specs = build_queries(specs, queries)
    setup_seconds = time.perf_counter() - started

    defect = naive_impact(conn, specs, OPEN_AT)

    main_body = {"batch": BATCH, "campus": CAMPUS, "at": OPEN_AT - 1800, "records": records}
    timed = time.perf_counter()
    ingest = opening.ingest_batch(conn, main_body, role="operator")
    ingest_seconds = time.perf_counter() - timed

    sets = opening.entrance_sets(conn, {"campus": CAMPUS, "at": OPEN_AT})

    query_body = {"campus": CAMPUS, "at": OPEN_AT,
                  "queries": [{"query": q["query"], "access": q["access"]} for q in query_specs]}
    timed = time.perf_counter()
    bench = opening.batch_search(conn, query_body, role="viewer")
    query_seconds = time.perf_counter() - timed
    qstats = aggregate_queries(query_specs, bench["results"], sets)

    draft = opening.prepare_checklist(conn, {
        "checklist": CHECKLIST, "campus": CAMPUS, "at": OPEN_AT, "batch": BATCH})
    draft_sets = {access: set(draft["cohorts"][access]["entrances"]) for access in passages.ACCESS}
    live_sets = {access: set(sets["entrance_sets"][access]) for access in passages.ACCESS}
    draft_matches_live = draft_sets == live_sets

    signed = opening.sign_checklist(conn, {
        "checklist": CHECKLIST, "at": OPEN_AT, "reason": "开馆清单签发，冻结签发时入口集"}, role="admin")
    frozen_digest = signed["digest"]
    frozen_sets = {access: set(signed["cohorts"][access]["entrances"]) for access in passages.ACCESS}
    frozen_rows = sum(len(signed["cohorts"][access]["entries"]) for access in passages.ACCESS)

    late_records = [
        {"record_id": "LATE-0001", "passage": "OP000", "crew": CREW_NEW, "unit": "cm",
         "raw_width": 212, "at": OPEN_AT + 700, "note": "晚到复测：旧尺宽厅净宽212cm"},
        {"record_id": "LATE-0002", "passage": "OP010", "crew": CREW_NEW, "unit": "cm",
         "raw_width": 96, "at": OPEN_AT + 700, "note": "晚到复测：窄道拓宽后净宽96cm"},
        {"record_id": "LATE-0003", "passage": "OP001", "crew": CREW_OLD, "unit": None,
         "raw_width": 21, "at": OPEN_AT + 700, "note": "晚到旧尺单：二十多即两米一"},
    ]
    late_body = {"batch": LATE_BATCH, "campus": CAMPUS, "at": OPEN_AT + 700,
                "records": late_records}
    late_ingest = opening.ingest_batch(conn, late_body, role="operator")

    read_after_late = opening.read_checklist(conn, {"checklist": CHECKLIST})
    read_sets = {access: set(read_after_late["cohorts"][access]["entrances"])
                 for access in passages.ACCESS}
    frozen_intact = (read_after_late["digest"] == frozen_digest and read_sets == frozen_sets)
    consistency = opening.consistency_report(conn, {"checklist": CHECKLIST, "at": OPEN_AT + 700})
    live_late = opening.entrance_sets(conn, {"campus": CAMPUS, "at": OPEN_AT + 700})

    rerun_main = opening.ingest_batch(conn, main_body, role="operator")
    rerun_late = opening.ingest_batch(conn, late_body, role="operator")
    read_after_rerun = opening.read_checklist(conn, {"checklist": CHECKLIST})
    frozen_after_rerun = read_after_rerun["digest"] == frozen_digest

    observation_count = conn.execute("SELECT count(*) FROM width_observations").fetchone()[0]
    batch_count = conn.execute("SELECT count(*) FROM width_batches").fetchone()[0]
    entry_count = conn.execute(
        "SELECT count(*) FROM opening_entries WHERE checklist=?", (CHECKLIST,)).fetchone()[0]
    campus_passage_total = len(passages.campus_passages(conn, CAMPUS))

    check_seconds = ingest_seconds + query_seconds
    invariants = {
        "supervisor_policy_decided": decision["policy"] == policy,
        "batch_500_records_loaded": ingest["records"] == inspections
        and ingest["observations"] == inspections,
        "old_anchor_20s_restored_as_200cm_plus": all(
            f"OP{i:03d}" in sets["entrance_sets"]["wide"] and
            f"OP{i:03d}" in sets["entrance_sets"]["step_free"] for i in range(10)),
        "genuine_narrow_tens_kept_blocked": all(
            f"OP{i:03d}" not in sets["entrance_sets"]["wide"] and
            f"OP{i:03d}" not in sets["entrance_sets"]["step_free"] for i in range(10, 22)),
        "draft_checklist_equals_live_entrance_sets": draft_matches_live,
        "public_wayfinding_hides_no_eligible_target": qstats["eligible_targets_hidden"] == 0,
        "all_5000_queries_executed": qstats["total"] == queries and len(bench["results"]) == queries,
        "signed_checklist_frozen_against_late_records": frozen_intact and frozen_after_rerun,
        "late_records_still_update_live_registry": (
            "OP010" in live_late["entrance_sets"]["wide"]
            and "OP010" not in frozen_sets["wide"]),
        "rerun_same_batch_reuses_without_new_rows": (
            rerun_main["reused"] is True and rerun_late["reused"] is True),
        "observation_rows_exact": observation_count == inspections + len(late_records),
        "checklist_entry_rows_fixed": entry_count == 3 * campus_passage_total == frozen_rows,
        "within_ten_seconds": check_seconds < TIME_LIMIT_SECONDS,
    }
    report = {
        "ok": all(invariants.values()),
        "policy": policy,
        "clock": {"open_at": OPEN_AT, "limit_seconds": TIME_LIMIT_SECONDS},
        "scale": {"new_passages": N_PASSAGES, "campus_passages_total": campus_passage_total,
                  "inspections": inspections, "queries": queries},
        "timings_seconds": {
            "setup": round(setup_seconds, 4),
            "ingest_500": round(ingest_seconds, 4),
            "query_5000": round(query_seconds, 4),
            "check_total": round(check_seconds, 4),
            "wall_total": round(time.perf_counter() - started, 4),
        },
        "policy_decision": decision,
        "crews": [opening.list_crews(conn)["crews"][i] for i in range(2)],
        "ingest": ingest,
        "late_ingest": late_ingest,
        "rerun": {"main": rerun_main, "late": rerun_late},
        "naive_width_defect_reproduction": defect,
        "entrance_sets_at_opening": sets["entrance_sets"],
        "blocked_counts_at_opening": sets["blocked_counts"],
        "checklist": {
            "key": CHECKLIST, "draft_digest": draft["draft_digest"],
            "signed_digest": frozen_digest, "frozen_entry_rows": frozen_rows,
            "frozen_sets": {access: sorted(entries) for access, entries in frozen_sets.items()},
        },
        "query_benchmark": qstats,
        "late_consistency": consistency,
        "live_sets_after_late": live_late["entrance_sets"],
        "row_counts": {"width_observations": observation_count, "width_batches": batch_count,
                      "opening_entries": entry_count},
        "policy_probe": policy_probe(),
        "invariants": invariants,
    }
    return report
