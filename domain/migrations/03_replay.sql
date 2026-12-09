CREATE TABLE IF NOT EXISTS comparison_runs (
  comparison TEXT PRIMARY KEY,
  book TEXT NOT NULL REFERENCES judgement_books(book),
  control TEXT NOT NULL REFERENCES candidate_builds(build),
  shadow TEXT NOT NULL REFERENCES candidate_builds(build),
  started INTEGER NOT NULL,
  checked INTEGER NOT NULL,
  book_digest TEXT NOT NULL,
  input_digest TEXT NOT NULL,
  outcome TEXT NOT NULL,
  reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS comparison_cases (
  comparison TEXT NOT NULL REFERENCES comparison_runs(comparison),
  trace TEXT NOT NULL REFERENCES traffic_pairs(trace),
  scenario TEXT NOT NULL,
  access TEXT NOT NULL,
  control_score REAL NOT NULL,
  proposed_score REAL NOT NULL,
  forbidden_first INTEGER NOT NULL,
  details TEXT NOT NULL,
  PRIMARY KEY(comparison,trace)
);
