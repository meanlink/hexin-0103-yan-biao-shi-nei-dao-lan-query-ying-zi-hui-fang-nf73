"""On-the-ground navigation facts with inspection, access and closure revisions."""
from unicodedata import normalize

from runtime.errors import BusinessError

ACCESS = ("standard", "wide", "step_free")


def field(body, key, limit=140):
    value = body.get(key)
    if not isinstance(value, str):
        raise BusinessError(f"{key} must be text", 400)
    value = normalize("NFKC", value).strip()
    if not value or len(value) > limit or any(ord(ch) < 32 for ch in value):
        raise BusinessError(f"Invalid value for {key}", 400)
    return value


def number(body, key, low=0, high=4_102_444_800):
    value = body.get(key)
    if type(value) is not int or not low <= value <= high:
        raise BusinessError(f"{key} is missing or outside range", 400)
    return value


def flag(body, key):
    mark = body.get(key)
    if type(mark) is not bool:
        raise BusinessError(f"{key} must be boolean", 400)
    return mark


def mode(body):
    access = field(body, "access")
    if access not in ACCESS:
        raise BusinessError("Access cohort is unknown", 400)
    return access


def get(conn, identifier):
    row = conn.execute("SELECT * FROM passageways WHERE passage=?", (identifier,)).fetchone()
    if not row:
        raise BusinessError("Passage unavailable", 404)
    return row


def inspect(conn, body, role=None):
    key, campus, segment = (field(body, item) for item in ("passage","campus","segment"))
    expected = number(body, "expected")
    row = conn.execute("SELECT * FROM passageways WHERE passage=?", (key,)).fetchone()
    if (row and row["campus"] != campus) or expected != (row["revision"] if row else 0):
        raise BusinessError("Inspection references a different current passage version")
    width = number(body, "width_cm", 20, 1200)
    checked, expiry = number(body, "at", 1), number(body, "expires", 1)
    note = field(body, "note", 250)
    if not checked < expiry <= checked + 30*86400:
        raise BusinessError("Inspection needs a current observation and expiration within thirty days")
    previous = conn.execute("SELECT max(at) FROM constraint_events WHERE passage=?", (key,)).fetchone()[0]
    if previous is not None and checked < previous:
        raise BusinessError("Inspection cannot replace a more recent observation")
    conn.execute(
        "INSERT INTO passageways VALUES(?,?,?,?,?,?,?,?,?,0) ON CONFLICT(passage) DO UPDATE SET "
        "segment=excluded.segment,width_cm=excluded.width_cm,stairs=excluded.stairs,lift=excluded.lift,"
        "checked=excluded.checked,expires=excluded.expires,revision=excluded.revision,closed=0",
        (key,campus,segment,width,int(flag(body,"stairs")),int(flag(body,"lift")),checked,expiry,expected+1)
    )
    conn.execute("INSERT INTO constraint_events VALUES(?,?,?,?)", (key,expected+1,checked,note))
    return {"passage": key, "revision": expected+1, "expires": expiry, "closed": False}


def close(conn, body, role=None):
    key, note = field(body, "passage"), field(body, "note", 250)
    row = get(conn, key)
    version, at = number(body, "expected", 1), number(body, "at", 1)
    previous = conn.execute("SELECT max(at) FROM constraint_events WHERE passage=?", (key,)).fetchone()[0]
    if version != row["revision"] or row["closed"] or at < previous:
        raise BusinessError("Closure does not match latest inspection")
    conn.execute("UPDATE passageways SET revision=revision+1,closed=1 WHERE passage=?", (key,))
    conn.execute("INSERT INTO constraint_events VALUES(?,?,?,?)", (key,version+1,at,note))
    return {"passage": key, "revision": version+1, "closed": True}


def reason(row, access, at):
    if row["closed"]:
        return "closed"
    if not row["checked"] <= at < row["expires"]:
        return "unverified_at_time"
    if access in {"wide","step_free"} and row["width_cm"] < 90:
        return "narrow"
    if access == "step_free" and row["stairs"] and not row["lift"]:
        return "stairs"
    return None


def campus_passages(conn, campus):
    return conn.execute("SELECT * FROM passageways WHERE campus=? ORDER BY passage", (campus,)).fetchall()


def catalogue(conn, body, role=None):
    campus, access, at = field(body, "campus"), mode(body), number(body, "at",1)
    result = []
    for item in campus_passages(conn,campus):
        result.append({"passage":item["passage"],"segment":item["segment"],"revision":item["revision"],
                       "blocked_by":reason(item,access,at),"checked":item["checked"]})
    return {"campus":campus,"access":access,"passages":result}


def history(conn, body, role=None):
    key = field(body,"passage")
    row = get(conn, key)
    updates = conn.execute("SELECT revision,at,note FROM constraint_events WHERE passage=? ORDER BY revision",(key,))
    return {"passage":key,"campus":row["campus"],"events":[dict(item) for item in updates]}


def expiring_inspections(conn, body, role=None):
    campus = field(body, "campus")
    current = number(body, "at", 1)
    within = number(body, "within", 1, 86400 * 14)
    access = mode(body)
    rows = conn.execute(
        "SELECT * FROM passageways WHERE campus=? AND closed=0 AND expires>? AND expires<=? "
        "ORDER BY expires,passage", (campus,current,current+within)
    )
    result = [
        {"passage": item["passage"], "revision": item["revision"], "expires": item["expires"],
         "seconds_remaining": item["expires"] - current}
        for item in rows if reason(item,access,current) is None
    ]
    return {"campus":campus,"access":access,"until":current+within,"eligible_due":result}
