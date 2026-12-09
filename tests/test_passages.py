from domain import passages
from runtime.errors import BusinessError
from tests.fixtures import CampusTests


class PassageTests(CampusTests):
    def test_stair_audit_applies_access_cohort(self):
        row = passages.get(self.conn,"STEPS")
        self.assertIsNone(passages.reason(row,"standard",self.at))
        self.assertEqual(passages.reason(row,"step_free",self.at),"narrow")

    def test_known_lift_clears_stairs_but_never_narrow_width(self):
        item = dict(passages.get(self.conn,"RAMP"))
        self.assertIsNone(passages.reason({**item,"stairs":1},"step_free",self.at))
        self.assertEqual(passages.reason({**item,"stairs":1,"lift":0},"step_free",self.at),"stairs")
        self.assertEqual(passages.reason({**item,"width_cm":85},"step_free",self.at),"narrow")

    def test_inspection_expiry_exact_last_second(self):
        item = passages.get(self.conn,"RAMP")
        self.assertIsNone(passages.reason(item,"wide",item["expires"]-1))
        self.assertEqual(passages.reason(item,"wide",item["expires"]),"unverified_at_time")

    def test_maintenance_closure_after_inspection_expiry_is_recorded(self):
        value = passages.close(self.conn, {**self.close_ramp,"at":self.at+9000})
        self.assertTrue(value["closed"])
        item = passages.get(self.conn,"RAMP")
        self.assertEqual(passages.reason(item,"wide",self.at+9001),"closed")
        self.assertEqual(len(passages.history(self.conn,{"passage":"RAMP"})["events"]),2)

    def test_out_of_order_reinspection_cannot_reopen_closure(self):
        passages.close(self.conn,self.close_ramp)
        with self.assertRaisesRegex(BusinessError,"more recent"):
            passages.inspect(self.conn,{**self.refit,"expected":2,"at":self.at})
        self.assertTrue(passages.get(self.conn,"RAMP")["closed"])

    def test_due_inspections_only_cover_currently_eligible_path(self):
        query = {"campus":self.campus,"access":"step_free","at":self.at,"within":5000}
        result = passages.expiring_inspections(self.conn,query)
        self.assertEqual([item["passage"] for item in result["eligible_due"]],["ENTRY","RAMP"])
        self.assertEqual(result["eligible_due"][0]["expires"],self.at+5000)
