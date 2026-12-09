CREATE TABLE IF NOT EXISTS judgement_books (
  book TEXT PRIMARY KEY,
  campus TEXT NOT NULL,
  revision INTEGER NOT NULL,
  sealed INTEGER NOT NULL,
  digest TEXT
);
CREATE TABLE IF NOT EXISTS route_labels (
  book TEXT NOT NULL REFERENCES judgement_books(book),
  scenario TEXT NOT NULL,
  query TEXT NOT NULL,
  access TEXT NOT NULL CHECK(access IN ('standard','wide','step_free')),
  good TEXT NOT NULL REFERENCES passageways(passage),
  avoid TEXT REFERENCES passageways(passage),
  weight INTEGER NOT NULL CHECK(weight BETWEEN 1 AND 5),
  PRIMARY KEY(book,scenario),
  UNIQUE(book,query,access),
  CHECK(good<>avoid)
);
