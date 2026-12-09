"""Score paired shadow requests and veto cohorts with non-usable results."""
from collections import defaultdict
from hashlib import sha256
import json

from domain import judgements, passages, shadow
from runtime.errors import BusinessError

PAIR_MINIMUM = 2
MAX_TRACES = 600


def get(conn,key):
    row = conn.execute("SELECT * FROM comparison_runs WHERE comparison=?",(key,)).fetchone()
    if not row:
        raise BusinessError("Comparison not found",404)
    return row


def inputs(conn,book,control,proposal,start,end):
    clean = conn.execute(
        "SELECT p.trace,p.at,p.observed_query,l.* FROM traffic_pairs p JOIN route_labels l USING(book,scenario) "
        "WHERE p.book=? AND control_build=? AND shadow_build=? AND p.at>=? AND p.at<? AND clean=1 "
        "ORDER BY p.trace LIMIT ?", (book,control,proposal,start,end,MAX_TRACES+1)
    ).fetchall()
    if len(clean)>MAX_TRACES:
        raise BusinessError("Close the trace interval to at most 600 accepted observations",400)
    return clean


def input_digest(conn, book, control, proposed, start, end):
    traces = inputs(conn,book["book"],control["build"],proposed["build"],start,end)
    surveyed = passages.campus_passages(conn,book["campus"])
    fingerprint = (book["digest"],control["version"],proposed["version"],control["checksum"],proposed["checksum"],
                   [tuple(row) for row in traces],[tuple(row) for row in surveyed])
    return sha256(json.dumps(fingerprint,ensure_ascii=False).encode()).hexdigest(),traces


def reciprocal(rows, picked):
    for rank, item in enumerate(rows,start=1):
        if item["passage"] == picked and not item["blocked"]:
            return 1/rank
    return 0.0


def evaluate(conn, book, baseline, proposal, start, end):
    stamp, traces = input_digest(conn,book,baseline,proposal,start,end)
    per_access = defaultdict(list)
    cases = []
    for sample in traces:
        over = sample["access"]
        base = shadow.scores(conn,baseline,sample["observed_query"],over,sample["at"])
        trial = shadow.scores(conn,proposal,sample["observed_query"],over,sample["at"])
        before = reciprocal(base,sample["good"])
        after = reciprocal(trial,sample["good"])
        violation = bool(trial and (trial[0]["blocked"] or trial[0]["passage"] == sample["avoid"]))
        per_access[over].append((before,after,violation,sample["weight"],sample["scenario"]))
        cases.append((sample["trace"],sample["scenario"],over,before,after,int(violation),
                      json.dumps({"baseline_top":base[:3],"shadow_top":trial[:3]})))
    metrics = {}
    for access in passages.ACCESS:
        votes = per_access[access]
        weights = sum(item[3] for item in votes) or 1
        metrics[access] = {
            "traces":len(votes),
            "distinct":len({item[4] for item in votes}),
            "delta":round(sum((item[1]-item[0])*item[3] for item in votes)/weights,5),
            "blocked_top":sum(item[2] for item in votes)
        }
    return stamp,metrics,cases


def decide(metrics):
    if any(item["blocked_top"] for item in metrics.values()):
        return "blocked","inaccessible_result"
    if any(item["distinct"] < PAIR_MINIMUM for item in metrics.values()):
        return "blocked","insufficient_distinct_queries"
    if any(metrics[access]["delta"] < 0 for access in ("wide","step_free")):
        return "blocked","access_cohort_regressed"
    if sum(item["delta"] for item in metrics.values()) < 0:
        return "blocked","overall_regressed"
    return "ready","all_gates_passed"


def run(conn,body,role=None):
    key = passages.field(body,"comparison")
    book = judgements.get(conn,passages.field(body,"book"))
    baseline = shadow.build(conn,passages.field(body,"control"))
    proposed = shadow.build(conn,passages.field(body,"shadow"))
    start,end = passages.number(body,"start",1),passages.number(body,"end",1)
    if baseline["build"] == proposed["build"] or baseline["disabled"] or proposed["disabled"]:
        raise BusinessError("Comparison needs distinct active builds")
    if not book["sealed"] or start>=end or end-start>86400*7:
        raise BusinessError("Comparison requires sealed labels and a replay window within a week")
    if any(item["campus"] != book["campus"] for item in (baseline,proposed)):
        raise BusinessError("Cross-campus trust boundary")
    stamp,metrics,cases = evaluate(conn,book,baseline,proposed,start,end)
    result,reason = decide(metrics)
    conn.execute("INSERT INTO comparison_runs VALUES(?,?,?,?,?,?,?,?,?,?)",
                 (key,book["book"],baseline["build"],proposed["build"],start,end,book["digest"],stamp,result,reason))
    conn.executemany("INSERT INTO comparison_cases VALUES(?,?,?,?,?,?,?,?)",
                     [(key,*item) for item in cases])
    return {"comparison":key,"result":result,"reason":reason,"input_digest":stamp,
            "cohorts":metrics,"sampled":len(cases)}


def failures(conn, body, role=None):
    key = passages.field(body,"comparison")
    run = get(conn,key)
    cases = conn.execute(
        "SELECT * FROM comparison_cases WHERE comparison=? AND (forbidden_first=1 OR proposed_score<control_score) "
        "ORDER BY forbidden_first DESC,access,trace", (key,)
    )
    return {"comparison":key,"result":run["outcome"],"reason":run["reason"],
            "failures":[{**dict(row),"details":json.loads(row["details"])} for row in cases]}


def cohort_details(conn, body, role=None):
    comparison = get(conn, passages.field(body, "comparison"))
    access = passages.mode(body)
    order = conn.execute(
        "SELECT trace,scenario,control_score,proposed_score,forbidden_first FROM comparison_cases "
        "WHERE comparison=? AND access=? ORDER BY scenario,trace",
        (comparison["comparison"],access)
    ).fetchall()
    unique = len({row["scenario"] for row in order})
    return {"comparison":comparison["comparison"],"access":access,
            "distinct_queries":unique,"enough_for_review":unique>=PAIR_MINIMUM,
            "cases":[dict(row) for row in order]}


def missing_cases(conn,body,role=None):
    scan = get(conn,passages.field(body,"comparison"))
    modes = {item: [] for item in passages.ACCESS}
    current = conn.execute(
        "SELECT l.scenario,l.access,COUNT(c.trace) AS accepted "
        "FROM route_labels l LEFT JOIN comparison_cases c ON l.scenario=c.scenario AND c.comparison=? "
        "WHERE l.book=? GROUP BY l.scenario,l.access ORDER BY l.access,l.scenario",
        (scan["comparison"],scan["book"])
    )
    for item in current:
        modes[item["access"]].append({"scenario":item["scenario"],"accepted":item["accepted"]})
    return {"comparison":scan["comparison"],"cohorts":modes,
            "missing":sum(item["accepted"]==0 for values in modes.values() for item in values)}
