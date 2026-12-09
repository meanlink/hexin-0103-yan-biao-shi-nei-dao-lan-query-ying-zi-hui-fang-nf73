from domain import shadow
from runtime.errors import BusinessError
from tests.fixtures import CampusTests


class ShadowTests(CampusTests):
    def test_clean_normalization_matches_uppercase_and_punctuation(self):
        accepted = shadow.capture(self.conn,{**self.observation,"query":"Gallery, stairs!"})
        self.assertTrue(accepted["clean"])
        self.assertFalse(accepted["reused"])

    def test_dirty_query_recorded_but_reported_separately(self):
        result = shadow.capture(self.conn,{**self.observation,"query":"gallery 99"})
        self.assertFalse(result["clean"])
        summary = shadow.sample_report(self.conn,{"book":self.book})
        self.assertEqual(summary["sample"],[{"access":"step_free","clean":0,"traces":1,"scenarios":1}])

    def test_retry_cannot_relabel_trace(self):
        shadow.capture(self.conn,self.observation)
        retry = shadow.capture(self.conn,self.observation)
        self.assertTrue(retry["reused"])
        with self.assertRaisesRegex(BusinessError,"changed inputs"):
            shadow.capture(self.conn,{**self.observation,"at":self.at+1})

    def test_probe_shows_unprotected_build_top_that_online_guard_would_filter(self):
        result = shadow.shadow_only(self.conn,{"build":self.bad,"query":"east gallery gallery",
                                               "at":self.at,"access":"step_free"})
        self.assertTrue(result["contains_invalid"])
        self.assertEqual(result["candidate_order"][0]["passage"],"STEPS")

    def test_current_control_cannot_be_retired(self):
        with self.assertRaisesRegex(BusinessError,"Switch"):
            shadow.retire(self.conn,{"build":self.base})
        self.assertTrue(shadow.describe_build(self.conn,{"build":self.base})["active"])

    def test_retired_candidate_excluded_from_future_observation(self):
        shadow.retire(self.conn,{"build":self.safe})
        with self.assertRaisesRegex(BusinessError,"distinct builds"):
            shadow.capture(self.conn,self.observation)
        self.assertTrue(shadow.describe_build(self.conn,{"build":self.safe})["retired"])
