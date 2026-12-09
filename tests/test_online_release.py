from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app import seed
from domain.seed import BOOK, CAMPUS, CONTROL, LABELS, NOW, SAFE, UNSAFE
from runtime.dispatch import invoke
from runtime.errors import BusinessError
from runtime.storage import connect


class ReleaseIntegrationTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.database = Path(folder) / "campus.sqlite3"
        self.boot = seed(self.database)
        self.live = {"campus": CAMPUS, "query": "east gallery", "access": "step_free", "at": NOW+35}
        self.apply = {"campus":CAMPUS,"comparison":"SIGNED","expected":1,"at":NOW+30}
        self.observation = {"trace":"REAL-LATE","book":BOOK,"scenario":"a1","control":CONTROL,
                            "shadow":SAFE,"at":NOW,"query":"gallery stairs"}

    def call(self, cmd, body, role="operator", key=None):
        return invoke(cmd, body, role, path=self.database, request_key=key)

    def observe(self, proposal=SAFE, subset=None):
        rows = LABELS if subset is None else subset
        for scenario, query, *_ in rows:
            actual = self.call("observe-shadow-request", {
                "trace":f"{proposal}-{scenario}", "book":BOOK, "scenario":scenario,
                "control":CONTROL, "shadow":proposal, "at":NOW, "query":query,
            })
            self.assertTrue(actual["clean"])

    def compare(self, proposal=SAFE, name="SIGNED"):
        return self.call("compare-rankers", {"comparison":name,"book":BOOK,"control":CONTROL,
                                            "shadow":proposal,"start":NOW-10,"end":NOW+20})

    def test_race_leaves_only_one_promotion_and_current_search_uses_it(self):
        self.observe()
        self.assertEqual(self.compare()["result"],"ready")

        def sign(index):
            try:
                self.call("publish-ranker", self.apply, "admin", f"DESK-{index}")
                return "signed"
            except BusinessError:
                return "stale"

        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(sign, (1,2)))
        self.assertEqual(sorted(result),["signed","stale"])
        record = self.call("publication-timeline", {"campus":CAMPUS}, "viewer")
        self.assertEqual(len(record["switches"]),1)
        self.assertEqual(record["live"]["build"],SAFE)

    def test_retract_uses_previous_build_and_is_independent_of_closed_passage(self):
        self.observe()
        self.compare()
        self.call("publish-ranker",self.apply,"admin")
        self.call("close-passage",{"passage":"RAMP","expected":1,"at":NOW+31,"note":"Floor cracked during move"})
        rollback = {"campus":CAMPUS,"expected":2,"at":NOW+32,"notice":"Use reviewed historical weights"}
        restored = self.call("retract-live-ranker",rollback,"admin")
        self.assertEqual((restored["revision"],restored["build"],restored["removed"]),(3,CONTROL,SAFE))
        live = self.call("find-passage",self.live,"viewer")
        self.assertEqual(live["routes"],[])
        self.assertEqual(live["revision"],3)
        log = self.call("publication-incidents",{"campus":CAMPUS})
        self.assertEqual(log["retractions"][0]["revision"],3)

    def test_rollback_to_retired_build_does_not_mutate_current_head(self):
        self.observe()
        self.compare()
        self.call("publish-ranker",self.apply,"admin")
        self.call("retire-ranker",{"build":CONTROL},"admin")
        with self.assertRaisesRegex(BusinessError,"retired"):
            self.call("retract-live-ranker",{"campus":CAMPUS,"expected":2,"at":NOW+32,"notice":"Test reset of head"},"admin")
        report = self.call("publication-incidents",{"campus":CAMPUS})
        self.assertEqual((report["head"],report["retractions"]),(2,[]))

    def test_missing_labels_visible_even_when_bad_inputs_arrive(self):
        self.observe(subset=LABELS[:1])
        bad = self.call("observe-shadow-request",{**self.observation,"query":"Foundry steps closed"})
        self.assertFalse(bad["clean"])
        result = self.compare()
        self.assertEqual(result["sampled"],1)
        rows = self.call("comparison-coverage",{"comparison":"SIGNED"})
        self.assertEqual(rows["missing"],5)
        self.assertTrue(all(item["accepted"]==0 for item in rows["cohorts"]["step_free"]))

    def test_normalized_label_lookup_indicates_access_quality_change(self):
        query = {"book":BOOK,"query":"GALLERY, STAIRS!","access":"step_free","at":NOW+3}
        first = self.call("locate-judgement", query)
        self.assertEqual(first["label"]["good"],"RAMP")
        self.assertTrue(first["eligible"])
        self.call("close-passage",{"passage":"RAMP","expected":1,"at":NOW+1,"note":"Ramp cleaning"})
        current = self.call("locate-judgement", query)
        self.assertEqual((current["located"],current["eligible"],current["reason"]),(True,False,"closed"))

    def test_same_sha_report_is_stale_when_observation_arrived_late(self):
        self.observe()
        record = self.compare()
        late = self.call("observe-shadow-request",self.observation)
        self.assertFalse(late["reused"])
        with self.assertRaises(BusinessError) as error:
            self.call("publish-ranker",self.apply,"admin")
        self.assertEqual(error.exception.code,"comparison_stale")
        rerun = self.compare(name="AFTER-LATE")
        self.assertNotEqual(record["input_digest"],rerun["input_digest"])
        self.assertEqual(rerun["sampled"],7)

    def test_review_roles_separate_candidate_manually_from_public_recommendation(self):
        self.observe(UNSAFE)
        comparison = self.compare(UNSAFE)
        self.assertEqual(comparison["reason"],"inaccessible_result")
        with self.assertRaises(BusinessError) as denied:
            self.call("comparison-failures",{"comparison":"SIGNED"},"viewer")
        self.assertEqual(denied.exception.status,403)
        answer = self.call("find-passage",self.live,"viewer")
        self.assertEqual(answer["build"],CONTROL)
        self.assertEqual({route["passage"] for route in answer["routes"]},{"RAMP"})

    def test_restart_seed_preserves_effective_routing_head(self):
        self.observe()
        self.compare()
        self.call("publish-ranker",self.apply,"admin")
        self.assertEqual(seed(self.database),self.boot)
        conn = connect(self.database)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0],"wal")
        live = self.call("find-passage",self.live)
        self.assertEqual((live["revision"],live["build"]),(2,SAFE))
        self.assertEqual(conn.execute("SELECT count(*) FROM publishing_heads").fetchone()[0],1)

    def test_publication_review_exact_expiration_prevents_old_signature(self):
        self.observe()
        self.compare()
        with self.assertRaisesRegex(BusinessError,"outside"):
            self.call("publish-ranker",{**self.apply,"at":NOW+20+86400},"admin")
        self.assertEqual(self.call("find-passage",self.live)["build"],CONTROL)

    def test_publication_idempotency_replays_exact_receipt_without_second_mutation(self):
        self.observe()
        self.compare()
        committed = self.call("publish-ranker", self.apply, "admin", "EAST-SWITCH")
        retry = self.call("publish-ranker", self.apply, "admin", "EAST-SWITCH")
        self.assertEqual(committed, retry)
        with self.assertRaisesRegex(BusinessError, "different body"):
            self.call("publish-ranker", {**self.apply,"at":NOW+31}, "admin", "EAST-SWITCH")
        entries = self.call("publication-timeline", {"campus":CAMPUS})
        self.assertEqual([item["revision"] for item in entries["switches"]],[2])

    def test_public_search_key_rechecks_recently_expired_passages(self):
        live = self.call("find-passage", self.live, "viewer", "EXHIBIT-GROUP")
        self.assertTrue(live["available"])
        close = {"passage":"RAMP","expected":1,"at":NOW+31,"note":"Damaged handrail"}
        self.call("close-passage", close)
        repeated = self.call("find-passage", self.live, "viewer", "EXHIBIT-GROUP")
        self.assertFalse(repeated["available"])
        health = self.call("live-readiness", self.live, "viewer")
        self.assertEqual(health["unavailable"],{"closed":1,"narrow":1})
        self.assertEqual(health["verified"],1)

    def test_archived_failure_retains_ranked_passages_at_report_time(self):
        self.observe(UNSAFE)
        blocked = self.compare(UNSAFE)
        self.assertEqual(blocked["result"],"blocked")
        before = self.call("comparison-failures", {"comparison":"SIGNED"})
        self.call("close-passage",{"passage":"STEPS","expected":1,"at":NOW+2,"note":"Remove queue barriers"})
        after = self.call("comparison-failures", {"comparison":"SIGNED"})
        self.assertEqual(before,after)
        ready = self.call("review-readiness", self.apply)
        self.assertIn("changed_inputs",ready["blocks"])

    def test_new_comparison_must_use_currently_deployed_control(self):
        self.observe()
        self.compare()
        self.call("publish-ranker",self.apply,"admin")
        self.observe(UNSAFE)
        self.compare(UNSAFE,name="WITH-OLD-CONTROL")
        with self.assertRaisesRegex(BusinessError,"live control"):
            self.call("publish-ranker",{**self.apply,"comparison":"WITH-OLD-CONTROL","expected":2,"at":NOW+34},"admin")
        resident = self.call("find-passage",self.live)
        self.assertEqual((resident["revision"], resident["build"]),(2,SAFE))

    def test_role_prevents_unauthorized_access_constraint_change(self):
        closure = {"passage":"RAMP","expected":1,"at":NOW+10,"note":"Invalid public change"}
        with self.assertRaises(BusinessError) as denied:
            self.call("close-passage",closure,"viewer")
        self.assertEqual(denied.exception.status,403)
        safe = self.call("find-passage",self.live,"viewer")
        self.assertTrue(safe["available"])
        self.assertEqual(safe["routes"][0]["revision"],1)
