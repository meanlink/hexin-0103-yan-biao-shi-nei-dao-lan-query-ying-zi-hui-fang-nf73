"""Move the live campus head only after an exact, current shadow comparison."""
from domain import judgements, passages, replay, shadow
from runtime.errors import BusinessError


def head(conn,campus):
    row = conn.execute("SELECT * FROM publishing_heads WHERE campus=?",(campus,)).fetchone()
    if row is None:
        raise BusinessError("Campus has no active route build",404)
    return row


def initialise(conn,body,role=None):
    code = passages.field(body,"build")
    campus = passages.field(body,"campus")
    row = shadow.build(conn,code)
    if row["campus"] != campus or row["disabled"]:
        raise BusinessError("Initial build cannot serve this campus")
    at = passages.number(body,"at",1)
    conn.execute("INSERT INTO publishing_heads VALUES(?,?,1,?)",(campus,code,at))
    return {"campus":campus,"build":code,"revision":1}


def promote(conn,body,role=None):
    campus = passages.field(body,"campus")
    current = head(conn,campus)
    expected = passages.number(body,"expected",1)
    now = passages.number(body,"at",1)
    if current["revision"] != expected or now < current["switched"]:
        raise BusinessError("Campus head changed before review")
    comparison = replay.get(conn,passages.field(body,"comparison"))
    if comparison["outcome"] != "ready" or current["build"] != comparison["control"]:
        raise BusinessError("Comparison did not clear the live control gate")
    if not comparison["checked"] <= now < comparison["checked"] + 86400:
        raise BusinessError("Comparison review is outside the publication window")
    book = judgements.get(conn,comparison["book"])
    control = shadow.build(conn,comparison["control"])
    proposed = shadow.build(conn,comparison["shadow"])
    if book["campus"] != campus or proposed["disabled"] or comparison["book_digest"] != book["digest"]:
        raise BusinessError("Publication inputs changed")
    stamp,traces = replay.input_digest(conn,book,control,proposed,comparison["started"],comparison["checked"])
    if stamp != comparison["input_digest"] or not traces:
        raise BusinessError("Passage inspection, samples or ranker versions changed",code="comparison_stale")
    for label in judgements.rows(conn,book["book"]):
        if passages.reason(passages.get(conn,label["good"]),label["access"],now):
            raise BusinessError("Positive label no longer satisfies the live access requirement",code="expired_inspection")
    conn.execute("UPDATE publishing_heads SET build=?,revision=revision+1,switched=? WHERE campus=?",
                 (proposed["build"],now,campus))
    conn.execute("INSERT INTO promotions VALUES(?,?,?,?,?,?)",
                 (campus,expected+1,comparison["comparison"],control["build"],proposed["build"],now))
    return {"campus":campus,"build":proposed["build"],"revision":expected+1,"input_digest":stamp}


def search(conn,body,role=None):
    campus = passages.field(body,"campus")
    access = passages.mode(body)
    query = passages.field(body,"query",360)
    at = passages.number(body,"at",1)
    active = head(conn,campus)
    build = shadow.build(conn,active["build"])
    if build["disabled"]:
        raise BusinessError("Campus route head is disabled")
    result = shadow.scores(conn,build,query,access,at,force_guard=True)
    return {"campus":campus,"build":build["build"],"revision":active["revision"],"access":access,
            "routes":result[:5],"available":bool(result)}


def timeline(conn,body,role=None):
    campus = passages.field(body,"campus")
    active = head(conn,campus)
    changes = conn.execute("SELECT revision,comparison,previous,revised,at FROM promotions "
                           "WHERE campus=? ORDER BY revision",(campus,))
    return {"live":dict(active),"switches":[dict(item) for item in changes]}


def explain(conn,body,role=None):
    key = passages.field(body,"comparison")
    report = replay.get(conn,key)
    campus = passages.field(body,"campus")
    active = head(conn,campus)
    book = judgements.get(conn,report["book"])
    if book["campus"] != campus:
        raise BusinessError("Comparison belongs to another campus",404)
    baseline, proposed = shadow.build(conn,report["control"]),shadow.build(conn,report["shadow"])
    fingerprint,traces = replay.input_digest(conn,book,baseline,proposed,report["started"],report["checked"])
    blocks = []
    if active["build"] != baseline["build"]:
        blocks.append("different_live_head")
    if fingerprint != report["input_digest"]:
        blocks.append("changed_inputs")
    if proposed["disabled"]:
        blocks.append("candidate_retired")
    if report["outcome"] != "ready":
        blocks.append(report["reason"])
    return {"comparison":key,"campus":campus,"live":active["build"],"target":proposed["build"],
            "candidate_trace_count":len(traces),"can_review":not blocks,"blocks":blocks}


def live_readiness(conn,body,role=None):
    campus = passages.field(body,"campus")
    access, time = passages.mode(body), passages.number(body,"at",1)
    active = head(conn,campus)
    accessible = passages.catalogue(conn,body)["passages"]
    reasons = {}
    usable = 0
    for entry in accessible:
        if entry["blocked_by"]:
            why = entry["blocked_by"]
            reasons[why] = reasons.get(why,0) + 1
        else:
            usable += 1
    return {"campus":campus,"build":active["build"],"release_revision":active["revision"],
            "as_of":time,"access":access,"verified":usable,"unavailable":reasons}


def revert(conn,body,role=None):
    campus = passages.field(body,"campus")
    active = head(conn,campus)
    current_revision = passages.number(body,"expected",1)
    at = passages.number(body,"at",1)
    notice = passages.field(body,"notice",250)
    if active["revision"] != current_revision or at < active["switched"]:
        raise BusinessError("Restore requires the exact current publication revision")
    promoted = conn.execute(
        "SELECT previous,revised FROM promotions WHERE campus=? AND revision=?",
        (campus,current_revision)
    ).fetchone()
    if not promoted or promoted["revised"] != active["build"]:
        raise BusinessError("Current head does not have an eligible preceding promotion")
    restored = shadow.build(conn,promoted["previous"])
    if restored["disabled"]:
        raise BusinessError("Preceding build has been retired")
    conn.execute("UPDATE publishing_heads SET revision=revision+1,build=?,switched=? WHERE campus=?",
                 (restored["build"],at,campus))
    conn.execute("INSERT INTO traffic_retractions VALUES(?,?,?,?,?,?)",
                 (campus,current_revision+1,active["build"],restored["build"],at,notice))
    return {"campus":campus,"build":restored["build"],"removed":active["build"],
            "revision":current_revision+1,"at":at}


def incident_records(conn,body,role=None):
    campus = passages.field(body,"campus")
    active = head(conn,campus)
    records = conn.execute(
        "SELECT revision,replaced,restored,at,notice FROM traffic_retractions WHERE campus=? ORDER BY revision",
        (campus,)
    )
    return {"campus":campus,"head":active["revision"],"retractions":[dict(row) for row in records]}
