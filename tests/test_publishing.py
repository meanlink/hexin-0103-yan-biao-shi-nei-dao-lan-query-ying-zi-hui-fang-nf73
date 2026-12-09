from domain import passages, publishing, replay, seed, shadow
from runtime.errors import BusinessError
from tests.fixtures import CampusTests


class PublishTests(CampusTests):
    def ready(self,proposal=None):
        seed.capture_round(self.conn,proposal or self.safe)
        replay.run(self.conn,self.comparison(proposal=proposal))
        return {"campus":self.campus,"comparison":"EVAL","expected":1,"at":self.at+22}

    def test_compare_and_swap_changes_live_version_and_rank(self):
        change = publishing.promote(self.conn,self.ready())
        self.assertEqual(change["revision"],2)
        response = publishing.search(self.conn,{"campus":self.campus,"query":"east gallery",
                                               "access":"step_free","at":self.at+25})
        self.assertEqual(response["build"],self.safe)
        self.assertEqual(response["routes"][0]["passage"],"RAMP")

    def test_closure_changes_comparison_stamp_before_signing(self):
        ready = self.ready()
        passages.close(self.conn,self.close_ramp)
        with self.assertRaises(BusinessError) as err:
            publishing.promote(self.conn,ready)
        self.assertEqual(err.exception.code,"comparison_stale")
        self.assertEqual(publishing.head(self.conn,self.campus)["build"],self.base)

    def test_live_guard_keeps_archived_path_out_after_publication(self):
        publishing.promote(self.conn,self.ready())
        passages.close(self.conn,{**self.close_ramp,"at":self.at+30})
        live = publishing.search(self.conn,{"campus":self.campus,"query":"east gallery",
                                           "access":"step_free","at":self.at+31})
        self.assertFalse(live["available"])
        self.assertEqual(live["routes"],[])

    def test_fresh_late_observation_invalidates_comparison_within_same_window(self):
        plan = self.ready()
        shadow.capture(self.conn,self.observation)
        verdict = publishing.explain(self.conn,plan)
        self.assertEqual(verdict["blocks"],["changed_inputs"])
        self.assertEqual(verdict["candidate_trace_count"],7)

    def test_unsafe_candidate_cannot_become_public_even_with_admin_call(self):
        with self.assertRaisesRegex(BusinessError,"live control"):
            publishing.promote(self.conn,self.ready(proposal=self.bad))

    def test_inspection_expiry_after_review_rejected_at_signoff(self):
        ready = self.ready()
        with self.assertRaises(BusinessError) as err:
            publishing.promote(self.conn,{**ready,"at":self.at+5000})
        self.assertEqual(err.exception.code,"expired_inspection")
