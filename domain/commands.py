"""Authorised operations for campus observations and publication."""
from domain import judgements, opening, passages, publishing, replay, shadow

ALL = ("viewer","operator","admin")
STAFF = ("operator","admin")
ADMIN = ("admin",)
OPERATIONS = {
    "inspect-passage":(passages.inspect,STAFF),
    "close-passage":(passages.close,STAFF),
    "passage-catalogue":(passages.catalogue,ALL),
    "expiring-inspections":(passages.expiring_inspections,STAFF),
    "inspection-history":(passages.history,STAFF),
    "register-width-crew":(opening.register_crew,STAFF),
    "width-crews":(opening.list_crews,STAFF),
    "set-width-policy":(opening.set_policy,ADMIN),
    "width-policy":(opening.policy_status,ALL),
    "ingest-width-batch":(opening.ingest_batch,STAFF),
    "preview-width-batch":(opening.preview_batch,STAFF),
    "entrance-sets":(opening.entrance_sets,ALL),
    "prepare-opening-checklist":(opening.prepare_checklist,STAFF),
    "sign-opening-checklist":(opening.sign_checklist,ADMIN),
    "opening-checklist":(opening.read_checklist,ALL),
    "opening-consistency":(opening.consistency_report,STAFF),
    "wayfinding-batch":(opening.batch_search,ALL),
    "open-judgement-book":(judgements.open_book,STAFF),
    "label-passage":(judgements.put_label,STAFF),
    "seal-judgements":(judgements.seal,ADMIN),
    "fork-judgements":(judgements.fork_book,STAFF),
    "locate-judgement":(judgements.locate_label,STAFF),
    "judgement-coverage":(judgements.coverage,STAFF),
    "judgement-status":(judgements.status,STAFF),
    "register-ranker":(shadow.configure,ADMIN),
    "retire-ranker":(shadow.retire,ADMIN),
    "observe-shadow-request":(shadow.capture,STAFF),
    "describe-ranker":(shadow.describe_build,STAFF),
    "probe-ranker":(shadow.shadow_only,STAFF),
    "shadow-samples":(shadow.sample_report,STAFF),
    "compare-rankers":(replay.run,STAFF),
    "comparison-coverage":(replay.missing_cases,STAFF),
    "comparison-cohort":(replay.cohort_details,STAFF),
    "comparison-failures":(replay.failures,STAFF),
    "initialise-campus-head":(publishing.initialise,ADMIN),
    "publish-ranker":(publishing.promote,ADMIN),
    "retract-live-ranker":(publishing.revert,ADMIN),
    "publication-incidents":(publishing.incident_records,STAFF),
    "publication-timeline":(publishing.timeline,ALL),
    "review-readiness":(publishing.explain,STAFF),
    "live-readiness":(publishing.live_readiness,ALL),
    "find-passage":(publishing.search,ALL),
}
NO_REPLAY = {key for key,(_,roles) in OPERATIONS.items() if roles == ALL} | {
    "judgement-status","shadow-samples","comparison-failures","review-readiness","inspection-history",
    "expiring-inspections","judgement-coverage","describe-ranker","probe-ranker","comparison-cohort",
    "publication-incidents","locate-judgement","comparison-coverage"
}
