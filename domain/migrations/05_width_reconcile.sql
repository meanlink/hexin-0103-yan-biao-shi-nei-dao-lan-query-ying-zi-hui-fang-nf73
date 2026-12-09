CREATE TABLE IF NOT EXISTS width_crews (
  crew TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  convention TEXT NOT NULL CHECK(convention IN ('cm','old_tape')),
  factor_cm INTEGER NOT NULL CHECK(factor_cm > 0),
  updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS width_policy (
  id INTEGER PRIMARY KEY CHECK(id = 1),
  policy TEXT NOT NULL CHECK(policy IN ('crew','range')),
  decided_by TEXT NOT NULL,
  decided_at INTEGER NOT NULL,
  reason TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS width_policy_decisions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  policy TEXT NOT NULL CHECK(policy IN ('crew','range')),
  decided_by TEXT NOT NULL,
  at INTEGER NOT NULL,
  reason TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS width_batches (
  batch TEXT PRIMARY KEY,
  campus TEXT NOT NULL,
  policy TEXT NOT NULL CHECK(policy IN ('crew','range')),
  digest TEXT NOT NULL,
  record_count INTEGER NOT NULL CHECK(record_count > 0),
  created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS width_observations (
  record_id TEXT NOT NULL,
  batch TEXT NOT NULL REFERENCES width_batches(batch),
  campus TEXT NOT NULL,
  passage TEXT NOT NULL,
  crew TEXT,
  raw_width INTEGER NOT NULL CHECK(raw_width > 0),
  raw_unit TEXT,
  scale_factor INTEGER NOT NULL CHECK(scale_factor > 0),
  width_cm INTEGER NOT NULL CHECK(width_cm > 0),
  basis TEXT NOT NULL CHECK(basis IN ('explicit_unit','crew','range_anchor','range_band')),
  at INTEGER NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(batch, record_id)
);

CREATE INDEX IF NOT EXISTS width_obs_passage_at ON width_observations(passage, at);
CREATE INDEX IF NOT EXISTS width_obs_batch ON width_observations(batch);

CREATE TABLE IF NOT EXISTS opening_checklists (
  checklist TEXT PRIMARY KEY,
  campus TEXT NOT NULL,
  batch TEXT REFERENCES width_batches(batch),
  policy TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('draft','signed')),
  created_at INTEGER NOT NULL,
  signed_at INTEGER,
  signed_by TEXT,
  digest TEXT,
  eligible_rows INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS opening_entries (
  checklist TEXT NOT NULL REFERENCES opening_checklists(checklist),
  passage TEXT NOT NULL,
  access TEXT NOT NULL CHECK(access IN ('standard','wide','step_free')),
  eligible INTEGER NOT NULL CHECK(eligible IN (0,1)),
  blocked_by TEXT,
  width_cm INTEGER NOT NULL CHECK(width_cm > 0),
  revision INTEGER NOT NULL,
  at INTEGER NOT NULL,
  PRIMARY KEY(checklist, passage, access)
);

CREATE INDEX IF NOT EXISTS opening_entries_sets
  ON opening_entries(checklist, access, eligible);
