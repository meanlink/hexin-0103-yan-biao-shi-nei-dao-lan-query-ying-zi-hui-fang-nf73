"""Reconcile width readings from the new centimetre sheets and the old tape.

The new crews record every width in canonical centimetres (``width_cm``).
The old measuring tape wrote a physical width of two-plus metres as a number
in the twenties: a raw ``21`` on the old sheet means about ``210 cm``, so the
old notation scale is ``factor_cm = 10``.  Old sheets often omit the tape
marker, which leaves a bare tens value ambiguous:

* ``21`` under the old-tape convention is ``210 cm`` -- a walkable wide hall;
* ``45`` read as centimetres is ``45 cm`` -- a genuinely narrow passage that
  fails the 90 cm wide / step-free threshold.

The duty supervisor decides how the legacy orders are backfilled:

``crew``
    Resolve every unmarked reading from the crew's registered measurement
    convention (the old crew used the old tape; the new crew uses cm).
``range``
    Infer the scale from the reading's numeric range: bare tens in the old
    tape band follow the calibrated ``x10`` notation, and same-passage
    centimetre anchors refine the choice when both crews measured the same
    corridor.

Every path produces one canonical integer-centimetre width.  That value is the
single width fact consumed by ``passages.reason`` and therefore by the opening
checklist, the catalogue and the public wayfinding search -- the same physical
width always yields the same passable entrance set.
"""
import re
import unicodedata

from runtime.errors import BusinessError

CM = "cm"
OLD_TAPE = "old_tape"

# Canonical convention -> raw reading multiplier to reach centimetres.
CONVENTION_FACTOR = {CM: 1, OLD_TAPE: 10}
POLICIES = ("crew", "range")

# Museum physical width band accepted by the inspection registry.
WIDTH_CM_MIN = 20
WIDTH_CM_MAX = 1200
RAW_MAX = 100_000

# Range policy: a bare value in the tens band ("几十") sits in the old tape's
# recorded notation range.  The calibration anchor is the ticket's own example:
# two-plus metres (200-299 cm) were written as twenty-plus (20-29).
RANGE_TENS_LOW = 10
RANGE_TENS_HIGH = 99

_UNIT_ALIASES = {
    "cm": CM, "cms": CM, "centimeter": CM, "centimeters": CM,
    "centimetre": CM, "centimetres": CM, "centi": CM,
    "厘米": CM, "公分": CM, "公厘": CM,
    "old_tape": OLD_TAPE, "oldtape": OLD_TAPE, "old": OLD_TAPE,
    "oldruler": OLD_TAPE, "oldtapemeasure": OLD_TAPE,
    "dm": OLD_TAPE, "dms": OLD_TAPE, "decimeter": OLD_TAPE,
    "decimeters": OLD_TAPE, "decimetre": OLD_TAPE, "decimetres": OLD_TAPE,
    "分米": OLD_TAPE, "旧尺": OLD_TAPE, "老尺": OLD_TAPE, "旧量尺": OLD_TAPE,
    "旧卷尺": OLD_TAPE, "市尺?": OLD_TAPE,
}
_COMPACT_RE = re.compile(r"[\s_\-\.]+")


def compact_text(value):
    """NFKC-normalise and strip separators so ``"Old Tape"`` matches ``old_tape``."""
    value = unicodedata.normalize("NFKC", value).strip().casefold()
    return _COMPACT_RE.sub("", value)


def canonical_unit(value):
    """Return the canonical convention for an explicit unit marker.

    ``None`` / empty means the sheet did not record its tape.  Unknown explicit
    markers are rejected rather than silently guessed.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise BusinessError("width unit must be text", 400)
    text = value.strip()
    if not text:
        return None
    key = compact_text(text)
    found = _UNIT_ALIASES.get(key) or _UNIT_ALIASES.get(text.casefold().strip())
    if found is None:
        raise BusinessError(f"Unknown width unit: {value!r}", 400)
    return found


def _raw_integer(raw, record_id=None):
    # bool is a subclass of int -- reject it explicitly.
    if type(raw) is not int:
        raise BusinessError(
            f"raw_width must be an integer reading{f' for {record_id}' if record_id else ''}", 400)
    if not 1 <= raw <= RAW_MAX:
        raise BusinessError(
            f"raw_width {raw} is outside the readable range{f' for {record_id}' if record_id else ''}", 400)
    return raw


def range_scale(raw, anchor_widths=None):
    """Infer the raw->cm factor from the reading range and optional anchors.

    Same-passage explicit centimetre readings (the two crews patrolled the
    same corridors) give the strongest range evidence: pick the scale whose
    conversion matches an anchor most closely.  Without anchors the calibrated
    tens band decides: ``10 <= raw <= 99`` is old-tape notation (x10),
    otherwise the reading is already in centimetres (x1).
    """
    anchors = [int(w) for w in (anchor_widths or ()) if isinstance(w, int) and w > 0]
    if anchors:
        def distance(factor):
            converted = raw * factor
            return min(abs(converted - anchor) for anchor in anchors)
        one, ten = distance(1), distance(10)
        if ten < one:
            return 10, "range_anchor"
        if one < ten:
            return 1, "range_anchor"
    if RANGE_TENS_LOW <= raw <= RANGE_TENS_HIGH:
        return 10, "range_band"
    return 1, "range_band"


def resolve_scale(raw, *, unit=None, crew_convention=None, policy="crew", anchor_widths=None):
    """Resolve the multiplier and provenance basis for one raw reading."""
    explicit = canonical_unit(unit)
    if explicit is not None:
        return CONVENTION_FACTOR[explicit], "explicit_unit"
    if policy == "crew":
        convention = canonical_unit(crew_convention) if crew_convention else None
        if convention is None:
            raise BusinessError(
                "Unmarked legacy sheet has no registered crew convention; "
                "register the crew or let the supervisor choose the range policy",
                409, code="width_ambiguous")
        return CONVENTION_FACTOR[convention], "crew"
    if policy == "range":
        return range_scale(raw, anchor_widths)
    raise BusinessError(f"Unknown width backfill policy: {policy!r}", 400)


def normalize_width(raw, *, unit=None, crew_convention=None, policy="crew",
                   anchor_widths=None, record_id=None):
    """Normalise one reading to canonical integer centimetres."""
    raw = _raw_integer(raw, record_id)
    factor, basis = resolve_scale(
        raw, unit=unit, crew_convention=crew_convention, policy=policy,
        anchor_widths=anchor_widths)
    width_cm = raw * factor
    if not WIDTH_CM_MIN <= width_cm <= WIDTH_CM_MAX:
        raise BusinessError(
            f"Normalised width {width_cm}cm from raw {raw} (x{factor}) is outside "
            f"the museum width band [{WIDTH_CM_MIN},{WIDTH_CM_MAX}]"
            f"{f' for {record_id}' if record_id else ''}", 400, code="width_out_of_band")
    return {"raw_width": raw, "scale_factor": factor, "width_cm": width_cm, "basis": basis}


def _pick(record, *keys):
    for key in keys:
        if key in record and record[key] is not None:
            return record[key]
    return None


def reconcile_records(records, policy, crews):
    """Normalise a whole intake batch.

    ``records`` are the raw inspection sheets.  ``crews`` maps crew id to its
    registered convention (``"cm"`` or ``"old_tape"``).  Explicit units always
    win; under the ``range`` policy, explicit centimetre readings of the same
    passage act as calibration anchors for unmarked sheets.
    """
    if not isinstance(records, list) or not records:
        raise BusinessError("width batch must contain at least one record", 400)
    if policy not in POLICIES:
        raise BusinessError(f"Unknown width backfill policy: {policy!r}", 400)

    parsed = []
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise BusinessError(f"Record {index} must be an object", 400)
        record_id = _pick(record, "record_id", "id", "sheet_id", "单号", "记录号")
        if not isinstance(record_id, str) or not record_id.strip():
            raise BusinessError(f"Record {index} is missing a record_id", 400)
        record_id = record_id.strip()
        passage = _pick(record, "passage", "passage_id", "通道", "通道号")
        if not isinstance(passage, str) or not passage.strip():
            raise BusinessError(f"Record {record_id} is missing a passage", 400)
        at = _pick(record, "at", "observed_at", "time", "观测时间")
        if type(at) is not int or at < 1:
            raise BusinessError(f"Record {record_id} needs an integer observation time", 400)
        crew = _pick(record, "crew", "crew_id", "team", "班组", "班组号")
        if crew is not None and not isinstance(crew, str):
            raise BusinessError(f"Record {record_id} crew must be text", 400)
        unit = _pick(record, "unit", "width_unit", "tape", "量尺", "单位")
        raw = _pick(record, "raw_width", "raw", "width_raw", "reading", "value", "width")
        note = _pick(record, "note", "备注") or ""
        if not isinstance(note, str):
            raise BusinessError(f"Record {record_id} note must be text", 400)
        parsed.append({
            "record_id": record_id,
            "passage": passage.strip(),
            "crew": crew.strip() if isinstance(crew, str) and crew.strip() else None,
            "unit": unit if isinstance(unit, str) else None,
            "raw_width": raw,
            "at": at,
            "note": note.strip()[:250],
        })

    # Pass 1: collect explicit centimetre anchors per passage for range calibration.
    anchors = {}
    for item in parsed:
        explicit = canonical_unit(item["unit"])
        if explicit == CM:
            value = _raw_integer(item["raw_width"], item["record_id"])
            anchors.setdefault(item["passage"], []).append(value)

    normalised = []
    for item in parsed:
        crew_convention = crews.get(item["crew"]) if item["crew"] else None
        result = normalize_width(
            item["raw_width"], unit=item["unit"], crew_convention=crew_convention,
            policy=policy, anchor_widths=anchors.get(item["passage"]),
            record_id=item["record_id"])
        normalised.append({**item, **result})
    return normalised


def canonical_winners(normalised):
    """Pick the one canonical width per passage from a reconciled batch.

    The most recent observation wins (late measurements supersede earlier
    ones, matching the inspection ordering rule); ties break on the stronger
    provenance basis and then the record id so reruns are deterministic.
    """
    basis_rank = {"explicit_unit": 4, "crew": 3, "range_anchor": 2, "range_band": 1}
    winners = {}
    for item in normalised:
        current = winners.get(item["passage"])
        key = (item["at"], basis_rank.get(item["basis"], 0), item["record_id"])
        if current is None or key > current["_key"]:
            winners[item["passage"]] = {**item, "_key": key}
    for winner in winners.values():
        winner.pop("_key", None)
    return winners
