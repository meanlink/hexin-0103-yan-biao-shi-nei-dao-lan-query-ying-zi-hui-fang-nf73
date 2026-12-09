"""Fictional museum concourse receiving two versions of a search ranker."""
from domain import judgements, passages, publishing, replay, shadow

NOW = 2_015_000_000
CAMPUS = "ROOK-ANNEX"
BOOK = "WINTER-VISITOR-2"
CONTROL = "SEARCH-BASE"
UNSAFE = "SEARCH-BOOST"
SAFE = "SEARCH-REVIEW"
LABELS = (
    ("s1","entry kiosk","standard","ENTRY",None),
    ("s2","cloak desk","standard","ENTRY",None),
    ("w1","gallery lift","wide","RAMP","STEPS"),
    ("w2","museum lift","wide","RAMP","STEPS"),
    ("a1","gallery stairs","step_free","RAMP","STEPS"),
    ("a2","east gallery gallery","step_free","RAMP","STEPS"),
)


def seed(conn):
    if conn.execute("SELECT 1 FROM publishing_heads WHERE campus=?",(CAMPUS,)).fetchone():
        return {"campus":CAMPUS,"book":BOOK,"now":NOW}
    for key, name, width, stairs, lift in (
        ("ENTRY","entry kiosk cloak desk",115,False,False),
        ("RAMP","east gallery museum lift ramp stairs bypass",190,False,True),
        ("STEPS","east gallery gallery stairs stairs museum lift",75,True,False),
    ):
        passages.inspect(conn,{"passage":key,"campus":CAMPUS,"segment":name,"width_cm":width,
                              "stairs":stairs,"lift":lift,"at":NOW-600,"expires":NOW+5000,
                              "note":"Verified opening for winter walk","expected":0})
    judgements.open_book(conn,{"book":BOOK,"campus":CAMPUS})
    for revision,(key,query,access,good,bad) in enumerate(LABELS):
        judgements.put_label(conn,{"book":BOOK,"scenario":key,"query":query,"access":access,"good":good,
                                  "avoid":bad,"expected":revision,"weight":3,"at":NOW})
    judgements.seal(conn,{"book":BOOK,"expected":len(LABELS),"at":NOW})
    for build, guard, width in ((CONTROL,True,0),(UNSAFE,False,0),(SAFE,True,2)):
        shadow.configure(conn,{"build":build,"campus":CAMPUS,"title":build,"lexical":10,
                              "width":width,"lift":0,"avoid_unsafe":guard})
    publishing.initialise(conn,{"campus":CAMPUS,"build":CONTROL,"at":NOW-30})
    return {"campus":CAMPUS,"book":BOOK,"now":NOW}


def capture_round(conn,proposal):
    for scenario,query,*_ in LABELS:
        shadow.capture(conn,{"trace":f"{proposal}-{scenario}","book":BOOK,"scenario":scenario,
                             "control":CONTROL,"shadow":proposal,"at":NOW,"query":query})


def demo(conn):
    reports = []
    for proposal in (UNSAFE,SAFE):
        capture_round(conn,proposal)
        reports.append(replay.run(conn,{"comparison":proposal,"book":BOOK,"control":CONTROL,
                                        "shadow":proposal,"start":NOW-10,"end":NOW+10}))
    promoted = publishing.promote(conn,{"campus":CAMPUS,"comparison":SAFE,"expected":1,"at":NOW+12})
    answer = publishing.search(conn,{"campus":CAMPUS,"query":"gallery stairs","access":"step_free","at":NOW+15})
    return {"blocked":reports[0],"candidate":reports[1],"published":promoted,"search":answer}
