from domain import judgements, passages
from runtime.errors import BusinessError
from tests.fixtures import CampusTests


class JudgementTests(CampusTests):
    def fresh(self):
        return judgements.open_book(self.conn,{"book":"SUMMER","campus":self.campus})

    def label(self,**changes):
        return judgements.put_label(self.conn,{
            "book":"SUMMER","scenario":"a9","query":"east gallery","access":"step_free","good":"RAMP",
            "avoid":"STEPS","weight":3,"expected":0,"at":self.at,**changes,
        })

    def test_sealed_book_never_accepts_edit_with_current_revision(self):
        with self.assertRaisesRegex(BusinessError,"unsealed"):
            self.label(book=self.book,expected=6)

    def test_new_book_requires_cohort_coverage(self):
        self.fresh()
        self.label()
        with self.assertRaisesRegex(BusinessError,"without labels"):
            judgements.seal(self.conn,{"book":"SUMMER","expected":1,"at":self.at})
        self.assertFalse(judgements.get(self.conn,"SUMMER")["sealed"])

    def test_wrong_label_due_to_step_access_rejected(self):
        self.fresh()
        with self.assertRaisesRegex(BusinessError,"violates"):
            self.label(good="STEPS",avoid="RAMP")
        self.assertEqual(judgements.rows(self.conn,"SUMMER"),[])

    def test_positive_and_negative_cannot_be_same(self):
        self.fresh()
        with self.assertRaisesRegex(BusinessError,"cannot be the same"):
            self.label(avoid="RAMP")

    def test_exact_digest_forks_current_labels_with_editable_copy(self):
        source = judgements.get(self.conn,self.book)
        with self.assertRaisesRegex(BusinessError,"exact sealed"):
            judgements.fork_book(self.conn,{"source":self.book,"book":"SUMMER","digest":"zero"})
        created = judgements.fork_book(self.conn,{"source":self.book,"book":"SUMMER","digest":source["digest"]})
        self.assertEqual(created["revision"],6)
        self.assertEqual(self.label(expected=6)["revision"],7)
        self.assertEqual(len(judgements.rows(self.conn,self.book)),6)

    def test_coverage_can_lose_label_safety_after_closure(self):
        passages.close(self.conn,self.close_ramp)
        result = judgements.coverage(self.conn,{"book":self.book,"at":self.at+3})
        self.assertEqual(result["cohorts"]["standard"]["valid"],2)
        self.assertEqual(result["cohorts"]["wide"]["valid"],0)
        self.assertEqual(result["cohorts"]["step_free"]["unverified"][0]["reason"],"closed")

    def test_normalized_duplicate_does_not_inflate_distinct_goal(self):
        self.fresh()
        self.label()
        with self.assertRaisesRegex(BusinessError,"already represents"):
            self.label(scenario="a10",query="EAST, Gallery!",expected=1)
        remaining = judgements.get(self.conn,"SUMMER")
        self.assertEqual(remaining["revision"],1)

    def test_scenario_lookup_uses_same_normalization_as_observation(self):
        result = judgements.locate_label(self.conn,{"book":self.book,"access":"step_free","query":"GALLERY STAIRS","at":self.at})
        self.assertEqual(result["label"]["scenario"],"a1")
        self.assertTrue(result["eligible"])
