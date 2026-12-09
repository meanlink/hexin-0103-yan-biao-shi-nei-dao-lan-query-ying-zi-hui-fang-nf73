"""Tests for cross-crew width reconciliation, frozen opening checklists
and the 500-inspection / 5000-query opening performance contract."""
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

import app
from domain import acceptance, widths
from domain.seed import CAMPUS, NOW
from runtime import storage
from runtime.dispatch import invoke
from runtime.errors import BusinessError
from runtime.storage import connect


AT = NOW + 1000
CREW_NEW = "CREW-NEW-CM"
CREW_OLD = "CREW-OLD-TAPE"


def record(record_id, passage, raw, *, crew=None, unit=None, at=AT - 10, note=""):
    return {"record_id": record_id, "passage": passage, "crew": crew, "unit": unit,
            "raw_width": raw, "at": at, "note": note}


class NormalizationTests(unittest.TestCase):
    def test_new_centimetre_reading_is_unchanged(self):
        result = widths.normalize_width(190, unit="cm")
        self.assertEqual(result, {"raw_width": 190, "scale_factor": 1,
                                   "width_cm": 190, "basis": "explicit_unit"})

    def test_chinese_and_alias_units_are_accepted(self):
        self.assertEqual(widths.canonical_unit("厘米"), "cm")
        self.assertEqual(widths.canonical_unit(" 旧尺 "), "old_tape")
        self.assertEqual(widths.canonical_unit("Old Tape"), "old_tape")
        with self.assertRaisesRegex(BusinessError, "Unknown width unit"):
            widths.canonical_unit("市寸")

    def test_old_tape_twenty_something_restores_two_plus_metres(self):
        result = widths.normalize_width(21, crew_convention="old_tape", policy="crew")
        self.assertEqual((result["scale_factor"], result["width_cm"], result["basis"]), (10, 210, "crew"))
        result = widths.normalize_width(29, unit="旧尺")
        self.assertEqual(result["width_cm"], 290)
        self.assertEqual(result["basis"], "explicit_unit")

    def test_crew_policy_needs_a_registered_convention_for_unmarked_sheets(self):
        with self.assertRaises(BusinessError) as error:
            widths.normalize_width(21, policy="crew")
        self.assertEqual(error.exception.code, "width_ambiguous")

    def test_range_policy_uses_tens_band_then_anchor_calibration(self):
        bare_old = widths.normalize_width(21, policy="range")
        self.assertEqual((bare_old["width_cm"], bare_old["basis"]), (210, "range_band"))
        # The range heuristic treats every bare tens value as old-tape notation.
        bare_tens = widths.normalize_width(75, policy="range")
        self.assertEqual((bare_tens["width_cm"], bare_tens["basis"]), (750, "range_band"))
        # A three-digit reading is already centimetres outside the tens band.
        self.assertEqual(widths.normalize_width(150, policy="range")["width_cm"], 150)
        anchored_old = widths.normalize_width(21, policy="range", anchor_widths=[210])
        self.assertEqual((anchored_old["width_cm"], anchored_old["basis"]), (210, "range_anchor"))
        anchored_narrow = widths.normalize_width(45, policy="range", anchor_widths=[45])
        self.assertEqual((anchored_narrow["width_cm"], anchored_narrow["basis"]), (45, "range_anchor"))

    def test_reconcile_batch_collects_same_passage_cm_anchors(self):
        records = [
            record("N1", "P1", 210, crew=CREW_NEW, unit="cm"),
            record("O1", "P1", 21, crew=CREW_OLD, unit=None),
            record("N2", "P2", 75, crew=CREW_NEW, unit="cm"),
            record("O2", "P2", 7, crew=CREW_OLD, unit=None),
        ]
        normalized = widths.reconcile_records(records, "range", {CREW_NEW: "cm", CREW_OLD: "old_tape"})
        by_id = {item["record_id"]: item for item in normalized}
        self.assertEqual(by_id["O1"]["width_cm"], 210)
        self.assertEqual(by_id["O1"]["basis"], "range_anchor")
        self.assertEqual(by_id["O2"]["width_cm"], 70)
        self.assertEqual(by_id["O2"]["basis"], "range_anchor")
        winners = widths.canonical_winners(normalized)
        self.assertEqual({k: v["width_cm"] for k, v in winners.items()}, {"P1": 210, "P2": 75})

    def test_latest_observation_wins_and_bool_is_not_an_integer(self):
        records = [
            record("EARLY", "P1", 100, crew=CREW_NEW, unit="cm", at=100),
            record("LATE", "P1", 210, crew=CREW_NEW, unit="cm", at=200),
        ]
        winners = widths.canonical_winners(widths.reconcile_records(records, "crew", {}))
        self.assertEqual(winners["P1"]["record_id"], "LATE")
        with self.assertRaises(BusinessError):
            widths.normalize_width(True, unit="cm")
        with self.assertRaises(BusinessError):
            widths.normalize_width(99999, unit="old_tape")


class FlowTestCase(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(TemporaryDirectory())
        self.database = Path(self.folder) / "width.sqlite3"
        app.seed(self.database)
        self.conn = connect(self.database)
        self.addCleanup(self.conn.close)
        for key, segment, width, stairs, lift in (
            ("OLDHALL", "开馆入口 OLDHALL 旧尺宽厅 展厅", 100, False, False),
            ("NARROW", "开馆入口 NARROW 真窄道 通道", 100, False, False),
            ("STEPN", "开馆入口 STEPN 台阶窄道", 100, True, False),
        ):
            self.call("inspect-passage", {
                "passage": key, "campus": CAMPUS, "segment": segment, "width_cm": width,
                "stairs": stairs, "lift": lift, "at": AT - 3600, "expires": AT + 86400,
                "note": "story fixture", "expected": 0})
        self._bootstrap_policy()

    def call(self, cmd, body, role="operator", key=None):
        return invoke(cmd, body, role, path=self.database, request_key=key)

    def _bootstrap_policy(self, policy="crew"):
        self.call("register-width-crew", {"crew": CREW_NEW, "label": "新班组",
                                          "convention": "cm", "at": AT - 100}, "operator")
        self.call("register-width-crew", {"crew": CREW_OLD, "label": "老班组",
                                          "convention": "old_tape", "at": AT - 100}, "operator")
        self.call("set-width-policy", {"policy": policy, "at": AT - 50,
                                       "reason": "值班主管裁定"}, "admin")

    def _story_batch(self, batch="BATCH-STORY"):
        return [
            record("O-OLDHALL", "OLDHALL", 21, crew=CREW_OLD),
            record("N-NARROW", "NARROW", 45, crew=CREW_NEW, unit="cm"),
            record("S-STEPN", "STEPN", 75, crew=CREW_NEW, unit="cm"),
        ]

    def test_policy_decision_is_admin_gated_and_persisted(self):
        # Fresh store without a decision rejects ingestion.
        fresh = Path(self.folder) / "fresh.sqlite3"
        app.seed(fresh)
        with self.assertRaises(BusinessError) as error:
            invoke("ingest-width-batch",
                   {"batch": "B", "campus": CAMPUS, "at": AT, "records": self._story_batch()},
                   "operator", path=fresh)
        self.assertEqual(error.exception.code, "policy_undecided")
        # Operators cannot decide the operating policy; the admin can.
        with self.assertRaises(BusinessError) as denied:
            self.call("set-width-policy", {"policy": "range", "at": AT}, "operator")
        self.assertEqual(denied.exception.status, 403)
        status = self.call("width-policy", {}, "viewer")
        self.assertEqual(status["effective_policy"], "crew")
        self.assertEqual([item["policy"] for item in status["history"]], ["crew"])
        self.assertEqual({crew["crew"] for crew in status["crews"]}, {CREW_NEW, CREW_OLD})

    def test_reconciled_widths_align_checklist_catalogue_and_wayfinding(self):
        receipt = self.call("ingest-width-batch",
                            {"batch": "BATCH-STORY", "campus": CAMPUS, "at": AT - 20,
                             "records": self._story_batch()})
        self.assertEqual((receipt["records"], receipt["passages_updated"]), (3, 3))
        oldhall = self.conn.execute(
            "SELECT width_cm,revision FROM passageways WHERE passage='OLDHALL'").fetchone()
        self.assertEqual((oldhall["width_cm"], oldhall["revision"]), (210, 2))

        sets = self.call("entrance-sets", {"campus": CAMPUS, "at": AT}, "viewer")
        self.assertIn("OLDHALL", sets["entrance_sets"]["wide"])
        self.assertIn("OLDHALL", sets["entrance_sets"]["step_free"])
        self.assertNotIn("NARROW", sets["entrance_sets"]["wide"])
        self.assertNotIn("STEPN", sets["entrance_sets"]["step_free"])

        wide_search = self.call("find-passage",
                                {"campus": CAMPUS, "query": "OLDHALL", "access": "wide", "at": AT},
                                "viewer")
        self.assertEqual([route["passage"] for route in wide_search["routes"]], ["OLDHALL"])
        self.assertEqual(wide_search["routes"][0]["revision"], 2)
        narrow_search = self.call("find-passage",
                                  {"campus": CAMPUS, "query": "NARROW", "access": "wide", "at": AT},
                                  "viewer")
        self.assertFalse(narrow_search["available"])

        draft = self.call("prepare-opening-checklist",
                          {"checklist": "CL-STORY", "campus": CAMPUS, "at": AT,
                           "batch": "BATCH-STORY"})
        self.assertEqual(set(draft["cohorts"]["wide"]["entrances"]),
                         set(sets["entrance_sets"]["wide"]))
        self.assertEqual(draft["status"], "draft")

        with self.assertRaises(BusinessError) as denied:
            self.call("sign-opening-checklist", {"checklist": "CL-STORY", "at": AT}, "operator")
        self.assertEqual(denied.exception.status, 403)
        signed = self.call("sign-opening-checklist",
                           {"checklist": "CL-STORY", "at": AT, "reason": "签发"}, "admin")
        self.assertEqual(signed["status"], "signed")
        self.assertTrue(signed["digest"])
        public = self.call("opening-checklist", {"checklist": "CL-STORY"}, "viewer")
        self.assertEqual(public["digest"], signed["digest"])
        report = self.call("opening-consistency",
                           {"checklist": "CL-STORY", "at": AT}, "operator")
        self.assertTrue(report["digest_intact"])
        self.assertTrue(report["matches_live"])

    def test_signed_checklist_keeps_its_entrances_through_late_records(self):
        self.call("ingest-width-batch",
                  {"batch": "BATCH-STORY", "campus": CAMPUS, "at": AT - 20,
                   "records": self._story_batch()})
        self.call("prepare-opening-checklist",
                  {"checklist": "CL-SIGN", "campus": CAMPUS, "at": AT, "batch": "BATCH-STORY"})
        signed = self.call("sign-opening-checklist",
                           {"checklist": "CL-SIGN", "at": AT}, "admin")
        frozen_digest = signed["digest"]
        self.assertNotIn("NARROW", signed["cohorts"]["wide"]["entrances"])

        late = [record("LATE-NARROW", "NARROW", 96, crew=CREW_NEW, unit="cm", at=AT + 500)]
        late_receipt = self.call("ingest-width-batch",
                                 {"batch": "BATCH-LATE", "campus": CAMPUS, "at": AT + 500,
                                  "records": late})
        self.assertEqual(late_receipt["passages_updated"], 1)

        read = self.call("opening-checklist", {"checklist": "CL-SIGN"}, "viewer")
        self.assertEqual(read["digest"], frozen_digest)
        self.assertNotIn("NARROW", read["cohorts"]["wide"]["entrances"])

        consistency = self.call("opening-consistency",
                                {"checklist": "CL-SIGN", "at": AT + 500}, "operator")
        self.assertTrue(consistency["digest_intact"])
        self.assertEqual(consistency["set_diffs"]["wide"]["added_live"], ["NARROW"])
        flipped = [change for change in consistency["entrance_changes"]
                   if change["passage"] == "NARROW" and change["access"] == "wide"]
        self.assertTrue(flipped and flipped[0]["eligibility_flipped"])

        live = self.call("entrance-sets", {"campus": CAMPUS, "at": AT + 500}, "viewer")
        self.assertIn("NARROW", live["entrance_sets"]["wide"])

        with self.assertRaisesRegex(BusinessError, "signed and keeps"):
            self.call("prepare-opening-checklist",
                       {"checklist": "CL-SIGN", "campus": CAMPUS, "at": AT + 500})

        revised = self.call("prepare-opening-checklist",
                            {"checklist": "CL-SIGN-V2", "campus": CAMPUS, "at": AT + 500},
                            "operator")
        self.assertIn("NARROW", revised["cohorts"]["wide"]["entrances"])
        signed_v2 = self.call("sign-opening-checklist",
                               {"checklist": "CL-SIGN-V2", "at": AT + 500}, "admin")
        self.assertNotEqual(signed_v2["digest"], frozen_digest)

    def test_rerun_and_retry_same_batch_add_no_rows_or_entrances(self):
        body = {"batch": "BATCH-IDEM", "campus": CAMPUS, "at": AT - 20,
                "records": self._story_batch("BATCH-IDEM")}
        # First call carries the transport idempotency key and applies the batch.
        first = self.call("ingest-width-batch", body, key="BATCH-RETRY-KEY")
        self.assertFalse(first["reused"])
        # Domain-level re-run with no key dedupes on the natural batch identity.
        rerun = self.call("ingest-width-batch", body)
        self.assertTrue(rerun["reused"])
        # Transport retry with the same key replays the exact stored receipt.
        retry = self.call("ingest-width-batch", body, key="BATCH-RETRY-KEY")
        self.assertEqual(retry, first)
        # Same key with a different body is a transport conflict.
        with self.assertRaisesRegex(BusinessError, "different body"):
            self.call("ingest-width-batch", {**body, "at": AT + 1}, key="BATCH-RETRY-KEY")
        # Same batch id with different records is a domain conflict.
        with self.assertRaises(BusinessError) as conflict:
            self.call("ingest-width-batch", {**body, "records": body["records"][:1]})
        self.assertEqual(conflict.exception.code, "batch_conflict")

        # Draft preparation is upserted on the fixed (checklist, passage, access) key.
        for _ in range(2):
            self.call("prepare-opening-checklist",
                      {"checklist": "CL-IDEM", "campus": CAMPUS, "at": AT,
                       "batch": "BATCH-IDEM"})
        entry_rows = self.conn.execute(
            "SELECT count(*) FROM opening_entries WHERE checklist='CL-IDEM'").fetchone()[0]
        # Six campus passages (three seeded + three story) x three cohorts.
        self.assertEqual(entry_rows, 18)
        self.call("sign-opening-checklist", {"checklist": "CL-IDEM", "at": AT}, "admin")

        observations = self.conn.execute("SELECT count(*) FROM width_observations").fetchone()[0]
        batches = self.conn.execute("SELECT count(*) FROM width_batches").fetchone()[0]
        self.assertEqual((observations, batches), (3, 1))
        # Re-running the batch after signing still adds nothing.
        self.assertTrue(self.call("ingest-width-batch", body)["reused"])
        self.assertEqual(self.conn.execute("SELECT count(*) FROM width_observations").fetchone()[0], 3)
        self.assertEqual(
            self.conn.execute("SELECT count(*) FROM opening_entries WHERE checklist='CL-IDEM'").fetchone()[0],
            18)

    def test_range_policy_standalone_band_and_batch_wayfinding(self):
        self.call("set-width-policy", {"policy": "range", "at": AT - 40}, "admin")
        self.call("inspect-passage", {
            "passage": "RANGEHALL", "campus": CAMPUS, "segment": "开馆入口 RANGEHALL 读数范围",
            "width_cm": 100, "stairs": False, "lift": False, "at": AT - 3600,
            "expires": AT + 86400, "note": "range fixture", "expected": 0})
        body = {"batch": "BATCH-RANGE", "campus": CAMPUS, "at": AT - 20, "records": [
            record("R1", "RANGEHALL", 21),  # bare tens -> old tape band -> 210 cm
        ]}
        receipt = self.call("ingest-width-batch", body)
        self.assertEqual(receipt["width_updates"][0]["width_cm"], 210)
        sets = self.call("entrance-sets", {"campus": CAMPUS, "at": AT}, "viewer")
        self.assertIn("RANGEHALL", sets["entrance_sets"]["wide"])

        batch_answer = self.call("wayfinding-batch", {"campus": CAMPUS, "at": AT, "queries": [
            {"query": "RANGEHALL", "access": "wide"},
            {"query": "OLDHALL", "access": "wide"},
        ]}, "viewer")
        self.assertEqual(batch_answer["count"], 2)
        self.assertEqual(batch_answer["results"][0]["routes"][0]["passage"], "RANGEHALL")


class OpeningAcceptanceContractTests(unittest.TestCase):
    def test_full_500_plus_5000_workload_passes_and_under_ten_seconds(self):
        with storage.transaction(":memory:") as conn:
            report = acceptance.run_acceptance(conn)
        failed = [name for name, ok in report["invariants"].items() if not ok]
        self.assertEqual(failed, [], msg=json.dumps(report["invariants"], ensure_ascii=False))
        self.assertTrue(report["ok"])
        self.assertEqual(report["scale"]["inspections"], 500)
        self.assertEqual(report["scale"]["queries"], 5000)
        self.assertLess(report["timings_seconds"]["check_total"], 10.0)
        self.assertEqual(report["query_benchmark"]["eligible_targets_hidden"], 0)

    def test_cli_opening_check_reports_success_json(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = app.main(["opening-check", "--policy", "range"])
        self.assertEqual(code, 0)
        report = json.loads(buffer.getvalue())
        self.assertTrue(report["ok"], msg=json.dumps(report["invariants"], ensure_ascii=False))
        self.assertLess(report["timings_seconds"]["check_total"], 10.0)


if __name__ == "__main__":
    unittest.main()
