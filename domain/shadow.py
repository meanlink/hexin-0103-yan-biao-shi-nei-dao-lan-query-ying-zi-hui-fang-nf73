"""Capture paired, de-duplicated production queries against two scoring builds."""
from collections import Counter
from hashlib import sha256
import json

from domain import judgements, passages
from runtime.errors import BusinessError


def build(conn,key):
    row = conn.execute("SELECT * FROM candidate_builds WHERE build=?",(key,)).fetchone()
    if row is None:
        raise BusinessError("Ranker build not registered",404)
    return row


def configure(conn, body, role=None):
    label = passages.field(body,"build")
    campus = passages.field(body,"campus")
    if not passages.campus_passages(conn,campus):
        raise BusinessError("Build belongs to no surveyed campus")
    weights = {
        "lexical": passages.number(body,"lexical",1,20),
        "width": passages.number(body,"width",0,20),
        "lift": passages.number(body,"lift",0,20),
        "avoid_unsafe": int(passages.flag(body,"avoid_unsafe")),
    }
    title = passages.field(body,"title")
    raw = json.dumps(weights,sort_keys=True)
    checksum = sha256(f"{label}|{campus}|{raw}".encode()).hexdigest()
    conn.execute("INSERT INTO candidate_builds VALUES(?,?,?,1,?,?,0)",(label,title,campus,raw,checksum))
    return {"build":label,"checksum":checksum,"campus":campus}


def retire(conn,body,role=None):
    code = passages.field(body,"build")
    row = build(conn,code)
    if conn.execute("SELECT 1 FROM publishing_heads WHERE build=?",(code,)).fetchone():
        raise BusinessError("Switch the live route head before retiring its build")
    conn.execute("UPDATE candidate_builds SET disabled=1,version=version+1 WHERE build=? AND disabled=0",(code,))
    return {"build":code,"retired":True,"version":row["version"]+(not row["disabled"])}


def capture(conn, body, role=None):
    key, book_key, scenario = (passages.field(body,name) for name in ("trace","book","scenario"))
    book = judgements.get(conn,book_key)
    if not book["sealed"]:
        raise BusinessError("Shadow observations require a sealed label book")
    label = judgements.as_label(conn,book_key,scenario)
    current = build(conn,passages.field(body,"control"))
    pending = build(conn,passages.field(body,"shadow"))
    if current["campus"] != book["campus"] or pending["campus"] != book["campus"]:
        raise BusinessError("Shadow builds and labelled campus differ")
    if current["build"] == pending["build"] or current["disabled"] or pending["disabled"]:
        raise BusinessError("Shadow observation requires two active, distinct builds")
    observed = judgements.normalize(passages.field(body,"query",360))
    at = passages.number(body,"at",1)
    row = conn.execute("SELECT * FROM traffic_pairs WHERE trace=?",(key,)).fetchone()
    same = (book_key,scenario,current["build"],pending["build"],at,observed)
    if row:
        actual = tuple(row[name] for name in ("book","scenario","control_build","shadow_build","at","observed_query"))
        if actual != same:
            raise BusinessError("Trace retry changed inputs")
        return {"trace":key,"clean":bool(row["clean"]),"reused":True}
    clean = observed == label["query"]
    conn.execute("INSERT INTO traffic_pairs VALUES(?,?,?,?,?,?,?,?)",(key,*same[:-1],clean,observed))
    return {"trace":key,"clean":clean,"reused":False}


def scores(conn, row, query, access, at, force_guard=False):
    weights = json.loads(row["weights"])
    words = Counter(judgements.normalize(query).split())
    ranking = []
    for passage in passages.campus_passages(conn,row["campus"]):
        blocked = passages.reason(passage,access,at)
        if blocked and (force_guard or weights["avoid_unsafe"]):
            continue
        nav = Counter(judgements.normalize(passage["segment"]).split())
        lexical = sum(min(freq,nav[word]) for word,freq in words.items())
        if lexical <= 0:
            continue
        total = lexical * weights["lexical"] + min(5,passage["width_cm"]//40)*weights["width"]
        total += passage["lift"]*weights["lift"]
        ranking.append({"passage":passage["passage"],"score":total,"blocked":blocked,"revision":passage["revision"]})
    return sorted(ranking,key=lambda item:(-item["score"],item["passage"]))


def sample_report(conn, body, role=None):
    book = judgements.get(conn,passages.field(body,"book"))
    values = conn.execute(
        "SELECT l.access,p.clean,count(*) AS traces,count(DISTINCT p.scenario) AS scenarios "
        "FROM traffic_pairs p JOIN route_labels l USING(book,scenario) WHERE p.book=? "
        "GROUP BY l.access,p.clean ORDER BY l.access,p.clean", (book["book"],)
    )
    return {"book":book["book"],"sample":[dict(item) for item in values]}


def describe_build(conn, body, role=None):
    row = build(conn, passages.field(body, "build"))
    current = conn.execute("SELECT 1 FROM publishing_heads WHERE build=?", (row["build"],)).fetchone()
    entries = conn.execute(
        "SELECT count(*) AS traces,sum(clean) AS clean,min(at) AS first_seen,max(at) AS last_seen "
        "FROM traffic_pairs WHERE shadow_build=?", (row["build"],)
    ).fetchone()
    return {"build": row["build"], "campus": row["campus"], "weights": json.loads(row["weights"]),
            "checksum": row["checksum"], "retired": bool(row["disabled"]), "active": bool(current),
            "observations": dict(entries)}


def shadow_only(conn, body, role=None):
    row = build(conn, passages.field(body, "build"))
    if row["disabled"]:
        raise BusinessError("Retired ranker cannot serve a shadow probe")
    access, at = passages.mode(body), passages.number(body, "at", 1)
    query = passages.field(body, "query", 360)
    preview = scores(conn, row, query, access, at)
    return {"build": row["build"], "access": access, "candidate_order": preview[:5],
            "contains_invalid": any(item["blocked"] for item in preview)}
