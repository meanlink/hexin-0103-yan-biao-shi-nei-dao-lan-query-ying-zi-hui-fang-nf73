CREATE TABLE IF NOT EXISTS publishing_heads (
  campus TEXT PRIMARY KEY,
  build TEXT NOT NULL REFERENCES candidate_builds(build),
  revision INTEGER NOT NULL,
  switched INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS promotions (
  campus TEXT NOT NULL REFERENCES publishing_heads(campus),
  revision INTEGER NOT NULL,
  comparison TEXT NOT NULL REFERENCES comparison_runs(comparison),
  previous TEXT NOT NULL REFERENCES candidate_builds(build),
  revised TEXT NOT NULL REFERENCES candidate_builds(build),
  at INTEGER NOT NULL,
  PRIMARY KEY(campus,revision)
);
CREATE TABLE IF NOT EXISTS traffic_retractions (
  campus TEXT NOT NULL REFERENCES publishing_heads(campus),
  revision INTEGER NOT NULL,
  replaced TEXT NOT NULL REFERENCES candidate_builds(build),
  restored TEXT NOT NULL REFERENCES candidate_builds(build),
  at INTEGER NOT NULL,
  notice TEXT NOT NULL,
  PRIMARY KEY(campus,revision)
);
