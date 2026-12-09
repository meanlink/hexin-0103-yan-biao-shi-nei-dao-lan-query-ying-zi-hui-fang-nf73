CREATE TABLE IF NOT EXISTS candidate_builds (
  build TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  campus TEXT NOT NULL,
  version INTEGER NOT NULL,
  weights TEXT NOT NULL,
  checksum TEXT NOT NULL,
  disabled INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS traffic_pairs (
  trace TEXT NOT NULL,
  book TEXT NOT NULL REFERENCES judgement_books(book),
  scenario TEXT NOT NULL,
  control_build TEXT NOT NULL REFERENCES candidate_builds(build),
  shadow_build TEXT NOT NULL REFERENCES candidate_builds(build),
  at INTEGER NOT NULL,
  clean INTEGER NOT NULL CHECK(clean IN (0,1)),
  observed_query TEXT NOT NULL,
  PRIMARY KEY(trace),
  FOREIGN KEY(book,scenario) REFERENCES route_labels(book,scenario)
);
CREATE INDEX IF NOT EXISTS traffic_by_plan ON traffic_pairs(book,control_build,shadow_build,at);
