"""Freeze traceable route label revisions before replay."""
from hashlib import sha256
import json
import re

from domain import passages
from runtime.errors import BusinessError


def normalize(query):
    return " ".join(re.findall(r"[\w]+", query.casefold(), re.UNICODE))


def get(conn, key):
    row = conn.execute("SELECT * FROM judgement_books WHERE book=?",(key,)).fetchone()
    if row is None:
        raise BusinessError("Judgement book was not found",404)
    return row


def open_book(conn, body, role=None):
    key,campus = passages.field(body,"book"),passages.field(body,"campus")
    if not passages.campus_passages(conn,campus):
        raise BusinessError("Campus must already have surveyed passageways")
    conn.execute("INSERT INTO judgement_books VALUES(?,?,0,0,NULL)",(key,campus))
    return {"book":key,"campus":campus,"revision":0}


def as_label(conn, book, key):
    row = conn.execute("SELECT * FROM route_labels WHERE book=? AND scenario=?",(book,key)).fetchone()
    if not row:
        raise BusinessError("Scenario was not labelled",404)
    return row


def put_label(conn, body, role=None):
    book = get(conn,passages.field(body,"book"))
    if book["sealed"] or book["revision"] != passages.number(body,"expected"):
        raise BusinessError("Edit requires the current unsealed judgement book")
    code = passages.field(body,"scenario")
    query = normalize(passages.field(body,"query",360))
    access = passages.mode(body)
    if not query:
        raise BusinessError("Judgement needs searchable terms",400)
    duplicate = conn.execute(
        "SELECT scenario FROM route_labels WHERE book=? AND query=? AND access=? AND scenario<>?",
        (book["book"],query,access,code)
    ).fetchone()
    if duplicate:
        raise BusinessError("Normalized query already represents a scenario in this access cohort")
    good = passages.get(conn,passages.field(body,"good"))
    avoid = passages.get(conn,passages.field(body,"avoid")) if body.get("avoid") is not None else None
    if good["campus"] != book["campus"] or (avoid and avoid["campus"] != book["campus"]):
        raise BusinessError("Label may only contain paths within this campus")
    if avoid and good["passage"] == avoid["passage"]:
        raise BusinessError("Positive and negative passage cannot be the same",400)
    at = passages.number(body,"at",1)
    if passages.reason(good,access,at):
        raise BusinessError("Positive passage violates current access inspection")
    weight = passages.number(body,"weight",1,5)
    conn.execute(
        "INSERT INTO route_labels VALUES(?,?,?,?,?,?,?) ON CONFLICT(book,scenario) DO UPDATE SET "
        "query=excluded.query,access=excluded.access,good=excluded.good,avoid=excluded.avoid,weight=excluded.weight",
        (book["book"],code,query,access,good["passage"],avoid["passage"] if avoid else None,weight)
    )
    conn.execute("UPDATE judgement_books SET revision=revision+1 WHERE book=?",(book["book"],))
    return {"book":book["book"],"scenario":code,"revision":book["revision"]+1,"access":access}


def rows(conn,key):
    return conn.execute("SELECT * FROM route_labels WHERE book=? ORDER BY scenario",(key,)).fetchall()


def seal(conn, body, role=None):
    key = passages.field(body,"book")
    book = get(conn,key)
    if book["sealed"] or book["revision"] != passages.number(body,"expected"):
        raise BusinessError("Book revision changed or was already sealed")
    items = rows(conn,key)
    if {item["access"] for item in items} != set(passages.ACCESS):
        raise BusinessError("Cannot seal without labels for standard, wide and step-free routes")
    at = passages.number(body,"at",1)
    for item in items:
        if passages.reason(passages.get(conn,item["good"]),item["access"],at):
            raise BusinessError(f"Positive label {item['scenario']} expired before sealing")
    digest = sha256(json.dumps([dict(item) for item in items],sort_keys=True).encode()).hexdigest()
    conn.execute("UPDATE judgement_books SET sealed=1,digest=? WHERE book=?",(digest,key))
    return {"book":key,"revision":book["revision"],"digest":digest,"labels":len(items)}


def fork_book(conn, body, role=None):
    source = get(conn,passages.field(body,"source"))
    new = passages.field(body,"book")
    if not source["sealed"] or passages.field(body,"digest",64) != source["digest"]:
        raise BusinessError("Fork requires the exact sealed label digest")
    labels = rows(conn,source["book"])
    conn.execute("INSERT INTO judgement_books VALUES(?,?,?,0,NULL)",(new,source["campus"],len(labels)))
    conn.executemany("INSERT INTO route_labels VALUES(?,?,?,?,?,?,?)",
                     ((new, row["scenario"],row["query"],row["access"],row["good"],row["avoid"],row["weight"])
                      for row in labels))
    return {"book":new,"derived_from":source["book"],"revision":len(labels)}


def status(conn, body, role=None):
    key = passages.field(body,"book")
    book = dict(get(conn,key))
    book["labels"] = [dict(row) for row in rows(conn,key)]
    return book


def coverage(conn, body, role=None):
    book = get(conn, passages.field(body, "book"))
    at = passages.number(body, "at", 1)
    visible = {row["passage"]: row for row in passages.campus_passages(conn, book["campus"])}
    counts = {mode: {"labels": 0, "valid": 0, "unverified": []} for mode in passages.ACCESS}
    for row in rows(conn, book["book"]):
        item = counts[row["access"]]
        item["labels"] += 1
        reason = passages.reason(visible[row["good"]], row["access"], at)
        if reason:
            item["unverified"].append({"scenario": row["scenario"], "reason": reason})
        else:
            item["valid"] += 1
    return {"book": book["book"], "revision": book["revision"], "cohorts": counts}


def locate_label(conn,body,role=None):
    book = get(conn,passages.field(body,"book"))
    access = passages.mode(body)
    query = normalize(passages.field(body,"query",360))
    if not query:
        raise BusinessError("Scenario lookup requires a searchable query",400)
    row = conn.execute("SELECT * FROM route_labels WHERE book=? AND access=? AND query=?",
                       (book["book"],access,query)).fetchone()
    if row is None:
        return {"book":book["book"],"access":access,"located":False}
    at = passages.number(body,"at",1)
    issue = passages.reason(passages.get(conn,row["good"]),access,at)
    return {"book":book["book"],"access":access,"located":True,"label":dict(row),
            "eligible":issue is None,"reason":issue}
