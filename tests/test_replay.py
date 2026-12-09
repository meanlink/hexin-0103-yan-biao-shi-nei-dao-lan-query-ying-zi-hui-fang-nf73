from domain import replay, seed, shadow
from tests.fixtures import CampusTests


class ReplayTests(CampusTests):
    def test_all_valid_cohorts_clear_comparison(self):
        seed.capture_round(self.conn,self.safe)
        result = replay.run(self.conn,self.comparison())
        self.assertEqual((result["result"],result["sampled"]),("ready",6))
        self.assertEqual(result["cohorts"]["step_free"]["distinct"],2)

    def test_unsafe_first_passage_vetoes_comparison(self):
        seed.capture_round(self.conn,self.bad)
        result = replay.run(self.conn,self.comparison(proposal=self.bad))
        self.assertEqual(result["reason"],"inaccessible_result")
        evidence = replay.failures(self.conn,{"comparison":"EVAL"})["failures"]
        self.assertEqual(evidence[0]["details"]["shadow_top"][0]["passage"],"STEPS")

    def test_dirty_omitted_sample_does_not_fill_missing_cohort(self):
        bad = {"trace":"DIRTY","query":"north lift"}
        shadow.capture(self.conn,{**self.observation,**bad})
        result = replay.run(self.conn,self.comparison())
        self.assertEqual(result["reason"],"insufficient_distinct_queries")
        self.assertEqual(result["sampled"],0)

    def test_repeat_observations_do_not_count_distinct_queries(self):
        for index in range(3):
            shadow.capture(self.conn,{**self.observation,"trace":str(index)})
        replay.run(self.conn,self.comparison())
        value = replay.cohort_details(self.conn,{"comparison":"EVAL","access":"step_free"})
        self.assertEqual(len(value["cases"]),3)
        self.assertEqual(value["distinct_queries"],1)
        self.assertFalse(value["enough_for_review"])

    def test_access_regression_vetoes_even_positive_all_cohort_delta(self):
        sample = {name:{"delta":1.0,"distinct":2,"blocked_top":0} for name in ("standard","wide","step_free")}
        sample["step_free"]["delta"] = -.1
        self.assertEqual(replay.decide(sample),("blocked","access_cohort_regressed"))

    def test_upper_sample_boundary_is_exclusive(self):
        shadow.capture(self.conn,self.observation)
        result = replay.run(self.conn,{**self.comparison(),"end":self.at})
        self.assertEqual(result["sampled"],0)
